"""Gemini 企业登录态的账号云托管（可选，默认关闭）。

本机存储是唯一必需路径；开启 `FLUX_GEMINI_CLOUD_SYNC` 后，refresh token 与
project 配置会按 Flux `user_id` 加密托管到账号云，实现「一端登录全端继承、
一端退出全端失效」。账号云接口目前只在本文档中定义（见 docs/gemini-subscription.md），
本 PR 不部署生产；未部署时关闭开关即可，不影响本机工作。

安全边界（PR #63 验收 P2-1 后收紧）：
- **身份来自账号云会话**：请求只带 `Authorization: Bearer <账号云 access token>`，
  用户 id 由服务端从已验签的 JWT 推导；不再发送 `X-Flux-User`，也不再让客户端把
  user_id 拼进 URL。
- **独立信封密钥**：只接受 `FLUX_GEMINI_CLOUD_SECRET`，禁止回落到
  `FLUX_CLOUD_SECRET_KEY`（账号云 JWT 的 HS256 签名密钥）。密钥缺失或与签名密钥
  相同时同步整体关闭，并在状态里给出明确中文原因。
- **按会话用户加密**：SecretBox 密钥由「独立密钥 + 会话 user_id」派生，user_id 来自
  本机账号云会话，而不是请求头自报。
- 任何云端失败都只记 `last_error`，由服务层回落到本机存储，绝不影响本机登录态展示。
- 任何 token / secret 都不进日志。
"""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx

from flux.cloud.session import (
    CloudClient,
    CloudError,
    load_session,
    save_session,
)
from flux.config import Settings
from flux.core.context.secretbox import SecretBox
from flux.logging import get_logger

logger = get_logger(__name__)

#: 单次请求超时（秒）
_TIMEOUT = 15.0
#: 账号云连接器接口（不带 /api/v1，服务端从 Bearer JWT 推导 user_id）
_ACCOUNT_PATH = "/api/connectors/gemini-subscription"


class GeminiCloudUnavailable(RuntimeError):
    """账号云未配置 / 未登录 / 不可达。消息可直接展示给用户。"""


class GeminiCloudStore:
    """账号云托管客户端；只在 `enabled` 为真时发起网络请求。"""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self.last_error = ""

    # --- 配置 ---

    @property
    def base_url(self) -> str:
        raw = (self._settings.gemini_cloud_base_url or "").strip()
        if not raw:
            raw = (self._settings.cloud_base_url or "").strip()
        return raw.rstrip("/")

    @property
    def auth_base_url(self) -> str:
        """账号云登录 / 续期接口的基址（会话令牌属于账号云，不是 Gemini 托管地址）。"""
        raw = (self._settings.cloud_base_url or "").strip()
        return (raw or self.base_url).rstrip("/")

    @property
    def secret(self) -> str:
        """信封加密密钥：只使用独立的 `gemini_cloud_secret`，绝不回落。"""
        return (self._settings.gemini_cloud_secret or "").strip()

    @property
    def secret_conflicts_with_token_key(self) -> bool:
        """独立密钥是否误配成了账号云 JWT 签名密钥（同一把密钥=没有隔离）。"""
        raw = self.secret
        fallback = (self._settings.cloud_secret_key or "").strip()
        return bool(raw and fallback and raw == fallback)

    @property
    def user_id(self) -> str:
        """当前本机登录的 Flux 用户 id；没登录账号云时为空。

        该值来自本机账号云会话（由账号云登录流程写入），不是请求头或客户端自报。
        """
        session = load_session(self._settings.cloud_session_path)
        return (session.user_id or "").strip() if session is not None else ""

    @property
    def _has_session(self) -> bool:
        session = load_session(self._settings.cloud_session_path)
        return bool(session is not None and session.access_token and session.user_id)

    @property
    def enabled(self) -> bool:
        return bool(
            self._settings.gemini_cloud_sync
            and self.base_url
            and self.secret
            and not self.secret_conflicts_with_token_key
            and self._has_session
        )

    def unavailable_reason(self) -> str:
        if not self._settings.gemini_cloud_sync:
            return "账号云托管未开启"
        if not self.base_url:
            return "未配置账号云地址"
        if not self.secret:
            return (
                "未配置独立的 Gemini 账号云加密密钥（FLUX_GEMINI_CLOUD_SECRET）；"
                "为避免与账号云令牌签名密钥混用，已关闭账号云托管"
            )
        if self.secret_conflicts_with_token_key:
            return (
                "Gemini 账号云加密密钥不得与账号云令牌签名密钥（FLUX_CLOUD_SECRET_KEY）相同；"
                "已拒绝回落到账号云令牌签名密钥"
            )
        if not self._has_session:
            return "本机尚未登录 Flux 账号云"
        return ""

    # --- HTTP ---

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=_TIMEOUT, transport=self._transport)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _path(self) -> str:
        """用户资源路径不含 user_id：服务端从已验签 JWT 推导。"""
        return _ACCOUNT_PATH

    async def _bearer_token(self) -> str:
        """取账号云 access token；过期时用现有 refresh token 续期。"""
        session = load_session(self._settings.cloud_session_path)
        if session is None or not session.access_token:
            raise GeminiCloudUnavailable("本机尚未登录 Flux 账号云")
        if session.expired and session.refresh_token:
            try:
                refreshed = await CloudClient(self.auth_base_url).refresh(session.refresh_token)
            except CloudError as exc:
                raise GeminiCloudUnavailable("刷新账号云会话失败，请重新登录 Flux 账号云") from exc
            save_session(self._settings.cloud_session_path, refreshed)
            return refreshed.access_token
        return session.access_token

    @staticmethod
    def _headers(token: str, *, json_body: bool = False) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers

    def _box(self) -> SecretBox:
        """按会话用户派生的信封密钥：独立密钥 + 会话 user_id。"""
        if not self.secret or self.secret_conflicts_with_token_key:
            # 绝不拿空密钥 / JWT 签名密钥派生信封密钥。
            raise GeminiCloudUnavailable(self.unavailable_reason() or "Gemini 账号云加密密钥不可用")
        return SecretBox(f"{self.secret}:gemini-subscription:{self.user_id}")

    async def fetch(self) -> tuple[bool, dict[str, Any] | None]:
        """读取托管记录。

        返回 `(ok, record)`：`ok=False` 表示网络/服务失败（调用方回落本机）；
        `ok=True` 且 `record=None` 表示云端明确没有这份登录态（例如另一端已退出）。
        """
        self.last_error = ""
        if not self.enabled:
            return False, None
        try:
            token = await self._bearer_token()
            response = await self._http().get(
                self.base_url + self._path(), headers=self._headers(token)
            )
        except GeminiCloudUnavailable as exc:
            self.last_error = str(exc)
            return False, None
        except httpx.HTTPError as exc:
            self.last_error = f"连接账号云失败：{exc}"
            return False, None
        if response.status_code == 404:
            return True, None
        if response.status_code >= 400:
            self.last_error = f"账号云返回 HTTP {response.status_code}"
            return False, None
        payload = _payload_of(response)
        sealed = str(payload.get("payload") or "")
        if not sealed:
            return True, None
        try:
            raw = self._box().open(base64.b64decode(sealed))
            record = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self.last_error = "账号云托管记录无法解密（会话身份或独立密钥不匹配）"
            return False, None
        return True, record if isinstance(record, dict) else None

    async def push(self, record: dict[str, Any]) -> bool:
        """把记录加密托管到账号云；失败返回 False（只记 last_error）。"""
        self.last_error = ""
        if not self.enabled:
            return False
        plain = json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8")
        sealed = base64.b64encode(self._box().seal(plain)).decode("ascii")
        body = json.dumps({"payload": sealed}, ensure_ascii=False).encode("utf-8")
        try:
            token = await self._bearer_token()
            response = await self._http().put(
                self.base_url + self._path(),
                content=body,
                headers=self._headers(token, json_body=True),
            )
        except GeminiCloudUnavailable as exc:
            self.last_error = str(exc)
            return False
        except httpx.HTTPError as exc:
            self.last_error = f"连接账号云失败：{exc}"
            return False
        if response.status_code >= 400:
            self.last_error = f"账号云返回 HTTP {response.status_code}"
            return False
        return True

    async def delete(self) -> bool:
        """删除云端托管记录（退出登录时调用）；未启用或失败都返回 False。"""
        self.last_error = ""
        if not self.enabled:
            return False
        try:
            token = await self._bearer_token()
            response = await self._http().delete(
                self.base_url + self._path(), headers=self._headers(token)
            )
        except GeminiCloudUnavailable as exc:
            self.last_error = str(exc)
            return False
        except httpx.HTTPError as exc:
            self.last_error = f"连接账号云失败：{exc}"
            return False
        if response.status_code >= 400 and response.status_code != 404:
            self.last_error = f"账号云返回 HTTP {response.status_code}"
            return False
        return True


def _payload_of(response: httpx.Response) -> dict[str, Any]:
    """兼容账号云统一信封（`data`）与裸 JSON 两种返回形态。"""
    try:
        data = response.json()
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    inner = data.get("data")
    return inner if isinstance(inner, dict) else data


__all__ = ["GeminiCloudStore", "GeminiCloudUnavailable"]

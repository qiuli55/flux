"""Gemini 企业登录态的账号云托管（可选，默认关闭）。

本机存储是唯一必需路径；开启 `FLUX_GEMINI_CLOUD_SYNC` 后，refresh token 与
project 配置会按 Flux `user_id` 加密托管到账号云，实现「一端登录全端继承、
一端退出全端失效」。账号云接口目前只在本文档中定义（见 docs/gemini-subscription.md），
本 PR 不部署生产；未部署时关闭开关即可，不影响本机工作。

安全边界：
- 载荷在离开本机前用共享密钥派生出的 per-user SecretBox 加密，云端数据库只看到密文；
- 请求用 HMAC-SHA256 签名（方法 + 路径 + 用户 + 时间戳 + 载荷哈希），防篡改/重放；
- 任何云端失败都只记 `last_error`，由服务层回落到本机存储，绝不影响登录态展示；
- 任何 token / secret 都不进日志。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

import httpx

from flux.cloud.session import load_session
from flux.config import Settings
from flux.core.context.secretbox import SecretBox

#: 单次请求超时（秒）
_TIMEOUT = 15.0
#: 内部接口前缀（不带 /api/v1）
_INTERNAL_PREFIX = "/internal/gemini-subscription"


class GeminiCloudUnavailable(RuntimeError):
    """账号云未配置 / 未登录 / 不可达。消息可直接展示给用户。"""


class GeminiCloudStore:
    """账号云托管客户端；只在 `enabled` 为真时发起网络请求。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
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
    def secret(self) -> str:
        raw = (self._settings.gemini_cloud_secret or "").strip()
        if not raw:
            raw = (self._settings.cloud_secret_key or "").strip()
        return raw

    @property
    def user_id(self) -> str:
        """当前本机登录的 Flux 用户 id；没登录账号云时为空。"""
        session = load_session(self._settings.cloud_session_path)
        return (session.user_id or "").strip() if session is not None else ""

    @property
    def enabled(self) -> bool:
        return bool(
            self._settings.gemini_cloud_sync
            and self.base_url
            and self.secret
            and self.user_id
        )

    def unavailable_reason(self) -> str:
        if not self._settings.gemini_cloud_sync:
            return "账号云托管未开启"
        if not self.base_url:
            return "未配置账号云地址"
        if not self.secret:
            return "未配置账号云共享密钥"
        if not self.user_id:
            return "本机尚未登录 Flux 账号云"
        return ""

    # --- HTTP ---

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=_TIMEOUT)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _path(self) -> str:
        return f"{_INTERNAL_PREFIX}/{self.user_id}"

    def _sign_headers(self, method: str, body: bytes) -> dict[str, str]:
        timestamp = str(int(time.time()))
        body_hash = hashlib.sha256(body).hexdigest()
        message = "\n".join(
            [method.upper(), self._path(), self.user_id, timestamp, body_hash]
        ).encode("utf-8")
        signature = hmac.new(self.secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
        return {
            "X-Flux-User": self.user_id,
            "X-Flux-Timestamp": timestamp,
            "X-Flux-Signature": signature,
            "Content-Type": "application/json",
        }

    def _box(self) -> SecretBox:
        """按用户派生的信封密钥：共享密钥 + user_id。"""
        return SecretBox(f"{self.secret}:gemini-subscription:{self.user_id}")

    async def fetch(self) -> tuple[bool, dict[str, Any] | None]:
        """读取托管记录。

        返回 `(ok, record)`：`ok=False` 表示网络/服务失败（调用方回落本机）；
        `ok=True` 且 `record=None` 表示云端明确没有这份登录态（例如另一端已退出）。
        """
        self.last_error = ""
        if not self.enabled:
            return False, None
        headers = self._sign_headers("GET", b"")
        headers.pop("Content-Type", None)
        try:
            response = await self._http().get(self.base_url + self._path(), headers=headers)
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
            self.last_error = "账号云托管记录无法解密"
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
            response = await self._http().put(
                self.base_url + self._path(),
                content=body,
                headers=self._sign_headers("PUT", body),
            )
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
            response = await self._http().delete(
                self.base_url + self._path(), headers=self._sign_headers("DELETE", b"")
            )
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

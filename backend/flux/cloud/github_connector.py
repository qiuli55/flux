"""账号云 GitHub 连接器（B 机 `flux.qiuli55.top`）对接。

授权流程统一走 Flux 后端的 HTTPS 回调：本机向账号云登记 `state` 与 PKCE
`code_verifier`，GitHub 回跳后用 HMAC 内部接口一次性消费 state，再把换到的
token 托管到账号云（一端授权，全端生效）。

两类接口的鉴权方式不同：

- **用户态**（登记 state、读状态、读 token、断开）：`Authorization: Bearer
  <Flux Cloud access token>`；
- **内部接口**（消费 state、写入连接）：`FLUX_CLOUD_SECRET_KEY` 的 HMAC-SHA256，
  规范串 `{timestamp}.{METHOD}.{path}.{body_sha256_hex}`，路径不含 query。

token 只作为方法参数在内存里传递，不写日志、不落盘。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

import httpx

from flux.config import Settings
from flux.logging import get_logger

logger = get_logger(__name__)

_STATE_PATH = "/api/connectors/github/oauth/state"
_CONSUME_STATE_PATH = "/api/connectors/github/oauth/consume-state"
_STATUS_PATH = "/api/connectors/github/status"
_TOKEN_PATH = "/api/connectors/github/token"
_CONNECTION_PATH = "/api/connectors/github"
_INTERNAL_CONNECTION_PATH = "/api/connectors/github/internal/connection"

_TIMESTAMP_HEADER = "X-Flux-Cloud-Timestamp"
_SIGNATURE_HEADER = "X-Flux-Cloud-Signature"

#: 与账号云约定的时间窗（秒）。本机只负责签名，服务端负责校验。
MAX_CLOCK_SKEW_SECONDS = 300


class CloudConnectorError(RuntimeError):
    """账号云 GitHub 连接器接口调用失败（网络、状态码或响应格式）。

    `status_code` 让上层区分「暂时不可用」（网络错误 / 超时 / 5xx，允许短时离线
    回退）与「权威失败」（401 / 403 / 其它 4xx / 非 JSON / 200 无 token，不得回退）。
    网络错误与超时没有状态码（`None`），也属于可重试。错误消息里只放状态码，
    绝不放响应体或 token。
    """

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code

    @property
    def retryable(self) -> bool:
        """是否属于「暂时不可用」：网络错误 / 超时 / 5xx。"""
        return self.status_code is None or 500 <= self.status_code < 600


def sign_request(*, secret: str, timestamp: str, method: str, path: str, body: bytes) -> str:
    """计算账号云内部接口的 HMAC-SHA256 签名（hex）。

    规范串：`{timestamp}.{METHOD}.{path}.{sha256(body).hexdigest()}`，UTF-8 编码。
    """
    digest = hashlib.sha256(body).hexdigest()
    canonical = f"{timestamp}.{method.upper()}.{path}.{digest}"
    return hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


class GitHubConnectorCloud:
    """账号云 GitHub 连接器 HTTP 客户端。

    `transport` 仅供单测注入 `httpx.MockTransport`；生产保持 `None`。
    """

    def __init__(
        self,
        settings: Settings,
        *,
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._timeout = timeout
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    @property
    def base_url(self) -> str:
        return (self._settings.cloud_base_url or "").strip().rstrip("/")

    @property
    def secret(self) -> str:
        return (self._settings.cloud_secret_key or "").strip()

    def configured(self) -> bool:
        """用户态登记 + 内部回调都需要的配置是否齐全。"""
        return bool(self.base_url and self.secret)

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            kwargs: dict[str, Any] = {
                "base_url": self.base_url,
                "timeout": self._timeout,
            }
            if self._transport is not None:
                kwargs["transport"] = self._transport
            self._client = httpx.AsyncClient(**kwargs)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # --- 用户态接口 ---

    async def register_state(
        self,
        access_token: str,
        *,
        state: str,
        code_verifier: str,
        client_kind: str,
    ) -> dict[str, Any]:
        return await self._user_json(
            "POST",
            _STATE_PATH,
            access_token,
            {"state": state, "code_verifier": code_verifier, "client_kind": client_kind},
        )

    async def get_status(self, access_token: str) -> dict[str, Any] | None:
        """账号云上的 GitHub 连接状态；404 / 无响应时返回 None。"""
        return await self._user_json("GET", _STATUS_PATH, access_token, None, allow_404=True)

    async def get_token(self, access_token: str) -> dict[str, Any] | None:
        """取账号云托管的解密 token；未连接（404）返回 None。"""
        return await self._user_json("GET", _TOKEN_PATH, access_token, None, allow_404=True)

    async def delete_connection(self, access_token: str) -> None:
        await self._user_json("DELETE", _CONNECTION_PATH, access_token, None, allow_404=True)

    # --- 内部接口（HMAC） ---

    async def consume_state(self, state: str) -> dict[str, Any] | None:
        """一次性消费 state；账号云没有该 state 时返回 None。"""
        return await self._signed_json(
            "POST", _CONSUME_STATE_PATH, {"state": state}, allow_404=True
        )

    async def put_connection(
        self,
        *,
        user_id: int,
        github_token: str,
        token_type: str,
        scope: str,
        github_login: str,
        github_name: str,
        github_avatar_url: str,
    ) -> dict[str, Any]:
        return await self._signed_json(
            "PUT",
            _INTERNAL_CONNECTION_PATH,
            {
                "user_id": user_id,
                "access_token": github_token,
                "token_type": token_type,
                "scope": scope,
                "github_login": github_login,
                "github_name": github_name,
                "github_avatar_url": github_avatar_url,
            },
        )

    # --- HTTP 基础 ---

    async def _user_json(
        self,
        method: str,
        path: str,
        access_token: str,
        payload: dict[str, Any] | None,
        *,
        allow_404: bool = False,
    ) -> dict[str, Any] | None:
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {access_token}",
        }
        body = _encode_body(payload)
        if body is not None:
            headers["Content-Type"] = "application/json"
        return await self._send(method, path, headers=headers, body=body, allow_404=allow_404)

    async def _signed_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None,
        *,
        allow_404: bool = False,
    ) -> dict[str, Any] | None:
        secret = self.secret
        if not secret:
            raise CloudConnectorError("未配置 FLUX_CLOUD_SECRET_KEY，无法调用账号云内部接口")
        body = _encode_body(payload) or b""
        timestamp = str(int(time.time()))
        signature = sign_request(
            secret=secret,
            timestamp=timestamp,
            method=method,
            path=path,
            body=body,
        )
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            _TIMESTAMP_HEADER: timestamp,
            _SIGNATURE_HEADER: signature,
        }
        return await self._send(method, path, headers=headers, body=body, allow_404=allow_404)

    async def _send(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str],
        body: bytes | None,
        allow_404: bool,
    ) -> dict[str, Any] | None:
        try:
            response = await self._http().request(method, path, headers=headers, content=body)
        except httpx.HTTPError as exc:
            raise CloudConnectorError(f"账号云请求失败：{exc}") from exc
        if response.status_code == 404 and allow_404:
            return None
        if response.status_code >= 400:
            # 只记录状态码，不打印响应体——避免把任何凭据带进日志。
            raise CloudConnectorError(
                f"账号云返回 {response.status_code}",
                status_code=response.status_code,
            )
        if response.status_code == 204 or not response.content:
            return {}
        try:
            data = response.json()
        except ValueError as exc:
            # 2xx 但响应体不是 JSON：属于云端异常，不得当作「暂时不可用」回退。
            raise CloudConnectorError(
                "账号云返回了非 JSON 响应",
                status_code=response.status_code,
            ) from exc
        return data if isinstance(data, dict) else {}


def _encode_body(payload: dict[str, Any] | None) -> bytes | None:
    if payload is None:
        return None
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


__all__ = [
    "CloudConnectorError",
    "GitHubConnectorCloud",
    "MAX_CLOCK_SKEW_SECONDS",
    "sign_request",
]

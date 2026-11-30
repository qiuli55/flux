"""账号云 MCP 连接器客户端（B 机 `/api/connectors/mcp`）。

两条鉴权路径，严格区分：
- **用户态**：用本机 `~/.flux/cloud.json` 里已登录账号的 access token（Bearer）；
- **内部态**：A 机 flux-server 用 `FLUX_CLOUD_SECRET_KEY` 做 HMAC，用于回调消费
  state、回写 token、以及无用户请求上下文时读取凭据。

本模块不把 token、verifier、Authorization 头写进日志；异常消息只带状态码与
账号云返回的中文 detail。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

import httpx

from flux.cloud.session import CloudClient, CloudSession, load_session, save_session
from flux.config import Settings
from flux.logging import get_logger

logger = get_logger(__name__)

DEFAULT_TIMEOUT_SECONDS = 15.0

#: 与账号云 internal_auth 保持一致的请求头
TIMESTAMP_HEADER = "X-Flux-Cloud-Timestamp"
SIGNATURE_HEADER = "X-Flux-Cloud-Signature"

_PREFIX = "/api/connectors/mcp"


class McpCloudError(RuntimeError):
    """账号云 MCP 接口失败（网络、状态码或响应格式）。"""


class McpCloudLoginRequired(McpCloudError):
    """本机没有可用的 Flux 账号登录态。"""


class McpCloudNotFound(McpCloudError):
    """账号云上没有这条连接 / state。"""


class McpCloudConflict(McpCloudError):
    """state 重复登记等冲突。"""


def _body_sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


class McpCloudClient:
    def __init__(
        self,
        settings: Settings,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._timeout = timeout
        self._transport = transport
        self._base = (settings.cloud_base_url or "").rstrip("/")

    # ---------------------------------------------------------------- 用户态

    def _load_session(self) -> CloudSession:
        session = load_session(self._settings.cloud_session_path)
        if session is None:
            raise McpCloudLoginRequired("请先登录 Flux 账号，再连接需要授权的 MCP 服务。")
        return session

    async def _access_token(self) -> tuple[str, CloudSession]:
        session = self._load_session()
        if not session.expired:
            return session.access_token, session
        try:
            refreshed = await CloudClient(self._base, timeout=self._timeout).refresh(
                session.refresh_token
            )
        except Exception:  # noqa: BLE001 - 任何刷新失败都退化为「请重新登录」
            raise McpCloudLoginRequired("Flux 账号登录已过期，请重新登录 Flux 账号。") from None
        save_session(self._settings.cloud_session_path, refreshed)
        return refreshed.access_token, refreshed

    async def _user_request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        token, _session = await self._access_token()
        response = await self._send(method, path, token=token, json_body=json_body)
        if response.status_code == 401:
            # 账号云可能刚轮换令牌：强制刷新一次再重试
            session = self._load_session()
            try:
                refreshed = await CloudClient(self._base, timeout=self._timeout).refresh(
                    session.refresh_token
                )
            except Exception:  # noqa: BLE001
                raise McpCloudLoginRequired("Flux 账号登录已过期，请重新登录 Flux 账号。") from None
            save_session(self._settings.cloud_session_path, refreshed)
            response = await self._send(
                method, path, token=refreshed.access_token, json_body=json_body
            )
        return self._json_or_raise(method, path, response)

    async def _send(
        self,
        method: str,
        path: str,
        *,
        token: str = "",
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        request_headers = {"Accept": "application/json"}
        if token:
            request_headers["Authorization"] = f"Bearer {token}"
        if headers:
            request_headers.update(headers)
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                return await client.request(
                    method,
                    f"{self._base}{path}",
                    headers=request_headers,
                    json=json_body,
                )
        except httpx.TimeoutException:
            raise McpCloudError("账号云请求超时，请稍后重试。") from None
        except httpx.HTTPError:
            raise McpCloudError("无法连接账号云，请检查网络后重试。") from None

    async def current_user_id(self) -> int:
        """本机账号会话里的 user_id；缺失时要求重新登录，绝不猜。"""
        _token, session = await self._access_token()
        try:
            value = int(session.user_id)
        except (TypeError, ValueError):
            raise McpCloudLoginRequired("无法确认 Flux 账号身份，请重新登录 Flux 账号。") from None
        if value <= 0:
            raise McpCloudLoginRequired("无法确认 Flux 账号身份，请重新登录 Flux 账号。")
        return value

    async def register_state(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._user_request("POST", f"{_PREFIX}/oauth/state", json_body=payload)

    async def list_connections(self) -> list[dict[str, Any]]:
        payload = await self._user_request("GET", f"{_PREFIX}/connections")
        items = payload.get("items")
        return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []

    async def get_connection(self, connector_id: str) -> dict[str, Any]:
        return await self._user_request("GET", f"{_PREFIX}/connections/{_quote(connector_id)}")

    async def get_token(self, connector_id: str) -> dict[str, Any]:
        return await self._user_request(
            "GET", f"{_PREFIX}/connections/{_quote(connector_id)}/token"
        )

    async def delete_connection(self, connector_id: str) -> dict[str, Any]:
        return await self._user_request("DELETE", f"{_PREFIX}/connections/{_quote(connector_id)}")

    # ---------------------------------------------------------------- 内部 HMAC

    def _signed_headers(self, method: str, path: str, body: bytes) -> dict[str, str]:
        secret = (self._settings.cloud_secret_key or "").strip()
        if not secret:
            raise McpCloudError("账号云内部鉴权未配置（缺少 FLUX_CLOUD_SECRET_KEY）。")
        timestamp = str(int(time.time()))
        canonical = f"{timestamp}.{method.upper()}.{path}.{_body_sha256(body)}"
        signature = hmac.new(
            secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return {
            TIMESTAMP_HEADER: timestamp,
            SIGNATURE_HEADER: signature,
            "Content-Type": "application/json",
        }

    async def _internal_request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body = (
            json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            if payload is not None
            else b""
        )
        headers = self._signed_headers(method, path, body)
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                response = await client.request(
                    method, f"{self._base}{path}", content=body, headers=headers
                )
        except httpx.TimeoutException:
            raise McpCloudError("账号云内部请求超时。") from None
        except httpx.HTTPError:
            raise McpCloudError("无法连接账号云内部接口。") from None
        return self._json_or_raise(method, path, response)

    async def consume_state(self, state: str) -> dict[str, Any]:
        return await self._internal_request(
            "POST", f"{_PREFIX}/oauth/consume-state", {"state": state}
        )

    async def put_connection(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._internal_request("PUT", f"{_PREFIX}/internal/connections", payload)

    async def list_internal_connections(self, user_id: int) -> list[dict[str, Any]]:
        payload = await self._internal_request(
            "GET", f"{_PREFIX}/internal/connections/{int(user_id)}"
        )
        items = payload.get("items")
        return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []

    async def get_internal_token(self, user_id: int, connector_id: str) -> dict[str, Any]:
        return await self._internal_request(
            "GET",
            f"{_PREFIX}/internal/connections/{int(user_id)}/{_quote(connector_id)}/token",
        )

    # ---------------------------------------------------------------- 公共

    @staticmethod
    def _json_or_raise(method: str, path: str, response: httpx.Response) -> dict[str, Any]:
        if response.status_code == 404:
            raise McpCloudNotFound("账号云上不存在该 MCP 连接或授权状态。")
        if response.status_code == 409:
            raise McpCloudConflict("账号云拒绝了重复的授权状态。")
        if response.status_code == 401:
            raise McpCloudLoginRequired("请先登录 Flux 账号，再连接需要授权的 MCP 服务。")
        if response.status_code >= 400:
            detail = _detail(response)
            # 只记录路径与状态码；不记录响应全文（可能被上游塞入敏感信息）
            logger.warning(
                "账号云 MCP 请求失败 method=%s path=%s status=%s",
                method,
                path,
                response.status_code,
            )
            raise McpCloudError(detail or f"账号云返回 HTTP {response.status_code}。")
        try:
            payload = response.json()
        except ValueError:
            raise McpCloudError("账号云返回了非 JSON 响应。") from None
        if not isinstance(payload, dict):
            raise McpCloudError("账号云响应格式不正确。")
        return payload


def _detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return ""
    if isinstance(payload, dict):
        return str(payload.get("detail") or "").strip()
    return ""


def _quote(value: str) -> str:
    from urllib.parse import quote

    return quote((value or "").strip(), safe="")


__all__ = [
    "McpCloudClient",
    "McpCloudConflict",
    "McpCloudError",
    "McpCloudLoginRequired",
    "McpCloudNotFound",
]

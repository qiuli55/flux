"""MCP 远程服务的 OAuth 2.1 客户端流程（服务端实现）。

覆盖标准 MCP OAuth：
1. 从 `WWW-Authenticate: Bearer resource_metadata="..."` 取受保护资源元数据；
2. GET RFC 9728 protected-resource metadata，读出 authorization_servers；
3. 按 RFC 8414（issuer 带路径时两种拼接都试）做授权服务器发现；
4. 能动态注册就 POST registration_endpoint（公开客户端 + PKCE S256）；
5. 生成授权码 URL；回调里用 code + PKCE verifier 换票，并支持 refresh。

所有网络调用都可通过 `transport` 注入 httpx.MockTransport，单测不依赖外网。
本模块不记录也不返回 Authorization 头；异常消息只包含状态码与服务端 error 字段。
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit

import httpx

DEFAULT_TIMEOUT_SECONDS = 15.0

#: 授权码 + PKCE 必须声明的 response type
RESPONSE_TYPE_CODE = "code"
PKCE_METHOD = "S256"

#: WWW-Authenticate 里的 key=value 对（quoted 或 bare）
_AUTH_PARAM_RE = re.compile(r'([A-Za-z0-9_\-]+)\s*=\s*"([^"]*)"|([A-Za-z0-9_\-]+)\s*=\s*([^,\s]+)')


class McpOauthError(RuntimeError):
    """OAuth 发现 / 注册 / 换票失败；消息可直接展示给用户（全中文）。"""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ProtectedResourceMetadata:
    resource: str
    authorization_servers: tuple[str, ...]
    scopes_supported: tuple[str, ...]
    resource_metadata_url: str
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AuthorizationServerMetadata:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    registration_endpoint: str = ""
    scopes_supported: tuple[str, ...] = ()
    code_challenge_methods_supported: tuple[str, ...] = ()
    token_endpoint_auth_methods_supported: tuple[str, ...] = ()
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RegisteredClient:
    client_id: str
    client_secret: str = ""
    token_endpoint_auth_method: str = "none"


@dataclass(frozen=True)
class TokenResult:
    access_token: str
    refresh_token: str = ""
    token_type: str = "bearer"
    scope: str = ""
    expires_in: int | None = None


# ---------------------------------------------------------------- WWW-Authenticate


def parse_www_authenticate(value: str) -> dict[str, str]:
    """解析 `Bearer key="value", key2=value2`，返回小写键的参数字典。

    只提取参数，不区分 scheme；服务器可能同时返回多个 challenge，这里取最后一个
    带 resource_metadata 的即可，调用方只关心这些标准参数。
    """
    text = (value or "").strip()
    if not text:
        return {}
    result: dict[str, str] = {}
    for match in _AUTH_PARAM_RE.finditer(text):
        quoted_key, quoted_value, bare_key, bare_value = match.groups()
        key = (quoted_key or bare_key or "").strip().lower()
        val = quoted_value if quoted_key else (bare_value or "")
        if key:
            result[key] = val.strip()
    return result


def resource_metadata_from_header(value: str) -> str:
    return parse_www_authenticate(value).get("resource_metadata", "")


def fallback_resource_metadata_url(resource_url: str) -> str:
    """RFC 9728 的默认发现地址：在资源路径前插入 well-known 段。"""
    parts = urlsplit((resource_url or "").strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    path = parts.path.rstrip("/")
    well_known = "/.well-known/oauth-protected-resource"
    return urlunsplit((parts.scheme, parts.netloc, f"{well_known}{path}", "", ""))


def _authorization_server_candidates(issuer: str) -> list[str]:
    """RFC 8414：issuer 带路径时，well-known 段既可能拼在路径前，也可能拼在路径后。"""
    parts = urlsplit((issuer or "").strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return []
    base = f"{parts.scheme}://{parts.netloc}"
    path = parts.path.rstrip("/")
    candidates: list[str] = []
    for suffix in ("oauth-authorization-server", "openid-configuration"):
        if path:
            candidates.append(f"{base}/.well-known/{suffix}{path}")
            candidates.append(f"{base}{path}/.well-known/{suffix}")
        else:
            candidates.append(f"{base}/.well-known/{suffix}")
    return candidates


# ---------------------------------------------------------------- PKCE


def generate_pkce() -> tuple[str, str]:
    """返回 (code_verifier, code_challenge)，S256。"""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _token_error_message(payload: Mapping[str, Any] | None, status: int) -> str:
    if isinstance(payload, Mapping):
        code = str(payload.get("error") or "").strip()
        desc = str(payload.get("error_description") or "").strip()
        if code or desc:
            text = "：".join(item for item in (code, desc) if item)
            return f"OAuth 服务返回错误（HTTP {status}）：{text}"
    return f"OAuth 服务返回 HTTP {status}，未能完成令牌交换。"


class McpOauthClient:
    """MCP OAuth 发现 / 注册 / 换票 / 刷新。测试注入 `transport`。"""

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._timeout = timeout
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self._timeout,
            transport=self._transport,
            follow_redirects=True,
        )

    async def discover_protected_resource(
        self,
        resource_url: str,
        *,
        resource_metadata_url: str = "",
    ) -> ProtectedResourceMetadata:
        """GET RFC 9728 元数据；优先用 WWW-Authenticate 里给出的地址。"""
        candidates: list[str] = []
        if resource_metadata_url.strip():
            candidates.append(resource_metadata_url.strip())
        fallback = fallback_resource_metadata_url(resource_url)
        if fallback and fallback not in candidates:
            candidates.append(fallback)
        if not candidates:
            raise McpOauthError("MCP 服务地址无效，无法发现 OAuth 受保护资源元数据。")

        last_status: int | None = None
        async with self._client() as client:
            for candidate in candidates:
                try:
                    response = await client.get(candidate, headers={"Accept": "application/json"})
                except httpx.TimeoutException:
                    raise McpOauthError("获取 MCP 受保护资源元数据超时，请稍后重试。") from None
                except httpx.HTTPError:
                    continue
                last_status = response.status_code
                if response.status_code != 200:
                    continue
                try:
                    payload = response.json()
                except ValueError:
                    continue
                if not isinstance(payload, dict):
                    continue
                servers = payload.get("authorization_servers")
                authorization_servers = (
                    tuple(
                        str(item).strip()
                        for item in servers
                        if isinstance(item, str) and item.strip()
                    )
                    if isinstance(servers, list)
                    else ()
                )
                scopes = payload.get("scopes_supported")
                scopes_supported = (
                    tuple(
                        str(item).strip()
                        for item in scopes
                        if isinstance(item, str) and item.strip()
                    )
                    if isinstance(scopes, list)
                    else ()
                )
                return ProtectedResourceMetadata(
                    resource=str(payload.get("resource") or resource_url),
                    authorization_servers=authorization_servers,
                    scopes_supported=scopes_supported,
                    resource_metadata_url=candidate,
                    raw=payload,
                )
        suffix = f"（HTTP {last_status}）" if last_status is not None else ""
        raise McpOauthError(
            f"无法获取 MCP 受保护资源元数据{suffix}，该服务可能不支持标准 OAuth 发现。"
        )

    async def discover_authorization_server(self, issuer: str) -> AuthorizationServerMetadata:
        candidates = _authorization_server_candidates(issuer)
        if not candidates:
            raise McpOauthError("OAuth 授权服务器地址无效。")
        last_status: int | None = None
        async with self._client() as client:
            for candidate in candidates:
                try:
                    response = await client.get(candidate, headers={"Accept": "application/json"})
                except httpx.TimeoutException:
                    raise McpOauthError("OAuth 授权服务器发现超时，请稍后重试。") from None
                except httpx.HTTPError:
                    continue
                last_status = response.status_code
                if response.status_code != 200:
                    continue
                try:
                    payload = response.json()
                except ValueError:
                    continue
                if not isinstance(payload, dict):
                    continue
                authorization_endpoint = str(payload.get("authorization_endpoint") or "").strip()
                token_endpoint = str(payload.get("token_endpoint") or "").strip()
                if not authorization_endpoint or not token_endpoint:
                    continue
                return self._as_metadata(payload, issuer)
        suffix = f"（HTTP {last_status}）" if last_status is not None else ""
        raise McpOauthError(f"无法完成 OAuth 授权服务器发现{suffix}，该服务可能不支持标准 OAuth。")

    @staticmethod
    def _as_metadata(payload: Mapping[str, Any], issuer: str) -> AuthorizationServerMetadata:
        def _list(key: str) -> tuple[str, ...]:
            value = payload.get(key)
            if not isinstance(value, list):
                return ()
            return tuple(
                str(item).strip() for item in value if isinstance(item, str) and item.strip()
            )

        return AuthorizationServerMetadata(
            issuer=str(payload.get("issuer") or issuer),
            authorization_endpoint=str(payload.get("authorization_endpoint") or "").strip(),
            token_endpoint=str(payload.get("token_endpoint") or "").strip(),
            registration_endpoint=str(payload.get("registration_endpoint") or "").strip(),
            scopes_supported=_list("scopes_supported"),
            code_challenge_methods_supported=_list("code_challenge_methods_supported"),
            token_endpoint_auth_methods_supported=_list("token_endpoint_auth_methods_supported"),
            raw=payload,
        )

    async def register_client(
        self,
        metadata: AuthorizationServerMetadata,
        *,
        redirect_uri: str,
        scope: str = "",
        client_name: str = "Flux",
    ) -> RegisteredClient:
        """动态客户端注册（公开客户端优先，PKCE S256）。"""
        endpoint = metadata.registration_endpoint.strip()
        if not endpoint:
            raise McpOauthError(
                "该 MCP 服务的授权服务器不支持动态客户端注册，且 Flux 没有预注册客户端凭据。"
            )
        body: dict[str, Any] = {
            "client_name": client_name,
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }
        if scope:
            body["scope"] = scope
        async with self._client() as client:
            try:
                response = await client.post(
                    endpoint,
                    json=body,
                    headers={"Accept": "application/json"},
                )
            except httpx.TimeoutException:
                raise McpOauthError("动态客户端注册超时，请稍后重试。") from None
            except httpx.HTTPError:
                raise McpOauthError("无法连接 OAuth 注册端点，动态客户端注册失败。") from None
        if response.status_code >= 400:
            raise McpOauthError(
                f"动态客户端注册失败（HTTP {response.status_code}）。", status=response.status_code
            )
        try:
            payload = response.json()
        except ValueError:
            raise McpOauthError("动态客户端注册返回了非 JSON 响应。") from None
        if not isinstance(payload, dict):
            raise McpOauthError("动态客户端注册响应格式不正确。")
        client_id = str(payload.get("client_id") or "").strip()
        if not client_id:
            raise McpOauthError("动态客户端注册响应缺少 client_id。")
        return RegisteredClient(
            client_id=client_id,
            client_secret=str(payload.get("client_secret") or ""),
            token_endpoint_auth_method=str(payload.get("token_endpoint_auth_method") or "none"),
        )

    @staticmethod
    def authorization_url(
        *,
        authorization_endpoint: str,
        client_id: str,
        redirect_uri: str,
        state: str,
        code_challenge: str,
        scope: str = "",
        scope_param: str = "scope",
        extra_params: Mapping[str, str] | None = None,
    ) -> str:
        params: dict[str, str] = {
            "response_type": RESPONSE_TYPE_CODE,
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": PKCE_METHOD,
        }
        if scope:
            params[scope_param or "scope"] = scope
        for key, value in (extra_params or {}).items():
            if key and key not in params:
                params[key] = str(value)
        parts = urlsplit(authorization_endpoint)
        query = urlencode(params)
        existing = parts.query
        merged = f"{existing}&{query}" if existing else query
        return urlunsplit((parts.scheme, parts.netloc, parts.path, merged, parts.fragment))

    async def exchange_code(
        self,
        *,
        token_endpoint: str,
        code: str,
        redirect_uri: str,
        client_id: str,
        code_verifier: str,
        client_secret: str = "",
        resource: str = "",
    ) -> TokenResult:
        data: dict[str, str] = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": code_verifier,
        }
        if client_secret:
            data["client_secret"] = client_secret
        if resource:
            data["resource"] = resource
        return await self._token_request(token_endpoint, data)

    async def refresh(
        self,
        *,
        token_endpoint: str,
        refresh_token: str,
        client_id: str,
        client_secret: str = "",
        scope: str = "",
        resource: str = "",
    ) -> TokenResult:
        data: dict[str, str] = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
        }
        if client_secret:
            data["client_secret"] = client_secret
        if scope:
            data["scope"] = scope
        if resource:
            data["resource"] = resource
        return await self._token_request(token_endpoint, data)

    async def _token_request(self, token_endpoint: str, data: Mapping[str, str]) -> TokenResult:
        if not token_endpoint:
            raise McpOauthError("缺少 OAuth 令牌端点，无法完成授权。")
        async with self._client() as client:
            try:
                response = await client.post(
                    token_endpoint,
                    data=dict(data),
                    headers={"Accept": "application/json"},
                )
            except httpx.TimeoutException:
                raise McpOauthError("OAuth 令牌请求超时，请稍后重试。") from None
            except httpx.HTTPError:
                raise McpOauthError("无法连接 OAuth 令牌端点，令牌交换失败。") from None
        payload: Mapping[str, Any] | None = None
        try:
            parsed = response.json()
            if isinstance(parsed, dict):
                payload = parsed
        except ValueError:
            payload = None
        if response.status_code >= 400:
            raise McpOauthError(
                _token_error_message(payload, response.status_code), status=response.status_code
            )
        if payload is None:
            raise McpOauthError("OAuth 令牌端点返回了非 JSON 响应。")
        access_token = str(payload.get("access_token") or "").strip()
        if not access_token:
            raise McpOauthError("OAuth 令牌响应缺少 access_token。")
        expires_in = payload.get("expires_in")
        try:
            expires_value = int(expires_in) if expires_in is not None else None
        except (TypeError, ValueError):
            expires_value = None
        return TokenResult(
            access_token=access_token,
            refresh_token=str(payload.get("refresh_token") or ""),
            token_type=str(payload.get("token_type") or "bearer"),
            scope=str(payload.get("scope") or ""),
            expires_in=expires_value,
        )


def dumps_metadata(metadata: Mapping[str, Any] | None) -> str:
    """调试用：只输出非敏感字段名，绝不把 metadata 全文写日志。"""
    if not isinstance(metadata, Mapping):
        return "{}"
    return json.dumps(sorted(str(key) for key in metadata), ensure_ascii=False)


__all__ = [
    "AuthorizationServerMetadata",
    "DEFAULT_TIMEOUT_SECONDS",
    "McpOauthClient",
    "McpOauthError",
    "PKCE_METHOD",
    "ProtectedResourceMetadata",
    "RegisteredClient",
    "TokenResult",
    "fallback_resource_metadata_url",
    "generate_pkce",
    "parse_www_authenticate",
    "resource_metadata_from_header",
]

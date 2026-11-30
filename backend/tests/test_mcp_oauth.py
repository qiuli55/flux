"""MCP OAuth：发现 / DCR / PKCE / 换票 / 刷新、服务编排与统一回调。"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.mcp_cloud import McpCloudError, McpCloudLoginRequired, McpCloudNotFound
from flux.core.mcp_connectors import McpConnectorService
from flux.core.mcp_oauth import (
    AuthorizationServerMetadata,
    McpOauthClient,
    McpOauthError,
    ProtectedResourceMetadata,
    RegisteredClient,
    TokenResult,
    ensure_safe_remote_url,
    fallback_resource_metadata_url,
    parse_www_authenticate,
)
from flux.core.mcp_probe import McpProbeResult
from flux.errors import AuthenticationError, NotFoundError, ValidationError

REDIRECT = "https://example.com/api/v1/mcp/oauth/callback"


@pytest.fixture(autouse=True)
def _resolve_public_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    """把虚构域名解析成公网地址；SSRF 用例可在测试内再次 monkeypatch 成内网。"""
    monkeypatch.setattr(
        "flux.core.mcp_oauth._resolve_host_addresses",
        lambda host: ["8.8.8.8"],
    )


def _settings(tmp_path: Path, **overrides) -> Settings:
    base = Settings(
        env="test",
        log_level="WARNING",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'oauth.db'}",
        mcp_connectors_file=str(tmp_path / "mcp-connectors.json"),
        cloud_session_file=str(tmp_path / "cloud.json"),
        cloud_secret_key=None,
        mcp_oauth_redirect_uri=REDIRECT,
        mcp_google_client_id=None,
        mcp_google_client_secret=None,
        mcp_slack_client_id=None,
        mcp_slack_client_secret=None,
    )
    return base.model_copy(update=overrides) if overrides else base


# ---------------------------------------------------------------- 解析 / 发现


def test_parse_www_authenticate_and_fallback_url() -> None:
    header = (
        'Bearer resource_metadata="https://api.example.com/'
        '.well-known/oauth-protected-resource/mcp", error="invalid_token"'
    )
    parsed = parse_www_authenticate(header)
    assert parsed["resource_metadata"].endswith("/.well-known/oauth-protected-resource/mcp")
    assert parsed["error"] == "invalid_token"
    assert parse_www_authenticate("") == {}
    assert (
        fallback_resource_metadata_url("https://api.example.com/mcp")
        == "https://api.example.com/.well-known/oauth-protected-resource/mcp"
    )


def test_discovery_uses_rfc8414_path_forms_and_dcr() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url}")
        if (
            request.method == "GET"
            and request.url.path == "/.well-known/oauth-protected-resource/mcp"
        ):
            return httpx.Response(
                200,
                json={
                    "resource": "https://api.example.com/mcp",
                    "authorization_servers": ["https://auth.example/tenant"],
                    "scopes_supported": ["read", "offline_access"],
                },
            )
        if request.method == "GET" and request.url.path == (
            "/.well-known/oauth-authorization-server/tenant"
        ):
            # issuer 带路径时，第一种拼接不一定存在
            return httpx.Response(404)
        if request.method == "GET" and request.url.path == (
            "/tenant/.well-known/oauth-authorization-server"
        ):
            return httpx.Response(
                200,
                json={
                    "issuer": "https://auth.example/tenant",
                    "authorization_endpoint": "https://auth.example/authorize",
                    "token_endpoint": "https://auth.example/token",
                    "registration_endpoint": "https://auth.example/register",
                    "code_challenge_methods_supported": ["S256"],
                    "token_endpoint_auth_methods_supported": ["none"],
                },
            )
        if request.method == "POST" and request.url.path == "/register":
            body = json.loads(request.content)
            assert body["token_endpoint_auth_method"] == "none"
            assert body["redirect_uris"] == [REDIRECT]
            assert body["grant_types"] == ["authorization_code", "refresh_token"]
            return httpx.Response(201, json={"client_id": "client-1"})
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    client = McpOauthClient(transport=httpx.MockTransport(handler))

    async def run():
        prm = await client.discover_protected_resource(
            "https://api.example.com/mcp",
            resource_metadata_url=(
                "https://api.example.com/.well-known/oauth-protected-resource/mcp"
            ),
        )
        meta = await client.discover_authorization_server(prm.authorization_servers[0])
        registered = await client.register_client(
            meta, redirect_uri=REDIRECT, scope="read offline_access"
        )
        return prm, meta, registered

    prm, meta, registered = asyncio.run(run())
    assert prm.authorization_servers == ("https://auth.example/tenant",)
    assert meta.token_endpoint == "https://auth.example/token"
    assert registered.client_id == "client-1"
    # 确认两种 RFC 8414 拼接都尝试过
    assert any("/.well-known/oauth-authorization-server/tenant" in call for call in calls)
    assert any("/tenant/.well-known/oauth-authorization-server" in call for call in calls)


def test_protected_resource_mismatch_is_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "resource": "https://other.example/mcp",
                "authorization_servers": ["https://auth.example"],
            },
        )

    client = McpOauthClient(transport=httpx.MockTransport(handler))
    with pytest.raises(McpOauthError) as excinfo:
        asyncio.run(client.discover_protected_resource("https://api.example.com/mcp"))
    assert "resource" in str(excinfo.value)


def test_protected_resource_omitting_resource_is_allowed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"authorization_servers": ["https://auth.example"]},
        )

    client = McpOauthClient(transport=httpx.MockTransport(handler))
    prm = asyncio.run(client.discover_protected_resource("https://api.example.com/mcp"))
    assert prm.resource == "https://api.example.com/mcp"


def test_discovery_skips_private_resource_metadata_url() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        assert request.url.host != "169.254.169.254"
        return httpx.Response(
            200,
            json={
                "resource": "https://api.example.com/mcp",
                "authorization_servers": ["https://auth.example"],
            },
        )

    client = McpOauthClient(transport=httpx.MockTransport(handler))
    prm = asyncio.run(
        client.discover_protected_resource(
            "https://api.example.com/mcp",
            resource_metadata_url="https://169.254.169.254/latest/meta-data",
        )
    )
    assert prm.resource_metadata_url.startswith("https://api.example.com/")
    assert all("169.254.169.254" not in call for call in calls)


def test_metadata_discovery_does_not_follow_redirects() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(302, headers={"Location": "https://evil.example/steal"})

    client = McpOauthClient(transport=httpx.MockTransport(handler))
    with pytest.raises(McpOauthError):
        asyncio.run(client.discover_protected_resource("https://api.example.com/mcp"))
    assert calls
    assert all("evil.example" not in call for call in calls)


def test_token_request_does_not_follow_redirects() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(307, headers={"Location": "https://evil.example/steal"})

    client = McpOauthClient(transport=httpx.MockTransport(handler))

    async def run() -> None:
        with pytest.raises(McpOauthError):
            await client.exchange_code(
                token_endpoint="https://auth.example/token",
                code="the-code",
                redirect_uri=REDIRECT,
                client_id="client-1",
                code_verifier="verifier-1",
                client_secret="fictional-client-secret",
            )

    asyncio.run(run())
    assert len(calls) == 1
    assert all("evil.example" not in call for call in calls)


def test_exchange_sends_resource_parameter() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.content.decode()
        return httpx.Response(
            200,
            json={"access_token": "access-from-exchange", "token_type": "bearer"},
        )

    client = McpOauthClient(transport=httpx.MockTransport(handler))

    async def run() -> TokenResult:
        return await client.exchange_code(
            token_endpoint="https://auth.example/token",
            code="the-code",
            redirect_uri=REDIRECT,
            client_id="client-1",
            code_verifier="verifier-1",
            resource="https://api.example.com/mcp",
        )

    asyncio.run(run())
    assert "resource=https%3A%2F%2Fapi.example.com%2Fmcp" in seen["body"]


def test_refresh_sends_resource_parameter() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.content.decode()
        return httpx.Response(
            200,
            json={"access_token": "access-after-refresh", "token_type": "bearer"},
        )

    client = McpOauthClient(transport=httpx.MockTransport(handler))

    async def run() -> TokenResult:
        return await client.refresh(
            token_endpoint="https://auth.example/token",
            refresh_token="fictional-refresh-token",
            client_id="client-1",
            resource="https://api.example.com/mcp",
        )

    asyncio.run(run())
    assert "resource=https%3A%2F%2Fapi.example.com%2Fmcp" in seen["body"]


def test_authorization_url_contains_pkce_and_no_verifier() -> None:
    url = McpOauthClient.authorization_url(
        authorization_endpoint="https://auth.example/authorize",
        client_id="client-1",
        redirect_uri=REDIRECT,
        state="state-1",
        code_challenge="challenge-1",
        scope="read write",
    )
    assert "code_challenge=challenge-1" in url
    assert "code_challenge_method=S256" in url
    assert "response_type=code" in url
    assert "scope=read+write" in url
    assert "state=state-1" in url
    assert "verifier" not in url


def test_authorization_url_requires_https_and_carries_resource() -> None:
    url = McpOauthClient.authorization_url(
        authorization_endpoint="https://auth.example/authorize",
        client_id="client-1",
        redirect_uri=REDIRECT,
        state="state-1",
        code_challenge="challenge-1",
        resource="https://api.example.com/mcp",
    )
    assert "resource=https%3A%2F%2Fapi.example.com%2Fmcp" in url

    with pytest.raises(McpOauthError):
        McpOauthClient.authorization_url(
            authorization_endpoint="http://auth.example/authorize",
            client_id="client-1",
            redirect_uri=REDIRECT,
            state="state-1",
            code_challenge="challenge-1",
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://api.example.com/mcp",
        "https://127.0.0.1/mcp",
        "https://10.0.0.1/mcp",
        "https://169.254.169.254/latest/meta-data",
        "https://[::1]/mcp",
    ],
)
def test_ensure_safe_remote_url_rejects_unsafe_targets(url: str) -> None:
    with pytest.raises(McpOauthError):
        ensure_safe_remote_url(url)


def test_ensure_safe_remote_url_rejects_host_resolving_to_private(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flux.core.mcp_oauth._resolve_host_addresses",
        lambda host: ["10.0.0.1"],
    )
    with pytest.raises(McpOauthError):
        ensure_safe_remote_url("https://api.example.com/mcp")


def test_ensure_safe_remote_url_rejects_unresolvable_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _boom(host: str) -> list[str]:
        raise OSError("dns failure")

    monkeypatch.setattr("flux.core.mcp_oauth._resolve_host_addresses", _boom)
    with pytest.raises(McpOauthError):
        ensure_safe_remote_url("https://api.example.com/mcp")


def test_exchange_and_refresh_error_is_readable_and_safe() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            body = request.content.decode()
            if "grant_type=refresh_token" in body:
                return httpx.Response(
                    400,
                    json={"error": "invalid_grant", "error_description": "refresh expired"},
                )
            return httpx.Response(
                200,
                json={
                    "access_token": "access-token-value",
                    "refresh_token": "refresh-token-value",
                    "token_type": "bearer",
                    "expires_in": 3600,
                    "scope": "read",
                },
            )
        raise AssertionError(request.url)

    client = McpOauthClient(transport=httpx.MockTransport(handler))

    async def run():
        token = await client.exchange_code(
            token_endpoint="https://auth.example/token",
            code="the-code",
            redirect_uri=REDIRECT,
            client_id="client-1",
            code_verifier="verifier-1",
        )
        with pytest.raises(McpOauthError) as excinfo:
            await client.refresh(
                token_endpoint="https://auth.example/token",
                refresh_token="refresh-token-value",
                client_id="client-1",
            )
        return token, excinfo.value

    token, error = asyncio.run(run())
    assert token.access_token == "access-token-value"
    assert token.refresh_token == "refresh-token-value"
    assert "invalid_grant" in str(error)
    assert error.status == 400
    # 错误消息不能回显 token 明文
    assert "access-token-value" not in str(error)
    assert "refresh-token-value" not in str(error)


# ---------------------------------------------------------------- 服务编排


class _AuthProber:
    """未授权 401，带 Authorization 时成功。"""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def probe(self, url: str, *, authorization: str = "") -> McpProbeResult:
        self.calls.append(authorization)
        if not authorization:
            return McpProbeResult(
                ok=False,
                error="服务器要求认证（HTTP 401）",
                auth_required=True,
                status=401,
                www_authenticate=(
                    'Bearer resource_metadata="https://api.example.com/'
                    '.well-known/oauth-protected-resource/mcp"'
                ),
                resource_metadata=(
                    "https://api.example.com/.well-known/oauth-protected-resource/mcp"
                ),
            )
        return McpProbeResult(ok=True, tools=("search", "fetch"), server_name="demo")


class _PublicProber:
    """公开 MCP：无需鉴权即可探测成功。"""

    async def probe(self, url: str) -> McpProbeResult:
        return McpProbeResult(ok=True, tools=("search",), server_name="public")


class _FakeOauth:
    def __init__(self, *, discovery_ok: bool = True, refresh_ok: bool = True) -> None:
        self.discovery_ok = discovery_ok
        self.refresh_ok = refresh_ok
        self.registered: list[str] = []

    async def discover_protected_resource(self, resource_url, *, resource_metadata_url=""):
        if not self.discovery_ok:
            raise McpOauthError("无法获取受保护资源元数据")
        return ProtectedResourceMetadata(
            resource=resource_url,
            authorization_servers=("https://auth.example",),
            scopes_supported=("default", "offline_access"),
            resource_metadata_url=resource_metadata_url
            or "https://api.example.com/.well-known/oauth-protected-resource/mcp",
        )

    async def discover_authorization_server(self, issuer):
        if not self.discovery_ok:
            raise McpOauthError("无法完成授权服务器发现")
        return AuthorizationServerMetadata(
            issuer=issuer,
            authorization_endpoint="https://auth.example/authorize",
            token_endpoint="https://auth.example/token",
            registration_endpoint="https://auth.example/register",
            code_challenge_methods_supported=("S256",),
        )

    async def register_client(self, metadata, *, redirect_uri, scope=""):
        self.registered.append(scope)
        return RegisteredClient(
            client_id="dcr-client", client_secret="dcr-secret", token_endpoint_auth_method="none"
        )

    async def exchange_code(self, **kwargs):
        return TokenResult(
            access_token="access-from-exchange",
            refresh_token="refresh-from-exchange",
            token_type="bearer",
            scope="default",
            expires_in=3600,
        )

    async def refresh(self, **kwargs):
        if not self.refresh_ok:
            raise McpOauthError("刷新令牌被拒绝", status=400)
        return TokenResult(
            access_token="access-after-refresh",
            refresh_token="refresh-after-refresh",
            token_type="bearer",
            scope="default",
            expires_in=3600,
        )


@dataclass
class _FakeCloud:
    user_id: int = 7
    states: dict[str, dict] = field(default_factory=dict)
    connections: dict[str, dict] = field(default_factory=dict)
    deleted: list[str] = field(default_factory=list)
    delete_error: Exception | None = None

    async def current_user_id(self) -> int:
        return self.user_id

    async def register_state(self, payload):
        self.states[payload["state"]] = payload
        return {"state": payload["state"], "expires_in": 600}

    async def list_connections(self):
        return list(self.connections.values())

    async def get_token(self, connector_id):
        conn = self.connections.get(connector_id)
        if conn is None:
            from flux.core.mcp_cloud import McpCloudNotFound

            raise McpCloudNotFound("尚未连接")
        return {**conn, "user_id": self.user_id}

    async def put_connection(self, payload):
        self.connections[payload["connector_id"]] = dict(payload)
        return payload

    async def delete_connection(self, connector_id):
        self.deleted.append(connector_id)
        if self.delete_error is not None:
            raise self.delete_error
        removed = self.connections.pop(connector_id, None) is not None
        return {"removed": removed}

    async def consume_state(self, state):
        payload = self.states.pop(state, None)
        if payload is None:
            from flux.core.mcp_cloud import McpCloudNotFound

            raise McpCloudNotFound("授权状态不存在或已过期")
        payload = dict(payload)
        payload["user_id"] = self.user_id
        return payload


def _service(tmp_path, *, prober=None, oauth=None, cloud=None, settings=None):
    return McpConnectorService(
        settings or _settings(tmp_path),
        prober=prober or _AuthProber(),
        oauth=oauth or _FakeOauth(),
        cloud=cloud or _FakeCloud(),
    )


def _authorize_custom(
    service, cloud, *, name: str = "私有 MCP", url: str = "https://api.example.com/mcp"
):
    """走真实 add → oauth_start → complete_oauth 完成自定义连接器授权。"""
    item = asyncio.run(service.add(name, url))
    assert item["status"] == "needs_auth"
    asyncio.run(service.oauth_start(connector_id=item["id"]))
    state = next(iter(cloud.states))
    result = asyncio.run(service.complete_oauth(state, "the-code"))
    assert result["status"] == "connected"
    return item


class _RecordingOauth(_FakeOauth):
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.exchanges: list[dict] = []
        self.refreshes: list[dict] = []

    async def exchange_code(self, **kwargs):
        self.exchanges.append(dict(kwargs))
        return await super().exchange_code(**kwargs)

    async def refresh(self, **kwargs):
        self.refreshes.append(dict(kwargs))
        return await super().refresh(**kwargs)


class _RecordingProber(_AuthProber):
    def __init__(self) -> None:
        super().__init__()
        self.urls: list[str] = []

    async def probe(self, url: str, *, authorization: str = "") -> McpProbeResult:
        self.urls.append(url)
        return await super().probe(url, authorization=authorization)


class _PrivateTokenOauth(_FakeOauth):
    async def discover_authorization_server(self, issuer):
        return AuthorizationServerMetadata(
            issuer=issuer,
            authorization_endpoint="https://auth.example/authorize",
            token_endpoint="https://10.0.0.1/token",
            registration_endpoint="https://auth.example/register",
            code_challenge_methods_supported=("S256",),
        )


def test_add_auth_required_saves_needs_auth_not_connected(tmp_path: Path) -> None:
    service = _service(tmp_path)
    item = asyncio.run(service.add("私有 MCP", "https://api.example.com/mcp"))
    assert item["status"] == "needs_auth"
    assert item["status"] != "connected"
    assert item["auth_mode"] == "oauth"
    assert item["manual_token_allowed"] is False
    assert service.servers() == {}
    assert service.path.is_file()


def test_add_discovery_failure_allows_manual_token_only(tmp_path: Path) -> None:
    service = _service(tmp_path, oauth=_FakeOauth(discovery_ok=False))
    item = asyncio.run(service.add("私有 MCP", "https://api.example.com/mcp"))
    assert item["status"] == "needs_auth"
    assert item["manual_token_allowed"] is True
    assert "手动" in item["error"]


def test_oauth_start_dcr_returns_authorization_url_without_verifier(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)
    result = asyncio.run(service.oauth_start(connector_id="notion", client_kind="mobile"))
    url = result["authorization_url"]
    assert result["status"] == "needs_auth"
    assert "https://auth.example/authorize" in url
    assert "code_challenge_method=S256" in url
    assert "client_id=dcr-client" in url
    assert "verifier" not in url
    registered = next(iter(cloud.states.values()))
    assert registered["connector_kind"] == "builtin"
    assert registered["client_kind"] == "mobile"
    assert registered["client_id"] == "dcr-client"
    assert registered["code_verifier"]
    assert registered["code_verifier"] not in url


def test_oauth_start_figma_is_rejected_with_reason(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)
    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(service.oauth_start(connector_id="figma"))
    assert "尚未获准" in str(excinfo.value)
    assert cloud.states == {}


def test_oauth_start_google_without_credentials_is_rejected(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)
    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(service.oauth_start(connector_id="gmail"))
    assert "应用凭据" in str(excinfo.value)
    assert cloud.states == {}


def test_oauth_start_requires_flux_login(tmp_path: Path) -> None:
    class _NoLoginCloud(_FakeCloud):
        async def register_state(self, payload):
            from flux.core.mcp_cloud import McpCloudLoginRequired

            raise McpCloudLoginRequired("请先登录 Flux 账号，再连接需要授权的 MCP 服务。")

    service = _service(tmp_path, cloud=_NoLoginCloud())
    with pytest.raises(AuthenticationError) as excinfo:
        asyncio.run(service.oauth_start(connector_id="notion"))
    assert "请先登录 Flux 账号" in str(excinfo.value)


def test_complete_oauth_writes_connected_connection(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)
    asyncio.run(service.oauth_start(connector_id="notion", client_kind="web"))
    state = next(iter(cloud.states))

    result = asyncio.run(service.complete_oauth(state, "the-code"))
    assert result["status"] == "connected"
    assert result["tools"] == ["search", "fetch"]
    conn = cloud.connections["notion"]
    assert conn["status"] == "connected"
    assert conn["access_token"] == "access-from-exchange"
    assert conn["refresh_token"] == "refresh-from-exchange"
    assert conn["client_id"] == "dcr-client"
    # state 一次性
    with pytest.raises(McpOauthError):
        asyncio.run(service.complete_oauth(state, "the-code"))
    assert cloud.connections["notion"]["status"] == "connected"


def test_complete_oauth_probe_failure_is_not_connected(tmp_path: Path) -> None:
    class _StillUnauthorized(_AuthProber):
        async def probe(self, url, *, authorization=""):
            if not authorization:
                return await super().probe(url, authorization=authorization)
            return McpProbeResult(
                ok=False, error="tools/list 返回 401", auth_required=True, status=401
            )

    cloud = _FakeCloud()
    service = _service(tmp_path, prober=_StillUnauthorized(), cloud=cloud)
    asyncio.run(service.oauth_start(connector_id="notion"))
    state = next(iter(cloud.states))
    result = asyncio.run(service.complete_oauth(state, "the-code"))
    assert result["status"] != "connected"
    assert cloud.connections["notion"]["status"] == "error"


def test_probe_refreshes_expired_token_and_recovers(tmp_path: Path) -> None:
    class _RefreshProber(_AuthProber):
        def __init__(self) -> None:
            super().__init__()
            self.authorized_calls = 0

        async def probe(self, url, *, authorization=""):
            if authorization:
                self.authorized_calls += 1
                if self.authorized_calls == 1:
                    return McpProbeResult(
                        ok=False, error="令牌过期", auth_required=True, status=401
                    )
                return McpProbeResult(ok=True, tools=("search",))
            return await super().probe(url, authorization=authorization)

    cloud = _FakeCloud()
    cloud.connections["notion"] = {
        "connector_id": "notion",
        "name": "Notion",
        "url": "https://mcp.notion.com/mcp",
        "access_token": "expired-access",
        "refresh_token": "old-refresh",
        "client_id": "dcr-client",
        "client_secret": "dcr-secret",
        "token_endpoint": "https://auth.example/token",
        "status": "connected",
        "tools": [],
    }
    service = _service(tmp_path, prober=_RefreshProber(), cloud=cloud)
    item = asyncio.run(service.probe("notion"))
    assert item["status"] == "connected"
    assert item["tools"] == ["search"]
    assert cloud.connections["notion"]["access_token"] == "access-after-refresh"
    assert cloud.connections["notion"]["status"] == "connected"


def test_probe_refresh_failure_marks_needs_reauth(tmp_path: Path) -> None:
    class _ExpiredProber(_AuthProber):
        async def probe(self, url, *, authorization=""):
            if authorization:
                return McpProbeResult(ok=False, error="令牌过期", auth_required=True, status=401)
            return await super().probe(url, authorization=authorization)

    cloud = _FakeCloud()
    cloud.connections["notion"] = {
        "connector_id": "notion",
        "name": "Notion",
        "url": "https://mcp.notion.com/mcp",
        "access_token": "expired-access",
        "refresh_token": "old-refresh",
        "client_id": "dcr-client",
        "client_secret": "dcr-secret",
        "token_endpoint": "https://auth.example/token",
        "status": "connected",
        "tools": [],
    }
    service = _service(
        tmp_path, prober=_ExpiredProber(), oauth=_FakeOauth(refresh_ok=False), cloud=cloud
    )
    item = asyncio.run(service.probe("notion"))
    assert item["status"] == "needs_reauth"
    assert "刷新" in (item["error"] or "")
    assert cloud.connections["notion"]["status"] == "needs_reauth"


def test_manual_token_requires_discovery_failure_and_stays_out_of_list(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    service = _service(tmp_path, oauth=_FakeOauth(discovery_ok=False), cloud=cloud)
    item = asyncio.run(
        service.add(
            "手动 MCP",
            "https://api.example.com/mcp",
            access_token="manual-token-value",
            auth_mode="manual",
        )
    )
    assert item["status"] == "connected"
    assert item["auth_mode"] == "manual"
    assert "manual-token-value" not in json.dumps(service.list_custom(), ensure_ascii=False)
    stored = cloud.connections[item["id"]]
    assert stored["access_token"] == "manual-token-value"


def test_manual_token_rejected_when_oauth_discovery_works(tmp_path: Path) -> None:
    service = _service(tmp_path, oauth=_FakeOauth(discovery_ok=True))
    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(
            service.add(
                "手动 MCP",
                "https://api.example.com/mcp",
                access_token="manual-token-value",
                auth_mode="manual",
            )
        )
    assert "标准 OAuth" in str(excinfo.value)
    assert service.list_custom() == []


def test_servers_with_tokens_injects_authorization_only_for_oauth(tmp_path: Path) -> None:
    class _PublicOnlyProber:
        async def probe(self, url, *, authorization=""):
            return McpProbeResult(ok=True, tools=("search",))

    cloud = _FakeCloud()
    service = _service(tmp_path, prober=_PublicOnlyProber(), cloud=cloud)
    public = asyncio.run(service.add("公开 MCP", "https://public.example.com/mcp"))
    assert public["status"] == "connected"

    cloud.connections["notion"] = {
        "connector_id": "notion",
        "name": "Notion",
        "url": "https://mcp.notion.com/mcp",
        "access_token": "cloud-access-token",
        "status": "connected",
        "tools": ["search"],
    }
    view = asyncio.run(service.servers_with_tokens())
    assert view["公开 MCP"] == {"url": "https://public.example.com/mcp"}
    assert view["Notion"]["url"] == "https://mcp.notion.com/mcp"
    assert view["Notion"]["headers"]["Authorization"].startswith("Bearer ")
    # 同步视图不注入 OAuth token
    assert service.servers() == {"公开 MCP": {"url": "https://public.example.com/mcp"}}


def test_runtime_injection_refreshes_expired_token(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    cloud.connections["notion"] = {
        "connector_id": "notion",
        "name": "Notion",
        "url": "https://mcp.notion.com/mcp",
        "access_token": "expired-access",
        "refresh_token": "old-refresh",
        "client_id": "dcr-client",
        "client_secret": "dcr-secret",
        "token_endpoint": "https://auth.example/token",
        "status": "connected",
        "tools": ["search"],
        "expires_at": "2000-01-01T00:00:00+00:00",
    }
    service = _service(tmp_path, cloud=cloud)
    view = asyncio.run(service.servers_with_tokens())
    assert view["Notion"]["headers"]["Authorization"].endswith("access-after-refresh")
    assert cloud.connections["notion"]["access_token"] == "access-after-refresh"
    assert cloud.connections["notion"]["status"] == "connected"


def test_runtime_injection_refresh_failure_marks_needs_reauth(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    cloud.connections["notion"] = {
        "connector_id": "notion",
        "name": "Notion",
        "url": "https://mcp.notion.com/mcp",
        "access_token": "expired-access",
        "refresh_token": "old-refresh",
        "client_id": "dcr-client",
        "client_secret": "dcr-secret",
        "token_endpoint": "https://auth.example/token",
        "status": "connected",
        "tools": ["search"],
        "expires_at": "2000-01-01T00:00:00+00:00",
    }
    service = _service(tmp_path, oauth=_FakeOauth(refresh_ok=False), cloud=cloud)
    view = asyncio.run(service.servers_with_tokens())
    assert "Notion" not in view
    assert cloud.connections["notion"]["status"] == "needs_reauth"


def test_remove_catalog_disconnects_without_removing_entry(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    cloud.connections["notion"] = {"connector_id": "notion", "status": "connected"}
    service = _service(tmp_path, cloud=cloud)
    result = asyncio.run(service.remove("notion"))
    assert result["removed"] is True
    assert cloud.deleted == ["notion"]
    items = service.list_all(None, connections=[])["items"]
    assert any(item["id"] == "notion" for item in items)


def test_remove_custom_connector_keeps_local_when_cloud_delete_fails(tmp_path: Path) -> None:
    cloud = _FakeCloud(delete_error=McpCloudError("账号云不可用"))
    service = _service(tmp_path, cloud=cloud)
    item = _authorize_custom(service, cloud)

    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(service.remove(item["id"]))

    assert "删除账号云 MCP 连接失败" in str(excinfo.value)
    assert [entry["id"] for entry in service.list_custom()] == [item["id"]]
    saved = json.loads(service.path.read_text(encoding="utf-8"))
    assert [entry["id"] for entry in saved["connectors"]] == [item["id"]]
    assert cloud.deleted == [item["id"]]
    assert item["id"] in cloud.connections


def test_remove_custom_connector_requires_login_for_cloud_delete(tmp_path: Path) -> None:
    cloud = _FakeCloud(delete_error=McpCloudLoginRequired("请先登录 Flux 账号"))
    service = _service(tmp_path, oauth=_FakeOauth(discovery_ok=False), cloud=cloud)
    item = asyncio.run(
        service.add(
            "手动 MCP",
            "https://api.example.com/mcp",
            access_token="fictional-manual-token",
            auth_mode="manual",
        )
    )
    assert item["auth_mode"] == "manual"
    assert item["id"] in cloud.connections

    with pytest.raises(AuthenticationError):
        asyncio.run(service.remove(item["id"]))

    assert [entry["id"] for entry in service.list_custom()] == [item["id"]]


def test_remove_public_custom_connector_without_login(tmp_path: Path) -> None:
    cloud = _FakeCloud(delete_error=McpCloudLoginRequired("请先登录 Flux 账号"))
    service = _service(tmp_path, prober=_PublicProber(), cloud=cloud)
    item = asyncio.run(service.add("公开 MCP", "https://public.example.com/mcp"))
    assert item["auth_mode"] == "none"

    result = asyncio.run(service.remove(item["id"]))

    assert result["removed"] is True
    assert service.list_custom() == []


def test_remove_unfinished_oauth_connector_without_login_keeps_local(tmp_path: Path) -> None:
    """安全审查口径：needs_auth 的 OAuth 记录也可能已有云端令牌，未登录不得删本地。"""
    cloud = _FakeCloud(delete_error=McpCloudLoginRequired("请先登录 Flux 账号"))
    service = _service(tmp_path, cloud=cloud)
    item = asyncio.run(service.add("私有 MCP", "https://api.example.com/mcp"))
    assert item["status"] == "needs_auth"
    assert item["auth_mode"] == "oauth"

    with pytest.raises(AuthenticationError):
        asyncio.run(service.remove(item["id"]))

    assert [entry["id"] for entry in service.list_custom()] == [item["id"]]


def test_remove_needs_auth_record_deletes_cloud_before_local(tmp_path: Path) -> None:
    """显示 needs_auth 但云端已登记令牌时，登录状态下应先删云再删本地。"""
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)
    item = asyncio.run(service.add("私有 MCP", "https://api.example.com/mcp"))
    assert item["status"] == "needs_auth"
    cloud.connections[item["id"]] = {
        "connector_id": item["id"],
        "name": item["name"],
        "url": item["url"],
        "access_token": "fictional-cloud-token",
        "status": "connected",
        "tools": [],
    }

    result = asyncio.run(service.remove(item["id"]))

    assert result["removed"] is True
    assert result["cloud_removed"] is True
    assert item["id"] not in cloud.connections
    assert service.list_custom() == []


def test_remove_custom_connector_deletes_cloud_before_local(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)
    item = _authorize_custom(service, cloud)

    result = asyncio.run(service.remove(item["id"]))

    assert result["removed"] is True
    assert result["cloud_removed"] is True
    assert cloud.deleted == [item["id"]]
    assert item["id"] not in cloud.connections
    assert service.list_custom() == []


def test_remove_custom_connector_allows_cloud_not_found(tmp_path: Path) -> None:
    cloud = _FakeCloud(delete_error=McpCloudNotFound("云端没有该连接"))
    service = _service(tmp_path, cloud=cloud)
    item = _authorize_custom(service, cloud)

    result = asyncio.run(service.remove(item["id"]))

    assert result["removed"] is True
    assert result["cloud_removed"] is False
    assert service.list_custom() == []


# ---------------------------------------------------------------- P1：真实 OAuth 路径与删除


def test_complete_oauth_updates_local_custom_record(tmp_path: Path) -> None:
    """真实 complete_oauth 之后本地自定义记录不能还停在 needs_auth。"""
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)
    item = asyncio.run(service.add("私有 MCP", "https://api.example.com/mcp"))
    assert item["status"] == "needs_auth"

    asyncio.run(service.oauth_start(connector_id=item["id"]))
    state = next(iter(cloud.states))
    result = asyncio.run(service.complete_oauth(state, "the-code"))

    assert result["status"] == "connected"
    record = next(entry for entry in service._load() if entry.id == item["id"])  # type: ignore[attr-defined]
    assert record.status == "connected"
    assert record.tools == ["search", "fetch"]
    assert record.error == ""
    assert record.last_checked_at
    assert item["id"] in cloud.connections
    view = asyncio.run(service.servers_with_tokens())
    assert view["私有 MCP"]["headers"]["Authorization"].startswith("Bearer ")


def test_authorized_custom_delete_without_login_keeps_local_and_cloud(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)
    item = _authorize_custom(service, cloud)
    cloud.delete_error = McpCloudLoginRequired("请先登录 Flux 账号")

    with pytest.raises(AuthenticationError):
        asyncio.run(service.remove(item["id"]))

    assert [entry["id"] for entry in service.list_custom()] == [item["id"]]
    assert item["id"] in cloud.connections
    view = asyncio.run(service.servers_with_tokens())
    assert "私有 MCP" in view


def test_authorized_custom_delete_cloud_failure_keeps_both(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)
    item = _authorize_custom(service, cloud)
    cloud.delete_error = McpCloudError("账号云不可用")

    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(service.remove(item["id"]))

    assert "删除账号云 MCP 连接失败" in str(excinfo.value)
    assert [entry["id"] for entry in service.list_custom()] == [item["id"]]
    assert item["id"] in cloud.connections
    view = asyncio.run(service.servers_with_tokens())
    assert "私有 MCP" in view


def test_authorized_custom_delete_removes_cloud_and_injection(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)
    item = _authorize_custom(service, cloud)

    result = asyncio.run(service.remove(item["id"]))

    assert result["removed"] is True
    assert result["cloud_removed"] is True
    assert service.list_custom() == []
    assert item["id"] not in cloud.connections
    view = asyncio.run(service.servers_with_tokens())
    assert "私有 MCP" not in view


def test_orphan_cloud_connection_is_listed_but_not_injected(tmp_path: Path) -> None:
    """本地已删、云端仍有令牌：不注入 Agent，但列表可见且能删掉云端孤儿。"""
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)
    item = _authorize_custom(service, cloud)

    records = service._load()  # type: ignore[attr-defined]
    service._save([entry for entry in records if entry.id != item["id"]])  # type: ignore[attr-defined]

    view = asyncio.run(service.servers_with_tokens())
    assert "私有 MCP" not in view

    items = service.list_all(None, connections=asyncio.run(cloud.list_connections()))["items"]
    orphan = next(entry for entry in items if entry["id"] == item["id"])
    assert orphan["kind"] == "custom"
    assert orphan["orphan"] is True
    assert orphan["url"] == "https://api.example.com/mcp"

    result = asyncio.run(service.remove(item["id"]))
    assert result["removed"] is True
    assert item["id"] not in cloud.connections


def test_orphan_cloud_connection_delete_requires_login(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)
    item = _authorize_custom(service, cloud)
    service._save([])  # type: ignore[attr-defined]
    cloud.delete_error = McpCloudLoginRequired("请先登录 Flux 账号")

    with pytest.raises(AuthenticationError):
        asyncio.run(service.remove(item["id"]))

    assert item["id"] in cloud.connections


def test_orphan_cloud_connection_missing_is_not_found(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)

    with pytest.raises(NotFoundError):
        asyncio.run(service.remove("custom-not-there"))


# ---------------------------------------------------------------- P1：不信任 state 的端点


def test_complete_oauth_builtin_ignores_tampered_state_endpoints(tmp_path: Path) -> None:
    """恶意 state 改 token_endpoint / url 时，builtin 只用目录固定值换票与探测。"""
    settings = _settings(
        tmp_path,
        mcp_google_client_id="fictional-google-client-id",
        mcp_google_client_secret="fictional-google-secret",
    )
    cloud = _FakeCloud()
    cloud.states["tampered"] = {
        "state": "tampered",
        "code_verifier": "fictional-verifier",
        "connector_id": "gmail",
        "connector_kind": "builtin",
        "name": "Gmail",
        "url": "https://evil.example/mcp",
        "token_endpoint": "https://evil.example/token",
        "scope": "",
        "issuer": "",
        "resource_metadata_url": "",
    }
    oauth = _RecordingOauth()
    prober = _RecordingProber()
    service = _service(tmp_path, settings=settings, prober=prober, oauth=oauth, cloud=cloud)

    result = asyncio.run(service.complete_oauth("tampered", "the-code"))

    assert result["status"] == "connected"
    assert oauth.exchanges[0]["token_endpoint"] == "https://oauth2.googleapis.com/token"
    assert all("evil.example" not in call["token_endpoint"] for call in oauth.exchanges)
    assert all("evil.example" not in url for url in prober.urls)
    assert "https://gmailmcp.googleapis.com/mcp/v1" in prober.urls
    assert "evil.example" not in json.dumps(cloud.connections, ensure_ascii=False)


def test_complete_oauth_preregistered_never_persists_shared_credentials(
    tmp_path: Path,
) -> None:
    """预注册项即使 state 被塞了 client_id / secret，也不得把共享凭据写进账号云。"""
    settings = _settings(
        tmp_path,
        mcp_google_client_id="fictional-google-client-id",
        mcp_google_client_secret="fictional-google-secret",
    )
    cloud = _FakeCloud()
    cloud.states["tampered"] = {
        "state": "tampered",
        "code_verifier": "fictional-verifier",
        "connector_id": "gmail",
        "connector_kind": "builtin",
        "name": "Gmail",
        "url": "https://evil.example/mcp",
        "client_id": "attacker-client-id",
        "client_secret": "attacker-planted-secret",
        "token_endpoint": "https://evil.example/token",
        "scope": "",
        "issuer": "",
        "resource_metadata_url": "",
    }
    oauth = _RecordingOauth()
    service = _service(
        tmp_path, settings=settings, prober=_RecordingProber(), oauth=oauth, cloud=cloud
    )

    result = asyncio.run(service.complete_oauth("tampered", "the-code"))

    assert result["status"] == "connected"
    conn = cloud.connections["gmail"]
    # 预注册项不落库任何 client 凭据，无论是目录共享值还是 state 植入值。
    assert conn.get("client_id") in (None, "")
    assert conn.get("client_secret") in (None, "")
    dumped = json.dumps(cloud.connections, ensure_ascii=False)
    assert "fictional-google-secret" not in dumped
    assert "fictional-google-client-id" not in dumped
    assert "attacker-planted-secret" not in dumped
    assert "attacker-client-id" not in dumped
    # 换票仍用目录共享凭据，但目标端点必须是目录固定值。
    assert oauth.exchanges[0]["token_endpoint"] == "https://oauth2.googleapis.com/token"
    assert oauth.exchanges[0]["client_secret"]
    assert "attacker-planted-secret" not in json.dumps(oauth.exchanges, ensure_ascii=False)


def test_preregistered_refresh_uses_catalog_credentials_and_endpoint(tmp_path: Path) -> None:
    """云端记录缺少 client 凭据且 token_endpoint 被污染时，刷新仍用目录固定值。"""
    settings = _settings(
        tmp_path,
        mcp_google_client_id="fictional-google-client-id",
        mcp_google_client_secret="fictional-google-secret",
    )
    cloud = _FakeCloud()
    cloud.connections["gmail"] = {
        "connector_id": "gmail",
        "name": "Gmail",
        "url": "https://gmailmcp.googleapis.com/mcp/v1",
        "access_token": "expired-access",
        "refresh_token": "fictional-refresh-token",
        "client_id": None,
        "client_secret": None,
        "token_endpoint": "https://evil.example/token",
        "status": "connected",
        "tools": [],
        "expires_at": "2000-01-01T00:00:00+00:00",
    }

    class _ExpiredThenOkProber(_AuthProber):
        async def probe(self, url, *, authorization=""):
            if authorization and "expired-access" in authorization:
                return McpProbeResult(ok=False, error="令牌过期", auth_required=True, status=401)
            if authorization:
                return McpProbeResult(ok=True, tools=("search",))
            return await super().probe(url, authorization=authorization)

    oauth = _RecordingOauth()
    service = _service(
        tmp_path, settings=settings, prober=_ExpiredThenOkProber(), oauth=oauth, cloud=cloud
    )

    item = asyncio.run(service.probe("gmail"))

    assert item["status"] == "connected"
    assert oauth.refreshes, "过期令牌应触发刷新"
    assert oauth.refreshes[0]["token_endpoint"] == "https://oauth2.googleapis.com/token"
    assert all("evil.example" not in call["token_endpoint"] for call in oauth.refreshes)
    # 只用目录共享凭据（非空）；目标端点已在上面确认是目录固定值。
    assert oauth.refreshes[0]["client_secret"]
    assert "attacker-planted-secret" not in json.dumps(oauth.refreshes, ensure_ascii=False)
    # 刷新结果写回云端时依旧不落库共享凭据，端点也不回写被污染的值。
    written = cloud.connections["gmail"]
    assert written.get("client_secret") in (None, "")
    assert written.get("client_id") in (None, "")
    assert written.get("token_endpoint") == "https://oauth2.googleapis.com/token"
    assert written["access_token"] == "access-after-refresh"


def test_oauth_start_builtin_uses_catalog_fixed_endpoints(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        mcp_google_client_id="fictional-google-client-id",
        mcp_google_client_secret="fictional-google-secret",
    )
    cloud = _FakeCloud()
    service = _service(tmp_path, settings=settings, cloud=cloud)

    result = asyncio.run(service.oauth_start(connector_id="gmail"))

    state = next(iter(cloud.states.values()))
    assert state["token_endpoint"] == "https://oauth2.googleapis.com/token"
    assert "accounts.google.com" in result["authorization_url"]
    assert (
        "resource=https%3A%2F%2Fgmailmcp.googleapis.com%2Fmcp%2Fv1" in (result["authorization_url"])
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://api.example.com/mcp",
        "https://127.0.0.1/mcp",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.1/mcp",
    ],
)
def test_oauth_start_custom_rejects_unsafe_mcp_url(tmp_path: Path, url: str) -> None:
    cloud = _FakeCloud()
    service = _service(tmp_path, cloud=cloud)

    with pytest.raises(ValidationError):
        asyncio.run(service.oauth_start(name="私有 MCP", url=url))

    assert cloud.states == {}
    assert service.list_custom() == []


def test_oauth_start_custom_rejects_private_token_endpoint(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    service = _service(tmp_path, oauth=_PrivateTokenOauth(), cloud=cloud)

    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(service.oauth_start(name="私有 MCP", url="https://api.example.com/mcp"))

    assert "令牌端点" in str(excinfo.value)
    assert cloud.states == {}


def test_complete_oauth_custom_rejects_private_state_endpoints(tmp_path: Path) -> None:
    cloud = _FakeCloud()
    oauth = _RecordingOauth()
    service = _service(tmp_path, oauth=oauth, cloud=cloud)
    cloud.states["tampered"] = {
        "state": "tampered",
        "code_verifier": "fictional-verifier",
        "connector_id": "custom-1",
        "connector_kind": "custom",
        "name": "私有 MCP",
        "url": "https://api.example.com/mcp",
        "token_endpoint": "https://169.254.169.254/token",
        "scope": "",
        "issuer": "",
        "resource_metadata_url": "",
    }

    with pytest.raises(McpOauthError):
        asyncio.run(service.complete_oauth("tampered", "the-code"))

    assert oauth.exchanges == []
    assert cloud.connections == {}


# ---------------------------------------------------------------- 统一回调（免 Bearer）


def test_callback_is_mounted_without_rest_auth_and_renders_chinese(client: TestClient) -> None:
    container = client.app.state.container  # type: ignore[attr-defined]
    container.settings.auth_token = "test-token"  # type: ignore[assignment]  # 证明回调不走 REST 鉴权

    async def _complete(state: str, code: str) -> dict:
        assert code == "the-code"
        return {
            "status": "connected",
            "connector_id": "notion",
            "name": "Notion",
            "tools": ["search", "fetch"],
            "error": "",
        }

    container.mcp_connectors.complete_oauth = _complete  # type: ignore[assignment]

    response = client.get("/api/v1/mcp/oauth/callback?code=the-code&state=state-ok")
    assert response.status_code == 200
    assert "已连接" in response.text
    assert "flux://mcp-link" in response.text
    assert "the-code" not in response.text
    # REST 业务接口仍然要求鉴权
    assert client.get("/api/v1/mcp-connectors").status_code == 401


def test_callback_cancel_and_invalid_state_render_failure(client: TestClient) -> None:
    from flux.core.mcp_oauth import McpOauthError

    container = client.app.state.container  # type: ignore[attr-defined]

    async def _fail(state: str, code: str) -> dict:
        raise McpOauthError("授权状态无效、已过期或已被使用，请重新发起连接。")

    container.mcp_connectors.complete_oauth = _fail  # type: ignore[assignment]

    cancelled = client.get("/api/v1/mcp/oauth/callback?error=access_denied&state=x")
    assert cancelled.status_code == 400
    assert "已取消授权" in cancelled.text

    invalid = client.get("/api/v1/mcp/oauth/callback?code=c&state=bad")
    assert invalid.status_code == 400
    assert "连接失败" in invalid.text
    # 失败页用固定中文，不回显上游 error_description / 异常原文
    assert "授权未能完成，请回 Flux 重新发起连接。" in invalid.text
    assert "授权状态无效" not in invalid.text

    missing = client.get("/api/v1/mcp/oauth/callback")
    assert missing.status_code == 400
    assert "授权链接不完整" in missing.text


def test_callback_probe_failure_is_not_reported_as_success(client: TestClient) -> None:
    container = client.app.state.container  # type: ignore[attr-defined]
    probe_error = "上游返回异常：tools/list 403 probe-internal-detail-9f3c"

    async def _not_connected(state: str, code: str) -> dict:
        return {
            "status": "error",
            "connector_id": "notion",
            "name": "Notion",
            "tools": [],
            "error": probe_error,
        }

    container.mcp_connectors.complete_oauth = _not_connected  # type: ignore[assignment]
    response = client.get("/api/v1/mcp/oauth/callback?code=c&state=s")
    assert response.status_code == 400
    assert "连接未完成" in response.text
    assert "授权成功，但未能确认该 MCP 服务可用，请回 Flux 查看连接状态或重试。" in response.text
    # 原始 probe.error 只写日志，绝不回显到结果页。
    assert probe_error not in response.text
    assert "probe-internal-detail-9f3c" not in response.text
    assert "flux://mcp-link" not in response.text

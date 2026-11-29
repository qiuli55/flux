"""Gemini 订阅 API 测试：企业 OAuth 状态机、失败不标已连接、个人路径与额度口径。

全部走假 HTTP（httpx.MockTransport），不访问真实 Google；用例里不写任何真实 secret。
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.agent_runtime.model_catalog import (
    GEMINI_API_BASE_URL,
    PROVIDER_GEMINI,
    default_base_url,
    supports_provider,
)
from flux.main import create_app

PREFIX = "/api/v1"
ACCESS_TOKEN = "fake-access-token-value"
REFRESH_TOKEN = "fake-refresh-token-value"
CLIENT_SECRET = "fake-client-secret-value"


@pytest.fixture()
def gemini_settings(settings: Settings, tmp_path: Path) -> Settings:
    return settings.model_copy(
        update={
            "gemini_oauth_client_id": "fake-client-id.apps.googleusercontent.com",
            "gemini_oauth_client_secret": CLIENT_SECRET,
            "gemini_oauth_redirect_uri": "https://flux.test/mobile/api/v1/gemini/oauth/callback",
            "gemini_oauth_authorize_url": "https://accounts.fake.test/o/oauth2/v2/auth",
            "gemini_oauth_token_url": "https://oauth2.fake.test/token",
            "gemini_oauth_revoke_url": "https://oauth2.fake.test/revoke",
            "gemini_oauth_userinfo_url": "https://userinfo.fake.test/v3/userinfo",
            "gemini_subscription_home": str(tmp_path / "gemini-subscription"),
            "gemini_cloud_sync": False,
        }
    )


def _fake_google_handler(request: httpx.Request) -> httpx.Response:
    """最小 Google OAuth 假端点：授权码 good / bad、refresh、revoke、userinfo。"""
    path = request.url.path
    if path.endswith("/token"):
        form = parse_qs(request.content.decode("utf-8"))
        grant = (form.get("grant_type") or [""])[0]
        if grant == "refresh_token":
            return httpx.Response(
                200,
                json={
                    "access_token": ACCESS_TOKEN + "-refreshed",
                    "expires_in": 3600,
                    "scope": "openid email profile",
                },
            )
        code = (form.get("code") or [""])[0]
        if code != "good-code":
            return httpx.Response(
                400,
                json={"error": "invalid_grant", "error_description": "Bad Request"},
            )
        return httpx.Response(
            200,
            json={
                "access_token": ACCESS_TOKEN,
                "refresh_token": REFRESH_TOKEN,
                "expires_in": 3600,
                "scope": "openid email profile https://www.googleapis.com/auth/cloud-platform",
            },
        )
    if path.endswith("/userinfo"):
        if request.headers.get("authorization") == f"Bearer {ACCESS_TOKEN}":
            return httpx.Response(200, json={"email": "dev@example.com", "name": "Flux Dev"})
        return httpx.Response(401, json={"error": "invalid_token"})
    if path.endswith("/revoke"):
        return httpx.Response(200, text="")
    return httpx.Response(404, json={"error": "not_found"})


@pytest.fixture()
def gemini_client(gemini_settings: Settings, db_schema: None) -> Iterator[TestClient]:
    app = create_app(gemini_settings)
    with TestClient(app) as test_client:
        service = test_client.app.state.container.gemini_subscription
        service._transport = httpx.MockTransport(_fake_google_handler)
        yield test_client


def _state_from(response: dict) -> str:
    query = parse_qs(urlparse(str(response["authorize_url"])).query)
    return str((query.get("state") or [""])[0])


def _start(client: TestClient) -> dict:
    response = client.post(f"{PREFIX}/gemini/login")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_status_without_client_is_unavailable_and_never_logged_in(
    client: TestClient,
) -> None:
    """未配置企业客户端：状态明确不可用，个人路径可用，logged_in 必须为 false。"""
    response = client.get(f"{PREFIX}/gemini")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["logged_in"] is False
    assert data["auth_mode"] == "none"
    assert data["status"] == "unavailable"
    assert data["oauth_ready"] is False
    assert data["personal_path"]["mode"] == "api_key"
    assert data["personal_path"]["antigravity_login_supported"] is False
    assert "API Key" in data["message"]


def test_login_start_fails_clearly_when_client_not_configured(client: TestClient) -> None:
    """1. 未配置 client 时启动登录失败，且状态仍是未连接。"""
    response = client.post(f"{PREFIX}/gemini/login")
    assert response.status_code == 503, response.text
    body = response.json()
    assert body["success"] is False
    assert "OAuth" in body["message"] or "企业" in body["message"]
    status = client.get(f"{PREFIX}/gemini").json()["data"]
    assert status["logged_in"] is False


def test_callback_success_requires_project_then_connects(gemini_client: TestClient) -> None:
    """2. 回调成功 → needs_project；填项目后 connected；响应/页面都不含 token。"""
    login = _start(gemini_client)
    assert login["status"] == "pending"
    state = _state_from(login)
    assert state

    callback = gemini_client.post(
        f"{PREFIX}/gemini/oauth/callback", json={"code": "good-code", "state": state}
    )
    assert callback.status_code == 200, callback.text
    text = callback.text
    assert "fake-access-token-value" not in text
    assert "fake-refresh-token-value" not in text
    assert CLIENT_SECRET not in text
    session = callback.json()["data"]
    assert session["status"] == "success"
    assert session["email"] == "dev@example.com"
    assert session["needs_project"] is True
    assert session["logged_in"] is False

    status = gemini_client.get(f"{PREFIX}/gemini").json()["data"]
    assert status["authorized"] is True
    assert status["status"] == "needs_project"
    assert status["logged_in"] is False
    assert status["email"] == "dev@example.com"
    assert "fake-" not in gemini_client.get(f"{PREFIX}/gemini").text

    saved = gemini_client.post(
        f"{PREFIX}/gemini/project",
        json={"project_id": "demo-project", "location": "global"},
    )
    assert saved.status_code == 200, saved.text
    connected = saved.json()["data"]
    assert connected["status"] == "connected"
    assert connected["logged_in"] is True
    assert connected["project_id"] == "demo-project"
    assert connected["location"] == "global"
    assert "fake-" not in saved.text

    # 登录态密文落盘：POSIX 断言 0600（Windows 走 icacls，没有 Unix 模式位）；
    # 任何平台都要求文件存在，且磁盘上没有明文 token。
    account = gemini_client.app.state.container.settings.gemini_subscription_path / "account.json"
    assert account.is_file()
    if sys.platform != "win32":
        assert (account.stat().st_mode & 0o777) == 0o600
    raw = account.read_text(encoding="utf-8")
    assert ACCESS_TOKEN not in raw
    assert REFRESH_TOKEN not in raw


def test_desktop_browser_callback_must_post_back_to_local_server(
    gemini_settings: Settings,
    gemini_client: TestClient,
    db_schema: None,
    tmp_path: Path,
) -> None:
    """桌面：公网 A 机没有本机 state，必须由内置浏览器截获 URL 再 POST 回本机。

    这是 P1 的端到端契约：本机 flux-server 发起登录 → 公网回调页拒绝 → 客户端把
    截获的 code + state POST 回本机 → 本机会话变 success（未填项目前 needs_project）。
    """
    login = _start(gemini_client)
    state = _state_from(login)
    redirect_uri = str(login["redirect_uri"])
    assert login["status"] == "pending"
    # 回调仍是公网形态（不改默认 redirect_uri）
    assert urlparse(redirect_uri).path.endswith("/api/v1/gemini/oauth/callback")
    assert urlparse(redirect_uri).path.startswith("/mobile/")

    # 另起一个「A 机公网进程」：不同 home，内存里没有这份 state。
    public_settings = gemini_settings.model_copy(
        update={"gemini_subscription_home": str(tmp_path / "gemini-public")}
    )
    with TestClient(create_app(public_settings)) as public_client:
        public_client.app.state.container.gemini_subscription._transport = httpx.MockTransport(
            _fake_google_handler
        )
        public = public_client.get(
            f"{PREFIX}/gemini/oauth/callback",
            params={"code": "good-code", "state": state},
        )
        assert public.status_code == 400
        assert "授权状态已失效" in public.text
        public_status = public_client.get(f"{PREFIX}/gemini").json()["data"]
        assert public_status["logged_in"] is False
        assert public_status["authorized"] is False

    # 桌面内置浏览器截获公网回调 URL → 从 query 取出 code/state → POST 回本机。
    intercepted = f"{redirect_uri}?{urlencode({'code': 'good-code', 'state': state})}"
    query = parse_qs(urlparse(intercepted).query)
    callback = gemini_client.post(
        f"{PREFIX}/gemini/oauth/callback",
        json={"code": query["code"][0], "state": query["state"][0]},
    )
    assert callback.status_code == 200, callback.text
    assert ACCESS_TOKEN not in callback.text
    assert REFRESH_TOKEN not in callback.text
    assert CLIENT_SECRET not in callback.text

    # 本机会话不再是 pending，且未填项目前是 needs_project / logged_in=false。
    session = gemini_client.get(f"{PREFIX}/gemini/login/{login['login_id']}")
    assert session.status_code == 200, session.text
    payload = session.json()["data"]
    assert payload["status"] == "success"
    assert payload["needs_project"] is True
    assert payload["logged_in"] is False
    assert payload["email"] == "dev@example.com"

    status = gemini_client.get(f"{PREFIX}/gemini").json()["data"]
    assert status["status"] == "needs_project"
    assert status["authorized"] is True
    assert status["logged_in"] is False
    assert "fake-" not in gemini_client.get(f"{PREFIX}/gemini").text


def test_browser_callback_html_is_chinese_and_has_no_token(gemini_client: TestClient) -> None:
    login = _start(gemini_client)
    state = _state_from(login)
    response = gemini_client.get(
        f"{PREFIX}/gemini/oauth/callback",
        params={"code": "good-code", "state": state},
    )
    assert response.status_code == 200
    assert "授权成功" in response.text
    assert "dev@example.com" in response.text
    assert ACCESS_TOKEN not in response.text
    assert REFRESH_TOKEN not in response.text


def test_callback_failures_never_mark_connected(gemini_client: TestClient) -> None:
    """3. 错误 code / 错误 state / 缺 code：不得标已连接，给出中文原因。"""
    bad_state = gemini_client.post(
        f"{PREFIX}/gemini/oauth/callback",
        json={"code": "good-code", "state": "not-a-real-state"},
    )
    assert bad_state.status_code == 422, bad_state.text
    assert "授权状态已失效" in bad_state.json()["message"]
    assert gemini_client.get(f"{PREFIX}/gemini").json()["data"]["logged_in"] is False

    login = _start(gemini_client)
    state = _state_from(login)
    bad_code = gemini_client.post(
        f"{PREFIX}/gemini/oauth/callback", json={"code": "bad-code", "state": state}
    )
    assert bad_code.status_code == 502, bad_code.text
    assert "授权码无效" in bad_code.json()["message"]
    session = gemini_client.get(f"{PREFIX}/gemini/login/{login['login_id']}")
    assert session.status_code == 200
    assert session.json()["data"]["status"] == "failed"
    status = gemini_client.get(f"{PREFIX}/gemini").json()["data"]
    assert status["logged_in"] is False
    assert status["status"] in {"disconnected", "needs_reauth"}

    missing = gemini_client.get(f"{PREFIX}/gemini/oauth/callback", params={"state": state})
    assert missing.status_code == 400
    assert "缺少授权码" in missing.text


def test_logout_removes_credentials_everywhere(gemini_client: TestClient) -> None:
    """4. 退出后本机与后续状态都显示未连接。"""
    login = _start(gemini_client)
    gemini_client.post(
        f"{PREFIX}/gemini/oauth/callback",
        json={"code": "good-code", "state": _state_from(login)},
    )
    gemini_client.post(
        f"{PREFIX}/gemini/project", json={"project_id": "demo-project", "location": "global"}
    )
    assert gemini_client.get(f"{PREFIX}/gemini").json()["data"]["logged_in"] is True

    out = gemini_client.post(f"{PREFIX}/gemini/logout")
    assert out.status_code == 200, out.text
    assert out.json()["data"]["status"]["logged_in"] is False
    assert out.json()["data"]["removed"] is True

    first = gemini_client.get(f"{PREFIX}/gemini").json()["data"]
    second = gemini_client.get(f"{PREFIX}/gemini").json()["data"]
    assert first["logged_in"] is False and second["logged_in"] is False
    assert first["status"] in {"disconnected", "needs_reauth"}
    account = gemini_client.app.state.container.settings.gemini_subscription_path / "account.json"
    assert not account.exists()


def test_personal_path_is_api_key_not_antigravity_oauth(gemini_client: TestClient) -> None:
    """5. 个人路径不是 OAuth；启动企业登录不会把个人订阅标成已连接。"""
    status = gemini_client.get(f"{PREFIX}/gemini").json()["data"]
    personal = status["personal_path"]
    assert personal["mode"] == "api_key"
    assert personal["key_provider"] == PROVIDER_GEMINI
    assert personal["antigravity_login_supported"] is False
    assert "aistudio.google.com/apikey" in personal["docs_url"]

    login = _start(gemini_client)
    assert login["auth_mode"] == "enterprise"
    assert "Antigravity" not in login["authorize_url"]
    after = gemini_client.get(f"{PREFIX}/gemini").json()["data"]
    assert after["logged_in"] is False
    assert after["auth_mode"] == "none"
    assert after["pending_login"]["login_id"] == login["login_id"]


def test_quota_is_local_only_and_never_fabricates_numbers(gemini_client: TestClient) -> None:
    """6. 没有官方额度接口：official_quota_wired=false，且不把未知当成已用尽。"""
    quota = gemini_client.get(f"{PREFIX}/gemini").json()["data"]["quota"]
    assert quota["official_quota_wired"] is False
    assert quota["official_quota_error"] is None
    assert quota["local_usage"] is None
    assert "尚未接入" in quota["message"]
    assert "已用尽" not in quota["message"]


def test_key_vault_accepts_gemini_provider(gemini_client: TestClient) -> None:
    """7. 密钥库接受 gemini 供应商，状态只回布尔 has_api_key。"""
    created = gemini_client.post(
        f"{PREFIX}/keys",
        json={
            "name": "Gemini 官方",
            "provider": "gemini",
            "api_key": "AIza-fake-key-value",
            "models": ["gemini-2.5-pro"],
        },
    )
    assert created.status_code == 200, created.text
    entry = created.json()["data"]
    assert entry["provider"] == PROVIDER_GEMINI
    assert entry["base_url"] == ""
    assert "api_key" not in entry

    status = gemini_client.get(f"{PREFIX}/gemini").json()["data"]
    assert status["has_api_key"] is True
    assert "AIza-fake" not in gemini_client.get(f"{PREFIX}/gemini").text


def test_browser_callback_is_public_but_status_requires_auth(
    gemini_settings: Settings, db_schema: None
) -> None:
    """Google 回跳不会带 Flux 令牌：回调必须免鉴权，其余 /gemini 端点仍受保护。"""
    secured = gemini_settings.model_copy(update={"auth_token": "test-auth-token"})
    app = create_app(secured)
    with TestClient(app) as client:
        assert client.get(f"{PREFIX}/gemini").status_code == 401
        callback = client.get(f"{PREFIX}/gemini/oauth/callback")
        assert callback.status_code == 400
        assert "缺少授权码" in callback.text


def test_gemini_provider_catalog_defaults(settings: Settings) -> None:
    assert default_base_url(settings, PROVIDER_GEMINI) == GEMINI_API_BASE_URL
    assert supports_provider("opencode", PROVIDER_GEMINI) is True
    assert supports_provider("claude-code", PROVIDER_GEMINI) is False


async def test_gemini_key_probe_uses_list_models_not_chat_completions() -> None:
    """Gemini 原生协议用官方 ListModels 探测，不去请求不存在的 chat 端点。"""
    from flux.core.agent_runtime.runtimes.base import ModelChannel
    from flux.core.key_vault.probe import probe_channel

    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"models": []})

    channel = ModelChannel(
        provider=PROVIDER_GEMINI,
        base_url=GEMINI_API_BASE_URL,
        api_key="AIza-fake-key-value",
        wire_api="",
        label="Gemini",
        key_id="k1",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await probe_channel(channel, "gemini-2.5-pro", client=client)

    assert result["ok"] is True
    assert seen and seen[0].endswith("/v1beta/models")
    assert all("/chat/completions" not in url for url in seen)

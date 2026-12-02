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
            # 授权页基址只允许 Google 官方主机；token/userinfo/revoke 仍走假端点。
            "gemini_oauth_authorize_url": "https://accounts.google.com/o/oauth2/v2/auth",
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
                    "scope": "openid email profile https://www.googleapis.com/auth/cloud-platform",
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


# ---------------------------------------------------------------- 安全 / 边界用例

SEC_OLD_ACCESS = "fake-sec-old-access"
SEC_NEW_ACCESS = "fake-sec-new-access"
SEC_SAME_ACCESS = "fake-sec-same-access"
SEC_OLD_REFRESH = "fake-sec-old-refresh"
_FULL_SCOPE = "openid email profile https://www.googleapis.com/auth/cloud-platform"


def _security_handler(request: httpx.Request) -> httpx.Response:
    """可区分新旧 Google 身份、scope 与撤销失败的假端点。"""
    path = request.url.path
    if path.endswith("/token"):
        form = parse_qs(request.content.decode("utf-8"))
        grant = (form.get("grant_type") or [""])[0]
        if grant == "refresh_token":
            return httpx.Response(
                200,
                json={
                    "access_token": SEC_OLD_ACCESS + "-refreshed",
                    "expires_in": 3600,
                    "scope": _FULL_SCOPE,
                },
            )
        code = (form.get("code") or [""])[0]
        if code == "first-code":
            return httpx.Response(
                200,
                json={
                    "access_token": SEC_OLD_ACCESS,
                    "refresh_token": SEC_OLD_REFRESH,
                    "expires_in": 3600,
                    "scope": _FULL_SCOPE,
                },
            )
        if code == "second-code-no-refresh":
            return httpx.Response(
                200,
                json={"access_token": SEC_NEW_ACCESS, "expires_in": 3600, "scope": _FULL_SCOPE},
            )
        if code == "same-account-no-refresh":
            return httpx.Response(
                200,
                json={"access_token": SEC_SAME_ACCESS, "expires_in": 3600, "scope": _FULL_SCOPE},
            )
        if code == "missing-scope-code":
            return httpx.Response(
                200,
                json={
                    "access_token": SEC_NEW_ACCESS,
                    "refresh_token": "fake-x",
                    "expires_in": 3600,
                    "scope": "openid email profile",
                },
            )
        if code == "expanded-scope-code":
            return httpx.Response(
                200,
                json={
                    "access_token": SEC_OLD_ACCESS,
                    "refresh_token": "fake-expanded-refresh",
                    "expires_in": 3600,
                    "scope": "openid "
                    "https://www.googleapis.com/auth/userinfo.email "
                    "https://www.googleapis.com/auth/userinfo.profile "
                    "https://www.googleapis.com/auth/cloud-platform",
                },
            )
        if code == "extra-scope-code":
            return httpx.Response(
                200,
                json={
                    "access_token": SEC_NEW_ACCESS,
                    "refresh_token": "fake-x",
                    "expires_in": 3600,
                    "scope": _FULL_SCOPE + " https://www.googleapis.com/auth/gmail.readonly",
                },
            )
        return httpx.Response(400, json={"error": "invalid_grant"})
    if path.endswith("/userinfo"):
        auth = request.headers.get("authorization", "")
        if auth == f"Bearer {SEC_OLD_ACCESS}" or auth == f"Bearer {SEC_SAME_ACCESS}":
            return httpx.Response(
                200,
                json={"email": "old@example.com", "name": "Old User", "sub": "sub-old"},
            )
        if auth == f"Bearer {SEC_NEW_ACCESS}":
            return httpx.Response(
                200,
                json={"email": "new@example.com", "name": "New User", "sub": "sub-new"},
            )
        return httpx.Response(401, json={"error": "invalid_token"})
    if path.endswith("/revoke"):
        return httpx.Response(400, text="invalid_token")
    return httpx.Response(404, json={"error": "not_found"})


@pytest.fixture()
def security_client(gemini_settings: Settings, db_schema: None) -> Iterator[TestClient]:
    app = create_app(gemini_settings)
    with TestClient(app) as test_client:
        service = test_client.app.state.container.gemini_subscription
        service._transport = httpx.MockTransport(_security_handler)
        yield test_client


class _CloudStub:
    """云端删除可控失败的账号云替身（不联网）。"""

    def __init__(self) -> None:
        self.enabled = True
        self.last_error = ""
        self.record: dict | None = None
        self.delete_calls = 0
        self.delete_succeeds = False

    async def fetch(self):
        return True, self.record

    async def push(self, record: dict) -> bool:
        self.record = dict(record)
        return True

    async def delete(self) -> bool:
        self.delete_calls += 1
        if self.delete_succeeds:
            self.record = None
            self.last_error = ""
            return True
        self.last_error = "simulated HTTP 500"
        return False

    async def aclose(self) -> None:
        return None


def _login_old_account(client: TestClient, *, project: str = "old-project") -> None:
    login = _start(client)
    callback = client.post(
        f"{PREFIX}/gemini/oauth/callback",
        json={"code": "first-code", "state": _state_from(login)},
    )
    assert callback.status_code == 200, callback.text
    if project:
        saved = client.post(
            f"{PREFIX}/gemini/project",
            json={"project_id": project, "location": "us-central1"},
        )
        assert saved.status_code == 200, saved.text


def test_p2_3_refuses_cross_account_refresh_reuse(security_client: TestClient) -> None:
    """换账号且 Google 未返回 refresh_token：必须失败，不能拼出新邮箱 + 旧 refresh。"""
    _login_old_account(security_client)
    service = security_client.app.state.container.gemini_subscription
    assert (service._load() or {}).get("refresh_token") == SEC_OLD_REFRESH

    second = _start(security_client)
    denied = security_client.post(
        f"{PREFIX}/gemini/oauth/callback",
        json={"code": "second-code-no-refresh", "state": _state_from(second)},
    )
    assert denied.status_code == 502, denied.text
    assert "不同" in denied.json()["message"]
    session = security_client.get(f"{PREFIX}/gemini/login/{second['login_id']}").json()["data"]
    assert session["status"] == "failed"

    record = service._load() or {}
    assert record.get("email") == "old@example.com"
    assert record.get("sub") == "sub-old"
    assert record.get("refresh_token") == SEC_OLD_REFRESH
    assert record.get("project_id") == "old-project"
    status = security_client.get(f"{PREFIX}/gemini").json()["data"]
    assert status["email"] == "old@example.com"
    assert status["project_id"] == "old-project"
    assert "new@example.com" not in security_client.get(f"{PREFIX}/gemini").text


def test_p2_3_same_identity_may_reuse_refresh_token(security_client: TestClient) -> None:
    """同一 Google 身份（sub 相同）缺 refresh_token 时可以沿用旧 refresh 与项目。"""
    _login_old_account(security_client)
    second = _start(security_client)
    callback = security_client.post(
        f"{PREFIX}/gemini/oauth/callback",
        json={"code": "same-account-no-refresh", "state": _state_from(second)},
    )
    assert callback.status_code == 200, callback.text
    record = security_client.app.state.container.gemini_subscription._load() or {}
    assert record.get("email") == "old@example.com"
    assert record.get("sub") == "sub-old"
    assert record.get("refresh_token") == SEC_OLD_REFRESH
    assert record.get("access_token") == SEC_SAME_ACCESS
    assert record.get("project_id") == "old-project"
    status = security_client.get(f"{PREFIX}/gemini").json()["data"]
    assert status["logged_in"] is True
    assert status["project_id"] == "old-project"


async def test_p2_2_logout_reports_cloud_delete_failure_and_restart_does_not_revive(
    security_client: TestClient,
) -> None:
    """云端删除失败要报错并落墓碑；新进程 status 不得把旧记录拉回。"""
    from flux.core.gemini_subscription.service import GeminiSubscriptionService

    stub = _CloudStub()
    service = security_client.app.state.container.gemini_subscription
    tuned = service._settings.model_copy(update={"gemini_cloud_sync": True})
    service._settings = tuned
    service._cloud = stub  # type: ignore[assignment]
    _login_old_account(security_client)

    out = security_client.post(f"{PREFIX}/gemini/logout")
    assert out.status_code == 502, out.text
    assert "账号云" in out.json()["message"]
    assert stub.delete_calls == 1
    assert stub.record is not None
    assert service.account_file.exists() is False
    assert service.tombstone_file.is_file()
    tombstone = service.tombstone_file.read_text(encoding="utf-8")
    assert "refresh" not in tombstone
    assert SEC_OLD_REFRESH not in tombstone

    restarted = GeminiSubscriptionService(
        tuned,
        security_client.app.state.container.key_vault,
        transport=httpx.MockTransport(_security_handler),
    )
    restarted._cloud = stub  # type: ignore[assignment]
    try:
        result = await restarted.status()
    finally:
        await restarted.aclose()

    assert result["logged_in"] is False
    assert result["authorized"] is False
    assert result["email"] is None
    assert result["project_id"] is None
    assert stub.delete_calls >= 2  # 重启后先重试删除
    assert restarted.tombstone_file.is_file()


def test_p2_2_revoke_http_failure_is_not_reported_as_success(security_client: TestClient) -> None:
    """Google 撤销返回 4xx：不得假装撤销成功，提示手动撤销，且响应不含 token。"""
    _login_old_account(security_client)
    out = security_client.post(f"{PREFIX}/gemini/logout")
    assert out.status_code == 200, out.text
    data = out.json()["data"]
    assert data["removed"] is True
    assert data["revoked"] is False
    assert "手动撤销" in data["warning"]
    assert "myaccount.google.com/permissions" in data["warning"]
    text = out.text
    assert SEC_OLD_REFRESH not in text
    assert SEC_OLD_ACCESS not in text


def test_p3_1_error_callback_consumes_state_and_fails_session(security_client: TestClient) -> None:
    login = _start(security_client)
    state = _state_from(login)
    denied = security_client.get(
        f"{PREFIX}/gemini/oauth/callback",
        params={"error": "access_denied", "state": state},
    )
    assert denied.status_code == 400
    assert "已取消" in denied.text
    session = security_client.get(f"{PREFIX}/gemini/login/{login['login_id']}").json()["data"]
    assert session["status"] == "failed"

    # state 已作废，同一 state 不能再换票。
    replay = security_client.post(
        f"{PREFIX}/gemini/oauth/callback",
        json={"code": "first-code", "state": state},
    )
    assert replay.status_code == 422, replay.text
    assert "授权状态已失效" in replay.json()["message"]
    assert security_client.get(f"{PREFIX}/gemini").json()["data"]["logged_in"] is False


def test_p3_2_callback_html_sets_security_headers(security_client: TestClient) -> None:
    login = _start(security_client)
    failed = security_client.get(
        f"{PREFIX}/gemini/oauth/callback",
        params={"error": "access_denied", "state": _state_from(login)},
    )
    success = security_client.get(
        f"{PREFIX}/gemini/oauth/callback",
        params={"code": "first-code", "state": _state_from(_start(security_client))},
    )
    for response in (failed, success):
        headers = {k.lower(): v.lower() for k, v in response.headers.items()}
        assert "default-src 'none'" in headers["content-security-policy"]
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["referrer-policy"] == "no-referrer"
        assert headers["cache-control"] == "no-store"
        assert headers["x-frame-options"] == "deny"


@pytest.mark.parametrize("code", ["missing-scope-code", "extra-scope-code"])
def test_p3_5_scope_must_match_enterprise_allowlist(security_client: TestClient, code: str) -> None:
    login = _start(security_client)
    callback = security_client.post(
        f"{PREFIX}/gemini/oauth/callback",
        json={"code": code, "state": _state_from(login)},
    )
    assert callback.status_code == 502, callback.text
    assert "范围" in callback.json()["message"]
    assert security_client.get(f"{PREFIX}/gemini").json()["data"]["logged_in"] is False
    assert security_client.app.state.container.gemini_subscription._load() is None


def test_p3_5_accepts_google_expanded_userinfo_aliases(security_client: TestClient) -> None:
    """Google 把 email / profile 展开成 userinfo.* 时仍算覆盖企业所需范围。"""
    login = _start(security_client)
    callback = security_client.post(
        f"{PREFIX}/gemini/oauth/callback",
        json={"code": "expanded-scope-code", "state": _state_from(login)},
    )
    assert callback.status_code == 200, callback.text
    assert callback.json()["data"]["needs_project"] is True
    assert security_client.get(f"{PREFIX}/gemini").json()["data"]["authorized"] is True


def test_p3_7_key_vault_config_error_does_not_break_status_or_logout(
    security_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from flux.errors import ConfigurationError

    _login_old_account(security_client)
    service = security_client.app.state.container.gemini_subscription
    original = service._vault.open_text

    def _boom(_value):
        raise ConfigurationError("主密钥已变化")

    monkeypatch.setattr(service._vault, "open_text", _boom)
    service._loaded = False
    service._account = None

    status = security_client.get(f"{PREFIX}/gemini")
    assert status.status_code == 200, status.text
    data = status.json()["data"]
    assert data["logged_in"] is False
    assert data["email"] is None

    out = security_client.post(f"{PREFIX}/gemini/logout")
    assert out.status_code == 200, out.text
    assert out.json()["data"]["removed"] is True
    assert not service.account_file.exists()

    monkeypatch.setattr(service._vault, "open_text", original)


def test_p3_4_start_login_rejects_non_google_authorize_url(
    gemini_settings: Settings, db_schema: None
) -> None:
    for base in ("http://accounts.google.com/o/oauth2/v2/auth", "https://evil.test/auth"):
        app = create_app(gemini_settings.model_copy(update={"gemini_oauth_authorize_url": base}))
        with TestClient(app) as client:
            response = client.post(f"{PREFIX}/gemini/login")
            assert response.status_code == 503, response.text
            assert "accounts.google.com" in response.json()["message"]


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
        # 父目录同样只能被本用户访问（P3-6）。
        assert (account.parent.stat().st_mode & 0o777) == 0o700
        assert not (account.parent / (account.name + ".tmp")).exists()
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
        assert client.post(f"{PREFIX}/gemini/login").status_code == 401
        assert client.get(f"{PREFIX}/gemini/login/abc").status_code == 401
        assert (
            client.post(
                f"{PREFIX}/gemini/oauth/callback", json={"code": "x", "state": "y"}
            ).status_code
            == 401
        )
        assert (
            client.post(
                f"{PREFIX}/gemini/project",
                json={"project_id": "demo-project", "location": "global"},
            ).status_code
            == 401
        )
        assert client.post(f"{PREFIX}/gemini/logout").status_code == 401
        # 只有浏览器直达的 GET 回调免鉴权（Google 不会带 Flux 令牌）。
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

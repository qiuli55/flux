"""账号云 GitHub 统一回调：登记 / HMAC 消费 / 托管凭据 / 状态优先云。

全部用 `httpx.MockTransport` 同时模拟 GitHub 与账号云，不碰真实网络。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from flux.cloud.github_connector import GitHubConnectorCloud
from flux.cloud.session import CloudSession, save_session
from flux.config import Settings
from flux.core.github.service import GitHubService
from flux.errors import ConfigurationError, ValidationError
from flux.main import create_app

CLOUD = "https://cloud.test"
SECRET = "test-cloud-secret"
USER_TOKEN = "cloud-user-access-token"
GITHUB_TOKEN = "ghp_cloud_token_456"
REDIRECT = "https://flux.test/mobile/api/v1/github/oauth/callback"
USER = {"login": "qiuli55", "name": "Qiuli", "avatar_url": "https://example.com/a.png"}


class _FakeVault:
    def seal_text(self, text: str) -> bytes:
        return b"v1:" + base64.b64encode(text.encode("utf-8"))

    def open_text(self, ciphertext: bytes) -> str:
        if not ciphertext.startswith(b"v1:"):
            raise ConfigurationError("密钥不匹配")
        return base64.b64decode(ciphertext[3:]).decode("utf-8")


class _CloudStub:
    """内存版账号云：校验 HMAC、一次性消费 state、托管 token。"""

    def __init__(self) -> None:
        self.registered: dict[str, dict[str, str]] = {}
        self.connection: dict[str, str] | None = None
        self.fail_state = False
        self.deleted = False
        self.status_calls = 0
        self.token_calls = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/connectors/github/oauth/state":
            if self.fail_state:
                return httpx.Response(500, json={"detail": "boom"})
            assert request.headers["authorization"].startswith("Bearer ")
            body = json.loads(request.content)
            self.registered[body["state"]] = body
            return httpx.Response(200, json={"state": body["state"], "expires_in": 600})
        if path == "/api/connectors/github/oauth/consume-state":
            self._assert_signed(request)
            body = json.loads(request.content)
            item = self.registered.pop(body["state"], None)
            if item is None:
                return httpx.Response(404, json={"detail": "state not found"})
            return httpx.Response(
                200,
                json={
                    "user_id": "user-1",
                    "code_verifier": item["code_verifier"],
                    "client_kind": item["client_kind"],
                },
            )
        if path == "/api/connectors/github/internal/connection":
            assert request.method == "PUT"
            self._assert_signed(request)
            self.connection = json.loads(request.content)
            return httpx.Response(200, json={"connected": True})
        if path == "/api/connectors/github/status":
            self.status_calls += 1
            return httpx.Response(200, json=self._status_payload())
        if path == "/api/connectors/github/token":
            self.token_calls += 1
            if self.connection is None:
                return httpx.Response(404, json={"detail": "not connected"})
            assert GITHUB_TOKEN not in json.dumps(self._status_payload())
            return httpx.Response(
                200,
                json={
                    "access_token": GITHUB_TOKEN,
                    "token_type": "bearer",
                    "scope": "repo,read:org",
                    "github_login": USER["login"],
                },
            )
        if path == "/api/connectors/github" and request.method == "DELETE":
            self.connection = None
            self.deleted = True
            return httpx.Response(204)
        return httpx.Response(404, json={"detail": "unknown"})

    def _status_payload(self) -> dict[str, object]:
        if self.connection is None:
            return {
                "connected": False,
                "github_login": None,
                "github_name": None,
                "github_avatar_url": None,
                "scope": None,
                "updated_at": None,
            }
        return {
            "connected": True,
            "github_login": self.connection["github_login"],
            "github_name": self.connection["github_name"],
            "github_avatar_url": self.connection["github_avatar_url"],
            "scope": self.connection["scope"],
            "updated_at": "2026-01-01T00:00:00+00:00",
        }

    @staticmethod
    def _assert_signed(request: httpx.Request) -> None:
        """按与账号云一致的规范串独立验签，避免和被测实现互相印证。"""
        timestamp = request.headers["x-flux-cloud-timestamp"]
        signature = request.headers["x-flux-cloud-signature"]
        body_digest = hashlib.sha256(request.content).hexdigest()
        canonical = f"{timestamp}.{request.method.upper()}.{request.url.path}.{body_digest}"
        expected = hmac.new(
            SECRET.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        assert hmac.compare_digest(expected, signature)
        assert abs(int(timestamp) - int(time.time())) <= 300


def _github_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/login/oauth/access_token":
        form = parse_qs(request.content.decode("utf-8"))
        assert form["code"] == ["code-1"]
        assert form["redirect_uri"] == [REDIRECT]
        assert form["code_verifier"][0]
        assert form["client_secret"] == ["secret-test"]
        return httpx.Response(
            200,
            json={"access_token": GITHUB_TOKEN, "scope": "repo,read:org", "token_type": "bearer"},
        )
    if request.url.path == "/user":
        assert request.headers["authorization"] == f"Bearer {GITHUB_TOKEN}"
        return httpx.Response(200, json=USER, headers={"x-oauth-scopes": "repo, read:org"})
    if request.url.path == "/user/repos":
        # 走到这里说明 _token() 用的是账号云托管的 token，而不是本地文件。
        assert request.headers["authorization"] == f"Bearer {GITHUB_TOKEN}"
        return httpx.Response(200, json=[])
    return httpx.Response(404, json={"message": "not found"})


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "env": "test",
        "log_level": "WARNING",
        "github_client_id": "client-test",
        "github_client_secret": "secret-test",
        "github_redirect_uri": REDIRECT,
        "github_account_file": str(tmp_path / "gh" / "account.json"),
        "cloud_base_url": CLOUD,
        "cloud_secret_key": SECRET,
        "cloud_session_file": str(tmp_path / "cloud.json"),
    }
    values.update(overrides)
    return Settings(**values)


def _seed_session(settings: Settings) -> None:
    save_session(
        settings.cloud_session_path,
        CloudSession(
            access_token=USER_TOKEN,
            refresh_token="refresh-token",
            expires_at=time.time() + 3600,
            user_id="user-1",
            username="qiuli55",
        ),
    )


def _service(settings: Settings, stub: _CloudStub) -> GitHubService:
    service = GitHubService(settings, _FakeVault())  # type: ignore[arg-type]
    service._client = httpx.AsyncClient(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(_github_handler),
        headers={"Accept": "application/vnd.github+json"},
    )
    service._cloud = GitHubConnectorCloud(settings, transport=httpx.MockTransport(stub.handler))
    return service


def _cloud_jwt(secret: str) -> str:
    def segment(payload: dict[str, object]) -> str:
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    header = segment({"alg": "HS256", "typ": "JWT"})
    payload = segment({"typ": "access", "sub": "user-1", "exp": time.time() + 600})
    signing_input = f"{header}.{payload}"
    signature = hmac.new(
        secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{signing_input}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode('ascii')}"


async def test_cloud_flow_registers_state_hosts_token_and_prefers_cloud_status(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    _seed_session(settings)
    stub = _CloudStub()
    service = _service(settings, stub)
    try:
        started = await service.start_oauth(client_kind="mobile")
        state = started["state"]
        assert state in stub.registered
        assert stub.registered[state]["client_kind"] == "mobile"
        assert "code_verifier" not in json.dumps(started)

        result = await service.complete_oauth("code-1", state)
        assert result["logged_in"] is True
        assert result["login"] == "qiuli55"
        assert result["client_kind"] == "mobile"
        assert GITHUB_TOKEN not in json.dumps(result)
        assert stub.connection is not None
        assert stub.connection["user_id"] == "user-1"
        assert stub.connection["access_token"] == GITHUB_TOKEN
        # 云端成功后本地也留一份缓存，离线仍可用；但文件里只有密文。
        assert service.account_path.is_file()
        assert GITHUB_TOKEN not in service.account_path.read_text(encoding="utf-8")

        status = await service.current_status()
        assert status["logged_in"] is True
        assert status["login"] == "qiuli55"
        assert status["scopes"] == "repo, read:org"
        assert GITHUB_TOKEN not in json.dumps(status)
        assert stub.status_calls >= 1

        # 仓库请求使用账号云解密的 token，而不是本地缓存。
        page = await service.list_repos()
        assert page["count"] == 0
        assert stub.token_calls >= 1

        logged_out = await service.logout()
        assert stub.deleted is True
        assert logged_out["removed"] is True
        assert logged_out["status"]["logged_in"] is False
        assert not service.account_path.exists()
    finally:
        await service.aclose()


async def test_cloud_start_failure_is_reported_and_state_not_usable(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _seed_session(settings)
    stub = _CloudStub()
    stub.fail_state = True
    service = _service(settings, stub)
    try:
        with pytest.raises(ConfigurationError) as excinfo:
            await service.start_oauth(client_kind="desktop")
        assert "账号云" in excinfo.value.message
        # 登记失败后不能留下一个本地可消费的 state（否则回调会假装成功）。
        assert service._oauth_flows == {}
    finally:
        await service.aclose()


async def test_no_cloud_session_falls_back_to_local_flow(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    stub = _CloudStub()
    service = _service(settings, stub)
    try:
        started = await service.start_oauth(client_kind="mobile")
        assert stub.registered == {}
        result = await service.complete_oauth("code-1", started["state"])
        assert result["logged_in"] is True
        assert result["client_kind"] == "mobile"
        assert stub.connection is None
        assert service.account_path.is_file()
    finally:
        await service.aclose()


async def test_provided_cloud_jwt_is_used_for_state_registration(tmp_path: Path) -> None:
    settings = _settings(tmp_path)  # 故意不写本机会话文件
    stub = _CloudStub()
    service = _service(settings, stub)
    try:
        started = await service.start_oauth(
            client_kind="web", cloud_access_token=_cloud_jwt(SECRET)
        )
        assert started["state"] in stub.registered
        assert stub.registered[started["state"]]["client_kind"] == "web"
    finally:
        await service.aclose()


async def test_unknown_state_without_cloud_returns_validation_error(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    stub = _CloudStub()
    service = _service(settings, stub)
    try:
        with pytest.raises(ValidationError):
            await service.complete_oauth("code-1", "no-such-state")
    finally:
        await service.aclose()


def _api_settings(settings: Settings, tmp_path: Path) -> Settings:
    return settings.model_copy(
        update={
            "github_client_id": "client-test",
            "github_client_secret": "secret-test",
            "github_redirect_uri": REDIRECT,
            "github_account_file": str(tmp_path / "gh" / "account.json"),
            "cloud_base_url": CLOUD,
            "cloud_secret_key": SECRET,
            "cloud_session_file": str(tmp_path / "cloud.json"),
            "auth_token": "rest-secret",
        }
    )


def test_public_callback_is_reachable_without_rest_token(
    settings: Settings, db_schema: None, tmp_path: Path
) -> None:
    app_settings = _api_settings(settings, tmp_path)
    _seed_session(app_settings)
    stub = _CloudStub()
    app = create_app(app_settings)
    service = app.state.container.github
    service._client = httpx.AsyncClient(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(_github_handler),
        headers={"Accept": "application/vnd.github+json"},
    )
    service._cloud = GitHubConnectorCloud(app_settings, transport=httpx.MockTransport(stub.handler))
    auth = {"Authorization": "Bearer rest-secret"}
    with TestClient(app) as client:
        started = client.post(
            "/api/v1/github/oauth/start", json={"client_kind": "mobile"}, headers=auth
        )
        assert started.status_code == 200, started.text
        state = started.json()["data"]["state"]

        # 关键：GitHub 回跳不带本机 REST 令牌，也不能 401。
        callback = client.get(
            "/api/v1/github/oauth/callback",
            params={"code": "code-1", "state": state},
        )
        assert callback.status_code == 200, callback.text
        assert "flux://github-link?status=success" in callback.text
        assert "code-1" not in callback.text
        assert GITHUB_TOKEN not in callback.text

        # 桌面 / 网页：提示关闭页面，不拉起 App。
        second = client.post(
            "/api/v1/github/oauth/start", json={"client_kind": "desktop"}, headers=auth
        )
        assert second.status_code == 200
        callback = client.get(
            "/api/v1/github/oauth/callback",
            params={"code": "code-1", "state": second.json()["data"]["state"]},
        )
        assert callback.status_code == 200
        assert "可关闭此页面" in callback.text
        assert "flux://github-link" not in callback.text

        cancelled = client.get("/api/v1/github/oauth/callback", params={"error": "access_denied"})
        assert cancelled.status_code == 400
        assert "已取消连接 GitHub" in cancelled.text

        missing = client.get("/api/v1/github/oauth/callback")
        assert missing.status_code == 400
        assert "缺少授权码" in missing.text

        # 旧的 App 回传路径仍在鉴权后，保持兼容。
        protected = client.post(
            "/api/v1/github/oauth/callback",
            json={"code": "code-1", "state": "x"},
        )
        assert protected.status_code == 401

        status = client.get("/api/v1/github/status", headers=auth)
        assert status.status_code == 200
        data = status.json()["data"]
        assert data["logged_in"] is True
        assert data["login"] == "qiuli55"
        assert GITHUB_TOKEN not in status.text


def test_cloud_error_pages_escape_untrusted_error_description(
    settings: Settings, db_schema: None, tmp_path: Path
) -> None:
    app_settings = _api_settings(settings, tmp_path)
    app = create_app(app_settings)
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/github/oauth/callback",
            params={"error": "server_error", "error_description": "<script>x</script>"},
        )
        assert response.status_code == 400
        assert "<script>x</script>" not in response.text
        assert "&lt;script&gt;" in response.text

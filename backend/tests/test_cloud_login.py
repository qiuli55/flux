"""Native login adapts the deployed cloud contract, never a second authority."""

import asyncio
import time

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from flux.api.deps import get_settings_dep
from flux.api.errors import register_exception_handlers
from flux.api.v1.cloud import router
from flux.cloud.session import CloudClient, CloudError, CloudSession, load_session, save_session


@pytest.fixture()
def cloud_api(settings, tmp_path):
    settings = settings.model_copy(
        update={
            "cloud_base_url": "https://cloud.example.test",
            "cloud_session_file": str(tmp_path / "cloud.json"),
            "cloud_login_required": True,
        }
    )
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_settings_dep] = lambda: settings
    register_exception_handlers(app)
    with TestClient(app) as client:
        yield client, settings


def test_existing_password_contract_and_token_only_persistence(cloud_api, monkeypatch):
    calls = []

    async def post(_client, url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(
            200,
            json={
                "access_token": "test-access",
                "refresh_token": "test-refresh",
                "expires_in": 1800,
                "user": {"id": 7, "username": "member"},
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    client, settings = cloud_api
    response = client.post(
        "/api/v1/cloud/login", json={"identifier": " member ", "password": "old"}
    )
    assert response.status_code == 200
    assert calls == [
        (
            "https://cloud.example.test/api/auth/login/token",
            {"json": {"identifier": "member", "password": "old"}},
        )
    ]
    assert response.json()["data"]["user"] == {"id": "7", "username": "member"}
    session = load_session(settings.cloud_session_path)
    assert session.access_token == "test-access" and session.expires_at > time.time()
    assert "old" not in settings.cloud_session_path.read_text()


@pytest.mark.parametrize(
    "status,message",
    [(401, "账号或密码不正确"), (403, "账号已停用"), (429, "操作频繁，请稍后再试")],
)
def test_preserves_safe_cloud_rejections(cloud_api, monkeypatch, status, message):
    async def post(*_args, **_kwargs):
        return httpx.Response(status, json={"detail": message})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    client, settings = cloud_api
    response = client.post(
        "/api/v1/cloud/login", json={"identifier": "member", "password": "wrong"}
    )
    assert response.status_code == status
    assert message in response.json()["message"]
    assert not settings.cloud_session_path.exists()


def test_network_failure_is_retryable_without_credentials(cloud_api, monkeypatch):
    async def post(*_args, **_kwargs):
        raise httpx.ConnectError("private network diagnostic")

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    client, _ = cloud_api
    response = client.post(
        "/api/v1/cloud/login", json={"identifier": "member", "password": "secret-password"}
    )
    assert response.status_code == 503
    assert "secret-password" not in response.text and "private network" not in response.text


def test_validation_does_not_echo_password(cloud_api):
    client, _ = cloud_api
    password = "never-echo-this" * 10
    response = client.post(
        "/api/v1/cloud/login", json={"identifier": "member", "password": password}
    )
    assert response.status_code == 422
    assert password not in response.text
    missing_identifier = client.post("/api/v1/cloud/login", json={"password": password[:50]})
    assert missing_identifier.status_code == 422
    assert password[:50] not in missing_identifier.text


def test_password_is_never_sent_over_http(monkeypatch):
    async def forbidden(*_args, **_kwargs):
        pytest.fail("credentials must not leave this process")

    monkeypatch.setattr(httpx.AsyncClient, "post", forbidden)
    with pytest.raises(CloudError, match="HTTPS"):
        asyncio.run(CloudClient("http://cloud.example.test").login("member", "password"))


def test_refresh_network_failure_keeps_durable_session_for_retry(cloud_api, monkeypatch):
    client, settings = cloud_api
    session = CloudSession("expired-access", "previous-refresh", time.time() - 1)
    save_session(settings.cloud_session_path, session)

    async def post(*_args, **_kwargs):
        raise httpx.ConnectError("private diagnostic")

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    response = client.post("/api/v1/cloud/refresh", json={"refresh_token": "previous-refresh"})
    assert response.status_code == 503
    assert load_session(settings.cloud_session_path) == session


def test_saved_session_restores_browser_identity_and_refresh_token(cloud_api):
    client, settings = cloud_api
    save_session(
        settings.cloud_session_path,
        CloudSession(
            "saved-access",
            "saved-refresh",
            time.time() + 1800,
            user_id="7",
            username="member",
        ),
    )
    response = client.get("/api/v1/cloud/session")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["authenticated"] is True
    assert data["user"] == {"id": "7", "username": "member"}
    assert data["access_token"] == "saved-access"
    assert data["refresh_token"] == "saved-refresh"
    assert data["expires_in"] > 0


def test_builtin_status_uses_saved_session_and_preserves_payload(cloud_api, monkeypatch):
    client, settings = cloud_api
    save_session(
        settings.cloud_session_path,
        CloudSession("saved-access", "saved-refresh", time.time() + 1800),
    )
    calls = []

    class StubResponse:
        is_success = True
        status_code = 200

        @staticmethod
        def json():
            return {"state": "ready", "balance_minor": None, "currency": "", "models": []}

    class StubClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, **kwargs):
            calls.append((url, kwargs))
            return StubResponse()

    monkeypatch.setattr(httpx, "AsyncClient", StubClient)
    response = client.get("/api/v1/cloud/builtin-models/status")
    assert response.status_code == 200
    assert response.json()["state"] == "ready"
    assert calls == [
        (
            "https://cloud.example.test/api/me/builtin-models/status",
            {"headers": {"Authorization": "Bearer saved-access"}},
        )
    ]


@pytest.mark.parametrize("status", [401, 403, 429])
def test_refresh_preserves_cloud_rejection_status(cloud_api, monkeypatch, status):
    async def post(*_args, **_kwargs):
        return httpx.Response(status, json={"detail": "请重新登录或稍后重试"})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    client, _ = cloud_api
    response = client.post("/api/v1/cloud/refresh", json={"refresh_token": "previous-refresh"})
    assert response.status_code == status


def test_builtin_permit_relays_saved_session_without_exposing_token(cloud_api, monkeypatch):
    client, settings = cloud_api
    save_session(
        settings.cloud_session_path,
        CloudSession("saved-access", "saved-refresh", time.time() + 1800),
    )
    calls = []

    class StubResponse:
        is_success = True
        status_code = 200

        @staticmethod
        def json():
            return {"grant_id": "na_test_grant"}

    class StubClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, **kwargs):
            calls.append((url, kwargs))
            return StubResponse()

    monkeypatch.setattr(httpx, "AsyncClient", StubClient)
    payload = {
        "device_id": "device-test",
        "model": "GLM-5-Free",
        "price_version": "price-test",
        "client_message_id": "message-test",
    }
    response = client.post("/api/v1/cloud/newapi/permit", json=payload)
    assert response.status_code == 200
    assert response.json() == {"grant_id": "na_test_grant"}
    assert calls == [
        (
            "https://cloud.example.test/api/me/newapi/permit",
            {"headers": {"Authorization": "Bearer saved-access"}, "json": payload},
        )
    ]
    assert "saved-access" not in response.text


def test_builtin_permit_refreshes_expired_session(cloud_api, monkeypatch):
    client, settings = cloud_api
    save_session(
        settings.cloud_session_path,
        CloudSession("expired-access", "refresh-token", time.time() - 1),
    )

    async def refresh(_self, _refresh_token):
        return CloudSession("fresh-access", "fresh-refresh", time.time() + 1800)

    monkeypatch.setattr(CloudClient, "refresh", refresh)
    calls = []

    class StubResponse:
        is_success = True
        status_code = 200

        @staticmethod
        def json():
            return {"grant_id": "na_fresh_grant"}

    class StubClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, **kwargs):
            calls.append((url, kwargs))
            return StubResponse()

    monkeypatch.setattr(httpx, "AsyncClient", StubClient)
    payload = {
        "device_id": "device-test",
        "model": "GLM-5-Free",
        "price_version": "v1",
        "client_message_id": "message-test",
    }
    response = client.post("/api/v1/cloud/newapi/permit", json=payload)
    assert response.status_code == 200
    assert calls[0][1]["headers"] == {"Authorization": "Bearer fresh-access"}
    assert load_session(settings.cloud_session_path).access_token == "fresh-access"


def test_builtin_permit_rejects_invalid_grant_without_echoing_token(cloud_api, monkeypatch):
    client, settings = cloud_api
    save_session(
        settings.cloud_session_path,
        CloudSession("saved-access", "saved-refresh", time.time() + 1800),
    )

    class StubResponse:
        is_success = True
        status_code = 200

        @staticmethod
        def json():
            return {"grant_id": "unexpected"}

    class StubClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, _url, **_kwargs):
            return StubResponse()

    monkeypatch.setattr(httpx, "AsyncClient", StubClient)
    payload = {
        "device_id": "device-test",
        "model": "GLM-5-Free",
        "price_version": "v1",
        "client_message_id": "message-test",
    }
    response = client.post("/api/v1/cloud/newapi/permit", json=payload)
    assert response.status_code == 502
    assert response.json()["code"] == "cloud_invalid_response"
    assert "saved-access" not in response.text

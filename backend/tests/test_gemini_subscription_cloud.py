"""账号云托管契约（P2-1）：独立密钥、Bearer 会话身份、禁止自报 user_id。

全部使用假会话 / 假 HTTP，不访问真实账号云；用例里不写任何真实 secret。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from flux.cloud.session import CloudSession, save_session
from flux.config import Settings
from flux.core.gemini_subscription.cloud import GeminiCloudStore, GeminiCloudUnavailable
from flux.main import create_app

ACCOUNT_PATH = "/api/connectors/gemini-subscription"
ALICE_ACCESS = "fake-alice-access-token"
BOB_ACCESS = "fake-bob-access-token"


def _settings_with_session(
    settings: Settings, tmp_path: Path, *, user_id: str, access_token: str
) -> Settings:
    path = tmp_path / f"cloud-{user_id}.json"
    save_session(
        path,
        CloudSession(
            access_token=access_token,
            refresh_token=f"fake-{user_id}-refresh",
            expires_at=time.time() + 3600,
            user_id=user_id,
            username=user_id,
        ),
    )
    return settings.model_copy(
        update={
            "gemini_cloud_sync": True,
            "gemini_cloud_base_url": "https://cloud.fake.test",
            "gemini_cloud_secret": "fake-independent-gemini-cloud-secret",
            "cloud_secret_key": "fake-account-cloud-jwt-signing-key",
            "cloud_session_file": str(path),
            "gemini_subscription_home": str(tmp_path / "gemini-subscription"),
        }
    )


def test_empty_secret_never_falls_back_to_jwt_signing_key(
    settings: Settings, tmp_path: Path
) -> None:
    """P2-1：空 gemini_cloud_secret 即使配了 cloud_secret_key 也不得 enabled。"""
    tuned = _settings_with_session(settings, tmp_path, user_id="alice", access_token=ALICE_ACCESS)
    tuned = tuned.model_copy(update={"gemini_cloud_secret": ""})
    store = GeminiCloudStore(tuned)

    assert store.secret == ""
    assert store.enabled is False
    with pytest.raises(GeminiCloudUnavailable):
        # 关键：没有独立密钥时拒绝构造 SecretBox，证明没有偷偷用 cloud_secret_key。
        store._box()
    reason = store.unavailable_reason()
    assert "独立" in reason
    assert "FLUX_GEMINI_CLOUD_SECRET" in reason


async def test_empty_secret_does_not_send_any_cloud_request(
    settings: Settings, tmp_path: Path
) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"data": {}})

    tuned = _settings_with_session(settings, tmp_path, user_id="alice", access_token=ALICE_ACCESS)
    tuned = tuned.model_copy(update={"gemini_cloud_secret": ""})
    store = GeminiCloudStore(tuned, transport=httpx.MockTransport(handler))

    assert await store.fetch() == (False, None)
    assert await store.push({"refresh_token": "fake"}) is False
    assert await store.delete() is False
    assert calls == []


def test_secret_equal_to_token_key_is_rejected(settings: Settings, tmp_path: Path) -> None:
    """P2-1：独立密钥与账号云 JWT 签名密钥相同时必须拒绝。"""
    tuned = _settings_with_session(settings, tmp_path, user_id="alice", access_token=ALICE_ACCESS)
    tuned = tuned.model_copy(update={"gemini_cloud_secret": "fake-account-cloud-jwt-signing-key"})
    store = GeminiCloudStore(tuned)

    assert store.secret_conflicts_with_token_key is True
    assert store.enabled is False
    assert "FLUX_CLOUD_SECRET_KEY" in store.unavailable_reason()


def test_status_exposes_invalid_cloud_secret(
    settings: Settings, tmp_path: Path, db_schema: None
) -> None:
    """P2-1：开启同步但密钥不合法时，状态必须能看到原因且不假装 ready。"""
    tuned = _settings_with_session(settings, tmp_path, user_id="alice", access_token=ALICE_ACCESS)
    tuned = tuned.model_copy(update={"gemini_cloud_secret": ""})
    app = create_app(tuned)
    with TestClient(app) as client:
        data = client.get("/api/v1/gemini").json()["data"]

    assert data["cloud_managed"] is True
    assert data["cloud_ready"] is False
    assert "FLUX_GEMINI_CLOUD_SECRET" in data["cloud_error"]
    assert "独立" in data["cloud_error"]


async def test_requests_use_bearer_jwt_and_never_self_report_user(
    settings: Settings, tmp_path: Path
) -> None:
    """P2-1：只带 Bearer JWT；头与路径里都没有自报 user_id / X-Flux-User / HMAC。"""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(404)
        return httpx.Response(200, json={"success": True, "data": {}})

    tuned = _settings_with_session(settings, tmp_path, user_id="alice", access_token=ALICE_ACCESS)
    store = GeminiCloudStore(tuned, transport=httpx.MockTransport(handler))
    assert store.enabled is True

    assert await store.fetch() == (True, None)
    assert await store.push({"refresh_token": "fake-refresh"}) is True
    assert await store.delete() is True
    await store.aclose()

    assert [request.method for request in seen] == ["GET", "PUT", "DELETE"]
    for request in seen:
        assert request.headers.get("authorization") == f"Bearer {ALICE_ACCESS}"
        assert "x-flux-user" not in request.headers
        assert "x-flux-signature" not in request.headers
        assert request.url.path == ACCOUNT_PATH
        assert "alice" not in str(request.url)
        assert ALICE_ACCESS not in str(request.url)


async def test_encryption_and_upload_are_bound_to_session_identity(
    settings: Settings, tmp_path: Path
) -> None:
    """P2-1：换一个会话用户既解不开对方的密文，上传也只代表自己。"""
    alice = _settings_with_session(settings, tmp_path, user_id="alice", access_token=ALICE_ACCESS)
    bob = _settings_with_session(settings, tmp_path, user_id="bob", access_token=BOB_ACCESS)
    store_alice = GeminiCloudStore(
        alice, transport=httpx.MockTransport(lambda _r: httpx.Response(200))
    )
    store_bob = GeminiCloudStore(bob, transport=httpx.MockTransport(lambda _r: httpx.Response(200)))

    sealed = store_alice._box().seal(b'{"refresh_token":"fake-secret"}')
    with pytest.raises(ValueError):
        store_bob._box().open(sealed)

    shared: dict[str, str] = {}
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "PUT":
            shared["payload"] = json.loads(request.content.decode("utf-8"))["payload"]
            return httpx.Response(200, json={"success": True})
        if shared.get("payload"):
            return httpx.Response(200, json={"data": {"payload": shared["payload"]}})
        return httpx.Response(404)

    alice_online = GeminiCloudStore(alice, transport=httpx.MockTransport(handler))
    bob_online = GeminiCloudStore(bob, transport=httpx.MockTransport(handler))
    try:
        assert await alice_online.push({"refresh_token": "fake-alice-refresh"}) is True
        ok, record = await bob_online.fetch()
        assert ok is False
        assert record is None
        assert "无法解密" in bob_online.last_error

        assert await bob_online.push({"refresh_token": "fake-bob-refresh"}) is True
    finally:
        await alice_online.aclose()
        await bob_online.aclose()

    put_auth = [request.headers.get("authorization") for request in seen if request.method == "PUT"]
    assert put_auth == [f"Bearer {ALICE_ACCESS}", f"Bearer {BOB_ACCESS}"]
    assert all("x-flux-user" not in request.headers for request in seen)

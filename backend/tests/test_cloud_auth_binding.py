"""安全审查 P0/P1 的账号云绑定与信任边界用例。

覆盖：
- P0-1：云 access token 验签通过**不等于**本机主人。只有 sub 在允许名单里、
  或等于本机绑定主人时才授权；缺 exp / typ 不符 / 签名错一律拒绝。REST 与
  WebSocket 共用同一判断。
- P0-2：未鉴权的公网请求不能改写服务器单例 `cloud.json` / 绑定主人，也不能读到
  服务器单例里的主人身份；只有本机主人（回环直连或有效 FLUX_AUTH_TOKEN）可以。
- P1-2：WebSocket 接受属于本实例的云 access token（Authorization 或 cookie）。

JWT 全部用标准库构造，测试用假密钥，不读也不打印任何真实凭据。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from starlette.websockets import WebSocketDisconnect

from flux.cloud.owner import CloudOwner, load_owner, save_owner
from flux.cloud.session import CloudClient, CloudSession, load_session, save_session
from flux.config import Settings
from flux.main import create_app

#: 测试专用假密钥（不是任何真实部署的密钥）。
SECRET = "unit-test-cloud-secret-6f1d0c"
LOCAL_TOKEN = "unit-test-local-owner-token-9a2b"

PUBLIC_CLIENT = {"client": ("203.0.113.9", 41234)}
LOOPBACK_CLIENT = {"client": ("127.0.0.1", 41234)}

HEALTH = "/api/v1/health"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def make_token(
    *,
    sub: str = "allowed-user",
    typ: str | None = "access",
    include_exp: bool = True,
    exp: float | None = None,
    secret: str = SECRET,
    issuer: str | None = None,
    audience: str | None = None,
    alg: str = "HS256",
    username: str | None = None,
) -> str:
    """构造一枚 HS256 JWT（标准库，不引入 PyJWT）。"""
    now = int(time.time())
    payload: dict[str, object] = {"sub": sub, "iat": now}
    if typ is not None:
        payload["typ"] = typ
    if include_exp:
        payload["exp"] = now + 3600 if exp is None else exp
    if issuer is not None:
        payload["iss"] = issuer
    if audience is not None:
        payload["aud"] = audience
    if username is not None:
        payload["username"] = username
    header = {"alg": alg, "typ": "JWT"}
    signing_input = ".".join(
        _b64(json.dumps(part, separators=(",", ":"), sort_keys=True).encode())
        for part in (header, payload)
    )
    signature = hmac.new(secret.encode(), signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{_b64(signature)}"


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _cloud_settings(settings: Settings, **updates: object) -> Settings:
    base = {
        "auth_token": LOCAL_TOKEN,
        "cloud_secret_key": SECRET,
        "cloud_allowed_users": "allowed-user",
        "cloud_base_url": "https://cloud.invalid",
    }
    base.update(updates)
    return settings.model_copy(update=base)


@pytest.fixture()
def cloud_settings(settings: Settings) -> Settings:
    return _cloud_settings(settings)


@pytest.fixture()
def cloud_client(cloud_settings: Settings, db_schema: None) -> Iterator[TestClient]:
    app = create_app(cloud_settings)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# P0-1：云令牌必须属于本实例
# ---------------------------------------------------------------------------


def test_allowed_cloud_user_passes_rest(cloud_client: TestClient) -> None:
    response = cloud_client.get(HEALTH, headers=_auth(make_token(sub="allowed-user")))
    assert response.status_code == 200


def test_cloud_user_outside_allowlist_is_rejected(cloud_client: TestClient) -> None:
    """签名正确但 sub 不在允许名单、也不是绑定主人：不能拿到本机 shell。"""
    response = cloud_client.get(HEALTH, headers=_auth(make_token(sub="attacker")))
    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


def test_cloud_token_without_exp_is_rejected(cloud_client: TestClient) -> None:
    response = cloud_client.get(HEALTH, headers=_auth(make_token(include_exp=False)))
    assert response.status_code == 401


def test_cloud_token_with_wrong_typ_is_rejected(cloud_client: TestClient) -> None:
    response = cloud_client.get(HEALTH, headers=_auth(make_token(typ="refresh")))
    assert response.status_code == 401


def test_cloud_token_expired_is_rejected(cloud_client: TestClient) -> None:
    response = cloud_client.get(HEALTH, headers=_auth(make_token(exp=time.time() - 60)))
    assert response.status_code == 401


def test_cloud_token_with_bad_signature_is_rejected(cloud_client: TestClient) -> None:
    response = cloud_client.get(
        HEALTH, headers=_auth(make_token(secret="wrong-secret-not-the-shared-one"))
    )
    assert response.status_code == 401


def test_cloud_token_with_empty_sub_is_rejected(cloud_client: TestClient) -> None:
    response = cloud_client.get(HEALTH, headers=_auth(make_token(sub="")))
    assert response.status_code == 401


def test_bound_owner_passes_without_allowlist(settings: Settings, db_schema: None) -> None:
    """没配 FLUX_CLOUD_ALLOWED_USERS：只有本机绑定主人的 sub 能授权。"""
    configured = _cloud_settings(settings, cloud_allowed_users="")
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="owner-user", username="Owner"))
    app = create_app(configured)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        assert (
            test_client.get(HEALTH, headers=_auth(make_token(sub="owner-user"))).status_code == 200
        )
        assert (
            test_client.get(HEALTH, headers=_auth(make_token(sub="other-user"))).status_code == 401
        )


def test_bound_owner_passes_even_when_allowlist_configured(
    settings: Settings, db_schema: None
) -> None:
    """允许名单与绑定主人是"或"：本机绑定过的主人不会被名单遗漏而锁在门外。"""
    configured = _cloud_settings(settings)
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="owner-user", username="Owner"))
    app = create_app(configured)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        assert (
            test_client.get(HEALTH, headers=_auth(make_token(sub="owner-user"))).status_code == 200
        )
        assert test_client.get(HEALTH, headers=_auth(make_token(sub="attacker"))).status_code == 401


def test_issuer_and_audience_are_enforced_when_configured(
    settings: Settings, db_schema: None
) -> None:
    configured = _cloud_settings(settings, cloud_issuer="flux-cloud", cloud_audience="flux-app")
    app = create_app(configured)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        good = make_token(issuer="flux-cloud", audience="flux-app")
        assert test_client.get(HEALTH, headers=_auth(good)).status_code == 200
        wrong_iss = make_token(issuer="evil-cloud", audience="flux-app")
        assert test_client.get(HEALTH, headers=_auth(wrong_iss)).status_code == 401
        wrong_aud = make_token(issuer="flux-cloud", audience="another-app")
        assert test_client.get(HEALTH, headers=_auth(wrong_aud)).status_code == 401


# ---------------------------------------------------------------------------
# P0-2：服务器单例会话 / 主人绑定只能由本机主人改写
# ---------------------------------------------------------------------------


def _session_for(user_id: str = "allowed-user", username: str = "") -> CloudSession:
    return CloudSession(
        access_token=make_token(sub=user_id),
        refresh_token="unit-test-refresh-token-value",
        expires_at=time.time() + 1800,
        user_id=user_id,
        username=username,
    )


def _mock_exchange(monkeypatch: pytest.MonkeyPatch, session: CloudSession) -> None:
    async def fake_exchange(self: CloudClient, code: str) -> CloudSession:  # noqa: ARG001
        return session

    monkeypatch.setattr(CloudClient, "exchange_code", fake_exchange)


def _mock_refresh(monkeypatch: pytest.MonkeyPatch, session: CloudSession) -> None:
    async def fake_refresh(self: CloudClient, refresh_token: str) -> CloudSession:  # noqa: ARG001
        return session

    monkeypatch.setattr(CloudClient, "refresh", fake_refresh)


def _existing_binding_bytes(settings: Settings) -> tuple[bytes, bytes]:
    save_session(settings.cloud_session_path, _session_for("owner-user", "Owner"))
    save_owner(settings.cloud_owner_path, CloudOwner(user_id="owner-user", username="Owner"))
    return (
        settings.cloud_session_path.read_bytes(),
        settings.cloud_owner_path.read_bytes(),
    )


def _assert_rejected_preserves_binding(
    response: object,
    settings: Settings,
    binding_bytes: tuple[bytes, bytes],
) -> None:
    assert response.status_code == 401, response.text
    cookies = response.headers.get("set-cookie", "")
    assert "flux_auth_token=" not in cookies
    assert "flux_refresh_token=" not in cookies
    assert settings.cloud_session_path.read_bytes() == binding_bytes[0]
    assert settings.cloud_owner_path.read_bytes() == binding_bytes[1]


def test_loopback_exchange_invalid_token_preserves_existing_binding(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """无效 access token 不能借回环信任改写已有服务器会话或主人绑定。"""
    configured = _cloud_settings(settings)
    binding_bytes = _existing_binding_bytes(configured)
    session = replace(
        _session_for("attacker", "Mallory"),
        access_token=make_token(sub="attacker", secret="unit-test-wrong-secret"),
    )
    _mock_exchange(monkeypatch, session)
    app = create_app(configured)
    with TestClient(app, **LOOPBACK_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        _assert_rejected_preserves_binding(response, configured, binding_bytes)


def test_exchange_token_identity_mismatch_cannot_bypass_allowlist(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """可信令牌的 sub 为 attacker 时，响应里的 allowed-user 不能绕过允许名单。"""
    configured = _cloud_settings(settings)
    binding_bytes = _existing_binding_bytes(configured)
    session = replace(_session_for("allowed-user"), access_token=make_token(sub="attacker"))
    _mock_exchange(monkeypatch, session)
    app = create_app(configured)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        _assert_rejected_preserves_binding(response, configured, binding_bytes)


def test_loopback_exchange_token_identity_mismatch_cannot_rebind_owner(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """响应里的 attacker 不能借 allowed-user 的令牌改写本机主人。"""
    configured = _cloud_settings(settings)
    binding_bytes = _existing_binding_bytes(configured)
    session = replace(_session_for("attacker"), access_token=make_token(sub="allowed-user"))
    _mock_exchange(monkeypatch, session)
    app = create_app(configured)
    with TestClient(app, **LOOPBACK_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        _assert_rejected_preserves_binding(response, configured, binding_bytes)


def test_loopback_refresh_invalid_token_preserves_existing_binding(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST refresh 收到无效令牌时返回 401，不写绑定或鉴权 cookie。"""
    configured = _cloud_settings(settings)
    binding_bytes = _existing_binding_bytes(configured)
    session = replace(
        _session_for("attacker"),
        access_token=make_token(sub="attacker", secret="unit-test-wrong-secret"),
    )
    _mock_refresh(monkeypatch, session)
    app = create_app(configured)
    with TestClient(app, **LOOPBACK_CLIENT) as test_client:
        response = test_client.post(
            "/api/v1/cloud/refresh", json={"refresh_token": "unit-test-refresh-token-value"}
        )
        _assert_rejected_preserves_binding(response, configured, binding_bytes)


def test_loopback_refresh_token_identity_mismatch_preserves_existing_binding(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST refresh 的令牌 sub 与 user.id 不一致时不能串号绑定。"""
    configured = _cloud_settings(settings)
    binding_bytes = _existing_binding_bytes(configured)
    session = replace(_session_for("attacker"), access_token=make_token(sub="allowed-user"))
    _mock_refresh(monkeypatch, session)
    app = create_app(configured)
    with TestClient(app, **LOOPBACK_CLIENT) as test_client:
        response = test_client.post(
            "/api/v1/cloud/refresh", json={"refresh_token": "unit-test-refresh-token-value"}
        )
        _assert_rejected_preserves_binding(response, configured, binding_bytes)


def test_public_exchange_allowed_user_only_sets_client_cookies(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """公网（非回环、无本机令牌）兑换：允许名单用户只回自己的 cookie，不写服务器单例。"""
    configured = _cloud_settings(settings)
    app = create_app(configured)
    _mock_exchange(monkeypatch, _session_for("allowed-user", "Allowed"))
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        assert response.status_code == 200, response.text
        assert response.json()["data"]["access_token"]
        assert "flux_auth_token" in response.headers.get("set-cookie", "")
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()


def test_public_exchange_outside_instance_is_rejected_without_cookie(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """验签通过但用户不属于本实例：403 + 中文说明，且不种登录 cookie。"""
    configured = _cloud_settings(settings)
    app = create_app(configured)
    _mock_exchange(monkeypatch, _session_for("attacker", "Mallory"))
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        assert response.status_code == 403, response.text
        payload = response.json()
        assert payload["code"] == "permission_denied"
        assert "不是本实例允许的用户" in payload["message"]
        assert "FLUX_CLOUD_ALLOWED_USERS" in payload["message"]
        # 关键：不能"假装登录成功"给浏览器种下可登录 cookie。
        assert "flux_auth_token=" not in response.headers.get("set-cookie", "")
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()


def test_public_exchange_without_owner_or_allowlist_is_rejected(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """既没允许名单也没绑定主人：公网官方 Web 兑换必须失败并提示先绑定主人。"""
    configured = _cloud_settings(settings, cloud_allowed_users="")
    app = create_app(configured)
    _mock_exchange(monkeypatch, _session_for("any-user", "Anyone"))
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        assert response.status_code == 403, response.text
        payload = response.json()
        assert payload["code"] == "permission_denied"
        assert "还没有绑定主人" in payload["message"]
        assert "flux_auth_token=" not in response.headers.get("set-cookie", "")


def test_loopback_exchange_binds_server_owner(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """同机直连（回环、无转发头）兑换：可以写服务器单例并绑定主人。"""
    configured = _cloud_settings(settings)
    app = create_app(configured)
    _mock_exchange(monkeypatch, _session_for("allowed-user", "Owner"))
    with TestClient(app, **LOOPBACK_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        assert response.status_code == 200, response.text
        assert configured.cloud_session_path.exists()
        owner = load_owner(configured.cloud_owner_path)
        assert owner is not None and owner.user_id == "allowed-user"


def test_forwarded_loopback_exchange_does_not_bind_server_owner(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """回环来源但带转发头 = 经代理的公网请求，不能借"看起来像本机"写服务器单例。"""
    configured = _cloud_settings(settings)
    app = create_app(configured)
    _mock_exchange(monkeypatch, _session_for("allowed-user", "Allowed"))
    with TestClient(app, **LOOPBACK_CLIENT) as test_client:
        response = test_client.post(
            "/api/v1/cloud/exchange",
            json={"code": "code-12345678"},
            headers={"X-Forwarded-For": "203.0.113.9"},
        )
        assert response.status_code == 200, response.text
        assert "flux_auth_token" in response.headers.get("set-cookie", "")
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()


def test_public_with_local_token_exchange_binds_server_owner(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """非回环但带有效 FLUX_AUTH_TOKEN，同样视为本机主人。"""
    configured = _cloud_settings(settings)
    app = create_app(configured)
    _mock_exchange(monkeypatch, _session_for("allowed-user", "Owner"))
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        response = test_client.post(
            "/api/v1/cloud/exchange",
            json={"code": "code-12345678"},
            headers=_auth(LOCAL_TOKEN),
        )
        assert response.status_code == 200, response.text
        assert configured.cloud_session_path.exists()
        assert load_owner(configured.cloud_owner_path) is not None


def test_public_logout_cannot_clear_server_session(settings: Settings, db_schema: None) -> None:
    """未鉴权的公网退出只能清自己的 cookie，不能清服务器单例 / 解绑主人。"""
    configured = _cloud_settings(settings)
    save_session(configured.cloud_session_path, _session_for("allowed-user"))
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="allowed-user", username="Owner"))
    app = create_app(configured)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/logout")
        assert response.status_code == 200
        assert configured.cloud_session_path.exists()
        assert load_owner(configured.cloud_owner_path) is not None
        # 客户端 cookie 仍要被清掉。
        assert "flux_auth_token" in response.headers.get("set-cookie", "")


def test_loopback_logout_only_clears_client_cookie(settings: Settings, db_schema: None) -> None:
    """同机直连的普通「退出登录」只清 cookie：服务器会话与主人绑定必须保留。"""
    configured = _cloud_settings(settings)
    save_session(configured.cloud_session_path, _session_for("allowed-user"))
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="allowed-user", username="Owner"))
    app = create_app(configured)
    with TestClient(app, **LOOPBACK_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/logout")
        assert response.status_code == 200
        assert "flux_auth_token" in response.headers.get("set-cookie", "")
        # 关键行为变更：不再因为"是本机主人"就解绑整台机器。
        assert configured.cloud_session_path.exists()
        owner = load_owner(configured.cloud_owner_path)
        assert owner is not None and owner.user_id == "allowed-user"


def test_loopback_unbind_clears_server_session_and_owner(
    settings: Settings, db_schema: None
) -> None:
    """专用解绑端点：本机主人调用才清除服务器单例并解绑主人。"""
    configured = _cloud_settings(settings)
    save_session(configured.cloud_session_path, _session_for("allowed-user"))
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="allowed-user", username="Owner"))
    app = create_app(configured)
    with TestClient(app, **LOOPBACK_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/unbind")
        assert response.status_code == 200, response.text
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()


def test_public_unbind_cannot_clear_server_session(settings: Settings, db_schema: None) -> None:
    """未鉴权的公网请求调用解绑端点：401，且服务器会话 / 主人绑定保持原样。"""
    configured = _cloud_settings(settings)
    save_session(configured.cloud_session_path, _session_for("allowed-user"))
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="allowed-user", username="Owner"))
    app = create_app(configured)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/unbind")
        assert response.status_code == 401, response.text
        assert response.json()["code"] == "unauthenticated"
        assert configured.cloud_session_path.exists()
        owner = load_owner(configured.cloud_owner_path)
        assert owner is not None and owner.user_id == "allowed-user"


def test_public_unbind_with_local_token_succeeds(settings: Settings, db_schema: None) -> None:
    """非回环但带有效 FLUX_AUTH_TOKEN，同样视为本机主人，可以解绑。"""
    configured = _cloud_settings(settings)
    save_session(configured.cloud_session_path, _session_for("allowed-user"))
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="allowed-user", username="Owner"))
    app = create_app(configured)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/unbind", headers=_auth(LOCAL_TOKEN))
        assert response.status_code == 200, response.text
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()


def test_session_does_not_leak_server_owner(settings: Settings, db_schema: None) -> None:
    """GET /session 不得把服务器单例里的主人身份透露给没带对应用户令牌的请求。"""
    configured = _cloud_settings(settings)
    save_session(configured.cloud_session_path, _session_for("owner-user", "Alice"))
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="owner-user", username="Alice"))
    app = create_app(configured)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200
        payload = response.json()["data"]
        assert payload["authenticated"] is False
        assert payload["user"] is None
        assert "Alice" not in response.text
        assert "owner-user" not in response.text


def test_session_reports_presented_allowed_token_not_server_owner(
    settings: Settings, db_schema: None
) -> None:
    """客户端出示自己的云令牌时只回报它自己的身份，不夹带服务器单例主人。"""
    configured = _cloud_settings(settings)
    save_session(configured.cloud_session_path, _session_for("owner-user", "Alice"))
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="owner-user", username="Alice"))
    app = create_app(configured)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        response = test_client.get(
            "/api/v1/cloud/session", headers=_auth(make_token(sub="allowed-user"))
        )
        assert response.status_code == 200
        payload = response.json()["data"]
        assert payload["authenticated"] is True
        assert payload["user"] == {"id": "allowed-user", "username": ""}
        assert "Alice" not in response.text


def test_public_refresh_uses_cookie_without_writing_server_session(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Web 续期只靠 HttpOnly refresh cookie；公网续期不写服务器单例。"""
    configured = _cloud_settings(settings)
    app = create_app(configured)
    _mock_refresh(monkeypatch, _session_for("allowed-user"))
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        test_client.cookies.set(
            "flux_refresh_token", "unit-test-refresh-token-value", path="/api/v1/cloud"
        )
        response = test_client.post("/api/v1/cloud/refresh")
        assert response.status_code == 200, response.text
        assert response.json()["data"]["authenticated"] is True
        assert "flux_auth_token" in response.headers.get("set-cookie", "")
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()


def test_public_refresh_outside_instance_is_rejected_without_cookie(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """续期回来的用户不属于本实例：与 exchange 对称，403 且不种登录 cookie。"""
    configured = _cloud_settings(settings)
    app = create_app(configured)
    _mock_refresh(monkeypatch, _session_for("attacker", "Mallory"))
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        test_client.cookies.set(
            "flux_refresh_token", "unit-test-refresh-token-value", path="/api/v1/cloud"
        )
        response = test_client.post("/api/v1/cloud/refresh")
        assert response.status_code == 403, response.text
        assert response.json()["code"] == "permission_denied"
        assert "flux_auth_token=" not in response.headers.get("set-cookie", "")
        assert not configured.cloud_session_path.exists()


def test_public_session_refresh_outside_instance_sets_no_cookie(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GET /session 续到不属于本实例的账号：仍 200 + 未登录，但绝不种 auth cookie。

    状态查询端点不改成 403（与 claims 分支一致），但不能像修复前那样无条件下发
    令牌——否则前端会假装登录成功。
    """
    configured = _cloud_settings(settings)
    app = create_app(configured)
    _mock_refresh(monkeypatch, _session_for("attacker", "Mallory"))
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        test_client.cookies.set(
            "flux_refresh_token", "unit-test-refresh-token-value", path="/api/v1/cloud"
        )
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200, response.text
        payload = response.json()["data"]
        assert payload["authenticated"] is False
        assert payload["user"] is None
        # TestClient 底层 httpx 会把多个 Set-Cookie 合并成一个逗号串，包含判断即可覆盖两枚 cookie。
        cookies = response.headers.get("set-cookie", "")
        assert "flux_auth_token=" not in cookies
        assert "flux_refresh_token=" not in cookies
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()


def test_public_session_refresh_allowed_user_sets_cookie(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GET /session 续到允许名单用户：照常下发 cookie 并回报登录态，不碰服务器单例。"""
    configured = _cloud_settings(settings)
    app = create_app(configured)
    _mock_refresh(monkeypatch, _session_for("allowed-user", "Allowed"))
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        test_client.cookies.set(
            "flux_refresh_token", "unit-test-refresh-token-value", path="/api/v1/cloud"
        )
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200, response.text
        payload = response.json()["data"]
        assert payload["authenticated"] is True
        assert payload["user"]["id"] == "allowed-user"
        assert "flux_auth_token=" in response.headers.get("set-cookie", "")
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()


def test_loopback_session_refresh_does_not_bind_new_owner_on_get(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GET /cloud/session 绝不新建或覆写本机主人绑定，即使请求来自本机回环。"""
    configured = _cloud_settings(settings)
    refreshed = _session_for("owner-user", "Owner")
    app = create_app(configured)
    _mock_refresh(monkeypatch, refreshed)
    with TestClient(app, **LOOPBACK_CLIENT) as test_client:
        test_client.cookies.set(
            "flux_refresh_token", "unit-test-old-refresh-token", path="/api/v1/cloud"
        )
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200, response.text
        payload = response.json()["data"]
        assert payload["authenticated"] is False
        assert payload["user"] is None
        assert "flux_auth_token=" not in response.headers.get("set-cookie", "")
        assert "flux_refresh_token=" not in response.headers.get("set-cookie", "")
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()


def test_public_session_refresh_invalid_access_preserves_binding_and_sets_no_cookies(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """公网续期返回无效 access token 时，不改绑定也不下发任何鉴权 cookie。"""
    configured = _cloud_settings(settings)
    save_session(configured.cloud_session_path, _session_for("owner-user", "Owner"))
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="owner-user", username="Owner"))
    session_bytes = configured.cloud_session_path.read_bytes()
    owner_bytes = configured.cloud_owner_path.read_bytes()
    refreshed = replace(
        _session_for("attacker", "Mallory"),
        access_token=make_token(sub="attacker", secret="unit-test-wrong-secret"),
    )
    app = create_app(configured)
    _mock_refresh(monkeypatch, refreshed)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        test_client.cookies.set(
            "flux_refresh_token", "unit-test-old-refresh-token", path="/api/v1/cloud"
        )
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200, response.text
        payload = response.json()["data"]
        assert payload["authenticated"] is False
        assert payload["user"] is None
        cookies = response.headers.get("set-cookie", "")
        assert "flux_auth_token=" not in cookies
        assert "flux_refresh_token=" not in cookies
        assert configured.cloud_session_path.read_bytes() == session_bytes
        assert configured.cloud_owner_path.read_bytes() == owner_bytes


def test_loopback_session_refresh_invalid_access_preserves_binding_and_sets_no_cookies(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """无效续期令牌不能借回环信任改写单例、绑主人或种鉴权 cookie。"""
    configured = _cloud_settings(settings)
    save_session(configured.cloud_session_path, _session_for("owner-user", "Owner"))
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="owner-user", username="Owner"))
    session_bytes = configured.cloud_session_path.read_bytes()
    owner_bytes = configured.cloud_owner_path.read_bytes()
    refreshed = replace(
        _session_for("attacker", "Mallory"),
        access_token=make_token(sub="attacker", secret="unit-test-wrong-secret"),
    )
    app = create_app(configured)
    _mock_refresh(monkeypatch, refreshed)
    with TestClient(app, **LOOPBACK_CLIENT) as test_client:
        test_client.cookies.set(
            "flux_refresh_token", "unit-test-old-refresh-token", path="/api/v1/cloud"
        )
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200, response.text
        payload = response.json()["data"]
        assert payload["authenticated"] is False
        assert payload["user"] is None
        cookies = response.headers.get("set-cookie", "")
        assert "flux_auth_token=" not in cookies
        assert "flux_refresh_token=" not in cookies
        assert configured.cloud_session_path.read_bytes() == session_bytes
        assert configured.cloud_owner_path.read_bytes() == owner_bytes


@pytest.mark.parametrize(
    ("client", "user_id", "token_sub"),
    [
        (LOOPBACK_CLIENT, "attacker", "allowed-user"),
        (PUBLIC_CLIENT, "attacker", "allowed-user"),
    ],
    ids=["loopback-owner-binding", "public-allowlist-bypass"],
)
def test_session_refresh_token_identity_mismatch_is_unauthenticated(
    settings: Settings,
    db_schema: None,
    monkeypatch: pytest.MonkeyPatch,
    client: dict[str, tuple[str, int]],
    user_id: str,
    token_sub: str,
) -> None:
    """续期令牌与响应身份串号时，无论回环或公网都按未登录处理。"""
    configured = _cloud_settings(settings)
    binding_bytes = _existing_binding_bytes(configured)
    refreshed = replace(_session_for(user_id), access_token=make_token(sub=token_sub))
    _mock_refresh(monkeypatch, refreshed)
    app = create_app(configured)
    with TestClient(app, **client) as test_client:
        test_client.cookies.set(
            "flux_refresh_token", "unit-test-old-refresh-token", path="/api/v1/cloud"
        )
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200, response.text
        payload = response.json()["data"]
        assert payload["authenticated"] is False
        assert payload["user"] is None
        cookies = response.headers.get("set-cookie", "")
        assert "flux_auth_token=" not in cookies
        assert "flux_refresh_token=" not in cookies
        assert configured.cloud_session_path.read_bytes() == binding_bytes[0]
        assert configured.cloud_owner_path.read_bytes() == binding_bytes[1]


def test_public_session_refresh_allowed_user_preserves_existing_binding(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """公网允许账号续期只更新自己的两枚 cookie，不改已有服务器绑定。"""
    configured = _cloud_settings(settings)
    save_session(configured.cloud_session_path, _session_for("owner-user", "Owner"))
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="owner-user", username="Owner"))
    session_bytes = configured.cloud_session_path.read_bytes()
    owner_bytes = configured.cloud_owner_path.read_bytes()
    refreshed = _session_for("allowed-user", "Allowed")
    app = create_app(configured)
    _mock_refresh(monkeypatch, refreshed)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        test_client.cookies.set(
            "flux_refresh_token", "unit-test-old-refresh-token", path="/api/v1/cloud"
        )
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200, response.text
        assert response.json()["data"]["authenticated"] is True
        assert response.cookies["flux_auth_token"] == refreshed.access_token
        assert response.cookies["flux_refresh_token"] == refreshed.refresh_token
        assert configured.cloud_session_path.read_bytes() == session_bytes
        assert configured.cloud_owner_path.read_bytes() == owner_bytes


def test_public_session_refresh_disallowed_user_preserves_existing_binding(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """公网不允许账号续期不登录、不种 cookie，也不改已有服务器绑定。"""
    configured = _cloud_settings(settings)
    save_session(configured.cloud_session_path, _session_for("owner-user", "Owner"))
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="owner-user", username="Owner"))
    session_bytes = configured.cloud_session_path.read_bytes()
    owner_bytes = configured.cloud_owner_path.read_bytes()
    refreshed = _session_for("attacker", "Mallory")
    app = create_app(configured)
    _mock_refresh(monkeypatch, refreshed)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        test_client.cookies.set(
            "flux_refresh_token", "unit-test-old-refresh-token", path="/api/v1/cloud"
        )
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200, response.text
        payload = response.json()["data"]
        assert payload["authenticated"] is False
        assert payload["user"] is None
        cookies = response.headers.get("set-cookie", "")
        assert "flux_auth_token=" not in cookies
        assert "flux_refresh_token=" not in cookies
        assert configured.cloud_session_path.read_bytes() == session_bytes
        assert configured.cloud_owner_path.read_bytes() == owner_bytes


def test_session_uses_username_claim_for_allowed_user(settings: Settings, db_schema: None) -> None:
    """允许名单用户没有主人文件可查时，用 JWT 里的 username claim 回填展示名。"""
    configured = _cloud_settings(settings)
    save_owner(
        configured.cloud_owner_path,
        CloudOwner(user_id="owner-user", username="ServerOwner"),
    )
    app = create_app(configured)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        response = test_client.get(
            "/api/v1/cloud/session",
            headers=_auth(make_token(sub="allowed-user", username="AllowedName")),
        )
        assert response.status_code == 200
        payload = response.json()["data"]
        assert payload["authenticated"] is True
        assert payload["user"] == {"id": "allowed-user", "username": "AllowedName"}
        # 不能把服务器单例里的主人 username 泄露给别的用户。
        assert "ServerOwner" not in response.text


def test_refresh_response_reports_session_username(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """允许名单用户的展示名也可来自 CloudSession.username（账号云返回值）。"""
    configured = _cloud_settings(settings)
    app = create_app(configured)
    _mock_refresh(monkeypatch, _session_for("allowed-user", "AllowedName"))
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        test_client.cookies.set(
            "flux_refresh_token", "unit-test-refresh-token-value", path="/api/v1/cloud"
        )
        response = test_client.post("/api/v1/cloud/refresh")
        assert response.status_code == 200, response.text
        user = response.json()["data"]["user"]
        assert user == {"id": "allowed-user", "username": "AllowedName"}


# ---------------------------------------------------------------------------
# P1：升级时**不得**把遗留 cloud.json 会话自动升为本机主人
# ---------------------------------------------------------------------------
#
# 历史事实：#41 修复**之前**，未鉴权的公网 `/cloud/exchange` 等就能把任意账号写进
# 服务器单例 `~/.flux/cloud.json`。因此从旧版本升级时，这份残留会话不能证明它属于
# 本机主人；启动期自动 `save_owner` 会把当时写进该文件的账号（可能是攻击者）升成
# 持久主人。绑定只应发生在本机主人鉴权之后（回环直连或有效 FLUX_AUTH_TOKEN）。


def test_create_app_does_not_promote_legacy_session_to_owner(
    settings: Settings, db_schema: None
) -> None:
    """启动时存在遗留会话、尚无主人文件：不得写主人文件，也不能因此放行。"""
    configured = _cloud_settings(settings, cloud_allowed_users="")
    save_session(configured.cloud_session_path, _session_for("legacy-user", "Legacy"))
    assert load_owner(configured.cloud_owner_path) is None

    app = create_app(configured)

    # 关键：启动期不写主人文件；残留会话仍留在磁盘上，但它不构成授权。
    assert load_owner(configured.cloud_owner_path) is None
    assert configured.cloud_session_path.exists()
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        response = test_client.get(HEALTH, headers=_auth(make_token(sub="legacy-user")))
        assert response.status_code == 401


def test_create_app_does_not_override_existing_owner(settings: Settings, db_schema: None) -> None:
    """已有合法主人时，遗留会话不参与启动流程，不会被升主或覆盖。"""
    configured = _cloud_settings(settings)
    save_session(configured.cloud_session_path, _session_for("legacy-user", "Legacy"))
    save_owner(
        configured.cloud_owner_path,
        CloudOwner(user_id="owner-user", username="Owner"),
    )
    create_app(configured)
    owner = load_owner(configured.cloud_owner_path)
    assert owner is not None and owner.user_id == "owner-user"


def test_create_app_does_not_bind_session_without_user_id(
    settings: Settings, db_schema: None
) -> None:
    """遗留会话没有 user_id 时不产生空绑定（fail-closed）。"""
    configured = _cloud_settings(settings, cloud_allowed_users="")
    save_session(configured.cloud_session_path, _session_for("", ""))
    create_app(configured)
    assert load_owner(configured.cloud_owner_path) is None


# ---------------------------------------------------------------------------
# P1-2：WebSocket 与 REST 共用云令牌绑定判断
# ---------------------------------------------------------------------------


@pytest.fixture()
def ws_cloud_settings(apply_settings: Settings) -> Settings:
    return _cloud_settings(apply_settings)


@pytest.mark.skipif(os.name == "nt", reason="native PTY is not enabled on Windows")
def test_websocket_accepts_allowed_cloud_token_header(
    ws_cloud_settings: Settings, db_schema: None
) -> None:
    app = create_app(ws_cloud_settings)
    token = make_token(sub="allowed-user")
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        created = test_client.post("/api/v1/terminal/pty/sessions", headers=_auth(token))
        assert created.status_code == 200, created.text
        session_id = created.json()["data"]["id"]
        with test_client.websocket_connect(
            f"/api/v1/terminal/pty/sessions/{session_id}/ws", headers=_auth(token)
        ) as websocket:
            websocket.send_json({"type": "stop", "force": True})


@pytest.mark.skipif(os.name == "nt", reason="native PTY is not enabled on Windows")
def test_websocket_accepts_allowed_cloud_token_cookie(
    ws_cloud_settings: Settings, db_schema: None
) -> None:
    app = create_app(ws_cloud_settings)
    token = make_token(sub="allowed-user")
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        created = test_client.post("/api/v1/terminal/pty/sessions", headers=_auth(token))
        assert created.status_code == 200, created.text
        session_id = created.json()["data"]["id"]
        with test_client.websocket_connect(
            f"/api/v1/terminal/pty/sessions/{session_id}/ws",
            headers={"Cookie": f"flux_auth_token={token}"},
        ) as websocket:
            websocket.send_json({"type": "stop", "force": True})


@pytest.mark.skipif(os.name == "nt", reason="native PTY is not enabled on Windows")
def test_websocket_rejects_cloud_token_outside_instance(
    ws_cloud_settings: Settings, db_schema: None
) -> None:
    app = create_app(ws_cloud_settings)
    allowed = make_token(sub="allowed-user")
    attacker = make_token(sub="attacker")
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        created = test_client.post("/api/v1/terminal/pty/sessions", headers=_auth(allowed))
        assert created.status_code == 200, created.text
        session_id = created.json()["data"]["id"]
        path = f"/api/v1/terminal/pty/sessions/{session_id}/ws"
        with (
            pytest.raises(WebSocketDisconnect) as exc,
            test_client.websocket_connect(path, headers=_auth(attacker)),
        ):
            pass
        assert exc.value.code == 1008
        # 签名对但没有 exp 的令牌同样不能进。
        no_exp = make_token(sub="allowed-user", include_exp=False)
        with (
            pytest.raises(WebSocketDisconnect) as exc2,
            test_client.websocket_connect(path, headers=_auth(no_exp)),
        ):
            pass
        assert exc2.value.code == 1008


# ---------------------------------------------------------------------------
# 无共享密钥的打包桌面端：只信任账号云兑换响应中的身份
# ---------------------------------------------------------------------------


def test_desktop_without_secret_loopback_exchange_binds_owner(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _cloud_settings(settings, cloud_secret_key=None, cloud_login_required=True)
    session = _session_for("allowed-user", "Desktop")
    _mock_exchange(monkeypatch, session)
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        assert response.status_code == 200, response.text
        assert response.cookies["flux_auth_token"] == session.access_token
        assert response.cookies["flux_refresh_token"] == session.refresh_token
        assert load_session(configured.cloud_session_path).user_id == "allowed-user"
        assert load_owner(configured.cloud_owner_path).user_id == "allowed-user"


def test_desktop_without_secret_loopback_refresh_succeeds(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _cloud_settings(settings, cloud_secret_key=None, cloud_login_required=True)
    session = _session_for("allowed-user", "Desktop")
    _mock_refresh(monkeypatch, session)
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.post(
            "/api/v1/cloud/refresh", json={"refresh_token": "unit-test-refresh-token-value"}
        )
        assert response.status_code == 200, response.text
        assert response.cookies["flux_auth_token"] == session.access_token
        assert load_session(configured.cloud_session_path).user_id == "allowed-user"


def test_desktop_without_secret_public_allowed_user_does_not_bind_server(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _cloud_settings(settings, cloud_secret_key=None, cloud_login_required=True)
    _mock_exchange(monkeypatch, _session_for("allowed-user", "Allowed"))
    with TestClient(create_app(configured), **PUBLIC_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        assert response.status_code == 200, response.text
        assert "flux_auth_token" in response.cookies
        assert "flux_refresh_token" in response.cookies
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()


def test_desktop_without_secret_public_disallowed_user_is_rejected(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _cloud_settings(settings, cloud_secret_key=None, cloud_login_required=True)
    _mock_exchange(monkeypatch, _session_for("attacker", "Mallory"))
    with TestClient(create_app(configured), **PUBLIC_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        assert response.status_code == 403, response.text
        cookies = response.headers.get("set-cookie", "")
        assert "flux_auth_token=" not in cookies
        assert "flux_refresh_token=" not in cookies
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()


@pytest.mark.parametrize("client", [LOOPBACK_CLIENT, PUBLIC_CLIENT], ids=["loopback", "public"])
def test_desktop_without_secret_session_refresh_authenticates(
    settings: Settings,
    db_schema: None,
    monkeypatch: pytest.MonkeyPatch,
    client: dict[str, tuple[str, int]],
) -> None:
    configured = _cloud_settings(settings, cloud_secret_key=None, cloud_login_required=True)
    session = _session_for("allowed-user", "Desktop")
    _mock_refresh(monkeypatch, session)
    with TestClient(create_app(configured), **client) as test_client:
        test_client.cookies.set(
            "flux_refresh_token", "unit-test-old-refresh-token", path="/api/v1/cloud"
        )
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200, response.text
        assert response.json()["data"]["authenticated"] is True
        assert response.cookies["flux_auth_token"] == session.access_token
        assert response.cookies["flux_refresh_token"] == session.refresh_token


def test_without_secret_and_login_not_required_exchange_is_rejected(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _cloud_settings(settings, cloud_secret_key=None, cloud_login_required=False)
    binding_bytes = _existing_binding_bytes(configured)
    _mock_exchange(monkeypatch, _session_for("allowed-user"))
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        _assert_rejected_preserves_binding(response, configured, binding_bytes)


def test_desktop_without_secret_empty_user_id_is_rejected(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _cloud_settings(settings, cloud_secret_key=None, cloud_login_required=True)
    _mock_exchange(monkeypatch, _session_for("   "))
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        assert response.status_code == 401, response.text
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()


# ---------------------------------------------------------------------------
# 可信本机请求在桌面端重启后恢复已绑定主人的会话
# ---------------------------------------------------------------------------


def _saved_restart_session(settings: Settings, session: CloudSession) -> tuple[bytes, bytes]:
    save_session(settings.cloud_session_path, session)
    save_owner(
        settings.cloud_owner_path,
        CloudOwner(user_id=session.user_id, username=session.username),
    )
    return (
        settings.cloud_session_path.read_bytes(),
        settings.cloud_owner_path.read_bytes(),
    )


def _assert_no_auth_cookies(response: Response) -> None:
    cookies = response.headers.get("set-cookie", "")
    assert "flux_auth_token=" not in cookies
    assert "flux_refresh_token=" not in cookies


def _assert_restart_rejected(
    response: Response, settings: Settings, binding_bytes: tuple[bytes, bytes]
) -> None:
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["authenticated"] is False
    assert payload["user"] is None
    _assert_no_auth_cookies(response)
    assert settings.cloud_session_path.read_bytes() == binding_bytes[0]
    assert settings.cloud_owner_path.read_bytes() == binding_bytes[1]


def _logout_path(settings: Settings) -> Path:
    return settings.cloud_session_path.with_name("cloud-logged-out.json")


def test_loopback_logout_prevents_session_restore(settings: Settings, db_schema: None) -> None:
    configured = _cloud_settings(settings)
    binding_bytes = _saved_restart_session(configured, _session_for("allowed-user", "Desktop"))
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        restored = test_client.get("/api/v1/cloud/session")
        assert restored.json()["data"]["authenticated"] is True
        assert test_client.post("/api/v1/cloud/logout").status_code == 200
    assert _logout_path(configured).exists()

    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        _assert_restart_rejected(
            test_client.get("/api/v1/cloud/session"), configured, binding_bytes
        )


def test_loopback_logout_prevents_session_restore_after_restart(
    settings: Settings, db_schema: None
) -> None:
    configured = _cloud_settings(settings)
    binding_bytes = _saved_restart_session(configured, _session_for("allowed-user", "Desktop"))
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        assert test_client.post("/api/v1/cloud/logout").status_code == 200

    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        _assert_restart_rejected(
            test_client.get("/api/v1/cloud/session"), configured, binding_bytes
        )


def test_loopback_exchange_clears_logout_marker_and_allows_restore(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _cloud_settings(settings)
    saved = _session_for("allowed-user", "Desktop")
    _saved_restart_session(configured, saved)
    _mock_exchange(monkeypatch, saved)
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        assert test_client.post("/api/v1/cloud/logout").status_code == 200
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        assert response.status_code == 200, response.text
    assert not _logout_path(configured).exists()

    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.get("/api/v1/cloud/session")
        assert response.json()["data"]["authenticated"] is True
        assert response.cookies["flux_auth_token"] == saved.access_token
        assert response.cookies["flux_refresh_token"] == saved.refresh_token


def test_loopback_refresh_does_not_clear_logout_marker(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _cloud_settings(settings)
    _saved_restart_session(configured, _session_for("allowed-user", "Desktop"))
    _mock_refresh(monkeypatch, _session_for("allowed-user", "Desktop"))
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        assert test_client.post("/api/v1/cloud/logout").status_code == 200
        assert _logout_path(configured).exists()
        response = test_client.post(
            "/api/v1/cloud/refresh", json={"refresh_token": "unit-test-refresh-token-value"}
        )
        assert response.status_code == 200, response.text
    assert _logout_path(configured).exists()

    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200, response.text
        assert response.json()["data"]["authenticated"] is False
        assert response.json()["data"]["user"] is None
        _assert_no_auth_cookies(response)
        assert _logout_path(configured).exists()


def test_loopback_session_refresh_does_not_clear_logout_marker(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _cloud_settings(settings)
    _saved_restart_session(configured, _session_for("allowed-user", "Desktop"))
    refreshed = _session_for("allowed-user", "Desktop")
    _mock_refresh(monkeypatch, refreshed)
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        assert test_client.post("/api/v1/cloud/logout").status_code == 200
        assert _logout_path(configured).exists()
        response = test_client.get(
            "/api/v1/cloud/session",
            cookies={"flux_refresh_token": refreshed.refresh_token},
        )
        assert response.status_code == 200, response.text
        assert response.json()["data"]["authenticated"] is True
        assert _logout_path(configured).exists()

    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200, response.text
        assert response.json()["data"]["authenticated"] is False
        _assert_no_auth_cookies(response)
        assert _logout_path(configured).exists()


def test_loopback_unbind_clears_logout_marker(settings: Settings, db_schema: None) -> None:
    configured = _cloud_settings(settings)
    _saved_restart_session(configured, _session_for("allowed-user", "Desktop"))
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        assert test_client.post("/api/v1/cloud/logout").status_code == 200
        assert _logout_path(configured).exists()
        response = test_client.post("/api/v1/cloud/unbind")
        assert response.status_code == 200, response.text
    assert not _logout_path(configured).exists()


def test_public_exchange_does_not_clear_logout_marker(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _cloud_settings(settings)
    _saved_restart_session(configured, _session_for("allowed-user", "Desktop"))
    _mock_exchange(monkeypatch, _session_for("allowed-user", "Public"))
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        assert test_client.post("/api/v1/cloud/logout").status_code == 200
    assert _logout_path(configured).exists()

    with TestClient(create_app(configured), **PUBLIC_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/exchange", json={"code": "code-12345678"})
        assert response.status_code == 200, response.text
    assert _logout_path(configured).exists()


def test_loopback_logout_marker_write_failure_returns_error(
    settings: Settings, db_schema: None
) -> None:
    configured = _cloud_settings(settings)
    _saved_restart_session(configured, _session_for("allowed-user", "Desktop"))
    _logout_path(configured).mkdir(parents=True)
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.post("/api/v1/cloud/logout")
        assert response.status_code == 500, response.text
        assert response.json()["code"] == "logout_marker_write_failed"
    assert list(configured.cloud_session_path.parent.glob("*.tmp")) == []


def test_public_logout_does_not_prevent_loopback_session_restore(
    settings: Settings, db_schema: None
) -> None:
    configured = _cloud_settings(settings)
    saved = _session_for("allowed-user", "Desktop")
    _saved_restart_session(configured, saved)
    with TestClient(create_app(configured), **PUBLIC_CLIENT) as test_client:
        assert test_client.post("/api/v1/cloud/logout").status_code == 200
    assert not _logout_path(configured).exists()

    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.get("/api/v1/cloud/session")
        assert response.json()["data"]["authenticated"] is True
        assert response.cookies["flux_auth_token"] == saved.access_token


def test_loopback_session_restores_saved_session_after_restart(
    settings: Settings, db_schema: None
) -> None:
    configured = _cloud_settings(settings)
    saved = _session_for("allowed-user", "Desktop")
    binding_bytes = _saved_restart_session(configured, saved)
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200, response.text
        assert response.json()["data"]["authenticated"] is True
        assert response.json()["data"]["user"] == {
            "id": "allowed-user",
            "username": "Desktop",
        }
        assert response.cookies["flux_auth_token"] == saved.access_token
        assert response.cookies["flux_refresh_token"] == saved.refresh_token
    assert configured.cloud_session_path.read_bytes() == binding_bytes[0]
    assert configured.cloud_owner_path.read_bytes() == binding_bytes[1]


def test_desktop_without_secret_restores_saved_session_after_restart(
    settings: Settings, db_schema: None
) -> None:
    configured = _cloud_settings(settings, cloud_secret_key=None, cloud_login_required=True)
    saved = _session_for("allowed-user", "Desktop")
    binding_bytes = _saved_restart_session(configured, saved)
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.get("/api/v1/cloud/session")
        assert response.json()["data"]["authenticated"] is True
        assert response.cookies["flux_auth_token"] == saved.access_token
        assert response.cookies["flux_refresh_token"] == saved.refresh_token
    assert configured.cloud_session_path.read_bytes() == binding_bytes[0]
    assert configured.cloud_owner_path.read_bytes() == binding_bytes[1]


@pytest.mark.parametrize(
    ("client", "headers"),
    [(PUBLIC_CLIENT, {}), (LOOPBACK_CLIENT, {"X-Forwarded-For": "203.0.113.9"})],
    ids=["public", "forwarded-loopback"],
)
def test_untrusted_session_restart_cannot_restore_saved_owner(
    settings: Settings,
    db_schema: None,
    client: dict[str, tuple[str, int]],
    headers: dict[str, str],
) -> None:
    configured = _cloud_settings(settings)
    binding_bytes = _saved_restart_session(configured, _session_for("allowed-user", "Desktop"))
    with TestClient(create_app(configured), **client) as test_client:
        response = test_client.get("/api/v1/cloud/session", headers=headers)
        _assert_restart_rejected(response, configured, binding_bytes)
        assert "allowed-user" not in response.text
        assert "Desktop" not in response.text


@pytest.mark.parametrize("owner_user_id", [None, "legacy-user"], ids=["no-owner", "wrong-owner"])
def test_loopback_session_restart_rejects_unbound_saved_session(
    settings: Settings, db_schema: None, owner_user_id: str | None
) -> None:
    configured = _cloud_settings(settings)
    saved = _session_for("allowed-user", "Desktop")
    save_session(configured.cloud_session_path, saved)
    if owner_user_id is not None:
        save_owner(
            configured.cloud_owner_path,
            CloudOwner(user_id=owner_user_id, username="Legacy"),
        )
    session_bytes = configured.cloud_session_path.read_bytes()
    owner_bytes = (
        configured.cloud_owner_path.read_bytes() if configured.cloud_owner_path.exists() else None
    )
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.get("/api/v1/cloud/session")
        assert response.status_code == 200, response.text
        assert response.json()["data"]["authenticated"] is False
        assert response.json()["data"]["user"] is None
        _assert_no_auth_cookies(response)
    assert configured.cloud_session_path.read_bytes() == session_bytes
    current_owner_bytes = (
        configured.cloud_owner_path.read_bytes() if configured.cloud_owner_path.exists() else None
    )
    assert current_owner_bytes == owner_bytes


def test_loopback_session_restart_refreshes_expired_saved_session(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _cloud_settings(settings)
    saved = replace(_session_for("allowed-user", "Desktop"), expires_at=time.time() - 60)
    _saved_restart_session(configured, saved)
    refreshed = replace(
        _session_for("allowed-user", "Desktop"),
        access_token=make_token(sub="allowed-user", exp=time.time() + 7200),
        refresh_token="unit-test-new-refresh-token-value",
    )
    _mock_refresh(monkeypatch, refreshed)
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.get("/api/v1/cloud/session")
        assert response.json()["data"]["authenticated"] is True
        assert response.cookies["flux_auth_token"] == refreshed.access_token
        assert response.cookies["flux_refresh_token"] == refreshed.refresh_token
    stored = load_session(configured.cloud_session_path)
    assert stored is not None
    assert stored.access_token == refreshed.access_token
    assert stored.refresh_token == refreshed.refresh_token
    owner = load_owner(configured.cloud_owner_path)
    assert owner is not None and owner.user_id == "allowed-user"


@pytest.mark.parametrize("invalid_token", [False, True], ids=["different-user", "invalid-token"])
def test_loopback_session_restart_rejects_invalid_refresh(
    settings: Settings,
    db_schema: None,
    monkeypatch: pytest.MonkeyPatch,
    invalid_token: bool,
) -> None:
    configured = _cloud_settings(settings)
    saved = replace(_session_for("allowed-user", "Desktop"), expires_at=time.time() - 60)
    binding_bytes = _saved_restart_session(configured, saved)
    refreshed = _session_for("allowed-user" if invalid_token else "legacy-user", "Desktop")
    if invalid_token:
        refreshed = replace(refreshed, access_token=make_token(secret="wrong-secret"))
    _mock_refresh(monkeypatch, refreshed)
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.get("/api/v1/cloud/session")
        _assert_restart_rejected(response, configured, binding_bytes)


def test_loopback_session_restart_rejects_invalid_unexpired_access(
    settings: Settings, db_schema: None
) -> None:
    configured = _cloud_settings(settings)
    saved = replace(_session_for("allowed-user", "Desktop"), access_token=make_token(secret="bad"))
    binding_bytes = _saved_restart_session(configured, saved)
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        response = test_client.get("/api/v1/cloud/session")
        _assert_restart_rejected(response, configured, binding_bytes)


# --- PR #43 缺陷修复回归 + 原生密码登录加固 -----------------------------------


def test_desktop_without_secret_session_accepts_saved_bearer_and_avoids_refresh_storm(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """无密钥桌面端 GET /cloud/session：合法 Bearer / Cookie 直接认证，不反复打上游 /refresh。"""
    configured = _cloud_settings(
        settings,
        cloud_secret_key=None,
        cloud_allowed_users="",
        cloud_login_required=True,
    )
    saved = CloudSession(
        access_token="opaque-desktop-access-token",
        refresh_token="opaque-desktop-refresh-token",
        expires_at=time.time() + 1800,
        user_id="desktop-owner",
        username="DesktopOwner",
    )
    _saved_restart_session(configured, saved)

    async def forbidden_refresh(self: CloudClient, refresh_token: str) -> CloudSession:  # noqa: ARG001
        pytest.fail("有效未过期的无密钥桌面会话不应触发 /refresh")

    monkeypatch.setattr(CloudClient, "refresh", forbidden_refresh)

    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        # 1) 仅带 Bearer 头（无 refresh cookie）
        bearer_resp = test_client.get(
            "/api/v1/cloud/session",
            headers={"Authorization": f"Bearer {saved.access_token}"},
        )
        assert bearer_resp.status_code == 200, bearer_resp.text
        assert bearer_resp.json()["data"]["authenticated"] is True
        assert bearer_resp.json()["data"]["user"] == {
            "id": "desktop-owner",
            "username": "DesktopOwner",
        }

        # 2) 同时带 access + refresh cookie：不应因 cloud_access_claims 为 None 而反复打 /refresh
        test_client.cookies.set("flux_auth_token", saved.access_token, path="/")
        test_client.cookies.set("flux_refresh_token", saved.refresh_token, path="/api/v1/cloud")
        cookie_resp = test_client.get("/api/v1/cloud/session")
        assert cookie_resp.status_code == 200, cookie_resp.text
        assert cookie_resp.json()["data"]["authenticated"] is True
        assert cookie_resp.json()["data"]["user"]["id"] == "desktop-owner"

        # 3) 伪造 Bearer 令牌（无 refresh cookie）必须被拒绝（不能退回无凭据恢复）
        test_client.cookies.clear()
        wrong_resp = test_client.get(
            "/api/v1/cloud/session",
            headers={"Authorization": "Bearer forged-token"},
        )
        assert wrong_resp.status_code == 200
        assert wrong_resp.json()["data"]["authenticated"] is False
        assert wrong_resp.json()["data"]["user"] is None


def test_desktop_without_secret_session_rejects_unowned_or_public_bearer(
    settings: Settings, db_schema: None
) -> None:
    """无密钥模式下：未绑定主人的遗留会话或公网携带相同令牌都必须被拒绝。"""
    configured = _cloud_settings(
        settings,
        cloud_secret_key=None,
        cloud_allowed_users="",
        cloud_login_required=True,
    )
    saved = CloudSession(
        access_token="opaque-desktop-access-token",
        refresh_token="opaque-desktop-refresh-token",
        expires_at=time.time() + 1800,
        user_id="legacy-user",
        username="Legacy",
    )
    save_session(configured.cloud_session_path, saved)

    app = create_app(configured)
    with TestClient(app, **LOOPBACK_CLIENT) as loopback_client:
        resp = loopback_client.get(
            "/api/v1/cloud/session",
            headers={"Authorization": f"Bearer {saved.access_token}"},
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["authenticated"] is False

    # 即使已绑定主人，公网客户端也不能借无密钥模式读取本机单例
    save_owner(configured.cloud_owner_path, CloudOwner(user_id="legacy-user", username="Legacy"))
    with TestClient(app, **PUBLIC_CLIENT) as public_client:
        resp = public_client.get(
            "/api/v1/cloud/session",
            headers={"Authorization": f"Bearer {saved.access_token}"},
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["authenticated"] is False


def test_desktop_without_secret_expired_session_refreshes_once_without_mutating_owner(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """无密钥桌面会话过期时只续期一次、更新 cloud.json，但绝不改写 cloud_owner_path。"""
    configured = _cloud_settings(
        settings,
        cloud_secret_key=None,
        cloud_allowed_users="",
        cloud_login_required=True,
    )
    expired = CloudSession(
        access_token="expired-desktop-access",
        refresh_token="old-desktop-refresh",
        expires_at=time.time() - 60,
        user_id="desktop-owner",
        username="DesktopOwner",
    )
    refreshed = CloudSession(
        access_token="fresh-desktop-access",
        refresh_token="fresh-desktop-refresh",
        expires_at=time.time() + 1800,
        user_id="desktop-owner",
        username="DesktopOwner",
    )
    _saved_restart_session(configured, expired)
    owner_bytes_before = configured.cloud_owner_path.read_bytes()

    refresh_calls = 0

    async def fake_refresh(self: CloudClient, refresh_token: str) -> CloudSession:  # noqa: ARG001
        nonlocal refresh_calls
        refresh_calls += 1
        return refreshed

    monkeypatch.setattr(CloudClient, "refresh", fake_refresh)

    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        test_client.cookies.set("flux_auth_token", expired.access_token, path="/")
        test_client.cookies.set("flux_refresh_token", expired.refresh_token, path="/api/v1/cloud")

        first = test_client.get("/api/v1/cloud/session")
        assert first.status_code == 200, first.text
        assert first.json()["data"]["authenticated"] is True
        assert refresh_calls == 1
        assert configured.cloud_owner_path.read_bytes() == owner_bytes_before
        stored = load_session(configured.cloud_session_path)
        assert stored is not None and stored.access_token == refreshed.access_token

        # 下一次带新 cookie 查询不再触发 /refresh
        second = test_client.get("/api/v1/cloud/session")
        assert second.status_code == 200, second.text
        assert second.json()["data"]["authenticated"] is True
        assert refresh_calls == 1
        assert configured.cloud_owner_path.read_bytes() == owner_bytes_before


def test_get_session_never_overwrites_existing_owner_binding(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GET /cloud/session（无论 refresh cookie 或过期恢复）绝不覆写已绑定的 cloud_owner_path。"""
    configured = _cloud_settings(settings, cloud_allowed_users="")
    owner_session = replace(_session_for("owner-user", "Owner"), expires_at=time.time() - 60)
    _saved_restart_session(configured, owner_session)
    owner_bytes_before = configured.cloud_owner_path.read_bytes()

    # 1) 回环带另一个账号的 refresh cookie → 不覆写主人，不认证，不种 cookie
    _mock_refresh(monkeypatch, _session_for("other-user", "Other"))
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        test_client.cookies.set("flux_refresh_token", "other-refresh-token", path="/api/v1/cloud")
        resp = test_client.get("/api/v1/cloud/session")
        assert resp.status_code == 200
        assert resp.json()["data"]["authenticated"] is False
        assert configured.cloud_owner_path.read_bytes() == owner_bytes_before

    # 2) 过期恢复刷新同一个主人的会话 → 更新 cloud.json，但 cloud_owner_path 字节完全不变
    _mock_refresh(monkeypatch, _session_for("owner-user", "OwnerRenamed"))
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        resp = test_client.get("/api/v1/cloud/session")
        assert resp.status_code == 200
        assert resp.json()["data"]["authenticated"] is True
        assert configured.cloud_owner_path.read_bytes() == owner_bytes_before


def test_logout_replace_denied_preserves_previous_marker(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from flux.api.v1.cloud import _has_logged_out, _mark_logged_out
    from flux.errors import AIOSError

    configured = _cloud_settings(settings)
    _mark_logged_out(configured)
    marker = _logout_path(configured)
    previous = marker.read_bytes()

    def deny_replace(src: Path, dst: Path) -> None:
        assert src.parent == marker.parent and src != marker and src.is_file()
        assert dst == marker
        raise PermissionError("access denied")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", deny_replace)
        with pytest.raises(AIOSError) as failed:
            _mark_logged_out(configured)
    assert failed.value.code == "logout_marker_write_failed"
    assert _has_logged_out(configured)
    assert marker.read_bytes() == previous
    assert not list(marker.parent.glob(f".{marker.name}.*.tmp"))
    _mark_logged_out(configured)  # A failed replacement must release the lock.


def test_mark_logged_out_concurrent_atomic_unique_temp_files(settings: Settings) -> None:
    """并发调用 _mark_logged_out 使用唯一临时文件，不会因固定 .tmp 名冲突而报 500。"""
    from concurrent.futures import ThreadPoolExecutor

    from flux.api.v1.cloud import _mark_logged_out

    configured = _cloud_settings(settings)
    # 故意在旧固定名 .tmp 位置放一个目录，验证已彻底脱离固定 .tmp 路径
    _logout_path(configured).with_name("cloud-logged-out.json.tmp").mkdir(parents=True)

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_mark_logged_out, configured) for _ in range(24)]
        for fut in futures:
            fut.result()

    assert _logout_path(configured).is_file()
    data = json.loads(_logout_path(configured).read_text(encoding="utf-8"))
    assert isinstance(data["logged_out_at"], float)
    leftovers = [
        p
        for p in configured.cloud_session_path.parent.glob("*.tmp")
        if p.name != "cloud-logged-out.json.tmp"
    ]
    assert leftovers == []


def test_cloud_login_enforces_owner_and_allowlist_and_clears_logout_marker(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /cloud/login 与 /cloud/exchange 遵循同一安全边界。"""
    configured = _cloud_settings(settings, cloud_allowed_users="allowed-user")
    app = create_app(configured)

    # 1) 公网未允许账号 → 403，不写会话不绑主人不种 cookie
    async def login_stranger(self: CloudClient, identifier: str, password: str) -> CloudSession:  # noqa: ARG001
        return _session_for("stranger-user", "Stranger")

    monkeypatch.setattr(CloudClient, "login", login_stranger)
    with TestClient(app, **PUBLIC_CLIENT) as public_client:
        resp = public_client.post(
            "/api/v1/cloud/login", json={"identifier": "stranger", "password": "pw"}
        )
        assert resp.status_code == 403, resp.text
        assert "flux_auth_token=" not in resp.headers.get("set-cookie", "")
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()

    # 2) 公网允许名单账号 → 200，只种客户端 cookie，不写服务器单例或主人
    async def login_allowed(self: CloudClient, identifier: str, password: str) -> CloudSession:  # noqa: ARG001
        return _session_for("allowed-user", "Allowed")

    monkeypatch.setattr(CloudClient, "login", login_allowed)
    with TestClient(app, **PUBLIC_CLIENT) as public_client:
        resp = public_client.post(
            "/api/v1/cloud/login", json={"identifier": "allowed", "password": "pw"}
        )
        assert resp.status_code == 200, resp.text
        assert "flux_auth_token=" in resp.headers.get("set-cookie", "")
        assert not configured.cloud_session_path.exists()
        assert not configured.cloud_owner_path.exists()

    # 3) 本机回环主人登录 → 绑定主人并清除退出标记
    with TestClient(app, **LOOPBACK_CLIENT) as loopback_client:
        assert loopback_client.post("/api/v1/cloud/logout").status_code == 200
        assert _logout_path(configured).exists()
        resp = loopback_client.post(
            "/api/v1/cloud/login", json={"identifier": "owner", "password": "pw"}
        )
        assert resp.status_code == 200, resp.text
        assert not _logout_path(configured).exists()
        owner = load_owner(configured.cloud_owner_path)
        assert owner is not None and owner.user_id == "allowed-user"


def test_cloud_post_endpoints_reject_cross_origin_non_bearer_auth(
    settings: Settings, db_schema: None
) -> None:
    """云端写端点拒绝带非 Bearer Authorization 头的跨站请求（strict Bearer CSRF 检查）。"""
    configured = _cloud_settings(settings)
    with TestClient(create_app(configured), **LOOPBACK_CLIENT) as test_client:
        for bad_auth in ("Basic dXNlcjpwYXNz", "Token xyz", "Bearer ", "Bearer"):
            resp = test_client.post(
                "/api/v1/cloud/logout",
                headers={"Origin": "https://evil.example", "Authorization": bad_auth},
            )
            assert resp.status_code == 401, bad_auth
            assert not _logout_path(configured).exists()

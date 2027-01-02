"""REST 面单用户令牌鉴权（`flux.api.auth`）。

三条规则各有一组用例：未配置 = 全放行；配置后 = 带对令牌放行 / 不带或带错 401；
回环 + 无转发头 = 免认证（桌面端与本地浏览器），但**带转发头就不免**
（这条正是 nginx 反代必须转发 XFF 的守护用例）。
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from flux.config import Settings
from flux.main import create_app

TOKEN = "test-token-3f9c1d7a"

#: TestClient 默认的 client.host 是 "testclient"（非回环），因此默认就落在"需要认证"的分支。
PUBLIC_CLIENT = {"client": ("203.0.113.9", 41234)}
LOOPBACK_CLIENT = {"client": ("127.0.0.1", 41234)}


@pytest.fixture()
def secured_app_settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"auth_token": TOKEN})


@pytest.fixture()
def secured_apply_settings(apply_settings: Settings) -> Settings:
    """带工作区根的加令牌配置。

    Human PTY 会话创建要求已配置 workspace_root（未配置即 422，见
    doc/HUMAN_TERMINAL_PTY.md），所以 PTY 的 WebSocket 鉴权用例必须在
    `apply_settings` 基础上加令牌，不能用裸 `settings`。
    """
    return apply_settings.model_copy(update={"auth_token": TOKEN})


@pytest.fixture()
def secured_client(secured_app_settings: Settings, db_schema: None) -> Iterator[TestClient]:
    app = create_app(secured_app_settings)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        yield test_client


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_without_token_configuration_everything_is_open(client: TestClient) -> None:
    """env=test 且监听回环时的零配置：本地开发 / 桌面端仍免令牌（回归保护）。

    这条**只**适用于 "env 不是 server 且监听回环"；server / 非回环部署在启动期
    就会被 `validate_auth_configuration` 拒绝（见下方用例），不能把它当成
    "生产也可以不配令牌" 的借口。
    """
    assert client.get("/api/v1/health").status_code == 200


def test_server_env_without_token_refuses_to_start(settings: Settings) -> None:
    """env=server 且 FLUX_AUTH_TOKEN 为空：create_app() 必须直接拒绝启动（P1-1）。"""
    server_settings = settings.model_copy(update={"env": "server", "auth_token": None})
    with pytest.raises(RuntimeError, match="FLUX_AUTH_TOKEN"):
        create_app(server_settings)


def test_non_loopback_listen_without_token_refuses_to_start(settings: Settings) -> None:
    """监听 0.0.0.0 也按公网处理：空令牌同样不能启动（P1-1）。"""
    public_settings = settings.model_copy(
        update={"env": "local", "host": "0.0.0.0", "auth_token": None}
    )
    with pytest.raises(RuntimeError, match="FLUX_AUTH_TOKEN"):
        create_app(public_settings)


def test_test_env_without_token_still_starts(settings: Settings, db_schema: None) -> None:
    """env=test + 回环监听仍允许空令牌，保证本地开发与现有测试可用。"""
    app = create_app(settings.model_copy(update={"env": "test", "auth_token": None}))
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        assert test_client.get("/api/v1/health").status_code == 200


def test_request_time_does_not_fail_open_without_token(
    settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """即使绕过启动闸门，请求期也不能因为"没配令牌"就放行（P1-1 兜底）。"""
    import flux.main as main

    monkeypatch.setattr(main, "validate_auth_configuration", lambda _settings: None)
    app = main.create_app(settings.model_copy(update={"env": "server", "auth_token": None}))
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        response = test_client.get("/api/v1/health")
        assert response.status_code == 401
        assert response.json()["code"] == "unauthenticated"


def test_health_requires_token_when_configured(secured_client: TestClient) -> None:
    response = secured_client.get("/api/v1/health")
    assert response.status_code == 401
    body = response.json()
    assert body["success"] is False
    assert body["code"] == "unauthenticated"


def test_auth_cookie_passes(secured_client: TestClient) -> None:
    response = secured_client.get("/api/v1/health", cookies={"flux_auth_token": TOKEN})
    assert response.status_code == 200


def test_valid_token_passes(secured_client: TestClient) -> None:
    response = secured_client.get("/api/v1/health", headers=_auth(TOKEN))
    assert response.status_code == 200
    assert response.json()["success"] is True


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="no-header"),
        pytest.param(_auth("wrong-token"), id="wrong-token"),
        pytest.param(_auth(TOKEN + "x"), id="token-prefix-plus-junk"),
        pytest.param({"Authorization": TOKEN}, id="missing-bearer-prefix"),
        pytest.param({"Authorization": f"Basic {TOKEN}"}, id="wrong-scheme"),
        pytest.param({"Authorization": "Bearer "}, id="empty-token"),
    ],
)
def test_bad_credentials_are_rejected(secured_client: TestClient, headers: dict[str, str]) -> None:
    """拒绝原因不区分（fail-closed），统一 unauthenticated。"""
    response = secured_client.get("/api/v1/health", headers=headers)
    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


def test_write_endpoints_are_protected_too(secured_client: TestClient) -> None:
    """不只是探活接口：真正能执行命令 / 落盘的接口同样被拦住。"""
    for path, payload in (
        ("/api/v1/terminal/sessions", {"agent_id": "x", "cwd": "/tmp"}),
        ("/api/v1/workspace/apply", {"change_ids": ["x"]}),
        ("/api/v1/git/commit", {"message": "x"}),
    ):
        response = secured_client.post(path, json=payload)
        assert response.status_code == 401, path
        assert response.json()["code"] == "unauthenticated"


def test_loopback_without_forward_headers_is_trusted(
    secured_app_settings: Settings, db_schema: None
) -> None:
    """同机直连（本机浏览器 / 桌面端反代）：不带令牌也放行。"""
    app = create_app(secured_app_settings)
    with TestClient(app, **LOOPBACK_CLIENT) as test_client:
        assert test_client.get("/api/v1/health").status_code == 200


@pytest.mark.parametrize(
    "header",
    [
        "X-Forwarded-For",
        "X-Real-IP",
        "Forwarded",
    ],
)
def test_loopback_with_forward_headers_must_authenticate(
    secured_app_settings: Settings, db_schema: None, header: str
) -> None:
    """关键约束：经反代进来的请求必须带令牌。

    nginx 若忘记 `proxy_set_header X-Forwarded-For`，公网请求会伪装成"回环直连"
    从而绕过鉴权——本用例把这个配置约束钉死在代码层面。
    """
    app = create_app(secured_app_settings)
    with TestClient(app, **LOOPBACK_CLIENT) as test_client:
        assert test_client.get("/api/v1/health", headers={header: "203.0.113.9"}).status_code == 401
        assert (
            test_client.get(
                "/api/v1/health", headers={header: "203.0.113.9", **_auth(TOKEN)}
            ).status_code
            == 200
        )


def test_docs_stay_public(secured_client: TestClient) -> None:
    """/docs 与 /openapi.json 在 /api/v1 之外：不泄密但也不该被令牌挡住（要留 Authorize 按钮）。"""
    assert secured_client.get("/openapi.json").status_code == 200
    assert secured_client.get("/docs").status_code == 200


def test_docs_are_closed_in_server_mode(settings: Settings, db_schema: None) -> None:
    """env=server 关闭 /docs 与 /openapi.json：公网 /mobile/ 只该暴露 /api/v1（P1-3）。"""
    server_settings = settings.model_copy(
        update={"env": "server", "auth_token": TOKEN, "host": "127.0.0.1"}
    )
    app = create_app(server_settings)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        assert test_client.get("/docs").status_code == 404
        assert test_client.get("/openapi.json").status_code == 404
        # /api/v1 本身仍然可用（带令牌）。
        assert test_client.get("/api/v1/health", headers=_auth(TOKEN)).status_code == 200


def test_csrf_rejects_cross_origin_cookie_post_and_non_bearer_auth(
    secured_client: TestClient,
) -> None:
    """跨站 cookie POST 与非 Bearer Authorization 头都必须被 same_origin_request 拦截。"""
    secured_client.cookies.set("flux_auth_token", TOKEN)

    # 1) 纯 cookie 跨站 Origin → 拒绝
    cross_origin = secured_client.post(
        "/api/v1/agents",
        json={"name": "csrf-agent", "role": "developer"},
        headers={"Origin": "https://evil.example"},
    )
    assert cross_origin.status_code == 401
    assert cross_origin.json()["code"] == "unauthenticated"

    # 2) 非 Bearer Authorization（Basic / Token / 空 Bearer）不能绕过 CSRF 检查
    for bad_auth in ("Basic dXNlcjpwYXNz", "Token abc123", "Bearer ", "Bearer", "Custom xyz"):
        response = secured_client.post(
            "/api/v1/agents",
            json={"name": "csrf-agent", "role": "developer"},
            headers={"Origin": "https://evil.example", "Authorization": bad_auth},
        )
        assert response.status_code == 401, bad_auth
        assert response.json()["code"] == "unauthenticated", bad_auth

    # 3) 跨站 Referer（无 Origin 时）同样拦截
    cross_referer = secured_client.post(
        "/api/v1/agents",
        json={"name": "csrf-agent", "role": "developer"},
        headers={"Referer": "https://evil.example/form"},
    )
    assert cross_referer.status_code == 401

    # 4) 同源 Origin + cookie → 放行
    same_origin = secured_client.post(
        "/api/v1/agents",
        json={"name": "same-origin-agent", "role": "developer"},
        headers={"Origin": "http://testserver"},
    )
    assert same_origin.status_code == 200, same_origin.text

    # 5) 显式 Bearer（不区分大小写）即使带不同 Origin 也放行
    bearer_ok = secured_client.post(
        "/api/v1/agents",
        json={"name": "bearer-agent", "role": "developer"},
        headers={"Origin": "https://app.example", "Authorization": f"bearer {TOKEN}"},
    )
    assert bearer_ok.status_code == 200, bearer_ok.text


def test_openapi_declares_bearer_scheme(secured_client: TestClient) -> None:
    """OpenAPI 里必须声明 bearerAuth，/docs 才会出现 Authorize 按钮。"""
    schema = secured_client.get("/openapi.json").json()
    schemes = schema["components"]["securitySchemes"]
    assert schemes["HTTPBearer"]["scheme"] == "bearer"
    assert schema["paths"]["/api/v1/health"]["get"]["security"] == [{"HTTPBearer": []}]


@pytest.mark.skipif(os.name == "nt", reason="native PTY is not enabled on Windows")
def test_human_websocket_requires_auth_when_rest_is_secured(
    secured_apply_settings: Settings, db_schema: None
) -> None:
    app = create_app(secured_apply_settings)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        created = test_client.post(
            "/api/v1/terminal/pty/sessions",
            headers=_auth(TOKEN),
        )
        assert created.status_code == 200
        session_id = created.json()["data"]["id"]

        ws_path = f"/api/v1/terminal/pty/sessions/{session_id}/ws"
        with pytest.raises(WebSocketDisconnect) as exc, test_client.websocket_connect(ws_path):
            pass
        assert exc.value.code == 1008


@pytest.mark.skipif(os.name == "nt", reason="native PTY is not enabled on Windows")
def test_human_websocket_accepts_auth_header_when_rest_is_secured(
    secured_apply_settings: Settings, db_schema: None
) -> None:
    app = create_app(secured_apply_settings)
    with TestClient(app, **PUBLIC_CLIENT) as test_client:
        created = test_client.post(
            "/api/v1/terminal/pty/sessions",
            headers=_auth(TOKEN),
        )
        assert created.status_code == 200
        session_id = created.json()["data"]["id"]

        with test_client.websocket_connect(
            f"/api/v1/terminal/pty/sessions/{session_id}/ws",
            headers=_auth(TOKEN),
        ) as websocket:
            websocket.send_json({"type": "stop", "force": True})

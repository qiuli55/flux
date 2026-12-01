"""内置浏览器：开关快照 / 立即关闭 / 需要电脑 / 假宿主真实往返（R8）。"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from flux.core.agent_capabilities import AGENT_CAPABILITY_DEFAULTS
from flux.core.mcp.auth import AgentIdentity
from flux.core.mcp.tools.capability_tools import (
    browser_click,
    browser_open,
    browser_read,
    browser_screenshot,
)
from flux.enums import DshRunStatus, TaskStatus
from flux.errors import ConflictError, PermissionDeniedError

PREFIX = "/api/v1"


def _container(client: TestClient):
    return client.app.state.container


def _create_task(client: TestClient) -> dict:
    response = client.post(f"{PREFIX}/tasks", json={"description": "内置浏览器测试"})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _attach_run(client: TestClient, task_id: str) -> str:
    container = _container(client)
    run_id = uuid.uuid4().hex
    asyncio.run(
        container.run_repo.create(
            run_id=run_id,
            session_id="test-session",
            instruction="x",
            status=DshRunStatus.RUNNING,
            task_id=uuid.UUID(task_id),
        )
    )
    asyncio.run(container.task_repo.set_run_id(uuid.UUID(task_id), run_id))
    asyncio.run(container.task_repo.set_status(uuid.UUID(task_id), TaskStatus.RUNNING))
    return run_id


def _identity(caps: dict[str, bool], run_id: str) -> AgentIdentity:
    return AgentIdentity(
        agent_id=str(uuid.uuid4()),
        token_id=str(uuid.uuid4()),
        scopes=frozenset(),
        run_id=run_id,
        agent_capabilities=caps,
    )


def _caps(**fields: bool) -> dict[str, bool]:
    values = dict(AGENT_CAPABILITY_DEFAULTS)
    values.update(fields)
    return values


def _ctx(client: TestClient, run_id: str, caps: dict[str, bool]):
    return SimpleNamespace(
        container=_container(client),
        identity=_identity(caps, run_id=run_id),
        tool_name="browser.open",
    )


def _fake_host(client: TestClient, calls: list, replies=None):
    container = _container(client)
    container.desktop_hosts.heartbeat("host-1", ["browser", "desktop"])

    async def responder(kind: str, session_key: str, payload: dict) -> dict:
        calls.append((kind, session_key, dict(payload)))
        return (replies or {}).get(kind, {"ok": True})

    container.desktop_hosts.register_fake_host(responder)
    return container


def test_browser_off_rejects_without_side_effects(client: TestClient) -> None:
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    calls: list = []
    _fake_host(client, calls)
    ctx = _ctx(client, run_id, _caps(builtin_browser=False))

    with pytest.raises(PermissionDeniedError) as excinfo:
        asyncio.run(browser_open(ctx, {"url": "https://example.com"}))
    assert "操作内置浏览器" in excinfo.value.message
    assert calls == []


def test_snapshot_off_but_db_on_still_rejects_until_next_session(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"builtin_browser": True})
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    calls: list = []
    _fake_host(client, calls)
    ctx = _ctx(client, run_id, _caps(builtin_browser=False))

    with pytest.raises(PermissionDeniedError) as excinfo:
        asyncio.run(browser_open(ctx, {"url": "https://example.com"}))
    assert "下一次对话生效" in excinfo.value.message
    assert calls == []


def test_snapshot_on_but_db_now_off_tears_down_immediately(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"builtin_browser": True})
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    calls: list = []
    _fake_host(client, calls)

    # 会话启动后用户关掉开关：落库值变为关。
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"builtin_browser": False})
    ctx = _ctx(client, run_id, _caps(builtin_browser=True))

    with pytest.raises(PermissionDeniedError) as excinfo:
        asyncio.run(browser_open(ctx, {"url": "https://example.com"}))
    assert "已立即停止" in excinfo.value.message
    kinds = [kind for kind, _, _ in calls]
    assert "browser.close" in kinds
    assert "browser.open" not in kinds


def test_browser_requires_computer_when_host_offline(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"builtin_browser": True})
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    ctx = _ctx(client, run_id, _caps(builtin_browser=True))

    with pytest.raises(ConflictError) as excinfo:
        asyncio.run(browser_open(ctx, {"url": "https://example.com"}))
    assert "需要电脑" in excinfo.value.message


def test_browser_open_really_reaches_desktop_and_returns_navigation(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"builtin_browser": True})
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    calls: list = []
    _fake_host(
        client,
        calls,
        replies={
            "browser.open": {"url": "https://example.com/", "title": "Example Domain"},
            "browser.read": {
                "url": "https://example.com/",
                "title": "Example Domain",
                "text": "示例正文",
            },
            "browser.click": {"clicked": True, "x": 10, "y": 20},
        },
    )
    ctx = _ctx(client, run_id, _caps(builtin_browser=True))

    opened = asyncio.run(browser_open(ctx, {"url": "https://example.com"}))
    assert opened["opened"] is True
    assert opened["url"] == "https://example.com/"
    assert opened["title"] == "Example Domain"
    assert calls[0][0] == "browser.open"
    assert calls[0][1] == f"run-{run_id}"

    read = asyncio.run(browser_read(ctx, {}))
    assert read["text"] == "示例正文"

    clicked = asyncio.run(browser_click(ctx, {"x": 10, "y": 20}))
    assert clicked["clicked"] is True


def test_browser_screenshot_writes_a_preview_message(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"builtin_browser": True})
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    data_url = (
        "data:image/png;base64,"
        "Cxk7cLb65AkGbisHf92pQYU9RJH2UzI3eVgMsmDQGtnGjK"
        "7a9vKBJsymgXH+MxxvEwYDG+dNKO/y7Lfr95j+huxfksh/"
        "nk4UmwF+FdfQ6pC7BL54FHKvVhF6RwMzlagl"
    )
    calls: list = []
    _fake_host(
        client,
        calls,
        replies={
            "browser.screenshot": {
                "captured": True,
                "url": "https://example.com/",
                "title": "Example Domain",
                "width": 640,
                "height": 480,
                "format": "png",
                "bytes": 24,
                "data_url": data_url,
            }
        },
    )
    ctx = _ctx(client, run_id, _caps(builtin_browser=True))

    result = asyncio.run(browser_screenshot(ctx, {}))
    assert result["captured"] is True
    assert result["message_id"]

    messages = client.get(f"{PREFIX}/tasks/{task['id']}/messages").json()["data"]
    screenshots = [item for item in messages if item["kind"] == "screenshot"]
    assert len(screenshots) == 1
    message = screenshots[0]
    assert message["payload"]["data_url"] == data_url
    assert message["payload"]["width"] == 640
    assert message["payload"]["height"] == 480
    assert message["payload"]["source"] == "agent-browser"
    assert message["payload"]["label"] == "Example Domain"
    assert "Agent 浏览器" in message["content"]


def test_browser_rejects_dangerous_schemes_before_touching_desktop(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"builtin_browser": True})
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    calls: list = []
    _fake_host(client, calls)
    ctx = _ctx(client, run_id, _caps(builtin_browser=True))

    from flux.errors import ValidationError

    for url in ("file:///etc/passwd", "javascript:alert(1)", "data:text/html,hi"):
        with pytest.raises(ValidationError):
            asyncio.run(browser_open(ctx, {"url": url}))
    assert calls == []


def test_turning_the_switch_off_tears_down_without_waiting_for_next_tool_call(
    client: TestClient,
) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"builtin_browser": True})
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    calls: list = []
    _fake_host(client, calls, replies={"browser.open": {"url": "https://example.com"}})
    ctx = _ctx(client, run_id, _caps(builtin_browser=True))
    assert asyncio.run(browser_open(ctx, {"url": "https://example.com"}))["opened"] is True

    # 设置页关掉开关：不等下一次工具调用，后端立即让桌面端关掉这个 Agent 浏览器会话。
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"builtin_browser": False})
    kinds = [kind for kind, _, _ in calls]
    assert "browser.close" in kinds

"""桌面宿主登记、命令通道与 Web 隔离（R8）。"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from flux.core.agent_capabilities import AGENT_CAPABILITY_DEFAULTS
from flux.core.desktop_host import DesktopHostService, clamp_point
from flux.core.mcp.auth import AgentIdentity
from flux.core.mcp.tools.capability_tools import desktop_control
from flux.enums import DshRunStatus, TaskStatus
from flux.errors import PermissionDeniedError, ValidationError

PREFIX = "/api/v1"
DESKTOP_HEADERS = {"X-Flux-Desktop": "1"}


def _container(client: TestClient):
    return client.app.state.container


def _create_task(client: TestClient, **body) -> dict:
    response = client.post(f"{PREFIX}/tasks", json={"description": "桌面控制测试", **body})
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


def _identity(caps: dict[str, bool], run_id: str = "") -> AgentIdentity:
    return AgentIdentity(
        agent_id=str(uuid.uuid4()),
        token_id=str(uuid.uuid4()),
        scopes=frozenset(),
        run_id=run_id or None,
        agent_capabilities=caps,
    )


def _enable(agent: str = "dsh", **fields: bool) -> dict[str, bool]:
    values = dict(AGENT_CAPABILITY_DEFAULTS)
    values.update(fields)
    return values


def _fake_host(client: TestClient, calls: list[tuple[str, str, dict]], replies=None):
    container = _container(client)
    container.desktop_hosts.heartbeat("test-host", ["browser", "desktop"])

    async def responder(kind: str, session_key: str, payload: dict) -> dict:
        calls.append((kind, session_key, dict(payload)))
        return (replies or {}).get(kind, {"ok": True})

    container.desktop_hosts.register_fake_host(responder)
    return container


def test_clamp_point_is_pure_and_never_escapes_the_shared_region() -> None:
    assert clamp_point(-20, -1, 800, 600) == (0, 0)
    assert clamp_point(9999, 9999, 800, 600) == (799, 599)
    assert clamp_point(12.4, 33.6, 800, 600) == (12, 34)
    with pytest.raises(ValidationError):
        clamp_point(0, 0, 0, 600)


def test_web_without_desktop_header_cannot_poll_commands_or_request_share(
    client: TestClient,
) -> None:
    assert client.get(f"{PREFIX}/desktop/commands/next").status_code == 403
    share = client.post(f"{PREFIX}/desktop/share/request", json={"session_key": "x"})
    assert share.status_code == 403
    assert client.post(f"{PREFIX}/desktop/share/end", json={"session_key": "x"}).status_code == 403
    assert client.post(f"{PREFIX}/desktop/host/heartbeat", json={"host_id": "h"}).status_code == 403
    assert (
        client.post(f"{PREFIX}/desktop/commands/abc/result", json={"ok": True}).status_code == 403
    )


def test_heartbeat_marks_online_and_workspace_can_read_status(client: TestClient) -> None:
    offline = client.get(f"{PREFIX}/desktop/status").json()["data"]
    assert offline["online"] is False
    assert "需要电脑" in offline["reason"]

    beat = client.post(
        f"{PREFIX}/desktop/host/heartbeat",
        headers=DESKTOP_HEADERS,
        json={"host_id": "host-1", "capabilities": ["browser", "desktop"]},
    )
    assert beat.status_code == 200, beat.text
    assert beat.json()["data"]["online"] is True

    status = client.get(f"{PREFIX}/desktop/status").json()["data"]
    assert status["online"] is True
    assert "需要电脑" not in status["reason"]

    # 有命令时桌面端能取走；没有命令时回 204。
    assert client.get(f"{PREFIX}/desktop/commands/next", headers=DESKTOP_HEADERS).status_code == 204


def test_desktop_control_availability_reflects_host_online(client: TestClient) -> None:
    offline = client.get(f"{PREFIX}/agent-capabilities/dsh").json()["data"]
    assert offline["desktop_control_available"] is False
    assert "尚未就绪" not in offline["desktop_control_reason"]
    assert "需要电脑" in offline["desktop_control_reason"]

    client.post(
        f"{PREFIX}/desktop/host/heartbeat",
        headers=DESKTOP_HEADERS,
        json={"host_id": "host-1"},
    )
    online = client.get(f"{PREFIX}/agent-capabilities/dsh").json()["data"]
    assert online["desktop_control_available"] is True
    assert "尚未就绪" not in online["desktop_control_reason"]
    assert "系统选择器" in online["desktop_control_reason"]


def test_command_queue_round_trip_and_timeout() -> None:
    service = DesktopHostService(command_timeout_seconds=2.0)
    service.heartbeat("h")

    async def scenario() -> dict:
        pending = asyncio.create_task(
            service.dispatch("browser.open", "run-1", {"url": "https://example.com"})
        )
        await asyncio.sleep(0)
        command = await service.next_command(wait=0.2)
        assert command is not None
        assert command["kind"] == "browser.open"
        assert command["session_key"] == "run-1"
        assert service.complete(command["id"], ok=True, data={"url": "https://example.com"})
        return await pending

    assert asyncio.run(scenario())["url"] == "https://example.com"


def test_agent_desktop_control_requires_share_and_clamps_click(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"desktop_control": True})
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    calls: list[tuple[str, str, dict]] = []
    container = _fake_host(
        client,
        calls,
        replies={
            "desktop.share": {
                "shared": True,
                "source_id": "window:1",
                "kind": "window",
                "x": 100,
                "y": 200,
                "width": 800,
                "height": 600,
                "scale_factor": 1.0,
            },
            "desktop.input": {"injected": True},
        },
    )
    ctx = SimpleNamespace(
        container=container,
        identity=_identity(_enable(desktop_control=True), run_id=run_id),
        tool_name="desktop.control",
    )

    # 未分享：拒绝，且没有输入命令被发出去。
    with pytest.raises(PermissionDeniedError) as excinfo:
        asyncio.run(desktop_control(ctx, {"action": "click", "x": 5, "y": 5}))
    assert "尚未分享" in excinfo.value.message
    assert not any(kind == "desktop.input" for kind, _, _ in calls)

    shared = asyncio.run(desktop_control(ctx, {"action": "request_share"}))
    assert shared["shared"] is True
    assert shared["region"]["kind"] == "window"

    clicked = asyncio.run(
        desktop_control(ctx, {"action": "click", "x": -30, "y": 9999, "button": "left"})
    )
    assert clicked["injected"] is True
    input_calls = [payload for kind, _, payload in calls if kind == "desktop.input"]
    assert input_calls[-1]["x"] == 0
    assert input_calls[-1]["y"] == 599
    assert input_calls[-1]["region"]["width"] == 800

    def last_input() -> dict:
        return [payload for kind, _, payload in calls if kind == "desktop.input"][-1]

    # 滚轮即使没给坐标，也必须带上夹紧后的范围内锚点（范围中心）。
    asyncio.run(desktop_control(ctx, {"action": "scroll", "delta_y": -120}))
    assert (last_input()["x"], last_input()["y"]) == (400, 300)

    # 键盘输入同样携带范围内锚点，越界坐标先夹紧。
    asyncio.run(desktop_control(ctx, {"action": "type", "text": "hi", "x": 9999, "y": -5}))
    assert (last_input()["x"], last_input()["y"]) == (799, 0)
    asyncio.run(desktop_control(ctx, {"action": "key", "key": "enter"}))
    assert (last_input()["x"], last_input()["y"]) == (400, 300)

    ended = asyncio.run(desktop_control(ctx, {"action": "end_share"}))
    assert ended["shared"] is False
    with pytest.raises(PermissionDeniedError) as excinfo:
        asyncio.run(desktop_control(ctx, {"action": "click", "x": 1, "y": 1}))
    assert "尚未分享" in excinfo.value.message


def test_desktop_screenshot_writes_a_preview_message(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"desktop_control": True})
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    data_url = (
        "data:image/png;base64,"
        "Cxk7cLb65AkGbisHf92pQYU9RJH2UzI3eVgMsmDQGtnGjK"
        "7a9vKBJsymgXH+MxxvEwYDG+dNKO/y7Lfr95j+huxfksh/"
        "nk4UmwF+FdfQ6pC7BL54FHKvVhF6RwMzlagl"
    )
    calls: list[tuple[str, str, dict]] = []
    _fake_host(
        client,
        calls,
        replies={
            "desktop.share": {
                "shared": True,
                "source_id": "screen:1",
                "kind": "screen",
                "x": 0,
                "y": 0,
                "width": 1280,
                "height": 720,
                "scale_factor": 1.0,
                "label": "主屏",
            },
            "desktop.screenshot": {
                "captured": True,
                "width": 1280,
                "height": 720,
                "format": "png",
                "bytes": 24,
                "data_url": data_url,
            },
        },
    )
    ctx = SimpleNamespace(
        container=_container(client),
        identity=_identity(_enable(desktop_control=True), run_id=run_id),
        tool_name="desktop.control",
    )
    asyncio.run(desktop_control(ctx, {"action": "request_share"}))

    result = asyncio.run(desktop_control(ctx, {"action": "screenshot"}))
    assert result["captured"] is True
    assert result["message_id"]

    messages = client.get(f"{PREFIX}/tasks/{task['id']}/messages").json()["data"]
    screenshots = [item for item in messages if item["kind"] == "screenshot"]
    assert len(screenshots) == 1
    message = screenshots[0]
    assert message["payload"]["data_url"] == data_url
    assert message["payload"]["width"] == 1280
    assert message["payload"]["height"] == 720
    assert message["payload"]["source"] == "desktop-share"
    assert message["payload"]["label"] == "主屏"
    assert "分享范围" in message["content"]


def test_agent_desktop_control_requires_computer_online(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"desktop_control": True})
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    ctx = SimpleNamespace(
        container=_container(client),
        identity=_identity(_enable(desktop_control=True), run_id=run_id),
        tool_name="desktop.control",
    )
    from flux.errors import ConflictError

    with pytest.raises(ConflictError) as excinfo:
        asyncio.run(desktop_control(ctx, {"action": "request_share"}))
    assert "需要电脑" in excinfo.value.message


def test_turning_desktop_control_off_ends_the_share_immediately(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"desktop_control": True})
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    calls: list[tuple[str, str, dict]] = []
    _fake_host(
        client,
        calls,
        replies={
            "desktop.share": {
                "shared": True,
                "kind": "screen",
                "x": 0,
                "y": 0,
                "width": 800,
                "height": 600,
            }
        },
    )
    ctx = SimpleNamespace(
        container=_container(client),
        identity=_identity(_enable(desktop_control=True), run_id=run_id),
        tool_name="desktop.control",
    )
    assert asyncio.run(desktop_control(ctx, {"action": "request_share"}))["shared"] is True

    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"desktop_control": False})
    kinds = [kind for kind, _, _ in calls]
    assert "desktop.share.end" in kinds

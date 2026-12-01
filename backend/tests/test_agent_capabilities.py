"""执行 Agent 附加能力（R5）：按 Agent 独立存储、会话快照与运行时拦截。"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from flux.core.agent_capabilities import (
    ensure_browser_allowed,
    permission_rank,
)
from flux.core.mcp.auth import AgentIdentity
from flux.core.mcp.tools.capability_tools import (
    browser_open,
    desktop_control,
    report_progress,
)
from flux.enums import DshRunStatus, TaskStatus
from flux.errors import PermissionDeniedError

PREFIX = "/api/v1"


def _container(client: TestClient):
    return client.app.state.container


def _create_task(client: TestClient, **body) -> dict:
    response = client.post(f"{PREFIX}/tasks", json={"description": "能力开关测试", **body})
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


def test_defaults_and_per_agent_storage_survive_reload(client: TestClient) -> None:
    response = client.get(f"{PREFIX}/agent-capabilities")
    assert response.status_code == 200
    rows = {item["agent"]: item for item in response.json()["data"]}
    assert set(rows) == {"codex", "opencode", "claude-code", "dsh"}
    assert rows["dsh"]["report_progress"] is False
    assert rows["dsh"]["pop_choices"] is True
    assert rows["dsh"]["builtin_browser"] is False
    assert rows["dsh"]["desktop_control"] is False
    assert rows["dsh"]["create_automations"] is False
    assert rows["dsh"]["desktop_control_available"] is False

    # 只改 codex：dsh 仍是默认值，证明不是全局总开关。
    client.put(f"{PREFIX}/agent-capabilities/codex", json={"report_progress": True})
    codex = client.get(f"{PREFIX}/agent-capabilities/codex").json()["data"]
    dsh = client.get(f"{PREFIX}/agent-capabilities/dsh").json()["data"]
    assert codex["report_progress"] is True
    assert dsh["report_progress"] is False

    # 重新 GET（模拟刷新）仍在。
    assert (
        client.get(f"{PREFIX}/agent-capabilities/codex").json()["data"]["report_progress"] is True
    )


def test_apply_all_writes_every_row_but_stays_per_agent(client: TestClient) -> None:
    response = client.post(
        f"{PREFIX}/agent-capabilities/apply-all",
        json={
            "report_progress": True,
            "pop_choices": False,
            "builtin_browser": True,
            "desktop_control": False,
            "create_automations": True,
        },
    )
    assert response.status_code == 200
    for item in response.json()["data"]:
        assert item["report_progress"] is True
        assert item["pop_choices"] is False

    # 再单独改一个 Agent，不影响其它行——「应用到全部」没有替代逐 Agent 存储。
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"pop_choices": True})
    rows = {
        item["agent"]: item for item in client.get(f"{PREFIX}/agent-capabilities").json()["data"]
    }
    assert rows["dsh"]["pop_choices"] is True
    assert rows["codex"]["pop_choices"] is False


def test_pop_choices_off_forces_auto_decision(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"pop_choices": False})
    task = _create_task(client, decision_mode="manual")
    assert task["decision_mode"] == "auto"
    assert task["agent_capabilities"]["pop_choices"] is False

    run_id = _attach_run(client, task["id"])
    response = client.post(
        f"{PREFIX}/tasks/{task['id']}/decisions",
        json={
            "question": "选哪个方案？",
            "options": [
                {"label": "方案 A", "recommended": True},
                {"label": "方案 B"},
            ],
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["decision"]["status"] == "auto_resolved"
    assert data["decision"]["chosen"] == "方案 A"
    assert data["task"]["status"] != "waiting_for_user_decision"
    assert data["message"]["kind"] == "decision_auto"
    assert run_id


def test_pop_choices_on_manual_waits_for_user(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"pop_choices": True})
    task = _create_task(client, decision_mode="manual")
    assert task["decision_mode"] == "manual"
    _attach_run(client, task["id"])
    response = client.post(
        f"{PREFIX}/tasks/{task['id']}/decisions",
        json={
            "question": "选哪个方案？",
            "options": [{"label": "方案 A"}, {"label": "方案 B"}],
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["decision"]["status"] == "pending"
    assert data["task"]["status"] == "waiting_for_user_decision"


def test_create_automations_off_rejects_agent_source(client: TestClient) -> None:
    body = {
        "name": "Agent 创建",
        "agent": "dsh",
        "prompt": "每日检查",
        "trigger": "manual",
        "permission_mode": "normal",
        "source": "agent",
    }
    blocked = client.post(f"{PREFIX}/automations", json=body)
    assert blocked.status_code == 403
    assert "创建定时任务" in blocked.json()["message"]
    assert client.get(f"{PREFIX}/automations").json()["data"] == []

    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"create_automations": True})
    created = client.post(f"{PREFIX}/automations", json=body)
    assert created.status_code == 200, created.text
    assert len(client.get(f"{PREFIX}/automations").json()["data"]) == 1


def test_builtin_browser_off_rejects_agent_browser_operation() -> None:
    with pytest.raises(PermissionDeniedError) as excinfo:
        ensure_browser_allowed({"builtin_browser": False})
    assert "操作内置浏览器" in excinfo.value.message

    ctx = SimpleNamespace(identity=_identity({"builtin_browser": False}))
    with pytest.raises(PermissionDeniedError) as excinfo:
        asyncio.run(browser_open(ctx, {"url": "https://example.com"}))
    assert "当前执行 Agent 未开启" in excinfo.value.message


def test_desktop_control_is_stored_and_requires_computer(client: TestClient) -> None:
    response = client.put(f"{PREFIX}/agent-capabilities/dsh", json={"desktop_control": True})
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["desktop_control"] is True
    # 没有桌面宿主心跳时不可用，但原因已经是「需要电脑」，不再是「尚未就绪」。
    assert data["desktop_control_available"] is False
    assert "尚未就绪" not in data["desktop_control_reason"]
    assert "需要电脑" in data["desktop_control_reason"]

    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    ctx = SimpleNamespace(
        container=_container(client),
        identity=_identity({"desktop_control": True}, run_id=run_id),
        tool_name="desktop.control",
    )
    from flux.errors import ConflictError

    with pytest.raises(ConflictError) as excinfo:
        asyncio.run(desktop_control(ctx, {"action": "request_share"}))
    assert "需要电脑" in excinfo.value.message


def test_report_progress_is_filtered_when_off(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"report_progress": False})
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    container = _container(client)

    ctx = SimpleNamespace(
        container=container,
        identity=_identity({"report_progress": False}, run_id=run_id),
    )
    result = asyncio.run(report_progress(ctx, {"message": "正在分析依赖"}))
    assert result["reported"] is False
    assert "未开启" in result["reason"]
    messages = client.get(f"{PREFIX}/tasks/{task['id']}/messages").json()["data"]
    assert not any(item["kind"] == "progress" for item in messages)
    assert not any(event.type == "progress" for event in container.task_stream.poll(task["id"]))


def test_report_progress_is_emitted_when_on(client: TestClient) -> None:
    client.put(f"{PREFIX}/agent-capabilities/dsh", json={"report_progress": True})
    task = _create_task(client)
    run_id = _attach_run(client, task["id"])
    container = _container(client)
    ctx = SimpleNamespace(
        container=container,
        identity=_identity({"report_progress": True}, run_id=run_id),
    )
    result = asyncio.run(report_progress(ctx, {"message": "正在分析依赖"}))
    assert result["reported"] is True
    messages = client.get(f"{PREFIX}/tasks/{task['id']}/messages").json()["data"]
    progress = [item for item in messages if item["kind"] == "progress"]
    assert progress and progress[0]["content"] == "正在分析依赖"
    events = container.task_stream.poll(task["id"])
    assert any(event.type == "progress" for event in events)
    # 时间线类事件没有被这条额外进度通道取代（关闭时也照常由运行事件产生）。
    assert all(
        event.type != "progress"
        for event in events
        if event.type in {"thinking", "tool_call", "text"}
    )


def test_permission_rank_is_monotonic() -> None:
    assert permission_rank("plan") < permission_rank("normal") < permission_rank("full")
    assert permission_rank("full") < permission_rank("unattended")


def test_unknown_agent_is_404(client: TestClient) -> None:
    assert client.get(f"{PREFIX}/agent-capabilities/unknown").status_code == 404
    assert client.put(f"{PREFIX}/agent-capabilities/unknown", json={}).status_code == 404

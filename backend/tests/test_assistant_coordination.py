from __future__ import annotations

import asyncio
import json
import subprocess
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.agent_runtime import platforms
from flux.core.model_gateway.base import ChatMessage
from flux.core.model_gateway.providers import chatgpt_plan
from flux.core.task_engine.assistant import AssistantTurn
from flux.errors import ProviderUnavailableError

TASKS = "/api/v1/tasks"


def test_plan_rejects_shared_credentials(tmp_path: Path) -> None:
    record = tmp_path / "plan.json"
    chatgpt_plan.write_private_json(
        record,
        {
            "scope": chatgpt_plan.PLAN_SCOPE,
            "client_id": "oaiapp_test",
            "access_token": "test-token",
            "expires_at": time.time() + 3600,
        },
    )
    assert chatgpt_plan.read_plan(record)

    if platforms.IS_WINDOWS:
        subprocess.run(["icacls", str(record), "/grant", "*S-1-1-0:R"], check=True)
    else:
        record.chmod(0o644)

    assert chatgpt_plan.read_plan(record) == {}


def test_plan_preserves_previous_file_if_permissions_cannot_be_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = tmp_path / "plan.json"
    chatgpt_plan.write_private_json(record, {"test": "previous"})

    def reject_permissions(path: Path) -> bool:
        assert path.read_bytes() == b""
        return False

    monkeypatch.setattr(chatgpt_plan, "protect_private_file", reject_permissions)
    with pytest.raises(PermissionError):
        chatgpt_plan.write_private_json(record, {"test": "new"})

    assert json.loads(record.read_text(encoding="utf-8")) == {"test": "previous"}
    assert list(tmp_path.iterdir()) == [record]


def test_assistant_running_message_strategy_is_persistent(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    container = client.app.state.container
    monkeypatch.setattr(container.assistant_coordinator, "_directory", tmp_path)

    initial = client.get(f"{TASKS}/assistant-settings")
    assert initial.status_code == 200, initial.json()
    assert initial.json()["data"]["preferences"]["running_message_strategy"] == "queue"

    updated = client.put(
        f"{TASKS}/assistant-settings", json={"running_message_strategy": "soft_priority"}
    )
    assert updated.status_code == 200, updated.json()
    assert updated.json()["data"]["preferences"]["running_message_strategy"] == "soft_priority"
    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert saved["running_message_strategy"] == "soft_priority"

    invalid = client.put(
        f"{TASKS}/assistant-settings", json={"running_message_strategy": "interrupt"}
    )
    assert invalid.status_code == 422


def test_assistant_reads_history_and_creates_a_separate_pending_task(
    client: TestClient, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    container = client.app.state.container
    monkeypatch.setattr(container.assistant_coordinator, "_directory", tmp_path)
    monkeypatch.setattr(settings, "dsh_enabled", True)
    provider = object()
    monkeypatch.setattr(
        container.assistant_coordinator, "provider", AsyncMock(return_value=provider)
    )
    responder = AsyncMock(
        return_value=AssistantTurn(
            reply="已安排检查。",
            delegation={"description": "检查已记录的问题并给出解决方案", "route_id": "1"},
            provider="openai",
            model="test-plan",
        )
    )
    monkeypatch.setattr(container.assistant, "respond", responder)
    monkeypatch.setattr(
        container.scheduler, "submit", lambda *a, **kw: pytest.fail("scheduled a run")
    )

    old = client.post(TASKS, json={"description": "老对话全量同步", "start": False}).json()["data"]
    agent_response = client.post("/api/v1/agents", json={"name": "测试 Agent", "role": "developer"})
    assert agent_response.status_code == 200, agent_response.json()
    agent = container.agents.get(agent_response.json()["data"]["id"])
    prefs = client.put(f"{TASKS}/assistant-settings", json={"task_agent_id": str(agent.id)})
    assert prefs.status_code == 200, prefs.json()
    assert prefs.json()["data"]["preferences"]["task_agent_id"] == str(agent.id)

    new = client.post(
        TASKS,
        json={
            "description": "助理",
            "origin": "assistant",
            "agent_id": str(agent.id),
            "start": True,
        },
    ).json()["data"]
    assert new["agent_id"] is None
    task_id = new["id"]
    assert client.post(f"{TASKS}/{task_id}/start", json={}).status_code == 400
    assert (
        client.post(f"{TASKS}/{task_id}/agent", json={"agent_id": str(agent.id)}).status_code == 400
    )
    response = client.post(f"{TASKS}/{task_id}/messages", json={"content": f"安排检查 {old['id']}"})
    assert response.status_code == 200, response.json()
    _, reply = response.json()["data"]["messages"]
    task = reply["payload"]["delegated_task"]
    child = client.get(f"{TASKS}/{task['task_id']}").json()["data"]
    assert child["status"] == "pending"
    assert child["agent_id"] == str(agent.id)
    assert child["run_id"] is None
    assert child["origin"] == "chat"
    assert response.json()["data"]["task"]["run_id"] is None
    kwargs = responder.await_args.kwargs
    assert kwargs["coordinator"] and kwargs["provider"] is provider
    assert json.loads(kwargs["context"])["conversations"][0]["id"] == old["id"]

    from flux.core.event.bus import Events
    from flux.core.task_engine import pending
    from tests.test_pending_messages import wait_for

    p = client.portal.call
    assigned = p(container.task_repo.get, uuid.UUID(child["id"]))
    p(pending.reserve_foreground, container, assigned, "first-delegation")
    p(
        container.task_runs._on_run_settled,
        Events.DSH_RUN_COMPLETED,
        dict(run_id="first-delegation", final_response="检查无误"),
    )
    wait_for(
        lambda: any(
            "检查无误" in m["content"]
            for m in client.get(f"{TASKS}/{task_id}/messages").json()["data"]
        )
    )


async def test_plan_refresh_stream_and_completion_without_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = tmp_path / "plan.json"
    chatgpt_plan.write_private_json(
        record,
        {
            "scope": chatgpt_plan.PLAN_SCOPE,
            "client_id": "oaiapp_test",
            "access_token": "expired",
            "refresh_token": "refresh-a",
            "expires_at": time.time() - 10,
        },
    )
    calls = []

    def upstream(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/oauth/token"):
            assert b"refresh_token=refresh-a" in request.content
            return httpx.Response(
                200,
                json={
                    "access_token": "fresh",
                    "refresh_token": "refresh-b",
                    "expires_in": 3600,
                },
            )
        assert request.headers["Authorization"] == "Bearer fresh"
        body = json.loads(request.content)
        assert body["model"] == "test-plan"
        assert body["store"] is False and body["stream"] is True
        assert body["tools"] == []
        assert body["instructions"] == "Flux rules"
        assert body["input"] == [{"role": "user", "content": "Read history"}]
        delta = {"type": "response.output_text.delta", "delta": "完成"}
        completed = {"type": "response.completed", "response": {"status": "completed"}}
        return httpx.Response(
            200, text=f"data: {json.dumps(delta)}\n\ndata: {json.dumps(completed)}\n\n"
        )

    monkeypatch.setattr(
        chatgpt_plan,
        "httpx",
        SimpleNamespace(
            AsyncClient=lambda **kw: httpx.AsyncClient(
                transport=httpx.MockTransport(upstream), **kw
            ),
            HTTPError=httpx.HTTPError,
        ),
    )
    provider = chatgpt_plan.ChatGPTPlanProvider("test-plan", record, asyncio.Lock(), 5)
    result = await provider.chat(
        [ChatMessage("system", "Flux rules"), ChatMessage("user", "Read history")]
    )
    assert result.content == "完成"
    assert calls == ["/api/accounts/oauth/token", "/v1/responses"]
    assert chatgpt_plan.read_plan(record)["refresh_token"] == "refresh-b"

    def disconnected(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, text='data: {"type":"response.output_text.delta","delta":"part"}\n\n'
        )

    monkeypatch.setattr(
        chatgpt_plan.httpx,
        "AsyncClient",
        lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(disconnected), **kw),
    )
    with pytest.raises(ProviderUnavailableError):
        await provider.chat([ChatMessage("user", "Read history")])


def test_assistant_retries_the_same_message_and_validates_history_links(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from flux.errors import ProviderUnavailableError

    container = client.app.state.container
    monkeypatch.setattr(container.assistant_coordinator, "_directory", tmp_path)
    monkeypatch.setattr(
        container.assistant_coordinator, "provider", AsyncMock(return_value=object())
    )
    historical = client.post(TASKS, json={"description": "支付回调验签", "start": False}).json()[
        "data"
    ]["id"]
    for n in range(12):
        client.post(TASKS, json={"description": f"其他项目 {n}", "start": False})
    assistant = client.post(TASKS, json={"description": "助理", "origin": "assistant"}).json()[
        "data"
    ]
    responder = AsyncMock(
        side_effect=[
            ProviderUnavailableError("temporary"),
            AssistantTurn(reply="有一条相关对话。", source_ids=(historical, "unverified")),
        ]
    )
    monkeypatch.setattr(container.assistant, "respond", responder)

    message = {"content": "帮我查一下支付回调验签的进度", "request_id": str(uuid.uuid4())}
    url = f"{TASKS}/{assistant['id']}/messages"
    assert client.post(url, json=message).status_code == 503
    result = client.post(url, json=message)
    assert result.status_code == 200, result.json()
    assert client.post(url, json=message).json() == result.json()
    messages = client.get(url).json()["data"]
    assert len(messages) == 2
    assert responder.await_count == 2
    assert messages[-1]["payload"]["conversation_sources"] == [
        {"task_id": historical, "title": "支付回调验签"},
    ]
    changed = client.post(url, json={**message, "content": "另一条消息"})
    assert changed.status_code == 409


def test_assistant_followup_keeps_cited_old_conversation(client, tmp_path, monkeypatch):
    from flux.core.task_engine.repository import MessageDraft

    container = client.app.state.container
    service = container.assistant_coordinator
    monkeypatch.setattr(service, "_directory", tmp_path)
    monkeypatch.setattr(service, "provider", AsyncMock(return_value=object()))
    old = client.post(TASKS, json={"description": "同步设计", "start": False}).json()["data"]["id"]
    client.portal.call(
        container.task_repo.add_messages,
        uuid.UUID(old),
        [
            MessageDraft(role="user", kind="secure_input", content="不能出现在检索中"),
            *[MessageDraft(role="user", content=f"同步设计 版本{i}") for i in range(225)],
        ],
    )
    for n in range(12):
        client.post(TASKS, json={"description": f"其他项目 {n}", "start": False})
    assistant = client.post(TASKS, json={"description": "助理", "origin": "assistant"}).json()[
        "data"
    ]
    responder = AsyncMock(return_value=AssistantTurn(reply="查到了", source_ids=(old,)))
    monkeypatch.setattr(container.assistant, "respond", responder)
    for question in ["查一下同步设计", "最早怎么定的"]:
        response = client.post(f"{TASKS}/{assistant['id']}/messages", json={"content": question})
        assert response.status_code == 200, response.text
    source = json.loads(responder.await_args.kwargs["context"])["conversations"][0]
    assert source["id"] == old
    assert any(m["text"] == "同步设计 版本0" and m["seq"] > 0 for m in source["messages"])
    assert source["messages"][-1]["text"] == "同步设计 版本224"
    assert "不能出现在检索中" not in str(source)


def test_assistant_wiki_is_on_demand_and_project_scoped(client, monkeypatch):
    c = client.app.state.container
    lookup = AsyncMock(
        return_value=[
            dict(status=status, title="同步约定", topic="api", content="分页策略")
            for status in ("verified", "stale")
        ]
    )
    monkeypatch.setattr(c.memory_wiki, "search_notes", lookup)
    for label in ["同步约定", "无关项目"]:
        project = client.post("/api/v1/projects", json={"name": label}).json()["data"]
        item = client.post(
            TASKS, json={"description": label, "project_id": project["id"], "start": False}
        ).json()["data"]
        if label == "同步约定":
            target = item["id"]
            project_id = project["id"]
    task = SimpleNamespace(id=uuid.uuid4())

    def snapshot(question):
        return client.portal.call(c.assistant_coordinator.context, task, question, {}, [target])

    snapshot("同步约定")
    lookup.assert_not_awaited()
    result = snapshot("帮我查一下项目记忆里的同步约定")
    assert lookup.await_count == 1
    assert str(lookup.await_args.args[0]) == project_id
    assert [n["status"] for n in result["conversations"][0]["project_notes"]] == ["verified"]


def test_existing_conversation_returns_only_assigned_run(client, monkeypatch, tmp_path):
    from flux.core.event.bus import Events
    from flux.core.task_engine import delegations
    from tests.test_pending_messages import post, setup_task, wait_for

    c, tid, queue, calls = setup_task(client, monkeypatch, tmp_path)
    p = client.portal.call

    def assistant():
        aid = client.post(
            TASKS, json={"description": "助理", "origin": "assistant", "start": False}
        ).json()["data"]["id"]
        return f"{TASKS}/{aid}/messages"

    owner = assistant()
    other = assistant()

    def finish(run, body):
        p(
            c.task_runs._on_run_settled,
            Events.DSH_RUN_COMPLETED,
            dict(run_id=run, final_response=body),
        )

    def reports(url):
        return [
            x["content"]
            for x in client.get(url).json()["data"]
            if (x["payload"] or {}).get("proactive")
        ]

    msg = {"content": f"派给 {tid} 检查构建", "request_id": str(uuid.uuid4())}
    assert client.post(owner, json=msg).status_code == 200
    assert client.post(owner, json=msg).status_code == 200
    finish("A", "与派单无关")
    wait_for(lambda: len(calls) == 1)
    assert not reports(owner)
    assert calls[0][1].endswith("检查构建")
    assert post(client, queue, "manual").status_code == 200
    finish(calls[0][0], "构建通过")
    finish(calls[0][0], "重复")
    wait_for(lambda: len(calls) == 2 and len(reports(owner)) == 1)
    finish(calls[1][0], "用户自己的追加工作")
    p(delegations.recover, c)
    assert len(reports(owner)) == 1 and "构建通过" in reports(owner)[0]
    assert not reports(other)

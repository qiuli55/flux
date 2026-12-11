"""Exercise queued turns using the worker database and terminal result bridge."""

from __future__ import annotations

import asyncio
import uuid

import pytest

from flux.core.event.bus import Events
from flux.enums import DshRunStatus, TaskStatus
from flux.errors import ConflictError


async def _make_task(container):
    return await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="first request",
        priority=0,
        project_id=None,
        agent_id=None,
    )


async def _accept(repo, task_id, content, **options):
    fields = {
        "request_id": uuid.uuid4(),
        "revision": 0,
        "observed_run_id": None,
        "attachment_ids": [],
        **options,
    }
    return await repo.accept(task_id, "owner", content=content, **fields)


async def _complete(container, task_id, run_id):
    await container.run_repo.create(
        run_id=run_id,
        session_id=run_id,
        instruction="fixture",
        task_id=task_id,
        status=DshRunStatus.COMPLETED,
    )
    await container.bus.publish(Events.DSH_RUN_COMPLETED, {"run_id": run_id, "status": "completed"})


async def test_queue_worker_polls_again_after_idle_wait(container, monkeypatch):
    service = container.chat_turns
    stopped = asyncio.Event()
    polls = 0

    async def waiting_tasks():
        nonlocal polls
        polls += 1
        if polls == 2:
            stopped.set()
        return []

    monkeypatch.setattr(service.repo, "waiting_tasks", waiting_tasks)
    await asyncio.wait_for(service.poll_forever(stopped), timeout=5)
    assert polls == 2


async def test_duplicate_submission_first_and_preference_version_conflict(container):
    repo = container.chat_turns.repo
    task = await _make_task(container)
    request_id = uuid.uuid4()
    results = await asyncio.gather(
        *(_accept(repo, task.id, "repeat", request_id=request_id) for _ in range(4))
    )
    assert len({row["turn_id"] for row in results}) == 1
    assert await repo.set_preference("owner", "interrupt", 0) == {
        "send_while_running": "interrupt",
        "revision": 1,
    }
    assert (await repo.preference("different-account"))["send_while_running"] == "queue"
    assert (await _accept(repo, task.id, "repeat", request_id=request_id)) == results[0]
    with pytest.raises(ConflictError) as error:
        await _accept(repo, task.id, "new stale submission")
    assert error.value.code == "chat_preferences_changed"
    with pytest.raises(ConflictError):
        await _accept(repo, task.id, "changed text", request_id=request_id)
    with pytest.raises(ConflictError):
        await repo.set_preference("owner", "queue", 0)


async def test_claim_is_serial_and_preserves_fifo_and_history(container, monkeypatch):
    service = container.chat_turns
    task = await _make_task(container)
    first_run = uuid.uuid4().hex
    await container.task_repo.reserve_run(task, first_run)
    second = await _accept(service.repo, task.id, "second request")
    third = await _accept(service.repo, task.id, "third UNIQUE third request")
    assert second["position"] < third["position"]
    assert await service.repo.claim(task.id, finished_run_id=first_run) is None

    starts = []

    async def run(task, *, followup, reserved_run_id, attachment_references):
        _package, instruction = await container.task_run_service.context_instruction(
            task, followup=followup, attachment_references=attachment_references
        )
        await container.task_repo.reserve_run(task, reserved_run_id, queued=True)
        starts.append((followup, reserved_run_id, instruction))

    monkeypatch.setattr(container.task_run_service, "start", run)
    await _complete(container, task.id, first_run)
    await asyncio.gather(*(service.advance(task.id) for _ in range(4)))
    assert len(starts) == 1
    assert starts[0][0] == "second request"
    assert "third UNIQUE" not in starts[0][2]
    assert (await service.repo.list(task.id))[1]["state"] == "pending"

    await _complete(container, task.id, starts[0][1])
    await service.advance(task.id)
    assert [row[0] for row in starts] == ["second request", "third UNIQUE third request"]
    await _complete(container, task.id, starts[1][1])
    messages, _total = await container.task_repo.list_messages(task.id)
    assert [row.content for row in messages if row.role == "user"] == [
        "second request",
        "third UNIQUE third request",
    ]
    assert await service.repo.list(task.id) == []


async def test_interrupt_targets_observed_run_and_pauses_after_manual_stop(container):
    service = container.chat_turns
    task = await _make_task(container)
    old_run = uuid.uuid4().hex
    await container.task_repo.reserve_run(task, old_run)
    await service.repo.set_preference("owner", "interrupt", 0)
    received = await _accept(
        service.repo,
        task.id,
        "follow-up",
        revision=1,
        observed_run_id=old_run,
    )
    assert received["target_run_id"] == old_run
    assert received["state"] == "waiting_interrupt"
    assert received["reason"] == "waiting_safe_point"
    stale = await _accept(
        service.repo,
        task.id,
        "different follow-up",
        revision=1,
        observed_run_id="old",
    )
    assert stale["target_run_id"] is None
    withdrawn = await service.repo.withdraw(task.id, uuid.UUID(stale["turn_id"]), "owner")
    assert withdrawn["state"] == "withdrawn"
    await container.task_repo.set_status(task.id, TaskStatus.CANCELLED)
    assert await service.repo.claim(task.id, finished_run_id=old_run) is None
    assert (await service.repo.list(task.id))[0]["state"] == "waiting_interrupt"


def test_chat_turn_endpoints_return_idempotent_receipts(client):
    prefix = "/api/v1"
    task_id = client.post(
        f"{prefix}/tasks",
        json={"description": "test", "start": False},
    ).json()["data"]["id"]
    prefs = f"{prefix}/me/chat-preferences"
    assert client.get(prefs).json()["data"]["revision"] == 0
    response = client.patch(prefs, json={"send_while_running": "interrupt", "revision": 0})
    assert response.status_code == 200
    endpoint = f"{prefix}/tasks/{task_id}/turns"
    payload = {"content": "pending", "request_id": str(uuid.uuid4()), "preferences_revision": 1}
    first = client.post(endpoint, json=payload)
    assert first.status_code == 200
    assert client.post(endpoint, json=payload).json()["data"] == first.json()["data"]
    turn = first.json()["data"]
    result = client.post(f"{endpoint}/{turn['turn_id']}/withdraw").json()["data"]
    assert result["state"] == "withdrawn"
    assert client.post(endpoint, json=payload).json()["data"] == result


async def test_retry_reuses_the_logical_message_after_a_launch_failure(container, monkeypatch):
    service = container.chat_turns
    task = await _make_task(container)
    first_run = uuid.uuid4().hex
    await container.task_repo.reserve_run(task, first_run)
    await service.repo.set_preference("owner", "interrupt", 0)
    turn = await _accept(
        service.repo,
        task.id,
        "interrupt successor",
        revision=1,
        observed_run_id=first_run,
    )
    await _complete(container, task.id, first_run)
    attempts = []

    async def run(task, *, followup, reserved_run_id, attachment_references):
        attempts.append(reserved_run_id)
        if len(attempts) == 1:
            raise ConflictError("fixture route unavailable")
        await container.task_repo.reserve_run(task, reserved_run_id, queued=True)

    monkeypatch.setattr(container.task_run_service, "start", run)
    await service.advance(task.id)
    assert (await service.repo.list(task.id))[0]["state"] == "failed"
    await service.advance(task.id, resume=True, retry_turn_id=uuid.UUID(turn["turn_id"]))
    assert len(set(attempts)) == 2
    assert (await service.repo.list(task.id))[0]["state"] == "running"
    messages, _total = await container.task_repo.list_messages(task.id)
    assert [row.content for row in messages if row.role == "user"] == ["interrupt successor"]


def test_linked_worker_reads_cloud_settings_and_retries_during_cloud_outage(client, monkeypatch):
    from flux.api.v1 import chat_turns
    from flux.errors import AIOSError

    monkeypatch.setattr(
        chat_turns,
        "device_preference_route",
        lambda _settings: ("/api/devices/fixture/chat-preferences", "fixture", "fixture"),
    )
    cloud = {"send_while_running": "interrupt", "revision": 2}
    calls = []

    async def preference(_settings, route, *, update=None):
        calls.append((route[0], update))
        if len(calls) > 2:
            raise AIOSError("test cloud outage", http_status=503)
        return cloud

    monkeypatch.setattr(chat_turns, "request_cloud_preference", preference)
    default = client.get("/api/v1/me/chat-preferences")
    assert default.json()["data"] == cloud
    task = client.post("/api/v1/tasks", json={"description": "test", "start": False}).json()["data"]
    endpoint = f"/api/v1/tasks/{task['id']}/turns"
    body = {"request_id": str(uuid.uuid4()), "content": "test", "preferences_revision": 2}
    first = client.post(endpoint, json=body)
    assert first.status_code == 200
    assert first.json()["data"]["effective_mode"] == "interrupt"
    assert client.post(endpoint, json=body).json() == first.json()
    assert len(calls) == 2
    assert client.post(endpoint, json={**body, "request_id": str(uuid.uuid4())}).status_code == 503


async def test_confirmed_native_interrupt_advances_only_after_predecessor_result(
    container, monkeypatch
):
    service = container.chat_turns
    task = await _make_task(container)
    run_id = uuid.uuid4().hex
    await container.task_repo.reserve_run(task, run_id)
    await service.repo.set_preference("owner", "interrupt", 0)
    message = await _accept(
        service.repo,
        task.id,
        "new request",
        revision=1,
        observed_run_id=run_id,
    )
    assert await service.repo.interrupt_targets((run_id, "unrelated-run")) == [run_id]
    assert await service.repo.claim(task.id, finished_run_id=run_id) is None
    starts = []

    async def run(task, *, followup, reserved_run_id, attachment_references):
        await container.task_repo.reserve_run(task, reserved_run_id, queued=True)
        starts.append((followup, reserved_run_id))

    monkeypatch.setattr(container.task_run_service, "start", run)
    await container.run_repo.create(
        run_id=run_id,
        session_id=run_id,
        instruction="fixture",
        task_id=task.id,
        status=DshRunStatus.RUNNING,
    )
    await container.run_repo.set_status(
        run_id,
        DshRunStatus.CANCELLED,
        finish_reason="followup_interrupt",
        finished=True,
    )
    await service.advance(task.id)
    assert starts == []
    await container.bus.publish(
        Events.DSH_RUN_CANCELLED,
        {
            "run_id": run_id,
            "status": "cancelled",
            "finish_reason": "followup_interrupt",
            "final_response": "partial output",
        },
    )
    assert task.id in await service.repo.waiting_tasks()
    await asyncio.gather(service.advance(task.id), service.advance(task.id))
    assert len(starts) == 1
    assert starts[0][0] == "new request"
    current = await service.repo.list(task.id, request_id=uuid.UUID(message["request_id"]))
    assert current[0]["run_id"] == starts[0][1]
    messages, _total = await container.task_repo.list_messages(task.id)
    assert any("partial output" in row.content and "中断" in row.content for row in messages)


def test_first_attachment_is_durable_and_direct_after_idempotent_create(client, monkeypatch):
    from types import SimpleNamespace

    from flux.api.v1 import tasks
    from flux.core.agent_runtime.runtimes.base import ModelChannel

    container = client.app.state.container
    attachment = client.post(
        "/api/v1/uploads",
        params={"name": "photo.png", "mime": "image/png"},
        content=b"\x89PNG\r\n\x1a\nfixture",
    )
    assert attachment.status_code == 200, attachment.text
    attachment_id = attachment.json()["data"]["id"]

    async def selected(**_kwargs):
        return "fixture", uuid.uuid4()

    async def channel(_id, _model):
        return ModelChannel(
            "openai", "https://fixture.test", "fixture", input_modalities=("image",)
        )

    monkeypatch.setattr(container.key_vault, "resolve_selection", selected)
    monkeypatch.setattr(container.key_vault, "channel_for_key", channel)
    monkeypatch.setattr(tasks, "sdk_enabled_for", lambda _settings, _runtime: True)
    agent_id = str(uuid.uuid4())
    real_get = container.agents.get

    def get_agent(value):
        if str(value) == agent_id:
            return SimpleNamespace(spec=SimpleNamespace(kind="local", runtime="codex"))
        return real_get(value)

    monkeypatch.setattr(container.agents, "get", get_agent)
    starts = []

    async def start(task, _confirmation, *, direct_attachments):
        starts.append((task.id, [file.id for file in direct_attachments]))
        return SimpleNamespace(task=task, run=None, message=None)

    monkeypatch.setattr(container.task_run_service, "start", start)
    payload = {
        "description": "image",
        "model": "fixture",
        "agent_id": agent_id,
        "permission_mode": "plan",
        "attachment_ids": [attachment_id],
        "attachment_delivery": "direct",
        "client_request_id": str(uuid.uuid4()),
        "start": False,
    }
    first = client.post("/api/v1/tasks", json=payload)
    assert first.status_code == 200, first.text
    task_id = first.json()["data"]["id"]
    assert not starts
    assert client.post("/api/v1/tasks", json=payload).json()["data"]["id"] == task_id
    messages = client.get(f"/api/v1/tasks/{task_id}/messages").json()["data"]
    assert len(messages) == 1 and messages[0]["kind"] == "attachments"
    reply = client.post(f"/api/v1/tasks/{task_id}/start", json={})
    assert reply.status_code == 200, reply.text
    assert starts == [(uuid.UUID(task_id), [attachment_id])]

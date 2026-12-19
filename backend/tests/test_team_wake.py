"""Independent worker completions must resume a settled parent, once per Run."""

import uuid

from flux.core.event.bus import Events
from flux.core.task_engine import pending
from flux.models.task import Task
from flux.models.team import TeamJob
from tests.test_pending_messages import setup_task, wait_for


def test_independent_team_wakes(client, monkeypatch, tmp_path):
    c, parent, _, calls = setup_task(client, monkeypatch, tmp_path)
    p = client.portal.call
    children = [
        uuid.UUID(
            client.post("/api/v1/tasks", json={"description": name, "start": False}).json()["data"][
                "id"
            ]
        )
        for name in ("B", "C", "D")
    ]
    job_id = uuid.uuid4()

    async def link():
        async with pending.locked(c, parent) as (session, t, _):
            t.team_mode = True
            session.add(
                TeamJob(
                    id=job_id,
                    parent_task_id=parent,
                    members=[
                        dict(task_id=str(x), title=name)
                        for x, name in zip(children, "BCD", strict=True)
                    ],
                )
            )
            for child_id, name in zip(children, "BCD", strict=True):
                child = await session.get(Task, child_id)
                child.team_job_id = job_id
                child.status = "running"
                child.run_id = name

    def settle(run):
        p(
            c.task_runs._on_run_settled,
            Events.DSH_RUN_COMPLETED,
            dict(run_id=run, final_response=f"result-{run}"),
        )

    p(link)
    settle("A")
    settle("B")
    wait_for(lambda: len(calls) == 1)
    assert "result-B" in calls[0][1]
    settle("B")
    settle("C")
    assert len(calls) == 1
    settle(calls[0][0])
    wait_for(lambda: len(calls) == 2)
    assert "result-C" in calls[1][1]
    settle(calls[1][0])
    assert client.post(f"/api/v1/tasks/{parent}/cancel").status_code == 200
    settle("D")
    assert not p(pending.snapshot, c, parent)["items"]
    assert len(calls) == 2


def test_assistant_callback_only_visible_result(client, monkeypatch):
    from unittest.mock import AsyncMock

    from flux.core.task_engine.assistant import AssistantTurn

    c = client.app.state.container
    service = c.assistant_coordinator
    monkeypatch.setattr(service, "provider", AsyncMock(return_value=object()))
    responder = AsyncMock(
        side_effect=[
            AssistantTurn(
                reply="构建通过，等待验收。",
                delegation={"description": "不应自动创建", "route_id": "1"},
            ),
            AssistantTurn(reply="NO_UPDATE"),
        ]
    )
    monkeypatch.setattr(c.assistant, "respond", responder)
    base = "/api/v1/tasks"
    task = client.post(
        base, json={"description": "跟进构建", "origin": "assistant", "start": False}
    ).json()["data"]
    url = f"{base}/{task['id']}"
    for index in range(2):
        response = client.post(
            url + "/wake", json={"enabled": True, "rotate": True, "analyze_events": True}
        )
        token = response.json()["data"]["token"]
        headers = {"Authorization": "Bearer " + token, "Idempotency-Key": "build"}
        assert client.post(url + "/wake/events", headers=headers).status_code == 202
        wait_for(lambda index=index: responder.await_count == index + 1)
        assert client.post(url + "/wake/events", headers=headers).json()["duplicate"]
        wait_for(
            lambda: any(
                m["content"] == "构建通过，等待验收。"
                for m in client.get(url + "/messages").json()["data"]
            )
        )
    msgs = client.get(url + "/messages").json()["data"]
    assert [m["content"] for m in msgs if m["role"] == "assistant"] == ["构建通过，等待验收。"]
    assert len(client.get(base).json()["data"]) == 1


def test_shared_workspace_assignments():
    import pytest

    from flux.core.team.lifecycle import assignments
    from flux.errors import ValidationError

    with pytest.raises(ValidationError, match="重叠"):
        assignments([{"write_paths": ["src/api"]}, {"write_paths": ["src/API/main.py"]}])
    with pytest.raises(ValidationError):
        assignments([{"write_paths": ["../other"]}])
    assert assignments([{"write_paths": ["a.py"]}, {"write_paths": ["b.py"]}]) == [
        ["a.py"],
        ["b.py"],
    ]

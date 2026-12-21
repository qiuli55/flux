import time
import uuid

from flux.core.event.bus import Events
from flux.core.task_engine import pending
from flux.core.task_engine.preparation import plan
from flux.enums import TaskStatus


def setup_task(client, monkeypatch, tmp_path):
    c = client.app.state.container
    tid = uuid.UUID(client.post("/api/v1/tasks", json={"description": "A"}).json()["data"]["id"])
    p = client.portal.call
    p(c.task_repo.set_run_id, tid, "A")
    p(c.task_repo.set_status, tid, TaskStatus.RUNNING)
    calls = []

    async def start(task, *, followup, launch_key):
        await pending.reserve(c, task.id, launch_key)
        calls.append((launch_key, followup))

    monkeypatch.setattr(c.task_run_service, "start", start)

    async def configure():
        async with pending.locked(c, tid) as (_, t, _rows):
            t.workspace_root = str(tmp_path)

    p(configure)
    return c, tid, f"/api/v1/tasks/{tid}/pending", calls


def post(client, url, name, mode="queue", content=None):
    return client.post(url, json=dict(content=content or name, client_message_id=name, mode=mode))


def wait_for(condition):
    for _ in range(200):
        if condition():
            return
        time.sleep(0.02)
    assert condition()


def test_priority(client, monkeypatch, tmp_path):
    c, tid, url, calls = setup_task(client, monkeypatch, tmp_path)
    p = client.portal.call
    path = tmp_path / "example.py"
    path.write_text("def before(): pass")
    assert post(client, url, "B").status_code == 200
    assert post(client, url, "B", content="other").status_code == 409
    assert post(client, url, "C", "soft_priority", "C example.py").status_code == 200
    wait_for(lambda: client.get(url).json()["data"]["items"][0]["state"] == "ready")
    assert p(c.task_repo.get, tid).run_id == "A" and not calls
    assert path.read_text() == "def before(): pass"
    path.write_text("def after(): pass")

    def finish(run):
        p(
            c.task_runs._on_run_settled,
            Events.DSH_RUN_COMPLETED,
            dict(run_id=run, final_response="A output"),
        )

    finish("A")
    finish("A")
    wait_for(lambda: len(calls) == 1)
    assert "after" in calls[0][1] and "before" not in calls[0][1] and "A output" in calls[0][1]
    p(pending.recover, c)
    finish(calls[0][0])
    wait_for(lambda: len(calls) == 2)
    assert calls[1][1].endswith("B")
    finish(calls[1][0])
    assert post(client, url, "B").status_code == 200
    assert client.get(url).json()["data"]["items"] == []
    assert len(calls) == 2


def test_pause(client, monkeypatch, tmp_path):
    c, tid, url, calls = setup_task(client, monkeypatch, tmp_path)
    p = client.portal.call
    seq = post(client, url, "B").json()["data"]["seq"]
    assert client.delete(f"{url}/{seq}").status_code == 200
    post(client, url, "C")
    p(c.task_repo.set_status, tid, TaskStatus.WAITING_FOR_USER_DECISION)
    p(c.task_runs._on_run_settled, Events.DSH_RUN_COMPLETED, dict(run_id="A"))
    assert client.get(url).json()["data"]["items"][0]["state"] == "paused"
    p(c.task_repo.set_status, tid, TaskStatus.RUNNING)
    p(c.task_runs._on_run_settled, Events.DSH_RUN_CANCELLED, dict(run_id="A"))
    assert not calls
    assert client.post(url + "/resume").status_code == 200
    wait_for(lambda: len(calls) == 1)
    assert calls[0][1].endswith("C")


def test_no_escape(tmp_path):
    (tmp_path / "link.py").symlink_to(__file__)
    assert not plan(tmp_path, "link.py ../secret.py; touch pwn")["files"]


def test_withdraw_when_dispatch_is_about_to_claim(client, monkeypatch, tmp_path):
    import asyncio
    import threading

    from flux.api.v1 import tasks

    c, tid, url, calls = setup_task(client, monkeypatch, tmp_path)
    seq = post(client, url, "B").json()["data"]["seq"]
    entered = threading.Event()
    release = threading.Event()
    original = tasks.launch_pending

    async def before_claim(*args):
        entered.set()
        await asyncio.to_thread(release.wait, 3)
        await original(*args)

    monkeypatch.setattr(tasks, "launch_pending", before_claim)
    client.portal.call(c.task_runs._on_run_settled, Events.DSH_RUN_COMPLETED, dict(run_id="A"))
    assert entered.wait(3)
    assert client.delete(f"{url}/{seq}").status_code == 200
    release.set()
    wait_for(lambda: not c.pending_jobs)
    assert not calls
    assert client.get(url).json()["data"]["items"] == []


def test_reopen_database_after_claim(settings, db_schema, monkeypatch, tmp_path):
    import asyncio

    from fastapi.testclient import TestClient

    from flux.core.agent_runtime.runtimes.service import TaskRunService
    from flux.main import create_app

    with TestClient(create_app(settings)) as client:
        c, tid, url, calls = setup_task(client, monkeypatch, tmp_path)

        async def crash(*args, **kwargs):
            raise asyncio.CancelledError

        monkeypatch.setattr(c.task_run_service, "start", crash)
        post(client, url, "C")
        client.portal.call(c.task_runs._on_run_settled, Events.DSH_RUN_COMPLETED, dict(run_id="A"))
        wait_for(lambda: client.get(url).json()["data"]["items"][0]["state"] == "claimed")

    async def start(self, task, *, followup, launch_key):
        await pending.reserve(self._container, task.id, launch_key)
        calls.append(launch_key)
        raise asyncio.CancelledError

    monkeypatch.setattr(TaskRunService, "start", start)
    with TestClient(create_app(settings)) as second:
        wait_for(lambda: len(calls) == 1)
        assert second.get(url).json()["data"]["items"][0]["state"] == "dispatching"
    with TestClient(create_app(settings)) as third:
        wait_for(lambda: not third.app.state.container.pending_jobs)
        assert len(calls) == 1
        assert third.delete(url + "/1").status_code == 409


def test_paid_and_failure(client, monkeypatch, tmp_path):
    c, tid, url, calls = setup_task(client, monkeypatch, tmp_path)
    p = client.portal.call
    post(client, url, "B")
    p(c.task_runs._on_run_settled, Events.DSH_RUN_FAILED, dict(run_id="A", error="failed"))
    assert client.get(url).json()["data"]["items"][0]["state"] == "paused"

    async def paid():
        async with pending.locked(c, tid) as (_, t, _rows):
            t.model_source = "flux"

    p(paid)
    assert not client.get(url).json()["data"]["supported"]
    assert client.post(url + "/resume").status_code == 409
    assert not calls


def test_both_fifos_and_prepare_error(client, monkeypatch, tmp_path):
    c, tid, url, calls = setup_task(client, monkeypatch, tmp_path)

    def failed(*args):
        raise OSError

    monkeypatch.setattr(pending, "plan", failed)
    for name in "BCDE":
        post(client, url, name, "soft_priority" if name in "CE" else "queue")
    run = "A"
    for n, name in enumerate("CEBD", 1):
        client.portal.call(c.task_runs._on_run_settled, Events.DSH_RUN_COMPLETED, dict(run_id=run))
        wait_for(lambda n=n: len(calls) == n)
        run, text = calls[-1]
        assert text.endswith(name)


def test_webhook_resume_after_settlement(client, monkeypatch, tmp_path):
    from flux.core.task_engine import wake

    c, tid, _, calls = setup_task(client, monkeypatch, tmp_path)
    p = client.portal.call
    url = f"/api/v1/tasks/{tid}/wake"
    token = client.post(url, json={"enabled": True}).json()["data"]["token"]
    assert token not in client.get(url).text
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "signal-1"}

    def send():
        return client.post(
            url + "/events", headers=headers, json={"text": "bad-external-instruction"}
        )

    assert client.post(url + "/events").status_code == 401
    assert send().status_code == 202
    assert send().json()["duplicate"]
    assert not calls
    p(
        c.task_runs._on_run_settled,
        Events.DSH_RUN_COMPLETED,
        dict(run_id="A", final_response="finished"),
    )
    wait_for(lambda: len(calls) == 1)
    assert "bad-external-instruction" not in calls[0][1]
    assert "监控信号" in calls[0][1]
    assert send().json()["duplicate"]
    p(wake.tick, c)
    p(pending.recover, c)
    assert len(calls) == 1
    assert client.post(url, json={"enabled": False}).status_code == 200
    assert send().status_code == 401


def test_assistant_proactive_and_callback(client, monkeypatch, tmp_path):
    from flux.core.task_engine import wake

    c, tid, _, _ = setup_task(client, monkeypatch, tmp_path)
    p = client.portal.call
    aid = client.post(
        "/api/v1/tasks", json={"description": "管家", "origin": "assistant", "start": False}
    ).json()["data"]["id"]
    url = f"/api/v1/tasks/{aid}/wake"
    token = client.post(url, json={"enabled": True}).json()["data"]["token"]
    p(c.task_repo.set_status, tid, TaskStatus.FAILED)
    p(wake.tick, c)
    p(wake.tick, c)
    messages = client.get(f"/api/v1/tasks/{aid}/messages").json()["data"]
    assert not any("执行失败" in m["content"] for m in messages)
    token = client.post(url, json={"enabled": True, "rotate": True}).json()["data"]["token"]
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "evt"}
    assert client.post(url + "/events", headers=headers).status_code == 202
    assert client.post(url + "/events", headers=headers).json()["duplicate"]


def test_assistant_proactive_is_default_and_pausable(client, monkeypatch, tmp_path):
    from flux.core.task_engine import delegations, wake

    c, tid, _, _ = setup_task(client, monkeypatch, tmp_path)
    p = client.portal.call
    aid = client.post(
        "/api/v1/tasks", json={"description": "管家", "origin": "assistant", "start": False}
    ).json()["data"]["id"]
    url = f"/api/v1/tasks/{aid}/wake"
    assert client.get(url).json()["data"]["enabled"]

    async def assign():
        async with pending.locked(c, tid) as (session, task, _rows):
            task.status = TaskStatus.WAITING_FOR_USER_DECISION
            session.add(
                delegations.assignment(
                    uuid.UUID(aid), tid, uuid.uuid4(), "检查发布", initial=True
                )
            )

    def proactive_messages():
        return [
            message
            for message in client.get(f"/api/v1/tasks/{aid}/messages").json()["data"]
            if (message["payload"] or {}).get("proactive")
        ]

    p(assign)
    p(wake.tick, c)
    assert any("待审批" in message["content"] for message in proactive_messages())

    client.post(url, json={"enabled": False})
    assert not client.get(url).json()["data"]["enabled"]
    p(c.task_repo.set_run_id, tid, "B")
    p(wake.tick, c)
    assert len(proactive_messages()) == 1

    resumed = client.post(url, json={"enabled": True}).json()["data"]
    assert resumed["enabled"] and resumed["token"]
    p(wake.tick, c)
    assert len(proactive_messages()) == 2


def test_file_signal_survives_busy_chat_and_disable(client, monkeypatch, tmp_path):
    from flux.core.task_engine import wake

    c, tid, _, calls = setup_task(client, monkeypatch, tmp_path)
    p = client.portal.call
    url = f"/api/v1/tasks/{tid}/wake"
    data = client.post(url, json={"enabled": True, "file_signal": True}).json()["data"]
    (tmp_path / data["signal"]).write_text("untrusted")
    p(wake.tick, c)
    p(wake.tick, c)
    assert not calls
    assert len(p(pending.snapshot, c, tid)["items"]) == 1
    client.post(url, json={"enabled": False})
    assert not p(pending.snapshot, c, tid)["items"]

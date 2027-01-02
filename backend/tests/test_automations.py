"""自动化（R6）：独立会话、调度、启动对账、权限边界与删除语义。"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from flux.core.automations import AutomationService, compute_next_run
from flux.core.automations.scheduler import parse_timezone
from flux.core.task_engine.approvals import raise_approval
from flux.enums import AutomationRunStatus, TaskOrigin, TaskStatus
from flux.errors import PermissionDeniedError, ValidationError

PREFIX = "/api/v1"


def _container(client: TestClient):
    return client.app.state.container


def _fake_runner(container, status: TaskStatus = TaskStatus.COMPLETED):
    async def run(task):
        await container.task_repo.set_status(task.id, status)

    return run


def _create(client: TestClient, **body) -> dict:
    payload = {
        "name": "每日检查",
        "agent": "dsh",
        "prompt": "检查依赖",
        "working_directory": "",
        "trigger": "manual",
        "enabled": True,
        "permission_mode": "normal",
        **body,
    }
    response = client.post(f"{PREFIX}/automations", json=payload)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _wait_run(client: TestClient, automation_id: str, *, terminal: bool = True) -> dict:
    deadline = time.time() + 5
    latest: dict = {}
    while time.time() < deadline:
        rows = client.get(f"{PREFIX}/automations/{automation_id}/runs").json()["data"]
        if rows:
            latest = rows[0]
            if not terminal or latest["status"] != "running":
                return latest
        time.sleep(0.03)
    return latest


def test_manual_automation_runs_in_a_new_independent_session(client: TestClient) -> None:
    item = _create(client, name="手动审计")
    assert item["trigger"] == "manual"
    assert item["permission_mode"] == "normal"
    assert client.get(f"{PREFIX}/automations").json()["data"][0]["id"] == item["id"]

    container = _container(client)
    container.automations.run_task = _fake_runner(container)
    response = client.post(f"{PREFIX}/automations/{item['id']}/run")
    assert response.status_code == 200, response.text
    run = response.json()["data"]
    assert run["status"] == "running"
    assert run["task_id"]

    task = client.get(f"{PREFIX}/tasks/{run['task_id']}").json()["data"]
    assert task["origin"] == TaskOrigin.AUTOMATION.value
    assert task["permission_mode"] == "normal"
    assert task["automation_id"] == item["id"]
    # 新会话不带旧上下文：没有 summary 消息，任务 id 与上次不同。
    messages = client.get(f"{PREFIX}/tasks/{run['task_id']}/messages").json()["data"]
    assert not any(message["kind"] == "summary" for message in messages)

    finished = _wait_run(client, item["id"])
    assert finished["status"] == "succeeded"
    assert finished["task_id"] == run["task_id"]

    # 第二次立即运行：仍是全新任务，不复用 task id。
    container.automations.run_task = _fake_runner(container)
    second = client.post(f"{PREFIX}/automations/{item['id']}/run").json()["data"]
    assert second["task_id"] != run["task_id"]


def test_weekday_schedule_sets_next_run_and_disabled_tick_does_not_run(
    client: TestClient,
) -> None:
    item = _create(
        client,
        trigger="scheduled",
        schedule={"kind": "weekdays", "time": "09:30"},
        timezone="Asia/Shanghai",
    )
    assert item["next_run_at"]
    assert item["timezone"] == "Asia/Shanghai"

    container = _container(client)
    container.automations.run_task = _fake_runner(container)

    # 停用后即使 next_run_at 已过期，tick 也不跑；停用仍可立即运行。
    asyncio.run(
        container.automation_repo.update(
            uuid.UUID(item["id"]),
            enabled=False,
            next_run_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
    )

    async def tick_only() -> int:
        return await container.automation_scheduler.tick()

    assert asyncio.run(tick_only()) == 0
    immediate = client.post(f"{PREFIX}/automations/{item['id']}/run")
    assert immediate.status_code == 200
    assert immediate.json()["data"]["task_id"]


def test_tick_runs_enabled_due_automation(client: TestClient) -> None:
    item = _create(
        client,
        trigger="scheduled",
        schedule={"kind": "daily", "time": "08:00"},
        timezone="UTC",
    )
    container = _container(client)
    container.automations.run_task = _fake_runner(container)
    asyncio.run(
        container.automation_repo.update(
            uuid.UUID(item["id"]),
            next_run_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
    )

    async def drive() -> int:
        handled = await container.automation_scheduler.tick()
        await container.automations.drain()
        return handled

    assert asyncio.run(drive()) == 1
    rows = client.get(f"{PREFIX}/automations/{item['id']}/runs").json()["data"]
    assert rows[0]["task_id"]
    updated = client.get(f"{PREFIX}/automations/{item['id']}").json()["data"]
    assert updated["next_run_at"]
    assert datetime.fromisoformat(updated["next_run_at"]) > datetime.now(timezone.utc)


async def test_aclose_cancels_background_execution_before_engine_dispose() -> None:
    """服务关闭必须取消并等待自己起的后台任务，不能留给已关闭的事件循环。

    这正是 CI 里 aiosqlite `Event loop is closed` / 连接 GC 告警的根因：后台
    `_execute` 任务在容器 dispose、事件循环关闭之后仍在写库。
    """
    started = asyncio.Event()

    async def slow(_task) -> None:  # noqa: ANN001
        started.set()
        await asyncio.Event().wait()

    service = AutomationService(
        session_factory=None,  # type: ignore[arg-type]
        agents=None,
        task_repo=None,  # type: ignore[arg-type]
        capabilities=None,  # type: ignore[arg-type]
        run_repository=None,  # type: ignore[arg-type]
        run_task=slow,
    )
    task = SimpleNamespace(id=uuid.uuid4())
    history = SimpleNamespace(id=uuid.uuid4(), automation_id=uuid.uuid4())
    background = asyncio.create_task(service._execute(task, history))  # noqa: SLF001
    service._background.add(background)  # noqa: SLF001

    await started.wait()
    assert not background.done()

    await service.aclose()

    assert background.done()
    assert service._background == set()  # noqa: SLF001


def test_aclose_tolerates_background_task_on_closed_loop() -> None:
    """dispose 可能在新 loop 里执行：别的（已关闭）loop 上的任务不能让关闭失败。

    这是跨 loop 的**不得已兜底**：任务属于已经关闭的 loop，既不能 await，也不能
    再确认它是否结束，只能跳过。`container` / `apply_container` 夹具已改成在同一个
    事件循环上 ``await instance.dispose()``，正常路径不应再产生这种任务；这里只锁
    「不抛异常、清空集合、关闭标志生效」，不把「任务仍未结束」当成成功标准。
    """
    closed_loop = asyncio.new_event_loop()
    closed_loop.close()

    class _ClosedLoopTask:
        def __init__(self) -> None:
            self.cancel_requested = False

        def done(self) -> bool:
            return False

        def get_loop(self):
            return closed_loop

        def cancel(self) -> None:
            self.cancel_requested = True

    service = AutomationService(
        session_factory=None,  # type: ignore[arg-type]
        agents=None,
        task_repo=None,  # type: ignore[arg-type]
        capabilities=None,  # type: ignore[arg-type]
        run_repository=None,  # type: ignore[arg-type]
        run_task=None,
    )
    task = _ClosedLoopTask()
    service._background.add(task)  # type: ignore[arg-type]  # noqa: SLF001

    # 新 loop 里调 aclose：不抛异常、集合清空、关闭标志生效即可。
    asyncio.run(service.aclose())

    assert service._background == set()  # noqa: SLF001
    assert service._closed is True  # noqa: SLF001
    # loop 已关闭，不能再线程安全地投递 cancel；跳过是预期行为。
    assert task.cancel_requested is False


async def test_aclose_returns_near_timeout_when_cancellation_is_slow() -> None:
    """后台任务在 CancelledError 里继续 await 时，aclose 不能无限等待。"""
    started = asyncio.Event()
    release = asyncio.Event()

    async def stubborn(_task) -> None:  # noqa: ANN001
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            # 故意拖延取消处理：模拟忽略取消 / 收尾很慢的执行器。
            await release.wait()
            raise

    service = AutomationService(
        session_factory=None,  # type: ignore[arg-type]
        agents=None,
        task_repo=None,  # type: ignore[arg-type]
        capabilities=None,  # type: ignore[arg-type]
        run_repository=None,  # type: ignore[arg-type]
        run_task=stubborn,
    )
    task = SimpleNamespace(id=uuid.uuid4())
    history = SimpleNamespace(id=uuid.uuid4(), automation_id=uuid.uuid4())
    background = asyncio.create_task(service._execute(task, history))  # noqa: SLF001
    service._background.add(background)  # noqa: SLF001
    await started.wait()

    began = time.monotonic()
    await service.aclose(timeout=0.05)
    elapsed = time.monotonic() - began

    # 只验证「超时附近返回」这个目标；不把「后台任务仍未结束」当成成功标准。
    assert elapsed < 1.0
    assert service._background == set()  # noqa: SLF001
    assert service._closed is True  # noqa: SLF001

    # 放行后任务按取消收尾，避免测试结束时留下 pending task。
    release.set()
    await asyncio.gather(background, return_exceptions=True)
    assert background.cancelled()


async def test_start_after_close_does_not_spawn_background_task() -> None:
    """服务关闭后，_start 不得再 create_task 或往 _background 里加任务。"""
    called = False

    async def runner(_task) -> None:  # noqa: ANN001
        nonlocal called
        called = True

    service = AutomationService(
        session_factory=None,  # type: ignore[arg-type]
        agents=None,
        task_repo=None,  # type: ignore[arg-type]
        capabilities=None,  # type: ignore[arg-type]
        run_repository=None,  # type: ignore[arg-type]
        run_task=runner,
    )
    await service.aclose()

    with pytest.raises(ValidationError) as excinfo:
        await service._start(SimpleNamespace(id=uuid.uuid4()), trigger="manual")  # noqa: SLF001

    assert "已关闭" in excinfo.value.message
    assert service._background == set()  # noqa: SLF001
    assert called is False


async def test_execute_marks_history_and_task_failed_when_cancelled() -> None:
    """取消后台执行：自动化历史与任务都收成 FAILED（原因「已取消」），并重新抛出取消。"""
    started = asyncio.Event()

    class _Runs:
        def __init__(self) -> None:
            self.updates: list[tuple[object, dict]] = []

        async def update_run(self, run_id, **fields):  # noqa: ANN001, ANN202
            self.updates.append((run_id, fields))

    class _Tasks:
        def __init__(self) -> None:
            self.status = TaskStatus.RUNNING

        async def get(self, task_id):  # noqa: ANN001, ANN202
            return SimpleNamespace(id=task_id, status=self.status.value)

        async def set_status(self, task_id, status):  # noqa: ANN001, ANN202
            self.status = status
            return SimpleNamespace(id=task_id, status=status.value)

    async def hanging(_task) -> None:  # noqa: ANN001
        started.set()
        await asyncio.Event().wait()

    runs = _Runs()
    tasks = _Tasks()
    service = AutomationService(
        session_factory=None,  # type: ignore[arg-type]
        agents=None,
        task_repo=tasks,  # type: ignore[arg-type]
        capabilities=None,  # type: ignore[arg-type]
        run_repository=None,  # type: ignore[arg-type]
        run_task=hanging,
    )
    service._repository = runs  # type: ignore[assignment]  # noqa: SLF001
    task = SimpleNamespace(id=uuid.uuid4())
    history = SimpleNamespace(id=uuid.uuid4(), automation_id=uuid.uuid4())

    execution = asyncio.create_task(service._execute(task, history))  # noqa: SLF001
    await started.wait()
    execution.cancel()
    with pytest.raises(asyncio.CancelledError):
        await execution

    assert execution.cancelled()
    assert runs.updates, "取消后必须把自动化历史收成失败"
    _, fields = runs.updates[-1]
    assert fields["status"] == AutomationRunStatus.FAILED.value
    assert fields["reason"] == "已取消"
    assert fields["finished_at"] is not None
    assert tasks.status is TaskStatus.FAILED


async def test_cancelled_execution_still_completes_failure_marking() -> None:
    """取消收尾用 shield 保护：标记写库期间再次取消，也不能把标记一起取消。"""
    started = asyncio.Event()

    class _Runs:
        def __init__(self) -> None:
            self.updates: list[tuple[object, dict]] = []
            self.entered = asyncio.Event()
            self.release = asyncio.Event()
            self.done = asyncio.Event()

        async def update_run(self, run_id, **fields):  # noqa: ANN001, ANN202
            self.entered.set()
            await self.release.wait()
            self.updates.append((run_id, fields))
            self.done.set()

    class _Tasks:
        def __init__(self) -> None:
            self.status = TaskStatus.RUNNING
            self.marked = asyncio.Event()

        async def get(self, task_id):  # noqa: ANN001, ANN202
            return SimpleNamespace(id=task_id, status=self.status.value)

        async def set_status(self, task_id, status):  # noqa: ANN001, ANN202
            self.status = status
            self.marked.set()

    async def hanging(_task) -> None:  # noqa: ANN001
        started.set()
        await asyncio.Event().wait()

    runs = _Runs()
    tasks = _Tasks()
    service = AutomationService(
        session_factory=None,  # type: ignore[arg-type]
        agents=None,
        task_repo=tasks,  # type: ignore[arg-type]
        capabilities=None,  # type: ignore[arg-type]
        run_repository=None,  # type: ignore[arg-type]
        run_task=hanging,
    )
    service._repository = runs  # type: ignore[assignment]  # noqa: SLF001
    task = SimpleNamespace(id=uuid.uuid4())
    history = SimpleNamespace(id=uuid.uuid4(), automation_id=uuid.uuid4())

    execution = asyncio.create_task(service._execute(task, history))  # noqa: SLF001
    await started.wait()
    execution.cancel()
    # 第一次取消后进入失败标记；此时再取消一次，shield 必须保护写库不被中断。
    await runs.entered.wait()
    execution.cancel()
    with pytest.raises(asyncio.CancelledError):
        await execution

    runs.release.set()
    await runs.done.wait()
    await tasks.marked.wait()

    assert runs.updates
    _, fields = runs.updates[-1]
    assert fields["status"] == AutomationRunStatus.FAILED.value
    assert fields["reason"] == "已取消"
    assert tasks.status is TaskStatus.FAILED


def test_previous_running_run_is_skipped_without_overlap(client: TestClient) -> None:
    item = _create(client)
    container = _container(client)
    asyncio.run(
        container.automation_repo.create_run(
            automation_id=uuid.UUID(item["id"]),
            status=AutomationRunStatus.RUNNING.value,
            task_id=None,
            trigger="manual",
        )
    )
    response = client.post(f"{PREFIX}/automations/{item['id']}/run")
    assert response.status_code == 200
    record = response.json()["data"]
    assert record["status"] == "skipped"
    assert "上一轮仍在运行" in record["reason"]
    assert record["task_id"] is None
    # 没有并行开出新的任务。
    assert client.get(f"{PREFIX}/tasks").json()["data"] == []


def test_startup_reconcile_does_not_replay_every_missed_tick(client: TestClient) -> None:
    item = _create(
        client,
        trigger="scheduled",
        schedule={"kind": "daily", "time": "07:00"},
        timezone="UTC",
    )
    container = _container(client)
    old = datetime.now(timezone.utc) - timedelta(days=3)
    asyncio.run(container.automation_repo.update(uuid.UUID(item["id"]), next_run_at=old))

    async def reconcile() -> int:
        return await container.automation_scheduler.on_startup_reconcile()

    assert asyncio.run(reconcile()) == 1
    rows = client.get(f"{PREFIX}/automations/{item['id']}/runs").json()["data"]
    assert len(rows) == 1
    assert rows[0]["status"] == "skipped"
    assert rows[0]["reason"] == "后端不在线，未执行"
    updated = client.get(f"{PREFIX}/automations/{item['id']}").json()["data"]
    assert datetime.fromisoformat(updated["next_run_at"]) > datetime.now(timezone.utc)
    # 列表里能看出最近一次跳过的原因。
    assert updated["latest_run"]["reason"] == "后端不在线，未执行"


def test_startup_reconcile_settles_stale_running_history(client: TestClient) -> None:
    """进程重启后残留的 running 历史与任务都要收口为失败，且不影响原有跳过逻辑。"""
    item = _create(
        client,
        trigger="scheduled",
        schedule={"kind": "daily", "time": "07:00"},
        timezone="UTC",
    )
    container = _container(client)
    created = client.post(
        f"{PREFIX}/tasks", json={"description": "重启前还在跑", "start": False}
    ).json()["data"]
    task_id = uuid.UUID(created["id"])

    async def seed():
        await container.task_repo.set_status(task_id, TaskStatus.RUNNING)
        run = await container.automation_repo.create_run(
            automation_id=uuid.UUID(item["id"]),
            status=AutomationRunStatus.RUNNING.value,
            task_id=task_id,
            trigger="manual",
        )
        # 同时造一条已过期的 next_run，验证原有「不补跑、记跳过」行为仍在。
        await container.automation_repo.update(
            uuid.UUID(item["id"]),
            next_run_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
        return run.id

    stale_run_id = asyncio.run(seed())

    async def reconcile() -> int:
        return await container.automation_scheduler.on_startup_reconcile()

    assert asyncio.run(reconcile()) == 1

    runs = client.get(f"{PREFIX}/automations/{item['id']}/runs").json()["data"]
    stale = next(row for row in runs if row["id"] == str(stale_run_id))
    assert stale["status"] == "failed"
    assert stale["reason"] == "服务重启中断"
    assert stale["finished_at"]
    assert any(row["status"] == "skipped" and row["reason"] == "后端不在线，未执行" for row in runs)
    task = client.get(f"{PREFIX}/tasks/{created['id']}").json()["data"]
    assert task["status"] == "failed"


def test_permission_defaults_to_normal_and_runs_with_saved_mode(client: TestClient) -> None:
    normal = _create(client)
    assert normal["permission_mode"] == "normal"
    unattended = _create(client, name="无人值守", permission_mode="unattended")
    assert unattended["permission_mode"] == "unattended"

    container = _container(client)
    container.automations.run_task = _fake_runner(container)
    normal_run = client.post(f"{PREFIX}/automations/{normal['id']}/run").json()["data"]
    unattended_run = client.post(f"{PREFIX}/automations/{unattended['id']}/run").json()["data"]
    normal_task = client.get(f"{PREFIX}/tasks/{normal_run['task_id']}").json()["data"]
    unattended_task = client.get(f"{PREFIX}/tasks/{unattended_run['task_id']}").json()["data"]
    assert normal_task["permission_mode"] == "normal"
    assert unattended_task["permission_mode"] == "unattended"


def test_automation_task_cannot_raise_permission_or_hang_for_approval(
    client: TestClient,
) -> None:
    item = _create(client)
    container = _container(client)
    container.automations.run_task = _fake_runner(container)
    run = client.post(f"{PREFIX}/automations/{item['id']}/run").json()["data"]
    task_id = run["task_id"]

    promoted = client.post(f"{PREFIX}/tasks/{task_id}/permission-mode", json={"mode": "full"})
    assert promoted.status_code == 403
    assert promoted.json()["code"] == "automation_permission_exceeded"
    message = promoted.json()["message"]
    assert "不能高于" in message
    # 用户可见文案用中文权限标签，不直接暴露机器值（如 normal）。
    assert "正常" in message
    assert "normal" not in message

    with pytest.raises(PermissionDeniedError) as excinfo:
        asyncio.run(
            raise_approval(
                container,
                task_id=uuid.UUID(task_id),
                run_id=None,
                kind="high_risk_command",
                title="高风险命令",
                detail="rm -rf",
                meta={},
            )
        )
    assert "自动化任务不会等待人工审批" in excinfo.value.message


def test_delete_soft_deletes_and_stops_scheduling_but_keeps_history(
    client: TestClient,
) -> None:
    item = _create(client, trigger="scheduled", schedule={"kind": "daily", "time": "06:00"})
    container = _container(client)
    container.automations.run_task = _fake_runner(container)
    run = client.post(f"{PREFIX}/automations/{item['id']}/run").json()["data"]
    _wait_run(client, item["id"])

    deleted = client.delete(f"{PREFIX}/automations/{item['id']}")
    assert deleted.status_code == 200
    assert deleted.json()["data"]["deleted"] is True
    assert client.get(f"{PREFIX}/automations").json()["data"] == []
    assert client.get(f"{PREFIX}/automations/{item['id']}").status_code == 404
    # 历史保留，且关联 task 仍可打开。
    runs = client.get(f"{PREFIX}/automations/{item['id']}/runs").json()["data"]
    assert runs and runs[0]["task_id"] == run["task_id"]
    assert client.get(f"{PREFIX}/tasks/{run['task_id']}").status_code == 200

    async def tick() -> int:
        return await container.automation_scheduler.tick()

    assert asyncio.run(tick()) == 0


def test_timezone_is_stored_and_next_run_uses_it() -> None:
    # 合法 IANA 名（含 UTC）在无系统时区库的平台（如官方 Windows runner）也应可解析。
    assert parse_timezone("UTC").key == "UTC"
    assert parse_timezone("Asia/Shanghai").key == "Asia/Shanghai"
    now = datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc)  # 上海 10:00
    nxt = compute_next_run({"kind": "daily", "time": "09:00"}, "Asia/Shanghai", now=now)
    assert nxt is not None
    local = nxt.astimezone(timezone(timedelta(hours=8)))
    assert local.hour == 9 and local.minute == 0
    # 上海今天 09:00 已过，下一次是明天。
    assert local.date() > now.astimezone(timezone(timedelta(hours=8))).date()


def test_automation_api_validates_trigger_and_working_directory(client: TestClient) -> None:
    missing_schedule = client.post(
        f"{PREFIX}/automations",
        json={
            "name": "缺规则",
            "agent": "dsh",
            "prompt": "x",
            "trigger": "scheduled",
            "permission_mode": "normal",
        },
    )
    assert missing_schedule.status_code == 422
    assert "schedule" in missing_schedule.json()["message"]

    missing_dir = client.post(
        f"{PREFIX}/automations",
        json={
            "name": "目录不存在",
            "agent": "dsh",
            "prompt": "x",
            "working_directory": "/definitely/not/here",
            "trigger": "manual",
            "permission_mode": "normal",
        },
    )
    assert missing_dir.status_code == 422
    assert "工作目录" in missing_dir.json()["message"]

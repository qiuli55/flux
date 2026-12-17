"""团队模式：子 Agent 池配置、对话开关、派活与汇总。"""

from __future__ import annotations

import asyncio
import inspect
import uuid
from types import SimpleNamespace

import pytest

from flux.enums import TaskStatus


def _agent_id() -> str:
    return str(uuid.uuid4())


async def _wait_until(predicate, timeout: float = 2.0) -> bool:
    """后台调度（名额/汇总）是异步的，测试里轮询到条件成立或超时。

    `predicate` 可以是同步或异步可调用对象：异步谓词会被真正 await（曾经有调用方
    传了 async def，协程对象恒为真值，条件其实从未被检查，还留下未 await 的告警）。
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout

    async def _check() -> bool:
        result = predicate()
        if inspect.isawaitable(result):
            result = await result
        return bool(result)

    while loop.time() < deadline:
        if await _check():
            return True
        await asyncio.sleep(0.01)
    return await _check()


async def test_team_settings_defaults_and_validation(container):
    settings = await container.team.settings()
    assert settings.members == []
    assert settings.max_parallel == 4

    updated = await container.team.update_settings(
        members=[{"agent_id": _agent_id(), "model": "gpt-5.5", "label": "研究员", "enabled": True}],
        max_parallel=99,
    )
    assert len(updated.members) == 1
    assert updated.max_parallel == 8  # 封顶 8
    assert updated.members[0]["model"] == "gpt-5.5"

    with pytest.raises(Exception, match="必须选择 Agent"):
        await container.team.update_settings(members=[{"agent_id": ""}], max_parallel=2)
    with pytest.raises(Exception, match="必须是整数"):
        await container.team.update_settings(members=[], max_parallel="many")


async def test_team_mode_toggle_persists(container):
    task = await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="对话",
        priority=0,
        project_id=None,
        agent_id=None,
    )
    assert task.team_mode is False

    on = await container.task_repo.set_team_mode(task.id, True)
    assert on.team_mode is True
    assert (await container.task_repo.get(task.id)).team_mode is True

    off = await container.task_repo.set_team_mode(task.id, False)
    assert off.team_mode is False


def test_team_mode_api_accepts_string_task_id(client):
    """回归：路径里的 task_id 是字符串，仓储层要求 UUID，不能再 500。"""
    created = client.post(
        "/api/v1/tasks",
        json={"description": "团队开关回归", "project_id": None, "start": False},
    )
    assert created.status_code == 200, created.text
    task_id = created.json()["data"]["id"]

    on = client.post(f"/api/v1/team/tasks/{task_id}/team-mode", json={"enabled": True})
    assert on.status_code == 200, on.text
    assert on.json()["data"]["team_mode"] is True

    off = client.post(f"/api/v1/team/tasks/{task_id}/team-mode", json={"enabled": False})
    assert off.status_code == 200, off.text
    assert off.json()["data"]["team_mode"] is False

    missing = client.post("/api/v1/team/tasks/not-a-uuid/team-mode", json={"enabled": True})
    assert missing.status_code != 500


async def test_spawn_requires_members_and_creates_child_tasks(container, monkeypatch):
    parent = await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="父对话",
        priority=0,
        project_id=None,
        agent_id=None,
    )
    await container.task_repo.set_team_mode(parent.id, True)

    with pytest.raises(Exception, match="还没有配置子 Agent"):
        await container.team.spawn(
            container=container,
            parent_task=parent,
            subtasks=[{"title": "A", "instruction": "做 A"}],
        )

    agent = _agent_id()
    await container.team.update_settings(
        members=[
            {"agent_id": agent, "model": "m1", "label": "甲", "enabled": True},
            {"agent_id": _agent_id(), "model": "m2", "label": "乙", "enabled": False},
        ],
        max_parallel=2,
    )

    started: list[object] = []

    async def fake_start(task, **_kwargs):
        started.append(task)
        return SimpleNamespace(task=task, run={})

    monkeypatch.setattr(container.task_run_service, "start", fake_start)

    async def no_monitor(*_args, **_kwargs):
        return None

    monkeypatch.setattr(container.team, "_monitor", no_monitor)

    job = await container.team.spawn(
        container=container,
        parent_task=parent,
        subtasks=[
            {"title": "调研", "instruction": "查资料"},
            {"title": "整理", "instruction": "写摘要"},
        ],
    )
    assert job.status == "running"
    assert len(job.members) == 2
    # 关闭的成员不参与：两个子任务都派给同一个启用的成员
    assert {m["agent_id"] for m in job.members} == {agent}
    assert await _wait_until(lambda: len(started) == 2)

    child_ids = [uuid.UUID(str(m["task_id"])) for m in job.members]
    for child_id in child_ids:
        child = await container.task_repo.get(child_id)
        assert child is not None
        assert child.status == TaskStatus.PENDING


async def test_monitor_verify_appends_verdict(container, monkeypatch):
    parent = await container.task_repo.create(
        task_id=uuid.uuid4(), description="父对话", priority=0, project_id=None, agent_id=None
    )
    child = await container.task_repo.create(
        task_id=uuid.uuid4(), description="子任务", priority=0, project_id=None, agent_id=None
    )
    await container.task_repo.set_status(child.id, TaskStatus.COMPLETED)
    from flux.core.task_engine.repository import MessageDraft

    await container.task_repo.add_messages(
        child.id, [MessageDraft(role="assistant", content="结论", kind="text")]
    )
    from flux.models.team import TeamJob

    async with container.session_factory() as session:
        row = TeamJob(
            id=uuid.uuid4(),
            parent_task_id=parent.id,
            status="running",
            verify=True,
            members=[{"task_id": str(child.id), "label": "甲", "model": "m1"}],
        )
        session.add(row)
        await session.commit()
        job_id = row.id

    async def fake_verifier(_container, _job, _summary):
        return "通过"

    monkeypatch.setattr(container.team, "_run_verifier", fake_verifier)
    await container.team._monitor(container, job_id)
    stored = await container.team.job(job_id)
    assert stored.status == "completed"
    assert stored.verdict == "通过"
    assert "验证意见" in (stored.summary or "")
    assert "通过" in stored.summary


async def test_monitor_negative_verdict_marks_job_failed(container, monkeypatch):
    """回归：执行完成 ≠ 复核通过；verifier 给否定结论时 job 应标记 failed。"""
    parent = await container.task_repo.create(
        task_id=uuid.uuid4(), description="父对话", priority=0, project_id=None, agent_id=None
    )
    child = await container.task_repo.create(
        task_id=uuid.uuid4(), description="子任务", priority=0, project_id=None, agent_id=None
    )
    await container.task_repo.set_status(child.id, TaskStatus.COMPLETED)
    from flux.core.task_engine.repository import MessageDraft

    await container.task_repo.add_messages(
        child.id, [MessageDraft(role="assistant", content="结论", kind="text")]
    )
    from flux.models.team import TeamJob

    async with container.session_factory() as session:
        row = TeamJob(
            id=uuid.uuid4(),
            parent_task_id=parent.id,
            status="running",
            verify=True,
            members=[{"task_id": str(child.id), "label": "甲", "model": "m1"}],
        )
        session.add(row)
        await session.commit()
        job_id = row.id

    async def fake_verifier(_container, _job, _summary):
        return "不通过：结论与目标不一致"

    monkeypatch.setattr(container.team, "_run_verifier", fake_verifier)
    await container.team._monitor(container, job_id)
    stored = await container.team.job(job_id)
    assert stored.status == "failed"
    assert stored.verdict == "不通过：结论与目标不一致"


async def test_spawn_max_parallel_holds_slot_until_terminal(container, monkeypatch):
    """回归：并发名额必须持有到 worker 终态，max_parallel=1 时同时只有一个在跑。"""
    parent = await container.task_repo.create(
        task_id=uuid.uuid4(), description="父对话", priority=0, project_id=None, agent_id=None
    )
    await container.task_repo.set_team_mode(parent.id, True)
    await container.team.update_settings(
        members=[{"agent_id": str(uuid.uuid4()), "model": "m1", "label": "甲", "enabled": True}],
        max_parallel=1,
    )
    started: list[str] = []

    async def fake_start(task, **_kwargs):
        started.append(str(task.id))
        await container.task_repo.set_status(task.id, TaskStatus.RUNNING)
        return SimpleNamespace(task=task, run={})

    async def no_monitor(*_args, **_kwargs):
        return None

    monkeypatch.setattr(container.task_run_service, "start", fake_start)
    monkeypatch.setattr(container.team, "_monitor", no_monitor)
    await container.team.spawn(
        container=container,
        parent_task=parent,
        subtasks=[{"title": f"T{i}", "instruction": "做"} for i in range(3)],
    )

    assert await _wait_until(lambda: len(started) == 1)
    await asyncio.sleep(0.05)
    # 第一个还在运行：名额未释放，后面的不能启动
    assert len(started) == 1
    await container.task_repo.set_status(uuid.UUID(started[0]), TaskStatus.COMPLETED)
    assert await _wait_until(lambda: len(started) == 2)
    await asyncio.sleep(0.05)
    assert len(started) == 2
    await container.task_repo.set_status(uuid.UUID(started[1]), TaskStatus.FAILED)
    assert await _wait_until(lambda: len(started) == 3)


async def test_spawn_start_failure_marks_child_failed(container, monkeypatch):
    """回归：启动失败不能静默——子任务标记失败，看板与汇总都能看到原因。"""
    parent = await container.task_repo.create(
        task_id=uuid.uuid4(), description="父对话", priority=0, project_id=None, agent_id=None
    )
    await container.task_repo.set_team_mode(parent.id, True)
    await container.team.update_settings(
        members=[{"agent_id": str(uuid.uuid4()), "model": "m1", "label": "甲", "enabled": True}],
        max_parallel=2,
    )

    async def boom(*_args, **_kwargs):
        raise RuntimeError("runtime 不可用")

    async def no_monitor(*_args, **_kwargs):
        return None

    monkeypatch.setattr(container.task_run_service, "start", boom)
    monkeypatch.setattr(container.team, "_monitor", no_monitor)
    job = await container.team.spawn(
        container=container, parent_task=parent, subtasks=[{"title": "A", "instruction": "做"}]
    )
    child_id = uuid.UUID(job.members[0]["task_id"])

    async def failed() -> bool:
        child = await container.task_repo.get(child_id)
        return child.status == TaskStatus.FAILED

    # 子任务真的进入失败态才算通过：轮询到 TaskStatus.FAILED，不靠 sleep 猜
    assert await _wait_until(failed)
    child = await container.task_repo.get(child_id)
    assert child.status == TaskStatus.FAILED


async def test_parallel_limit_is_global_across_jobs(container, monkeypatch):
    """T1：并发名额是全后端共享的，两个 Job 同时到达时峰值仍受 max_parallel 约束。"""
    parent = await container.task_repo.create(
        task_id=uuid.uuid4(), description="父对话", priority=0, project_id=None, agent_id=None
    )
    await container.task_repo.set_team_mode(parent.id, True)
    await container.team.update_settings(
        members=[{"agent_id": str(uuid.uuid4()), "model": "m1", "label": "甲", "enabled": True}],
        max_parallel=1,
    )
    started: list[str] = []

    async def fake_start(task, **_kwargs):
        started.append(str(task.id))
        await container.task_repo.set_status(task.id, TaskStatus.RUNNING)
        return SimpleNamespace(task=task, run={})

    async def no_monitor(*_args, **_kwargs):
        return None

    monkeypatch.setattr(container.task_run_service, "start", fake_start)
    monkeypatch.setattr(container.team, "_monitor", no_monitor)
    await container.team.spawn(
        container=container, parent_task=parent, subtasks=[{"title": "A", "instruction": "x"}]
    )
    await container.team.spawn(
        container=container, parent_task=parent, subtasks=[{"title": "B", "instruction": "x"}]
    )

    assert await _wait_until(lambda: len(started) == 1)
    await asyncio.sleep(0.05)
    # 第二个 Job 也不能越过全局名额
    assert len(started) == 1
    for sid in list(started):
        await container.task_repo.set_status(uuid.UUID(sid), TaskStatus.COMPLETED)
    assert await _wait_until(lambda: len(started) == 2)
    for sid in list(started):
        await container.task_repo.set_status(uuid.UUID(sid), TaskStatus.COMPLETED)
    assert await _wait_until(lambda: len(started) >= 2)


async def test_reconcile_on_startup_marks_interrupted_and_resumes(container, monkeypatch) -> None:
    """T2：重启后 running 成员标记中断并说明原因；待执行成员保持，调度与汇总重启。"""
    parent = await container.task_repo.create(
        task_id=uuid.uuid4(), description="父对话", priority=0, project_id=None, agent_id=None
    )
    running_child = await container.task_repo.create(
        task_id=uuid.uuid4(), description="运行中", priority=0, project_id=None, agent_id=None
    )
    pending_child = await container.task_repo.create(
        task_id=uuid.uuid4(), description="待执行", priority=0, project_id=None, agent_id=None
    )
    await container.task_repo.set_status(running_child.id, TaskStatus.RUNNING)
    from flux.models.team import TeamJob

    async with container.session_factory() as session:
        session.add(
            TeamJob(
                id=uuid.uuid4(),
                parent_task_id=parent.id,
                status="running",
                members=[
                    {"task_id": str(running_child.id), "label": "甲", "model": "m1"},
                    {"task_id": str(pending_child.id), "label": "乙", "model": "m1"},
                ],
            )
        )
        await session.commit()

    async def no_run(*_args, **_kwargs):
        return None

    async def no_monitor(*_args, **_kwargs):
        return None

    monkeypatch.setattr(container.team, "_run_members", no_run)
    monkeypatch.setattr(container.team, "_monitor", no_monitor)
    resumed = await container.team.reconcile_on_startup(container)

    assert resumed == 1
    interrupted = await container.task_repo.get(running_child.id)
    assert interrupted.status == TaskStatus.CANCELLED
    messages, _ = await container.task_repo.list_messages(running_child.id)
    assert any("已中断" in (m.content or "") for m in messages)
    pending = await container.task_repo.get(pending_child.id)
    assert pending.status == TaskStatus.PENDING


async def test_monitor_is_idempotent_across_restarts(container) -> None:
    """T2：报告已写入后重启对账再次触发汇总，父任务只收到一份报告。"""
    parent = await container.task_repo.create(
        task_id=uuid.uuid4(), description="父对话", priority=0, project_id=None, agent_id=None
    )
    child = await container.task_repo.create(
        task_id=uuid.uuid4(), description="子任务", priority=0, project_id=None, agent_id=None
    )
    await container.task_repo.set_status(child.id, TaskStatus.COMPLETED)
    from flux.core.task_engine.repository import MessageDraft
    from flux.models.team import TeamJob

    await container.task_repo.add_messages(
        child.id, [MessageDraft(role="assistant", content="结论", kind="text")]
    )
    async with container.session_factory() as session:
        row = TeamJob(
            id=uuid.uuid4(),
            parent_task_id=parent.id,
            status="running",
            members=[{"task_id": str(child.id), "label": "甲", "model": "m1"}],
        )
        session.add(row)
        await session.commit()
        job_id = row.id

    await container.team._monitor(container, job_id)
    # 重启对账会再次触发同一个 Job 的汇总：不能重复写报告
    await container.team._monitor(container, job_id)

    messages, _ = await container.task_repo.list_messages(parent.id)
    reports = [m for m in messages if "团队协作结果" in (m.content or "")]
    assert len(reports) == 1


async def test_board_and_steer_resume_workers(container, monkeypatch):
    parent = await container.task_repo.create(
        task_id=uuid.uuid4(), description="父对话", priority=0, project_id=None, agent_id=None
    )
    await container.task_repo.set_team_mode(parent.id, True)
    await container.team.update_settings(
        members=[{"agent_id": str(uuid.uuid4()), "model": "m1", "label": "甲", "enabled": True}],
        max_parallel=2,
    )
    started: list[tuple[object, dict]] = []

    async def fake_start(task, **kwargs):
        started.append((task, kwargs))
        return SimpleNamespace(task=task, run={})

    async def no_monitor(*_args, **_kwargs):
        return None

    monkeypatch.setattr(container.task_run_service, "start", fake_start)
    monkeypatch.setattr(container.team, "_monitor", no_monitor)
    job = await container.team.spawn(
        container=container,
        parent_task=parent,
        subtasks=[{"title": "A", "instruction": "做 A"}],
    )
    child_id = uuid.UUID(job.members[0]["task_id"])
    await container.task_repo.set_status(child_id, TaskStatus.COMPLETED)

    # 广播 steer：写板 + 唤醒已完成 worker，followup 带消息板上下文
    result = await container.team.steer(
        container=container, job_id=job.id, instruction="补充一点", target="all"
    )
    assert result["resumed"] == [str(child_id)]
    followup = started[-1][1]["followup"]
    assert "补充一点" in followup
    assert "团队消息板" in followup
    messages = await container.team.list_messages(job.id)
    assert [m.body for m in messages] == ["补充一点"]

    # 运行中的 worker 不重复启动，只留板
    await container.task_repo.set_status(child_id, TaskStatus.RUNNING)
    again = await container.team.steer(
        container=container, job_id=job.id, instruction="再补一点", target="all"
    )
    assert again["resumed"] == []
    assert again["already_running"] == [str(child_id)]

    # 定向到不存在的 worker 报错
    with pytest.raises(Exception, match="目标 worker"):
        await container.team.post_message(job_id=job.id, body="x", target="nobody")


async def test_monitor_summarizes_children_into_parent(container):
    parent = await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="父对话",
        priority=0,
        project_id=None,
        agent_id=None,
    )
    child = await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="子任务",
        priority=0,
        project_id=None,
        agent_id=None,
    )
    await container.task_repo.set_status(child.id, TaskStatus.COMPLETED)
    from flux.core.task_engine.repository import MessageDraft

    await container.task_repo.add_messages(
        child.id, [MessageDraft(role="assistant", content="子 Agent 的结论", kind="text")]
    )

    from flux.models.team import TeamJob

    async with container.session_factory() as session:
        row = TeamJob(
            id=uuid.uuid4(),
            parent_task_id=parent.id,
            status="running",
            members=[{"task_id": str(child.id), "label": "研究员", "model": "m1"}],
        )
        session.add(row)
        await session.commit()
        job_id = row.id

    await container.team._monitor(container, job_id)

    stored = await container.team.job(job_id)
    assert stored.status == "completed"
    assert "子 Agent 的结论" in (stored.summary or "")

    messages, _ = await container.task_repo.list_messages(parent.id)
    assert any("团队协作结果" in (m.content or "") for m in messages)

"""团队模式：子 Agent 池配置、对话开关、派活与汇总。"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from flux.enums import TaskStatus


def _agent_id() -> str:
    return str(uuid.uuid4())


async def test_team_settings_defaults_and_validation(container):
    settings = await container.team.settings()
    assert settings.members == []
    assert settings.max_parallel == 4

    updated = await container.team.update_settings(
        members=[
            {"agent_id": _agent_id(), "model": "gpt-5.5", "label": "研究员", "enabled": True}
        ],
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

    missing = client.post(
        "/api/v1/team/tasks/not-a-uuid/team-mode", json={"enabled": True}
    )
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
    assert len(started) == 2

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
    assert "验证意见" in (stored.summary or "")
    assert "通过" in stored.summary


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

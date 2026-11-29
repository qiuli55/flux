"""子任务调度器的取消 / 更换 / 启动竞态单测（P1-2）。

产品口径：
- 取消失败绝不能假装「已取消」——旧 Agent 可能仍在改工作区；
- 需要更换但旧子任务停不下来时，不得派出新子任务（避免两个 Agent 同时写）；
- start() 期间 / 返回后若子任务已被取消，必须把刚拉起的 Run 按同一套语义停掉。
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from flux.container import Container
from flux.core.task_engine.subtask_dispatcher import SubtaskDispatcher
from flux.enums import DshRunStatus, TaskOrigin, TaskStatus
from flux.errors import ConflictError


async def _parent(container: Container):  # noqa: ANN202
    return await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="主助理",
        priority=100,
        project_id=None,
        agent_id=None,
        origin=TaskOrigin.ASSISTANT,
    )


async def _child(container: Container, parent) -> object:  # noqa: ANN001, ANN202
    return await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="子任务",
        priority=100,
        project_id=None,
        agent_id=None,
        origin=TaskOrigin.SUBTASK,
        parent_task_id=parent.id,
    )


async def _running_child(container: Container, parent, run_id: str):  # noqa: ANN001, ANN202
    child = await _child(container, parent)
    await container.task_repo.set_run_id(child.id, run_id)
    await container.task_repo.set_status(child.id, TaskStatus.RUNNING)
    return await container.task_repo.get(child.id)


def test_cancel_active_does_not_fake_cancelled_when_dsh_fails(container: Container) -> None:
    async def scenario() -> None:
        parent = await _parent(container)
        child = await _running_child(container, parent, "run-cancel-fail")

        async def _cannot_cancel(run_id: str) -> object:
            raise RuntimeError(f"进程树清理失败：{run_id}")

        container.dsh.cancel = _cannot_cancel  # type: ignore[method-assign]
        dispatcher = SubtaskDispatcher(container)

        with pytest.raises(ConflictError):
            await dispatcher.cancel_active(parent)

        latest = await container.task_repo.get(child.id)
        # 清理失败如实记 failed，绝不粉饰成 cancelled。
        assert latest.status == TaskStatus.FAILED.value

    asyncio.run(scenario())


def test_replace_does_not_dispatch_new_child_when_old_cannot_stop(
    container: Container,
) -> None:
    async def scenario() -> None:
        parent = await _parent(container)
        child = await _running_child(container, parent, "run-replace-fail")

        async def _cannot_cancel(run_id: str) -> object:
            raise RuntimeError(f"进程树清理失败：{run_id}")

        container.dsh.cancel = _cannot_cancel  # type: ignore[method-assign]
        dispatcher = SubtaskDispatcher(container)

        with pytest.raises(ConflictError):
            await dispatcher.dispatch(parent, "换一个做法", replace=True)

        children = await container.task_repo.list_children(parent.id)
        # 旧 Agent 可能仍在跑：不能又派一个新子任务去改同一工作区。
        assert [item.id for item in children] == [child.id]

    asyncio.run(scenario())


def test_start_race_stops_new_run_when_cancelled_during_start(container: Container) -> None:
    async def scenario() -> None:
        parent = await _parent(container)
        child = await _child(container, parent)
        dispatcher = SubtaskDispatcher(container)
        cancelled_runs: list[str] = []

        async def _start_during_cancel(task, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
            # 模拟竞态：start() 已登记 run_id / running，期间用户取消把状态改成 cancelled。
            await container.task_repo.set_run_id(task.id, "run-race")
            await container.task_repo.set_status(task.id, TaskStatus.RUNNING)
            await container.task_repo.set_status(task.id, TaskStatus.CANCELLED)

        async def _cancel(run_id: str) -> object:
            cancelled_runs.append(run_id)
            return SimpleNamespace(status=DshRunStatus.CANCELLED)

        container.task_run_service.start = _start_during_cancel  # type: ignore[method-assign]
        container.dsh.cancel = _cancel  # type: ignore[method-assign]

        await dispatcher._start_child(child.id)

        # 启动竞态下刚拉起的 Run 必须被停掉，不能继续改工作区。
        assert cancelled_runs == ["run-race"]
        latest = await container.task_repo.get(child.id)
        assert latest.status == TaskStatus.CANCELLED.value

    asyncio.run(scenario())

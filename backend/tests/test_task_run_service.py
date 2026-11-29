"""任务状态仓储的「终态不可逆」约束（start() 启动竞态闭环）。

产品口径：
- 只有非终态任务才能转入 running；取消 / 删除窗口内的终态不能被预登记覆盖；
- start() 的回滚同样不能把终态改回 pending；
- `reopen()` 把终态拉回 pending 仍是合法路径，不能被上面的限制误伤。
"""

from __future__ import annotations

import asyncio
import uuid

import pytest

from flux.container import Container
from flux.enums import TaskStatus
from flux.errors import InvalidTransitionError


async def _task(container: Container):  # noqa: ANN202
    return await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="任务",
        priority=100,
        project_id=None,
        agent_id=None,
    )


def test_reopen_from_terminal_is_still_allowed(container: Container) -> None:
    async def scenario() -> None:
        task = await _task(container)
        await container.task_repo.set_status(task.id, TaskStatus.CANCELLED)

        reopened = await container.task_repo.reopen(task.id)

        assert reopened.status == TaskStatus.PENDING.value
        assert reopened.run_id is None

    asyncio.run(scenario())


def test_set_status_running_does_not_overwrite_terminal(container: Container) -> None:
    async def scenario() -> None:
        task = await _task(container)
        await container.task_repo.set_status(task.id, TaskStatus.CANCELLED)

        with pytest.raises(InvalidTransitionError):
            await container.task_repo.set_status(task.id, TaskStatus.RUNNING)

        latest = await container.task_repo.get(task.id)
        assert latest.status == TaskStatus.CANCELLED.value

    asyncio.run(scenario())


def test_mark_running_is_a_noop_for_terminal_task(container: Container) -> None:
    async def scenario() -> None:
        task = await _task(container)
        await container.task_repo.set_run_id(task.id, "old-run")
        await container.task_repo.set_status(task.id, TaskStatus.CANCELLED)

        assert await container.task_repo.mark_running(task.id, "new-run") is None

        latest = await container.task_repo.get(task.id)
        assert latest.status == TaskStatus.CANCELLED.value
        assert latest.run_id == "old-run"

    asyncio.run(scenario())


def test_mark_running_transitions_pending_task(container: Container) -> None:
    async def scenario() -> None:
        task = await _task(container)

        updated = await container.task_repo.mark_running(task.id, "run-1")

        assert updated is not None
        assert updated.status == TaskStatus.RUNNING.value
        assert updated.run_id == "run-1"

    asyncio.run(scenario())


def test_rollback_run_does_not_overwrite_terminal(container: Container) -> None:
    async def scenario() -> None:
        task = await _task(container)
        assert await container.task_repo.mark_running(task.id, "run-1") is not None
        await container.task_repo.set_status(task.id, TaskStatus.CANCELLED)

        rolled_back = await container.task_repo.rollback_run(
            task.id, "run-1", TaskStatus.PENDING.value
        )

        assert rolled_back is None
        latest = await container.task_repo.get(task.id)
        assert latest.status == TaskStatus.CANCELLED.value
        assert latest.run_id == "run-1"

    asyncio.run(scenario())


def test_rollback_run_restores_pending_and_clears_run_id(container: Container) -> None:
    async def scenario() -> None:
        task = await _task(container)
        assert await container.task_repo.mark_running(task.id, "run-1") is not None

        rolled_back = await container.task_repo.rollback_run(
            task.id, "run-1", TaskStatus.PENDING.value
        )

        assert rolled_back is not None
        assert rolled_back.status == TaskStatus.PENDING.value
        assert rolled_back.run_id is None

    asyncio.run(scenario())

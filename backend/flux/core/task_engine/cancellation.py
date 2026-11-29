"""任务停止（取消）的统一语义。

取消一个任务不是「把状态改成 cancelled」这么简单：队列里的调度项要摘掉，正在跑的
DSH Run 要连进程树一起停，并且**以 Run 的终态为准**映射任务状态：

- Run 已 ``COMPLETED``：任务记 ``completed``，绝不把一次成功的执行改判成取消/失败；
- 清理失败（取消抛错，或拿到非 ``CANCELLED`` 的终态）：任务记 ``failed``，不粉饰成取消成功；
- 确认已经取消，或本来就没有 Run：任务记 ``cancelled``。

取消 / 删除父助理对话、更换子任务都要用同一套口径，避免各写一套彼此不一致的实现。
"""

from __future__ import annotations

import contextlib
import enum
from typing import Any

from flux.enums import DshRunStatus, TaskStatus
from flux.errors import NotFoundError
from flux.logging import get_logger
from flux.models.task import Task

logger = get_logger(__name__)

#: 仍在进行中的状态：取消 / 删除父对话时要逐个停掉的子任务就是这些。
ACTIVE_STATUSES = frozenset(
    {
        TaskStatus.PENDING.value,
        TaskStatus.RUNNING.value,
        TaskStatus.WAITING_FOR_USER_DECISION.value,
    }
)

#: 终态：后台启动协程发现这些状态时不能再起 Run，起过也要停掉。
TERMINAL_STATUSES = frozenset(
    {
        TaskStatus.COMPLETED.value,
        TaskStatus.FAILED.value,
        TaskStatus.CANCELLED.value,
    }
)


class StopOutcome(enum.Enum):
    """一次停止动作的真实结果（调用方据此决定能否删除 / 派新任务）。"""

    CANCELLED = "cancelled"
    COMPLETED = "completed"
    FAILED = "failed"

    @property
    def is_safe(self) -> bool:
        """是否已确认没有 Agent 仍在改工作区。"""
        return self is not StopOutcome.FAILED


async def _cancel_run(container: Any, run_id: str) -> DshRunStatus | None:
    """取消任务所属的 DSH Run；Run 不存在时返回 None（历史任务没有 Run，不算失败）。"""
    try:
        return (await container.dsh.cancel(run_id)).status
    except NotFoundError:
        return None


async def stop_task(container: Any, task: Task) -> StopOutcome:
    """按统一口径停止一个任务：摘调度队列 → 停 Run → 按 Run 终态映射任务状态。"""
    with contextlib.suppress(NotFoundError):
        container.scheduler.cancel(str(task.id))
    if not task.run_id:
        await container.task_repo.set_status(task.id, TaskStatus.CANCELLED)
        return StopOutcome.CANCELLED
    try:
        run_status = await _cancel_run(container, task.run_id)
    except Exception:  # noqa: BLE001 - 清理失败必须如实反映，不能假装取消
        logger.exception("停止任务时取消 Run 失败 task=%s run=%s", task.id, task.run_id)
        await container.task_repo.set_status(task.id, TaskStatus.FAILED)
        return StopOutcome.FAILED
    if run_status is DshRunStatus.COMPLETED:
        # 取消来晚了：Run 已成功结束。任务按真实结局收尾，不改判成失败。
        await container.task_repo.set_status(task.id, TaskStatus.COMPLETED)
        return StopOutcome.COMPLETED
    if run_status is not None and run_status is not DshRunStatus.CANCELLED:
        # 进程树没清干净 / 超时：Agent 可能仍在改文件，如实记失败。
        await container.task_repo.set_status(task.id, TaskStatus.FAILED)
        return StopOutcome.FAILED
    await container.task_repo.set_status(task.id, TaskStatus.CANCELLED)
    return StopOutcome.CANCELLED


async def active_children(container: Any, parent_id: Any) -> list[Task]:
    """某主助理对话下仍处于未终态的子任务（按 list_children 的顺序）。"""
    children = await container.task_repo.list_children(parent_id)
    return [child for child in children if child.status in ACTIVE_STATUSES]


async def stop_active_children(container: Any, parent_id: Any) -> list[tuple[Task, StopOutcome]]:
    """逐个停止某父对话下所有未终态子任务，返回每一条的真实停止结果。"""
    results: list[tuple[Task, StopOutcome]] = []
    for child in await active_children(container, parent_id):
        results.append((child, await stop_task(container, child)))
    return results


__all__ = [
    "ACTIVE_STATUSES",
    "TERMINAL_STATUSES",
    "StopOutcome",
    "active_children",
    "stop_active_children",
    "stop_task",
]

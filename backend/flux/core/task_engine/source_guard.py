"""任务模型来源守卫（所有会发起模型调用的入口共用）。

任务原来的密钥来源被删除后，`source_removed=True` 且 `api_key_id` 被清空。
如果此时回落 runtime 原生模型 / 平台路由器，用户会在不知情的情况下用另一条
通道执行——所以必须在任何模型调用之前统一拒绝，并告诉他们重新选择来源。

本模块只依赖错误类型，不引入仓储 / provider，避免与编排层循环导入。
"""

from __future__ import annotations

from typing import Any

from flux.errors import SourceUnavailableError

_SOURCE_REMOVED_MESSAGE = "这条对话使用的模型来源已被移除，无法启动 Run；请重新选择模型或密钥"


def task_source_id(task: Any) -> str | None:
    """任务当前（或曾经）引用的来源标识；没有则返回 None。"""
    removed = str(getattr(task, "removed_source_id", "") or "").strip()
    if removed:
        return removed
    key_id = getattr(task, "api_key_id", None)
    return f"key:{key_id}" if key_id is not None else None


def ensure_task_source_usable(task: Any) -> None:
    """来源已移除时抛 422 `source_removed`；正常任务直接返回。

    所有会使用任务 `model` / `api_key_id` 发起模型调用的入口都必须先调用它，
    包括 Run 启动、续聊、平台助手回复与群聊 bot 发言。
    """
    if not getattr(task, "source_removed", False):
        return
    raise SourceUnavailableError(
        _SOURCE_REMOVED_MESSAGE,
        details={
            "source_id": task_source_id(task),
            "task_id": str(getattr(task, "id", "") or "") or None,
            "model": getattr(task, "model", None),
        },
    )


__all__ = ["ensure_task_source_usable", "task_source_id"]

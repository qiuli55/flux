"""执行 Agent 附加能力工具（R5）：浏览器 / 桌面 / 实时进度。

三个工具都先看**会话快照**（``identity.agent_capabilities``），再决定是否放行：

- 关闭「操作内置浏览器」：``browser.open`` 中文拒绝；
- 桌面控制本批未就绪：开与不开都不能假装成功；
- 关闭「实时汇报进度」：``progress.report`` 不写消息、不发事件，只回一条未开启说明。
"""

from __future__ import annotations

import uuid
from typing import Any

from flux.core.agent_capabilities import (
    ensure_browser_allowed,
    ensure_desktop_allowed,
)
from flux.core.mcp.tools.base import ToolContext, ToolSpec, optional_str, reject_unknown
from flux.core.task_engine.repository import MessageDraft
from flux.enums import Capability, TaskMessageRole
from flux.errors import ConflictError, ValidationError


async def _task_uuid(ctx: ToolContext) -> uuid.UUID:
    run_id = getattr(ctx.identity, "run_id", None)
    if not run_id:
        raise ValidationError(
            f"{ctx.tool_name} 必须在 Flux 任务 Run 内调用（当前调用没有关联 Run）"
        )
    run = await ctx.container.run_repo.get(run_id)
    if run is None or run.task_id is None:
        raise ValidationError(
            f"{ctx.tool_name} 找不到当前 Run 归属的任务", details={"run_id": run_id}
        )
    return run.task_id


async def browser_open(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, {"url"})
    url = optional_str(params, "url") or ""
    # 关闭时这里抛中文 PermissionDeniedError；打开时底层浏览器控制仍未接入，也不冒充成功。
    ensure_browser_allowed(ctx.identity.agent_capabilities)
    raise ConflictError(
        "内置浏览器控制尚未接入：开关已打开，但本批只完成了权限拦截，不会真正操作浏览器。",
        code="builtin_browser_unavailable",
        details={"url": url},
    )


async def desktop_control(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, {"action"})
    # 未开启 → 未开启说明；已开启 → 未就绪说明。两条路都失败，绝不假装正在控制桌面。
    ensure_desktop_allowed(ctx.identity.agent_capabilities)
    raise ConflictError(
        "桌面控制能力尚未就绪，不会真正操控桌面。",
        code="desktop_control_unavailable",
    )


async def report_progress(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, {"message"})
    message = optional_str(params, "message") or ""
    if not message:
        raise ValidationError("message 不能为空", details={"param": "message"})
    caps = ctx.identity.agent_capabilities or {}
    if not bool(caps.get("report_progress")):
        # 关闭时过滤：不写 kind=progress 消息，也不发额外进度事件。
        return {
            "reported": False,
            "reason": "当前执行 Agent 未开启「实时汇报进度」，本次进度未发送。",
        }
    task_id = await _task_uuid(ctx)
    row = (
        await ctx.container.task_repo.add_messages(
            task_id,
            [
                MessageDraft(
                    role=TaskMessageRole.ASSISTANT.value,
                    kind="progress",
                    content=message,
                    payload={"progress": True},
                )
            ],
        )
    )[0]
    await ctx.container.task_stream.publish(
        task_id,
        "progress",
        {"message": message, "message_id": str(row.id), "run_id": ctx.identity.run_id},
    )
    return {
        "reported": True,
        "message_id": str(row.id),
        "note": "进度已发到当前对话。",
    }


def capability_tools() -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            name="browser.open",
            title="操作内置浏览器",
            description=(
                "在当前任务的内置浏览器中打开页面。注意：只有用户在设置里为当前执行 Agent "
                "打开「操作内置浏览器」后才允许调用；关闭时会被中文拒绝。"
            ),
            input_schema={
                "type": "object",
                "properties": {"url": {"type": "string", "description": "要打开的地址"}},
                "additionalProperties": False,
            },
            capability=Capability.BROWSER_OPEN,
            handler=browser_open,
        ),
        ToolSpec(
            name="desktop.control",
            title="操作桌面",
            description=(
                "尝试操作本机桌面。该能力本批尚未就绪：无论开关是否打开都不会真正操控桌面。"
            ),
            input_schema={
                "type": "object",
                "properties": {"action": {"type": "string", "description": "想执行的桌面动作"}},
                "additionalProperties": False,
            },
            capability=Capability.DEVICE_COMMAND,
            handler=desktop_control,
        ),
        ToolSpec(
            name="progress.report",
            title="实时汇报进度",
            description=(
                "运行过程中给用户一条额外进度说明。只有当前执行 Agent 打开「实时汇报进度」时"
                "才会真正发送；关闭时静默过滤（仍会返回未发送的原因）。"
            ),
            input_schema={
                "type": "object",
                "properties": {"message": {"type": "string", "description": "一句话进度说明"}},
                "required": ["message"],
                "additionalProperties": False,
            },
            capability=Capability.FILE_READ,
            handler=report_progress,
        ),
    )


__all__ = ["browser_open", "capability_tools", "desktop_control", "report_progress"]

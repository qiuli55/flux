"""团队模式工具：主 Agent 在对话内派子任务、读消息板、唤醒 worker。"""

from __future__ import annotations

import uuid
from typing import Any

from flux.core.mcp.tools.base import ToolContext, ToolSpec
from flux.enums import Capability
from flux.errors import BadRequestError, ValidationError

_CAPABILITY = Capability.TEAM_SPAWN


async def _parent_task(ctx: ToolContext) -> Any:
    """team 系列工具的共同前置：必须在开启团队模式的对话 Run 内。"""
    container = ctx.container
    run_id = ctx.identity.run_id or ""
    task_id = container.task_stream.task_for_run(run_id) if run_id else None
    if not task_id:
        raise BadRequestError("team 工具必须在对话的 Run 内调用", details={"reason": "no_run"})
    parent = await container.task_repo.get(task_id)
    if parent is None:
        raise BadRequestError("找不到当前对话", details={"reason": "no_task"})
    if not getattr(parent, "team_mode", False):
        raise BadRequestError(
            "本对话未开启团队模式；请在对话设置里打开「团队模式」后再派子任务",
            details={"reason": "team_mode_disabled"},
        )
    return parent


async def _job_for_parent(ctx: ToolContext, parent: Any, job_id: str) -> uuid.UUID:
    try:
        job_uuid = uuid.UUID(job_id)
    except ValueError as exc:
        raise ValidationError("job_id 不是合法 UUID", details={"param": "job_id"}) from exc
    job = await ctx.container.team.job(job_uuid)
    if str(job.parent_task_id) != str(parent.id):
        raise BadRequestError("这次协同不属于当前对话", details={"reason": "wrong_parent"})
    return job_uuid


async def team_spawn(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    """把可并行的子任务派给团队里的子 Agent；结果稍后自动汇总回本对话。"""
    raw = params.get("subtasks")
    if not isinstance(raw, list) or not raw:
        raise ValidationError("subtasks 必须是非空数组", details={"param": "subtasks"})
    subtasks: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValidationError(f"第 {index + 1} 个子任务格式无效", details={"param": "subtasks"})
        subtasks.append(
            {
                "title": str(item.get("title") or f"子任务 {index + 1}").strip(),
                "instruction": str(item.get("instruction") or "").strip(),
                "write_paths": item.get("write_paths", []),
            }
        )
    verify = bool(params.get("verify", False))

    parent = await _parent_task(ctx)
    job = await ctx.container.team.spawn(
        container=ctx.container, parent_task=parent, subtasks=subtasks, verify=verify
    )
    return {
        "job_id": str(job.id),
        "spawned": len(job.members or []),
        "members": job.members or [],
        "verify": bool(job.verify),
        "message": (
            f"已派出 {len(job.members or [])} 个子任务，逐个回传，无须等待。"
            "需要补充或纠偏时用 team.steer 唤醒对应 worker；job_id 见本返回。"
        ),
    }


async def team_steer(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    """给 worker 追加指令：写入消息板并唤醒（保留各自上下文）。"""
    instruction = str(params.get("instruction") or "").strip()
    if not instruction:
        raise ValidationError("instruction 不能为空", details={"param": "instruction"})
    target = str(params.get("target") or "all").strip() or "all"
    parent = await _parent_task(ctx)
    job_uuid = await _job_for_parent(ctx, parent, str(params.get("job_id") or "").strip())
    result = await ctx.container.team.steer(
        container=ctx.container,
        job_id=job_uuid,
        instruction=instruction,
        target=target,
        author="coordinator",
    )
    return {
        **result,
        "note": (
            f"已唤醒 {len(result['resumed'])} 个 worker；"
            f"{len(result['already_running'])} 个仍在运行（指令已留在消息板，本轮结束后可再 steer）"
        ),
    }


async def team_board(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    """读消息板与协同状态。"""
    parent = await _parent_task(ctx)
    job_uuid = await _job_for_parent(ctx, parent, str(params.get("job_id") or "").strip())
    job = await ctx.container.team.job(job_uuid)
    messages = await ctx.container.team.list_messages(job_uuid)
    return {
        "status": job.status,
        "summary": job.summary,
        "messages": [m.to_dict() for m in messages],
    }


def team_tools() -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            name="team.spawn",
            title="派子任务给团队",
            description=(
                "团队模式：把可并行的子任务派给配置好的子 Agent（各自可指定 Agent 与模型）。\n"
                "仅在对话开启「团队模式」时可用；每个 worker 有独立上下文与明确 brief，"
                "每个子任务完成后独立通知你，继续其他工作或正常收尾即可，无需轮询或等待。"
                "subtasks 含 title、instruction，写文件用 write_paths 声明相对路径。"
                "verify=true 会在汇总前追加一个 verifier 校验产出。"
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "subtasks": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 15,
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "instruction": {"type": "string"},
                                "write_paths": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "maxItems": 64,
                                },
                            },
                            "required": ["title", "instruction"],
                            "additionalProperties": False,
                        },
                    },
                    "verify": {"type": "boolean", "default": False},
                },
                "required": ["subtasks"],
                "additionalProperties": False,
            },
            capability=_CAPABILITY,
            handler=team_spawn,
        ),
        ToolSpec(
            name="team.steer",
            title="唤醒 worker 并追加指令",
            description=(
                "Swarm 协同：给一次协同（team.spawn 返回的 job_id）里的 worker 追加指令。\n"
                "指令先写入共享消息板，再唤醒目标 worker（保留它自己的上下文续跑）。\n"
                "target 传 all 广播给所有 worker，或传某个 member 的 task_id 只唤醒它。\n"
                "仍在运行的 worker 不会被重复启动，指令会留在消息板上。"
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "job_id": {"type": "string"},
                    "instruction": {"type": "string"},
                    "target": {"type": "string", "default": "all"},
                },
                "required": ["job_id", "instruction"],
                "additionalProperties": False,
            },
            capability=_CAPABILITY,
            handler=team_steer,
        ),
        ToolSpec(
            name="team.board",
            title="读取团队消息板",
            description=(
                "读取一次协同的消息板（你发给 worker 的广播/定向指令）与当前状态、汇总。"
                "在 steer 之后或等待结果时用它确认协同进展。"
            ),
            input_schema={
                "type": "object",
                "properties": {"job_id": {"type": "string"}},
                "required": ["job_id"],
                "additionalProperties": False,
            },
            capability=_CAPABILITY,
            handler=team_board,
        ),
    )

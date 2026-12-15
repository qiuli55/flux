"""团队模式工具：主 Agent 在对话内把子任务派给团队成员。"""

from __future__ import annotations

from typing import Any

from flux.core.mcp.tools.base import ToolContext, ToolSpec
from flux.enums import Capability
from flux.errors import BadRequestError, ValidationError

_CAPABILITY = Capability.TEAM_SPAWN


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
            }
        )

    container = ctx.container
    run_id = ctx.identity.run_id or ""
    task_id = container.task_stream.task_for_run(run_id) if run_id else None
    if not task_id:
        raise BadRequestError("team.spawn 必须在对话的 Run 内调用", details={"reason": "no_run"})
    parent = await container.task_repo.get(task_id)
    if parent is None:
        raise BadRequestError("找不到当前对话", details={"reason": "no_task"})
    if not getattr(parent, "team_mode", False):
        raise BadRequestError(
            "本对话未开启团队模式；请在对话设置里打开「团队模式」后再派子任务",
            details={"reason": "team_mode_disabled"},
        )

    job = await container.team.spawn(container=container, parent_task=parent, subtasks=subtasks)
    return {
        "job_id": str(job.id),
        "spawned": len(job.members or []),
        "members": job.members or [],
        "message": f"已派出 {len(job.members or [])} 个子任务，结果完成后会自动汇总回本对话",
    }


def team_tools() -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            name="team.spawn",
            title="派子任务给团队",
            description=(
                "团队模式：把可并行的子任务派给配置好的子 Agent（各自可指定 Agent 与模型）。\n"
                "仅在对话开启「团队模式」时可用；子任务并行执行，全部完成后结果会自动汇总回本对话，"
                "再由你基于结果继续回答。subtasks 每项包含 title 与 instruction。"
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "subtasks": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 8,
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "instruction": {"type": "string"},
                            },
                            "required": ["title", "instruction"],
                            "additionalProperties": False,
                        },
                    }
                },
                "required": ["subtasks"],
                "additionalProperties": False,
            },
            capability=_CAPABILITY,
            handler=team_spawn,
        ),
    )

"""团队模式 API：子 Agent 池配置、对话开关、协同进度。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.errors import NotFoundError

router = APIRouter(prefix="/team", tags=["team"])


class TeamMemberPayload(BaseModel):
    agent_id: str
    model: str = ""
    key_id: str = ""
    label: str = ""
    enabled: bool = True


class TeamSettingsPayload(BaseModel):
    members: list[TeamMemberPayload] = Field(default_factory=list)
    max_parallel: int = 4


class TeamModePayload(BaseModel):
    enabled: bool


@router.get("/settings")
async def get_team_settings(
    container: Container = Depends(get_container),
) -> dict[str, object]:
    settings = await container.team.settings()
    return ok(settings.to_dict())


@router.put("/settings")
async def update_team_settings(
    payload: TeamSettingsPayload, container: Container = Depends(get_container)
) -> dict[str, object]:
    settings = await container.team.update_settings(
        members=[member.model_dump() for member in payload.members],
        max_parallel=payload.max_parallel,
    )
    return ok(settings.to_dict())


@router.post("/tasks/{task_id}/team-mode")
async def set_team_mode(
    task_id: str, payload: TeamModePayload, container: Container = Depends(get_container)
) -> dict[str, object]:
    try:
        task_uuid = uuid.UUID(task_id)
    except ValueError as exc:
        raise NotFoundError(f"任务 {task_id} 不存在", details={"task_id": task_id}) from exc
    task = await container.task_repo.get(task_uuid)
    task = await container.task_repo.set_team_mode(task_uuid, payload.enabled)
    return ok({"task_id": str(task.id), "team_mode": bool(task.team_mode)})


@router.get("/tasks/{task_id}/jobs")
async def list_team_jobs(
    task_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    jobs = await container.team.list_jobs(uuid.UUID(task_id))
    return ok([job.to_dict() for job in jobs])


class TeamSteerPayload(BaseModel):
    instruction: str
    target: str = "all"


@router.get("/jobs/{job_id}/messages")
async def list_board_messages(
    job_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """Swarm 消息板：协调者与用户发给 worker 的广播/定向指令。"""
    messages = await container.team.list_messages(uuid.UUID(job_id))
    return ok([message.to_dict() for message in messages])


@router.post("/jobs/{job_id}/steer")
async def steer_job(
    job_id: str, payload: TeamSteerPayload, container: Container = Depends(get_container)
) -> dict[str, object]:
    """界面上的人给 worker 追加指令：写消息板 + 唤醒目标 worker。"""
    result = await container.team.steer(
        container=container,
        job_id=uuid.UUID(job_id),
        instruction=payload.instruction,
        target=payload.target or "all",
        author="user",
    )
    return ok(result)

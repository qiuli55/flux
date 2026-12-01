"""自动化 API（R6）：桌面 / Web 侧栏「资源与管理 → 自动化」。"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container

router = APIRouter(prefix="/automations", tags=["automations"])


class AutomationSchedule(BaseModel):
    kind: Literal["daily", "weekdays", "weekly"]
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekday: int | str | None = None


class AutomationCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    agent: Literal["codex", "opencode", "claude-code", "dsh"]
    prompt: str = Field(min_length=1)
    working_directory: str = ""
    trigger: Literal["scheduled", "manual"] = "manual"
    enabled: bool = True
    schedule: AutomationSchedule | None = None
    timezone: str | None = None
    permission_mode: Literal["plan", "normal", "full", "unattended"] = "normal"
    source: Literal["user", "agent"] = "user"
    created_by_agent: str | None = None


class AutomationUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    agent: Literal["codex", "opencode", "claude-code", "dsh"] | None = None
    prompt: str | None = None
    working_directory: str | None = None
    trigger: Literal["scheduled", "manual"] | None = None
    enabled: bool | None = None
    schedule: AutomationSchedule | None = None
    permission_mode: Literal["plan", "normal", "full", "unattended"] | None = None


def _payload(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(exclude_none=True)


@router.get("")
async def list_automations(container: Container = Depends(get_container)) -> dict[str, object]:
    """列出未软删的自动化；每项带 next_run_at、时区、权限与最近一次运行结果。"""
    items = await container.automations.list()
    return ok(items, metadata={"count": len(items)})


@router.post("")
async def create_automation(
    payload: AutomationCreateRequest,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """创建自动化；agent 来源会检查该 Agent 的「创建定时任务」开关。"""
    return ok(await container.automations.create(_payload(payload)))


@router.get("/{automation_id}")
async def get_automation(
    automation_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    row = await container.automations.get(automation_id)
    latest = await container.automations.repository.latest_run(row.id)
    return ok(row.to_dict(latest_run=latest))


@router.patch("/{automation_id}")
async def update_automation(
    automation_id: str,
    payload: AutomationUpdateRequest,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """编辑 / 启用停用；改 schedule 时重算 next_run_at，不改创建时时区。"""
    return ok(await container.automations.update(automation_id, _payload(payload)))


@router.delete("/{automation_id}")
async def delete_automation(
    automation_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """软删并停止调度；运行历史保留在库里。"""
    return ok(await container.automations.delete(automation_id))


@router.post("/{automation_id}/run")
async def run_automation(
    automation_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """立即运行（停用也可）；上一轮仍在跑时记一条跳过，不并行叠跑。"""
    return ok(await container.automations.run_now(automation_id))


@router.get("/{automation_id}/runs")
async def list_automation_runs(
    automation_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    runs = await container.automations.runs(automation_id)
    return ok(runs[:limit], metadata={"count": min(len(runs), limit)})


__all__ = ["router"]

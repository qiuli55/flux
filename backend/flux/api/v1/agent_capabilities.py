"""执行 Agent 附加能力开关（R5）：按 Agent 独立存储，缺行返回默认值。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container

router = APIRouter(prefix="/agent-capabilities", tags=["agent-capabilities"])


class AgentCapabilityUpdate(BaseModel):
    """五个开关的任意子集（缺省字段保持原值 / 默认值）。"""

    report_progress: bool | None = None
    pop_choices: bool | None = None
    builtin_browser: bool | None = None
    desktop_control: bool | None = None
    create_automations: bool | None = None


class AgentCapabilityApplyAll(BaseModel):
    """「应用到全部」：一组值写进所有已知 Agent，但仍然是逐行存储。"""

    report_progress: bool = False
    pop_choices: bool = True
    builtin_browser: bool = False
    desktop_control: bool = False
    create_automations: bool = False


def _changes(payload: BaseModel) -> dict[str, bool]:
    return {
        key: value
        for key, value in payload.model_dump(exclude_none=True).items()
        if isinstance(value, bool)
    }


@router.get("")
async def list_agent_capabilities(
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """列出全部已知 Agent 的开关（数据库缺行也带默认值）。"""
    return ok(await container.agent_capabilities.list())


@router.get("/{agent}")
async def get_agent_capabilities(
    agent: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """取单个 Agent 的开关；未知 Agent 404。"""
    return ok(await container.agent_capabilities.get(agent))


@router.put("/{agent}")
async def update_agent_capabilities(
    agent: str,
    payload: AgentCapabilityUpdate,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """更新一个 Agent 的开关（只落库；从该 Agent 的下一次会话生效）。"""
    return ok(await container.agent_capabilities.update(agent, _changes(payload)))


@router.post("/apply-all")
async def apply_all_agent_capabilities(
    payload: AgentCapabilityApplyAll,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """把同一组值写入全部已知 Agent；不会替代逐 Agent 存储。"""
    return ok(await container.agent_capabilities.apply_all(payload.model_dump()))


__all__ = ["router"]

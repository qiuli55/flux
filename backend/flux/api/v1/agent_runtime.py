"""Agent Runtime 通用能力查询（R2 思考档位）。"""

from __future__ import annotations

from fastapi import APIRouter

from flux.api.response import ok
from flux.core.agent_runtime.runtimes.base import DEFAULT_RUNTIME
from flux.core.agent_runtime.thinking import thinking_capability

router = APIRouter(prefix="/agent-runtime", tags=["agent-runtime"])


@router.get("/thinking")
async def get_thinking_capability(
    runtime: str = DEFAULT_RUNTIME,
    model: str = "",
) -> dict[str, object]:
    """查询某个 runtime + 模型是否支持思考档位、支持哪些、以及原生参数映射。

    前端据此决定选择器是否禁用；不支持时 `reason` 是可直接展示的中文说明。
    """
    return ok(thinking_capability(runtime, model).to_dict())


__all__ = ["router"]

"""执行设置目录 API（#14）：执行 Agent → 来源 → 模型的聚合视图。

思考部分只聚合 main 的 `agent-runtime/thinking` 能力（`none/low/medium/high`），
不新建平行接口；前端据此决定思考控件是否显示与有哪些档位。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.core.agent_runtime.execution_catalog import build_execution_catalog

router = APIRouter(prefix="/execution", tags=["execution"])


@router.get("/catalog")
async def get_execution_catalog(
    agent: str | None = None,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """返回执行设置浮层的聚合目录；`agent` 可限定单个执行 Agent。

    `agent` 取产品的 `claude` / `codex` / `opencode` / `cursor` / `antigravity`，
    服务端启用 DSH 时还可取 `dsh`；非法值返回 400（中文）。每个 Agent 下只包含
    自己的来源与模型，不混入其他 Agent。
    """
    return ok(await build_execution_catalog(container, agent))


__all__ = ["router"]

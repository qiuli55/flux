"""内置模型能力接口（内置模型实施单 §7.1）。

客户端先校验本节点能力，再决定是否展示付费发送：

- 新端连旧节点时该接口 404，前端保留原功能、禁止付费选择；
- 本接口只返回**本机实际能力**：`flux` 只有在总开关、目录开关、设备身份与已验证的
  SDK 执行后端都就绪时才出现；未验证的协议组合不进 `supported_wire_apis`。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container

router = APIRouter(prefix="/commerce", tags=["commerce"])


@router.get("/capabilities")
async def capabilities(container: Container = Depends(get_container)) -> dict[str, object]:
    """本机任务契约能力；字段与主文档 §7.1 一致。"""
    commerce = getattr(container, "commerce", None)
    if commerce is None:  # pragma: no cover - 容器装配错误
        return ok(
            {
                "contract_version": 1,
                "supported_sources": ["native", "byok"],
                "runtime_backend": {},
                "supported_wire_apis": [],
                "permission_modes": [],
                "device_binding_state": "unbound",
                "supports_signed_inference": False,
                "supports_turn_queue": False,
            }
        )
    return ok(commerce.capabilities())


__all__ = ["router"]


@router.get("/catalog")
async def catalog(
    runtime: str, mode: str = "normal", container: Container = Depends(get_container)
):
    """仅返回当前节点、执行器与权限组合可用的目录。"""
    commerce = container.commerce
    items = await commerce.offers(runtime, mode)
    return ok(
        {
            "mock": commerce.client.mock,
            "personal": container.settings.commerce_personal_gateway,
            "items": [
                {
                    key: item[key]
                    for key in ("model_id", "offer_id", "price_version", "display_name")
                    if key in item
                }
                for item in items
            ],
        }
    )

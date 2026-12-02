"""手机排队任务的本地状态与开关接口。

只暴露本机拉取器的运行状态，不包含设备令牌、租约令牌或任何素材正文。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container

router = APIRouter(prefix="/phone-queue", tags=["phone-queue"])


class PhoneQueueSettingsIn(BaseModel):
    enabled: bool


@router.get("/status", summary="手机排队任务的运行状态")
async def phone_queue_status(
    container: Container = Depends(get_container),
) -> dict[str, object]:
    return ok(container.phone_queue.status())


@router.put("/settings", summary="开关「接受手机排队任务」")
async def phone_queue_settings(
    body: PhoneQueueSettingsIn,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    return ok(await container.phone_queue.set_enabled(body.enabled))


@router.post("/poll", summary="立即检查并处理一次手机排队任务")
async def phone_queue_poll(
    container: Container = Depends(get_container),
) -> dict[str, object]:
    await container.phone_queue.poll_now()
    return ok(container.phone_queue.status())


__all__ = ["router"]

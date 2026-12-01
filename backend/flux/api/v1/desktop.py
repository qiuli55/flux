"""本机桌面宿主登记与命令通道（R8）。

命令通道**只允许桌面端调用**：所有 ``/desktop/*`` 操作都要求
``X-Flux-Desktop: 1``。Web 工作台只能读在线状态（``GET /desktop/status``），
既不能取命令、回传结果，也不能发起系统分享。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container

router = APIRouter(prefix="/desktop", tags=["desktop"])


def require_desktop(x_flux_desktop: str | None = Header(default=None)) -> None:
    """桌面专用接口的硬门槛；Web 请求拿不到 ``X-Flux-Desktop``。"""
    if x_flux_desktop != "1":
        raise HTTPException(
            status_code=403,
            detail="此接口只允许本机 Flux 桌面端调用，Web 工作台不能取命令或发起系统分享。",
        )


class HostHeartbeat(BaseModel):
    host_id: str
    capabilities: list[str] = []


class CommandResult(BaseModel):
    ok: bool
    data: dict[str, Any] | None = None
    error: str = ""


class ShareRequest(BaseModel):
    session_key: str


@router.post("/host/heartbeat", dependencies=[Depends(require_desktop)])
async def desktop_heartbeat(
    payload: HostHeartbeat, container: Container = Depends(get_container)
) -> dict[str, object]:
    """桌面端登记 / 续约；超过 TTL 没心跳即视为不在线。"""
    return ok(container.desktop_hosts.heartbeat(payload.host_id, payload.capabilities))


@router.post("/host/unregister", dependencies=[Depends(require_desktop)])
async def desktop_unregister(
    payload: HostHeartbeat, container: Container = Depends(get_container)
) -> dict[str, object]:
    """桌面端主动注销（退出 / 重启前）。"""
    return ok(container.desktop_hosts.unregister(payload.host_id))


@router.get("/host")
async def desktop_host_status(container: Container = Depends(get_container)) -> dict[str, object]:
    """工作台读取桌面宿主是否在线。"""
    return ok(container.desktop_hosts.status())


@router.get("/status")
async def desktop_status(container: Container = Depends(get_container)) -> dict[str, object]:
    """``/desktop/host`` 的别名，供前端状态探测。"""
    return ok(container.desktop_hosts.status())


@router.get("/commands/next", dependencies=[Depends(require_desktop)])
async def desktop_next_command(
    wait: float = Query(default=0.0, ge=0.0, le=30.0),
    container: Container = Depends(get_container),
) -> Response:
    """桌面端取待执行命令；没有命令时回 204（可带 ``wait`` 做长轮询）。"""
    command = await container.desktop_hosts.next_command(wait=wait)
    if command is None:
        return Response(status_code=204)
    return JSONResponse(ok(command))


@router.post("/commands/{command_id}/result", dependencies=[Depends(require_desktop)])
async def desktop_command_result(
    command_id: str,
    payload: CommandResult,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """桌面端回传命令结果；未知 / 超时的命令不冒充成功。"""
    accepted = container.desktop_hosts.complete(
        command_id, ok=payload.ok, data=payload.data, error=payload.error
    )
    if not accepted:
        raise HTTPException(status_code=409, detail="命令已过期或不存在，结果未被接受。")
    return ok({"accepted": True, "command_id": command_id})


@router.post("/share/request", dependencies=[Depends(require_desktop)])
async def desktop_request_share(
    payload: ShareRequest, container: Container = Depends(get_container)
) -> dict[str, object]:
    """桌面端专用：请用户用系统选择器分享一个窗口或一块屏幕。"""
    region = await container.desktop_hosts.request_share(payload.session_key)
    return ok(region.to_dict())


@router.post("/share/end", dependencies=[Depends(require_desktop)])
async def desktop_end_share(
    payload: ShareRequest, container: Container = Depends(get_container)
) -> dict[str, object]:
    """桌面端专用：用户结束分享后立即作废后端记录。"""
    removed = container.desktop_hosts.end_share(payload.session_key)
    return ok({"session_key": payload.session_key, "ended": removed})


__all__ = ["require_desktop", "router"]

"""执行 Agent 官方安装器生命周期 API（R1）。

只有桌面端能真正执行安装 / 升级 / 卸载：请求必须带 `X-Flux-Desktop: 1`，且后端处于
`env=local`。Web 请求被中文拒绝，绝不会在浏览器路径上跑安装器。

接入 / 取消接入仍走既有的 `/installations`：取消接入不调用卸载，卸载成功后才清除登记。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.core.agent_runtime.installer import (
    AgentLifecycleService,
    LifecycleError,
    LifecycleJob,
)
from flux.errors import BadRequestError, ConflictError, NotFoundError
from flux.schemas.api import AgentUninstallRequest

router = APIRouter(prefix="/agent-lifecycle", tags=["agent-lifecycle"])


#: 不同动作给用户下一步的指引不同：安装 / 升级 / 卸载分别说明。
_DESKTOP_ONLY_HINTS: dict[str, str] = {
    "install": "请在桌面端安装",
    "upgrade": "请在桌面端升级",
    "uninstall": "请在桌面端卸载",
}


def _require_desktop(container: Container, x_flux_desktop: str | None, action: str) -> None:
    """安装 / 升级 / 卸载只允许本机桌面端；按动作给出可读中文说明。"""
    if container.settings.env != "local" or x_flux_desktop != "1":
        raise HTTPException(
            status_code=403,
            detail=_DESKTOP_ONLY_HINTS.get(action, "请在桌面端操作"),
        )


def _service(container: Container) -> AgentLifecycleService:
    return container.agent_lifecycle


@router.post("/{agent}/install")
async def install_agent(
    agent: str,
    container: Container = Depends(get_container),
    x_flux_desktop: str | None = Header(default=None),
) -> dict[str, object]:
    """通过该 Agent 的官方安装器安装（仅桌面端）；返回可轮询的 job。"""
    _require_desktop(container, x_flux_desktop, "install")
    return ok(await _start(container, agent, "install"))


@router.post("/{agent}/upgrade")
async def upgrade_agent(
    agent: str,
    container: Container = Depends(get_container),
    x_flux_desktop: str | None = Header(default=None),
) -> dict[str, object]:
    """通过该 Agent 的官方升级方式升级（仅桌面端）；返回可轮询的 job。"""
    _require_desktop(container, x_flux_desktop, "upgrade")
    return ok(await _start(container, agent, "upgrade"))


@router.post("/{agent}/uninstall")
async def uninstall_agent(
    agent: str,
    payload: AgentUninstallRequest,
    container: Container = Depends(get_container),
    x_flux_desktop: str | None = Header(default=None),
) -> dict[str, object]:
    """确认后通过官方方式卸载（仅桌面端）；成功后登记同步清除。"""
    _require_desktop(container, x_flux_desktop, "uninstall")
    if not payload.confirm:
        raise BadRequestError("卸载需要确认，请明确选择「确认卸载」", details={"agent": agent})
    return ok(await _start(container, agent, "uninstall"))


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: str,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """轮询安装 / 升级 / 卸载任务的实时日志与结果。"""
    job: LifecycleJob | None = _service(container).get_job(job_id)
    if job is None:
        raise NotFoundError(f"安装任务不存在或已过期：{job_id}", details={"job_id": job_id})
    return ok(job.to_dict())


async def _start(container: Container, agent: str, action: str) -> dict[str, object]:
    if container.settings.agent_sdk_only:
        raise ConflictError("此节点使用官方 SDK，请通过节点依赖管理安装 SDK", code="sdk_only")
    try:
        job = await _service(container).start(agent, action)
    except LifecycleError as exc:
        raise BadRequestError(exc.message, details={"agent": agent, "action": action}) from exc
    return job.to_dict()


__all__ = ["router"]

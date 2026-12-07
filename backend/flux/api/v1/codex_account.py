"""ChatGPT 账号（Codex 订阅通道）API。

只做登录态管理：状态 / 设备码登录 / 轮询登录结果 / 退出。
响应里不出现 access_token / refresh_token / id_token —— status 只给邮箱、套餐与过期时间。
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.core.agent_runtime.codex_account import CodexAccountService
from flux.core.agent_runtime.model_catalog import PROVIDER_CODEX_SUBSCRIPTION
from flux.errors import ConflictError, NotFoundError
from flux.schemas.api import SubscriptionProfileCreateRequest

router = APIRouter(prefix="/codex-account", tags=["codex-account"])


async def _account(container: Container, profile_id: UUID | None) -> CodexAccountService:
    if profile_id is None:
        return container.codex_account
    account = await container.key_vault.subscription_account(
        profile_id, PROVIDER_CODEX_SUBSCRIPTION
    )
    if not isinstance(account, CodexAccountService):
        raise NotFoundError("订阅账号不存在")
    return account


@router.get("/profiles")
async def list_profiles(container: Container = Depends(get_container)) -> dict[str, object]:
    return ok(await container.key_vault.list_subscriptions(PROVIDER_CODEX_SUBSCRIPTION))


@router.post("/profiles")
async def create_profile(
    payload: SubscriptionProfileCreateRequest,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    row = await container.key_vault.create_subscription(
        PROVIDER_CODEX_SUBSCRIPTION,
        payload.name,
        payload.models,
    )
    return ok({"id": str(row.id), "name": row.name, "models": row.models, "logged_in": False})


@router.get("")
async def account_status(
    profile_id: UUID | None = None,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """当前 ChatGPT 账号的登录态（不含任何令牌）。"""
    return ok((await _account(container, profile_id)).status())


@router.post("/login")
async def start_login(
    profile_id: UUID | None = None,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """发起设备码登录；返回授权链接与设备码，前端据此引导用户授权。"""
    if container.settings.agent_sdk_only:
        raise ConflictError("此节点尚未接入 SDK 订阅登录，请选用支持的密钥库模型", code="sdk_only")
    session = await (await _account(container, profile_id)).start_login()
    return ok(session)


@router.get("/login/{login_id}")
async def login_state(
    login_id: str, profile_id: UUID | None = None, container: Container = Depends(get_container)
) -> dict[str, object]:
    """轮询登录结果：starting / pending / success / failed。"""
    state = (await _account(container, profile_id)).login_state(login_id)
    if state is None:
        raise NotFoundError(f"登录会话不存在或已过期：{login_id}", details={"login_id": login_id})
    if profile_id is not None and state["status"] == "success":
        await container.key_vault.refresh_codex_subscription_models(profile_id)
    return ok(state)


@router.post("/logout")
async def logout(
    profile_id: UUID | None = None,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """退出 ChatGPT 账号：删除 Flux 账号目录里的 auth.json。"""
    return ok(await (await _account(container, profile_id)).logout())


__all__ = ["router"]

"""Claude Code 订阅（claude.ai）账号 API。

状态 / 开始登录 / 轮询 / 提交授权码 / 退出。响应里永远不出现订阅令牌：
status 只给是否已登录与登录态目录，login 只给授权链接和状态。
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.core.agent_runtime.claude_account import ClaudeAccountService
from flux.core.agent_runtime.model_catalog import PROVIDER_CLAUDE_SUBSCRIPTION
from flux.errors import ConflictError, NotFoundError
from flux.schemas.api import ClaudeLoginCodeRequest, SubscriptionProfileCreateRequest

router = APIRouter(prefix="/claude-account", tags=["claude-account"])


async def _account(container: Container, profile_id: UUID | None) -> ClaudeAccountService:
    if profile_id is None:
        return container.claude_account
    account = await container.key_vault.subscription_account(
        profile_id, PROVIDER_CLAUDE_SUBSCRIPTION
    )
    if not isinstance(account, ClaudeAccountService):
        raise NotFoundError("订阅账号不存在")
    return account


@router.get("/profiles")
async def list_profiles(container: Container = Depends(get_container)) -> dict[str, object]:
    return ok(await container.key_vault.list_subscriptions(PROVIDER_CLAUDE_SUBSCRIPTION))


@router.post("/profiles")
async def create_profile(
    payload: SubscriptionProfileCreateRequest,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    row = await container.key_vault.create_subscription(
        PROVIDER_CLAUDE_SUBSCRIPTION,
        payload.name,
        payload.models,
    )
    return ok({"id": str(row.id), "name": row.name, "models": row.models, "logged_in": False})


@router.get("")
async def account_status(
    profile_id: UUID | None = None,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """当前 Claude Code 订阅的登录态（不含任何令牌）。"""
    return ok((await _account(container, profile_id)).status())


@router.post("/login")
async def start_login(
    profile_id: UUID | None = None,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """发起官方 setup-token 登录；返回可在手机打开的授权链接。"""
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
    return ok(state)


@router.post("/login/{login_id}/code")
async def submit_code(
    login_id: str,
    payload: ClaudeLoginCodeRequest,
    profile_id: UUID | None = None,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """把浏览器授权页给出的 `code#state` 粘回登录进程。"""
    return ok(await (await _account(container, profile_id)).submit_code(login_id, payload.code))


@router.post("/logout")
async def logout(
    profile_id: UUID | None = None,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """退出 Claude Code 订阅：删除 Flux 隔离目录里的订阅令牌。"""
    return ok(await (await _account(container, profile_id)).logout())


__all__ = ["router"]

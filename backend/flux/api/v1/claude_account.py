"""Claude Code 订阅（claude.ai）账号 API。

状态 / 开始登录 / 轮询 / 提交授权码 / 退出。响应里永远不出现订阅令牌：
status 只给是否已登录与登录态目录，login 只给授权链接和状态。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.errors import NotFoundError
from flux.schemas.api import ClaudeLoginCodeRequest, SubscriptionAccountLoginRequest

router = APIRouter(prefix="/claude-account", tags=["claude-account"])
accounts_router = APIRouter(prefix="/claude-accounts", tags=["claude-account"])


@router.get("")
async def account_status(container: Container = Depends(get_container)) -> dict[str, object]:
    """当前 Claude Code 订阅的登录态（不含任何令牌）。"""
    return ok(container.claude_account.status())


@router.post("/login")
async def start_login(container: Container = Depends(get_container)) -> dict[str, object]:
    """发起官方 setup-token 登录；返回可在手机打开的授权链接。"""
    session = await container.claude_account.start_login()
    return ok(session)


@router.get("/login/{login_id}")
async def login_state(
    login_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """轮询登录结果：starting / pending / success / failed。"""
    state = container.claude_account.login_state(login_id)
    if state is None:
        raise NotFoundError(f"登录会话不存在或已过期：{login_id}", details={"login_id": login_id})
    return ok(state)


@router.post("/login/{login_id}/code")
async def submit_code(
    login_id: str,
    payload: ClaudeLoginCodeRequest,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """把浏览器授权页给出的 `code#state` 粘回登录进程。"""
    return ok(await container.claude_account.submit_code(login_id, payload.code))


@router.post("/logout")
async def logout(container: Container = Depends(get_container)) -> dict[str, object]:
    """退出 Claude Code 订阅：删除 Flux 隔离目录里的订阅令牌。

    多账号时该旧接口作用于「主账号」：只有一个账号时即该账号；有多个账号时取
    最近登录（token 文件最新）的那个，避免旧客户端 404。
    """
    return ok(await container.claude_account.logout())


# --- 多订阅账号（每个账号一个隔离目录）---


@accounts_router.get("")
async def list_accounts(container: Container = Depends(get_container)) -> dict[str, object]:
    """列出全部 Claude 订阅账号槽；`primary` 标记旧接口当前作用的账号。"""
    accounts = container.claude_account.list_accounts()
    return ok(
        {
            "accounts": accounts,
            "count": len(accounts),
            "primary_account_id": container.claude_account.primary_account_id(),
        }
    )


@accounts_router.post("/login")
async def start_account_login(
    payload: SubscriptionAccountLoginRequest | None = None,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """新开一个账号槽并开始 setup-token 登录；传 `account_id` 则重新登录已有账号。"""
    account_id = (payload.account_id or "").strip() if payload else ""
    session = await container.claude_account.start_login(
        account_id or None, new_account=not account_id
    )
    return ok(session)


@accounts_router.get("/logins/{login_id}")
async def account_login_state(
    login_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """轮询多账号登录会话：starting / pending / success / failed。"""
    state = container.claude_account.login_state(login_id)
    if state is None:
        raise NotFoundError(f"登录会话不存在或已过期：{login_id}", details={"login_id": login_id})
    return ok(state)


@accounts_router.post("/logins/{login_id}/code")
async def account_submit_code(
    login_id: str,
    payload: ClaudeLoginCodeRequest,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """把浏览器授权页给出的 `code#state` 粘回对应账号的登录进程。"""
    return ok(await container.claude_account.submit_code(login_id, payload.code))


@accounts_router.get("/{account_id}")
async def get_account_status(
    account_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """某个 Claude 订阅账号槽的登录态（不含任何令牌）。"""
    return ok(container.claude_account.status(account_id))


@accounts_router.post("/{account_id}/primary")
async def set_primary_account(
    account_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """把指定账号设为显式主账号；账号不存在 404，未完成登录 422。"""
    primary = container.claude_account.set_primary(account_id)
    return ok({"primary_account_id": primary})


@accounts_router.post("/{account_id}/logout")
async def logout_account(
    account_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """退出指定 Claude 订阅账号：删除该账号目录及其订阅令牌。

    若退出的是主账号，响应里带 `primary_changed` 提示（已把最近使用的剩余账号
    提为主账号；没有剩余账号则清除标记）。
    """
    return ok(await container.claude_account.logout(account_id))


__all__ = ["accounts_router", "router"]

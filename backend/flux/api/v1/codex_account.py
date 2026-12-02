"""ChatGPT 账号（Codex 订阅通道）API。

只做登录态管理：状态 / 设备码登录 / 轮询登录结果 / 退出。
响应里不出现 access_token / refresh_token / id_token —— status 只给邮箱、套餐与过期时间。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.errors import NotFoundError
from flux.schemas.api import SubscriptionAccountLoginRequest

router = APIRouter(prefix="/codex-account", tags=["codex-account"])
accounts_router = APIRouter(prefix="/codex-accounts", tags=["codex-account"])


@router.get("")
async def account_status(container: Container = Depends(get_container)) -> dict[str, object]:
    """当前 ChatGPT 账号的登录态（不含任何令牌）。"""
    return ok(container.codex_account.status())


@router.post("/login")
async def start_login(container: Container = Depends(get_container)) -> dict[str, object]:
    """发起设备码登录；返回授权链接与设备码，前端据此引导用户授权。"""
    session = await container.codex_account.start_login()
    return ok(session)


@router.get("/login/{login_id}")
async def login_state(
    login_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """轮询登录结果：starting / pending / success / failed。"""
    state = container.codex_account.login_state(login_id)
    if state is None:
        raise NotFoundError(f"登录会话不存在或已过期：{login_id}", details={"login_id": login_id})
    return ok(state)


@router.post("/logout")
async def logout(container: Container = Depends(get_container)) -> dict[str, object]:
    """退出 ChatGPT 账号：删除 Flux 账号目录里的 auth.json。

    多账号时该旧接口作用于「主账号」：只有一个账号时即该账号；有多个账号时取
    最近登录（auth.json 最新）的那个，避免旧客户端 404。
    """
    return ok(await container.codex_account.logout())


# --- 多订阅账号（每个账号一个隔离目录）---


@accounts_router.get("")
async def list_accounts(container: Container = Depends(get_container)) -> dict[str, object]:
    """列出全部 ChatGPT 账号槽；`primary` 标记旧接口当前作用的账号。"""
    accounts = container.codex_account.list_accounts()
    return ok(
        {
            "accounts": accounts,
            "count": len(accounts),
            "primary_account_id": container.codex_account.primary_account_id(),
        }
    )


@accounts_router.post("/login")
async def start_account_login(
    payload: SubscriptionAccountLoginRequest | None = None,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """新开一个账号槽并开始设备码登录；传 `account_id` 则重新登录已有账号。"""
    account_id = (payload.account_id or "").strip() if payload else ""
    session = await container.codex_account.start_login(
        account_id or None, new_account=not account_id
    )
    return ok(session)


@accounts_router.get("/logins/{login_id}")
async def account_login_state(
    login_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """轮询多账号登录会话：starting / pending / success / failed。"""
    state = container.codex_account.login_state(login_id)
    if state is None:
        raise NotFoundError(f"登录会话不存在或已过期：{login_id}", details={"login_id": login_id})
    return ok(state)


@accounts_router.get("/{account_id}")
async def get_account_status(
    account_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """某个 ChatGPT 账号槽的登录态（不含任何令牌）。"""
    return ok(container.codex_account.status(account_id))


@accounts_router.post("/{account_id}/primary")
async def set_primary_account(
    account_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """把指定账号设为显式主账号；账号不存在 404，未完成登录 422。"""
    primary = container.codex_account.set_primary(account_id)
    return ok({"primary_account_id": primary})


@accounts_router.post("/{account_id}/logout")
async def logout_account(
    account_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """退出指定 ChatGPT 账号：删除该账号目录及其登录态。

    若退出的是主账号，响应里带 `primary_changed` 提示（已把最近使用的剩余账号
    提为主账号；没有剩余账号则清除标记）。
    """
    return ok(await container.codex_account.logout(account_id))


__all__ = ["accounts_router", "router"]

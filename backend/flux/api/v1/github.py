"""GitHub API：账号授权、仓库浏览与提交。

主授权链路是 Authorization Code（PKCE）：`/oauth/start` 返回 GitHub 授权页地址，
浏览器回跳后 App 把 code + state 交给 `/oauth/callback` 换票。设备码与手工令牌
作为旧客户端回退保留。令牌由服务层加密落盘，本层响应里永远不出现令牌。
仓库读取覆盖用户可见的全部仓库（含私有），提交与建 PR 是显式动作，不会被 Agent
静默触发（MCP 侧另有权限门与审批标记）。
"""

from __future__ import annotations

import html

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse

from flux.api.auth import request_cloud_access_token
from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.errors import AIOSError, NotFoundError
from flux.schemas.api import (
    GitHubCommitRequest,
    GitHubOAuthCallbackRequest,
    GitHubOAuthStartRequest,
    GitHubPullRequestCreate,
    GitHubTokenRequest,
)

router = APIRouter(prefix="/github", tags=["github"])
#: 公开路由：GitHub 浏览器回跳时没有本机 REST 令牌，不能挂在 require_rest_auth 下。
public_router = APIRouter(prefix="/github", tags=["github"])


@router.get("/status")
async def github_status(
    request: Request, container: Container = Depends(get_container)
) -> dict[str, object]:
    """当前 GitHub 登录态（不含令牌）；登录账号云时优先云端状态。"""
    return ok(
        await container.github.current_status(
            cloud_access_token=_request_cloud_token(request, container)
        )
    )


@router.post("/device/start")
async def start_device_login(
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """申请设备码：返回授权地址与用户码，前端引导用户去浏览器授权。"""
    return ok(await container.github.start_device_login())


@router.get("/device/{flow_id}")
async def device_login_state(
    flow_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """轮询设备码登录结果：pending / success / failed / expired / cancelled。"""
    state = await container.github.device_login_state(flow_id)
    if state is None:
        raise NotFoundError(f"登录会话不存在或已过期：{flow_id}", details={"flow_id": flow_id})
    return ok(state)


@router.post("/oauth/start")
async def start_oauth(
    request: Request,
    payload: GitHubOAuthStartRequest | None = None,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """创建 state + PKCE，返回 GitHub 授权页地址（App / 桌面 / 网页打开）。"""
    client_kind = (payload.client_kind if payload is not None else "desktop") or "desktop"
    cloud_token = _request_cloud_token(request, container)
    return ok(
        await container.github.start_oauth(
            client_kind=client_kind,
            cloud_access_token=cloud_token,
        )
    )


@router.post("/oauth/callback")
async def complete_oauth(
    payload: GitHubOAuthCallbackRequest,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """App 回传浏览器拿到的 code + state，服务端换票并保存登录态。"""
    return ok(await container.github.complete_oauth(payload.code, payload.state))


@public_router.get("/oauth/callback", response_class=HTMLResponse)
async def complete_oauth_browser(
    code: str = Query(default=""),
    state: str = Query(default=""),
    error: str = Query(default=""),
    error_description: str = Query(default=""),
    container: Container = Depends(get_container),
) -> HTMLResponse:
    """GitHub 浏览器统一 HTTPS 回调（免 REST 鉴权）；返回一张中文结果页。"""
    if error.strip():
        if error.strip() == "access_denied":
            return _oauth_html(
                "已取消连接 GitHub",
                "你取消了 GitHub 授权，Flux 没有保存任何令牌。",
                ok=False,
            )
        return _oauth_html("授权失败", _callback_error_text(error, error_description), ok=False)
    if not code.strip():
        return _oauth_html("授权失败", "缺少授权码，请回到 Flux 重新连接 GitHub", ok=False)
    try:
        status = await container.github.complete_oauth(code, state)
    except AIOSError as exc:
        return _oauth_html("授权失败", exc.message, ok=False)
    login = str(status.get("login") or "").strip()
    client_kind = str(status.get("client_kind") or "desktop")
    return _oauth_success_html(client_kind, login)


def _request_cloud_token(request: Request, container: Container) -> str | None:
    """请求头里带的是账号云 JWT 时交给服务层；其它令牌（本机 REST 令牌）忽略。"""
    return request_cloud_access_token(request, container.settings)


def _callback_error_text(error: str, description: str) -> str:
    if description.strip():
        return f"GitHub 授权失败：{description.strip()}"
    return f"GitHub 授权失败：{error.strip()}"


def _oauth_success_html(client_kind: str, login: str) -> HTMLResponse:
    """成功页：mobile 尝试拉起 App；桌面 / 网页提示关闭页面并等待轮询。"""
    who = f"已连接 @{login}。" if login else "已连接 GitHub。"
    if client_kind == "mobile":
        deep_link = "flux://github-link?status=success"
        message = f"{who}正在返回 Flux App…若没有自动跳转，请点击下方按钮。"
        actions = (
            f'<p style="margin:22px 0 0;"><a href="{deep_link}" '
            'style="display:inline-block;padding:10px 18px;border-radius:10px;'
            'background:#111827;color:#fff;text-decoration:none;font-size:14px;">'
            "返回 Flux App</a></p>"
        )
        head_extra = (
            f'<meta http-equiv="refresh" content="0;url={deep_link}" />'
            f"<script>setTimeout(function(){{window.location.href='{deep_link}';}},200);</script>"
        )
        return _oauth_html(
            "授权成功",
            message,
            ok=True,
            head_extra=head_extra,
            actions=actions,
        )
    message = f"{who}可关闭此页面，Flux 将自动刷新状态。"
    return _oauth_html("授权成功", message, ok=True)


def _oauth_html(
    title: str,
    message: str,
    *,
    ok: bool,
    head_extra: str = "",
    actions: str = "",
) -> HTMLResponse:
    color = "#059669" if ok else "#e11d48"
    body = (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8" />'
        '<meta name="viewport" content="width=device-width, initial-scale=1" />'
        f"<title>{html.escape(title)}</title>{head_extra}</head>"
        '<body style="margin:0;min-height:100vh;display:flex;align-items:center;'
        "justify-content:center;background:#f6f7f9;color:#1d1f23;"
        'font-family:system-ui,-apple-system,sans-serif;">'
        '<main style="max-width:420px;padding:32px 24px;text-align:center;">'
        f'<h1 style="font-size:20px;margin:0 0 10px;color:{color};">'
        f"{html.escape(title)}</h1>"
        '<p style="font-size:14px;line-height:1.7;color:#52565e;margin:0;">'
        f"{html.escape(message)}</p>{actions}"
        "</main></body></html>"
    )
    return HTMLResponse(body, status_code=200 if ok else 400)


@router.post("/token")
async def save_token(
    payload: GitHubTokenRequest, container: Container = Depends(get_container)
) -> dict[str, object]:
    """保存手工提供的令牌（Personal Access Token 回退路径）。"""
    return ok(await container.github.save_token(payload.token, kind=payload.kind))


@router.post("/logout")
async def logout(
    request: Request, container: Container = Depends(get_container)
) -> dict[str, object]:
    """退出 GitHub 账号：有云会话时删除云端托管凭据，再清本地加密登录态。"""
    return ok(
        await container.github.logout(cloud_access_token=_request_cloud_token(request, container))
    )


@router.delete("/logout")
async def logout_delete(
    request: Request, container: Container = Depends(get_container)
) -> dict[str, object]:
    """退出 GitHub 账号（DELETE 别名，语义与 POST /logout 相同）。"""
    return ok(
        await container.github.logout(cloud_access_token=_request_cloud_token(request, container))
    )


@router.get("/repos")
async def list_repos(
    request: Request,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=50, ge=1, le=100),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """列出当前账号可见的全部仓库（含私有 / 组织仓库）。"""
    return ok(
        await container.github.list_repos(
            page=page,
            per_page=per_page,
            cloud_access_token=_request_cloud_token(request, container),
        )
    )


@router.get("/repos/{owner}/{repo}")
async def get_repo(
    owner: str,
    repo: str,
    request: Request,
    container: Container = Depends(get_container),
) -> dict:
    return ok(
        await container.github.get_repo(
            owner, repo, cloud_access_token=_request_cloud_token(request, container)
        )
    )


@router.get("/repos/{owner}/{repo}/branches")
async def list_branches(
    owner: str,
    repo: str,
    request: Request,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    return ok(
        await container.github.list_branches(
            owner, repo, cloud_access_token=_request_cloud_token(request, container)
        )
    )


@router.get("/repos/{owner}/{repo}/file")
async def read_file(
    owner: str,
    repo: str,
    request: Request,
    path: str = Query(min_length=1),
    ref: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    return ok(
        await container.github.read_file(
            owner,
            repo,
            path,
            ref=ref,
            cloud_access_token=_request_cloud_token(request, container),
        )
    )


@router.post("/repos/{owner}/{repo}/commit")
async def commit_files(
    owner: str,
    repo: str,
    payload: GitHubCommitRequest,
    request: Request,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """把一组文件提交到指定分支（逐个文件走 Contents API）。"""
    files = [item.model_dump() for item in payload.files]
    return ok(
        await container.github.commit_files(
            owner,
            repo,
            branch=payload.branch,
            message=payload.message,
            files=files,
            cloud_access_token=_request_cloud_token(request, container),
        )
    )


@router.post("/repos/{owner}/{repo}/pulls")
async def create_pull_request(
    owner: str,
    repo: str,
    payload: GitHubPullRequestCreate,
    request: Request,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    return ok(
        await container.github.create_pull_request(
            owner,
            repo,
            title=payload.title,
            head=payload.head,
            base=payload.base,
            body=payload.body,
            cloud_access_token=_request_cloud_token(request, container),
        )
    )


@router.get("/repos/{owner}/{repo}/pulls")
async def list_pull_requests(
    owner: str,
    repo: str,
    request: Request,
    state: str = Query(default="open"),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    return ok(
        await container.github.list_pull_requests(
            owner,
            repo,
            state=state,
            cloud_access_token=_request_cloud_token(request, container),
        )
    )


__all__ = ["public_router", "router"]

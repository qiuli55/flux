"""Gemini 订阅 API（企业 Google Cloud OAuth + 个人 API Key 指引）。

- `GET /gemini`：登录态 / 项目 / 个人路径 / 额度说明；响应与日志永远不带 token。
- `POST /gemini/login`：只启动**企业** Google Cloud OAuth（授权码 + PKCE）。
- `GET /gemini/login/{id}`：轮询 starting / pending / success / failed。
- `GET|POST /gemini/oauth/callback`：浏览器 HTTPS 回调 + 客户端回传双通道。
- `POST /gemini/project`：保存 Google Cloud 项目 ID 与 location。
- `POST /gemini/logout`：撤销并删除本机 / 账号云托管凭据。

个人 Antigravity / Google AI 订阅**没有**登录入口：个人用户走 Google AI Studio
API Key + 密钥库（`personal_path` 字段给出官方链接）。
"""

from __future__ import annotations

import html

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.errors import AIOSError, NotFoundError

router = APIRouter(prefix="/gemini", tags=["gemini"])
#: 浏览器直达的回调必须豁免 REST 鉴权：Google 带着 code+state 跳回来时没有 Flux 令牌。
#: 安全性由一次性 state + PKCE verifier 保证；别的 Gemini 端点仍然要求鉴权。
public_router = APIRouter(prefix="/gemini", tags=["gemini"])


class GeminiOAuthCallbackIn(BaseModel):
    code: str = Field(default="", max_length=4096, description="Google 授权码")
    state: str = Field(default="", max_length=256, description="服务端下发的 state")


class GeminiProjectIn(BaseModel):
    project_id: str = Field(min_length=1, max_length=64, description="Google Cloud 项目 ID")
    location: str = Field(default="", max_length=64, description="Vertex location，如 global")


@router.get("")
async def gemini_status(container: Container = Depends(get_container)) -> dict[str, object]:
    """当前 Gemini 订阅状态（不含任何令牌）。"""
    return ok(await container.gemini_subscription.status())


@router.post("/login")
async def start_login(container: Container = Depends(get_container)) -> dict[str, object]:
    """启动企业 Google Cloud OAuth；未配置客户端时返回清晰中文错误。"""
    return ok(await container.gemini_subscription.start_login())


@router.get("/login/{login_id}")
async def login_state(
    login_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """轮询企业登录结果：pending / success / failed。"""
    state = container.gemini_subscription.login_state(login_id)
    if state is None:
        raise NotFoundError(f"登录会话不存在或已过期：{login_id}", details={"login_id": login_id})
    return ok(state)


@public_router.get("/oauth/callback", response_class=HTMLResponse)
async def complete_oauth_browser(
    code: str = Query(default=""),
    state: str = Query(default=""),
    error: str = Query(default=""),
    container: Container = Depends(get_container),
) -> HTMLResponse:
    """浏览器直达的 HTTPS 回调（内置浏览器 / 系统浏览器）。"""
    if error.strip():
        message = (
            "已取消企业 Google Cloud 授权，请回到 Flux 重试"
            if error.strip() == "access_denied"
            else "企业 Google Cloud 授权失败，请回到 Flux 重试"
        )
        # P3-1：消费 / 作废 state 并把会话标为 failed，之后同一 state 不能再换票。
        container.gemini_subscription.fail_login(state, message)
        return _result_html("授权未完成", message, ok=False)
    if not code.strip():
        return _result_html(
            "授权失败", "缺少授权码，请回到 Flux 重新登录企业 Google Cloud 账号", ok=False
        )
    try:
        result = await container.gemini_subscription.complete_oauth(code, state)
    except AIOSError as exc:
        return _result_html("授权失败", exc.message, ok=False)
    email = str(result.get("email") or "").strip()
    if result.get("needs_project"):
        detail = (
            f"已授权 {email}，还需回到 Flux 填写 Google Cloud 项目 ID 与 location。"
            if email
            else "已授权企业 Google Cloud 账号，还需回到 Flux 填写项目 ID 与 location。"
        )
    else:
        detail = (
            f"已连接 {email}，可以回到 Flux 继续。" if email else "已连接企业 Google Cloud 账号。"
        )
    return _result_html("授权成功", detail, ok=True)


@router.post("/oauth/callback")
async def complete_oauth(
    payload: GeminiOAuthCallbackIn, container: Container = Depends(get_container)
) -> dict[str, object]:
    """客户端把浏览器拿到的 code + state 交回（与 GitHub 相同的双通道）。"""
    return ok(await container.gemini_subscription.complete_oauth(payload.code, payload.state))


@router.post("/project")
async def save_project(
    payload: GeminiProjectIn, container: Container = Depends(get_container)
) -> dict[str, object]:
    """保存 / 更新 Google Cloud 项目与 location；保存后状态才可能变成 connected。"""
    return ok(await container.gemini_subscription.set_project(payload.project_id, payload.location))


@router.post("/logout")
async def logout(container: Container = Depends(get_container)) -> dict[str, object]:
    """退出企业登录：撤销 token 并删除本机与账号云托管凭据。"""
    return ok(await container.gemini_subscription.logout())


def _result_html(title: str, message: str, *, ok: bool) -> HTMLResponse:
    color = "#059669" if ok else "#e11d48"
    body = (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8" />'
        '<meta name="viewport" content="width=device-width, initial-scale=1" />'
        f"<title>{html.escape(title)}</title></head>"
        '<body style="margin:0;min-height:100vh;display:flex;align-items:center;'
        "justify-content:center;background:#f6f7f9;color:#1d1f23;"
        'font-family:system-ui,-apple-system,sans-serif;">'
        '<main style="max-width:440px;padding:32px 24px;text-align:center;">'
        f'<h1 style="font-size:20px;margin:0 0 10px;color:{color};">'
        f"{html.escape(title)}</h1>"
        '<p style="font-size:14px;line-height:1.7;color:#52565e;margin:0;">'
        f"{html.escape(message)}</p>"
        "</main></body></html>"
    )
    # P3-2：回调页不需要外链资源，也不应被缓存 / 被嵌入 / 泄露 referrer。
    headers = {
        "Content-Security-Policy": (
            "default-src 'none'; style-src 'unsafe-inline'; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        ),
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
        "Pragma": "no-cache",
        "X-Frame-Options": "DENY",
    }
    return HTMLResponse(body, status_code=200 if ok else 400, headers=headers)


__all__ = ["public_router", "router"]

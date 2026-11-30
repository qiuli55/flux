"""MCP OAuth 统一回调（免 Bearer）。

浏览器在第三方授权页完成后回到 `GET /api/v1/mcp/oauth/callback`。这个 GET
**不能要求本机 REST 令牌**（浏览器跳转带不上），安全性来自账号云签发、一次性
消费的 `state`：任何人拿到已消费或伪造的 state 都无法写入连接。

成功时：
1. HMAC 消费账号云上的 state（绑定 user_id + PKCE verifier + connector 元数据）；
2. 用 code + verifier 换票；
3. 带 token 调 tools/list 验证；
4. 令牌加密写入账号云，状态标 connected。
失败 / 取消 / state 无效都只返回中文结果页，绝不把失败标成已连接。
"""

from __future__ import annotations

from html import escape
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse

from flux.api.deps import get_container
from flux.container import Container
from flux.core.mcp_oauth import McpOauthError
from flux.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/mcp/oauth", tags=["mcp-oauth"])

_STYLE = """
:root { color-scheme: light dark; }
body { margin: 0; min-height: 100vh; display: flex; align-items: center;
       justify-content: center; font-family: -apple-system, BlinkMacSystemFont,
       "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
       background: #f5f5f7; color: #1d1d1f; }
@media (prefers-color-scheme: dark) { body { background: #1c1c1e; color: #f5f5f7; } }
.card { width: min(420px, calc(100vw - 48px)); padding: 32px 28px;
        border-radius: 18px; background: #fff;
        box-shadow: 0 12px 40px rgba(0,0,0,.12); text-align: center; }
@media (prefers-color-scheme: dark) { .card { background: #2c2c2e;
        box-shadow: none; } }
.badge { width: 56px; height: 56px; border-radius: 50%; margin: 0 auto 18px;
         display: flex; align-items: center; justify-content: center;
         font-size: 28px; color: #fff; }
.ok { background: #34c759; } .fail { background: #ff3b30; }
h1 { font-size: 20px; margin: 0 0 10px; }
p { font-size: 14px; line-height: 1.7; margin: 8px 0; color: #6e6e73; }
@media (prefers-color-scheme: dark) { p { color: #aeaeb2; } }
a { color: #0a84ff; text-decoration: none; }
"""


def _page(
    *,
    ok: bool,
    title: str,
    message: str,
    deep_link: str = "",
) -> str:
    badge = "✓" if ok else "!"
    badge_class = "ok" if ok else "fail"
    link = ""
    if deep_link:
        # 只带 connector_id 与状态，不带 code / token；桌面与 Web 会忽略这个跳转。
        link = (
            f'<p><a href="{escape(deep_link)}">返回 Flux</a></p>'
            f"<script>setTimeout(function(){{location.href={deep_link!r}}},300);</script>"
        )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} - Flux</title>
<style>{_STYLE}</style>
</head>
<body>
<main class="card">
  <div class="badge {badge_class}">{badge}</div>
  <h1>{escape(title)}</h1>
  <p>{escape(message)}</p>
  {link}
  <p>你可以关闭此页面，回到 Flux 查看连接状态。</p>
</main>
</body>
</html>"""


def _html(
    *,
    ok: bool,
    title: str,
    message: str,
    deep_link: str = "",
    status_code: int,
) -> HTMLResponse:
    return HTMLResponse(
        _page(ok=ok, title=title, message=message, deep_link=deep_link),
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/callback", response_class=HTMLResponse)
async def oauth_callback(
    request: Request,
    code: str = Query(default=""),
    state: str = Query(default=""),
    error: str = Query(default=""),
    container: Container = Depends(get_container),
) -> HTMLResponse:
    """第三方授权回跳：免 Bearer，只靠一次性 state 验权。"""
    if error:
        if error == "access_denied":
            return _html(
                ok=False,
                title="已取消授权",
                message="你取消了授权，连接没有建立。需要时可以重新点击连接。",
                status_code=400,
            )
        logger.info("MCP OAuth 回调带 error=%s", error[:64])
        return _html(
            ok=False,
            title="授权未完成",
            message="第三方服务没有完成授权，请回 Flux 重新发起连接。",
            status_code=400,
        )
    if not code or not state:
        return _html(
            ok=False,
            title="授权链接不完整",
            message="缺少授权码或状态参数，请回 Flux 重新发起连接。",
            status_code=400,
        )

    service = container.mcp_connectors
    try:
        result = await service.complete_oauth(state, code)
    except McpOauthError as exc:
        # 失败原因可能来自上游换票响应（含 error_description），只在日志里截断记录，
        # 结果页统一用固定中文文案，避免把第三方内容回显到浏览器。
        logger.info("MCP OAuth 回调失败：%s", str(exc)[:200])
        return _html(
            ok=False,
            title="连接失败",
            message="授权未能完成，请回 Flux 重新发起连接。",
            status_code=400,
        )
    except Exception:  # noqa: BLE001 - 页面必须给出可读结果，不能裸 500
        logger.exception("MCP OAuth 回调未预期异常")
        return _html(
            ok=False,
            title="连接失败",
            message="连接过程中出现异常，请稍后在 Flux 中重试。",
            status_code=500,
        )

    connector_id = str(result.get("connector_id") or "")
    if str(result.get("status")) != "connected":
        # probe.error 可能夹带上游响应内容，只写日志，页面固定中文。
        logger.info(
            "MCP OAuth 回调未完成 connector=%s reason=%s",
            connector_id[:64],
            str(result.get("error") or "")[:200],
        )
        return _html(
            ok=False,
            title="连接未完成",
            message="授权成功，但未能确认该 MCP 服务可用，请回 Flux 查看连接状态或重试。",
            status_code=400,
        )

    name = str(result.get("name") or "MCP 服务")
    tools = result.get("tools") or []
    deep_link = "flux://mcp-link?status=success&connector_id=" + quote(connector_id, safe="")
    return _html(
        ok=True,
        title="已连接",
        message=f"{name} 已授权，共发现 {len(tools)} 个工具。",
        deep_link=deep_link,
        status_code=200,
    )


__all__ = ["router"]

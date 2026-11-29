"""设置页「连接器」API（内置目录 + 官方远程 MCP + 自定义 MCP 服务器）。

与 `/api/v1/connectors/execute`（Agent 执行 connector action，主规格 §12.7）分离：
本路由只做连接器设置，不改旧 action API 的契约。

OAuth 主路径：`POST /oauth/start` 返回授权 URL；浏览器授权后统一 HTTPS 回调
（`GET /api/v1/mcp/oauth/callback`，免 Bearer）完成换票。手动令牌只在发现不可用时
作为次要入口，且令牌不进入任何列表响应。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.schemas.api import McpConnectorCreateRequest, McpOauthStartRequest

router = APIRouter(prefix="/mcp-connectors", tags=["mcp-connectors"])


@router.get("")
async def list_connectors(container: Container = Depends(get_container)) -> dict[str, object]:
    """GitHub + 官方目录 + 用户自定义连接器（连接状态合并账号云）。"""
    return ok(await container.mcp_connectors.list_all_live(container.github.status()))


@router.post("")
async def add_connector(
    payload: McpConnectorCreateRequest,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """探测自定义 MCP 服务器。

    - 公开可用：保存并标记 connected；
    - 需要 OAuth：返回 `status=needs_auth`（不再报「只支持无需额外鉴权」）；
    - 手动令牌：仅在自动发现不可用时提供，令牌加密存账号云。
    """
    return ok(
        await container.mcp_connectors.add(
            payload.name,
            payload.url,
            access_token=payload.access_token or "",
            auth_mode=payload.auth_mode or "",
            client_kind=payload.client_kind,
        )
    )


@router.post("/oauth/start")
async def start_oauth(
    payload: McpOauthStartRequest,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """生成 state + PKCE 并登记到账号云，返回授权 URL（不返回 verifier）。"""
    return ok(
        await container.mcp_connectors.oauth_start(
            connector_id=payload.connector_id,
            name=payload.name,
            url=payload.url,
            client_kind=payload.client_kind,
        )
    )


@router.post("/{connector_id}/probe")
async def probe_connector(
    connector_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """重新测试连接器；OAuth 连接会带云端 token，过期自动刷新。"""
    return ok(await container.mcp_connectors.probe(connector_id))


@router.delete("/{connector_id}")
async def delete_connector(
    connector_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """移除自定义连接器（一并删云端凭据）；官方目录只断开，不消失。"""
    return ok(await container.mcp_connectors.remove(connector_id))


__all__ = ["router"]

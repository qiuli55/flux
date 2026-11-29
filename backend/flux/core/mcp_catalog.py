"""第一批官方远程 MCP 目录。

目录项只描述「如何连接」与「是否当前可用」，不包含任何用户凭据。
- `dcr`：支持动态客户端注册 + PKCE，可直接连接；
- `preregistered`：必须使用 Flux 预注册的应用凭据（Google / Slack），缺凭据时不可用；
- `unavailable`：服务方限制或 Flux 尚未获准，不发起 OAuth 主路径。

GitHub 不在这里：它仍是既有的 `github` 内置连接器（非 MCP），保持原 action。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from flux.config import Settings

AUTH_MODE_DCR = "dcr"
AUTH_MODE_PREREGISTERED = "preregistered"
AUTH_MODE_UNAVAILABLE = "unavailable"

#: 缺凭据时的统一中文说明
MISSING_CREDENTIALS_REASON = "Flux 尚未配置该服务的应用凭据，暂无法连接"
FIGMA_UNAVAILABLE_REASON = (
    "Figma 远程 MCP 目前只允许已进入官方 MCP 目录的客户端连接，Flux 尚未获准，暂无法连接。"
)


@dataclass(frozen=True)
class McpCatalogEntry:
    id: str
    name: str
    description: str
    url: str
    auth_mode: str = AUTH_MODE_DCR
    scopes: tuple[str, ...] = ()
    #: preregistered 时的应用凭据提供方（google / slack）
    provider: str = ""
    #: 固定不可用原因（auth_mode=unavailable）
    unavailable_reason: str = ""
    #: True 时优先使用 PRP 返回的 scopes_supported
    use_discovered_scopes: bool = False
    #: 令牌端点已由服务方公开文档固定，发现失败时兜底
    authorization_endpoint: str = ""
    token_endpoint: str = ""
    #: 部分服务（Slack v2_user）用 user_scope 而非 scope
    authorize_scope_param: str = "scope"
    #: 授权页附加参数（例如 Google 的 access_type=offline）
    extra_authorize_params: Mapping[str, str] = field(default_factory=dict)
    featured: bool = True

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "url": self.url,
            "kind": "builtin",
            "auth_mode": self.auth_mode,
            "provider": self.provider or None,
            "featured": self.featured,
        }


_GOOGLE_SCOPES_EXTRA = {
    "access_type": "offline",
    "prompt": "consent",
    "include_granted_scopes": "true",
}


CATALOG: tuple[McpCatalogEntry, ...] = (
    McpCatalogEntry(
        id="notion",
        name="Notion",
        description="读取与更新 Notion 工作区中的页面和数据库",
        url="https://mcp.notion.com/mcp",
        auth_mode=AUTH_MODE_DCR,
        scopes=("default",),
    ),
    McpCatalogEntry(
        id="linear",
        name="Linear",
        description="查找、创建与更新 Linear 的 issue、项目与文档",
        url="https://mcp.linear.app/mcp",
        auth_mode=AUTH_MODE_DCR,
        scopes=("read", "write"),
    ),
    McpCatalogEntry(
        id="figma",
        name="Figma",
        description="读取与操作 Figma 设计文件",
        url="https://mcp.figma.com/mcp",
        auth_mode=AUTH_MODE_UNAVAILABLE,
        scopes=("mcp:connect",),
        unavailable_reason=FIGMA_UNAVAILABLE_REASON,
    ),
    McpCatalogEntry(
        id="gmail",
        name="Gmail",
        description="搜索、阅读与撰写 Gmail 邮件",
        url="https://gmailmcp.googleapis.com/mcp/v1",
        auth_mode=AUTH_MODE_PREREGISTERED,
        provider="google",
        scopes=("https://www.googleapis.com/auth/gmail.modify",),
        authorization_endpoint="https://accounts.google.com/o/oauth2/v2/auth",
        token_endpoint="https://oauth2.googleapis.com/token",
        extra_authorize_params=_GOOGLE_SCOPES_EXTRA,
    ),
    McpCatalogEntry(
        id="google-calendar",
        name="Google Calendar",
        description="查看与安排 Google 日历日程",
        url="https://calendarmcp.googleapis.com/mcp/v1",
        auth_mode=AUTH_MODE_PREREGISTERED,
        provider="google",
        scopes=("https://www.googleapis.com/auth/calendar",),
        authorization_endpoint="https://accounts.google.com/o/oauth2/v2/auth",
        token_endpoint="https://oauth2.googleapis.com/token",
        extra_authorize_params=_GOOGLE_SCOPES_EXTRA,
    ),
    McpCatalogEntry(
        id="google-drive",
        name="Google Drive",
        description="读取与管理 Google Drive 文件",
        url="https://drivemcp.googleapis.com/mcp/v1",
        auth_mode=AUTH_MODE_PREREGISTERED,
        provider="google",
        scopes=(),
        use_discovered_scopes=True,
        authorization_endpoint="https://accounts.google.com/o/oauth2/v2/auth",
        token_endpoint="https://oauth2.googleapis.com/token",
        extra_authorize_params=_GOOGLE_SCOPES_EXTRA,
    ),
    McpCatalogEntry(
        id="atlassian",
        name="Atlassian",
        description="搜索与处理 Jira、Confluence 等工作项",
        url="https://mcp.atlassian.com/v2/mcp",
        auth_mode=AUTH_MODE_DCR,
        scopes=(),
        use_discovered_scopes=True,
    ),
    McpCatalogEntry(
        id="gitlab",
        name="GitLab.com",
        description="访问 GitLab.com 上的项目、议题与合并请求",
        url="https://gitlab.com/api/v4/mcp",
        auth_mode=AUTH_MODE_DCR,
        scopes=("mcp",),
    ),
    McpCatalogEntry(
        id="slack",
        name="Slack",
        description="搜索、阅读与发送 Slack 消息",
        url="https://mcp.slack.com/mcp",
        auth_mode=AUTH_MODE_PREREGISTERED,
        provider="slack",
        scopes=(),
        use_discovered_scopes=True,
        authorization_endpoint="https://slack.com/oauth/v2_user/authorize",
        token_endpoint="https://slack.com/api/oauth.v2.user.access",
        authorize_scope_param="user_scope",
    ),
)

CATALOG_BY_ID: dict[str, McpCatalogEntry] = {entry.id: entry for entry in CATALOG}


def get_entry(connector_id: str) -> McpCatalogEntry | None:
    return CATALOG_BY_ID.get((connector_id or "").strip().lower())


def credentials_for(settings: Settings, entry: McpCatalogEntry) -> tuple[str, str] | None:
    """预注册应用凭据；未配置返回 None（目录项不可用，不发起注定失败的 OAuth）。"""
    if entry.provider == "google":
        client_id = (settings.mcp_google_client_id or "").strip()
        client_secret = (settings.mcp_google_client_secret or "").strip()
    elif entry.provider == "slack":
        client_id = (settings.mcp_slack_client_id or "").strip()
        client_secret = (settings.mcp_slack_client_secret or "").strip()
    else:
        return None
    if not client_id or not client_secret:
        return None
    return client_id, client_secret


def availability(settings: Settings, entry: McpCatalogEntry) -> tuple[bool, str]:
    """返回 (是否可用, 不可用原因)。"""
    if entry.auth_mode == AUTH_MODE_UNAVAILABLE:
        return False, entry.unavailable_reason or "当前不可用"
    if entry.auth_mode == AUTH_MODE_PREREGISTERED and credentials_for(settings, entry) is None:
        return False, MISSING_CREDENTIALS_REASON
    return True, ""


__all__ = [
    "AUTH_MODE_DCR",
    "AUTH_MODE_PREREGISTERED",
    "AUTH_MODE_UNAVAILABLE",
    "CATALOG",
    "CATALOG_BY_ID",
    "FIGMA_UNAVAILABLE_REASON",
    "MISSING_CREDENTIALS_REASON",
    "McpCatalogEntry",
    "availability",
    "credentials_for",
    "get_entry",
]

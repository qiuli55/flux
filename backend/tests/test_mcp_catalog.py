"""第一批官方远程 MCP 目录：状态、可用性与中文文案。"""

from __future__ import annotations

from pathlib import Path

from flux.config import Settings
from flux.core.mcp_catalog import (
    AUTH_MODE_DCR,
    AUTH_MODE_PREREGISTERED,
    AUTH_MODE_UNAVAILABLE,
    CATALOG,
    get_entry,
)
from flux.core.mcp_connectors import McpConnectorService
from flux.core.mcp_probe import McpProbeResult


class _PublicProber:
    """Google 风格：未认证探测也返回 200 与工具列表。"""

    async def probe(self, url: str, *, authorization: str = "") -> McpProbeResult:
        return McpProbeResult(ok=True, tools=("read",), server_name="google-style")


def _settings(tmp_path: Path, **overrides) -> Settings:
    base = Settings(
        env="test",
        log_level="WARNING",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'catalog.db'}",
        mcp_connectors_file=str(tmp_path / "mcp-connectors.json"),
        cloud_session_file=str(tmp_path / "cloud.json"),
        cloud_secret_key=None,
        mcp_oauth_redirect_uri="https://example.com/api/v1/mcp/oauth/callback",
        mcp_google_client_id=None,
        mcp_google_client_secret=None,
        mcp_slack_client_id=None,
        mcp_slack_client_secret=None,
    )
    return base.model_copy(update=overrides) if overrides else base


def test_catalog_ids_and_modes_are_stable() -> None:
    ids = [entry.id for entry in CATALOG]
    assert ids == [
        "notion",
        "linear",
        "figma",
        "gmail",
        "google-calendar",
        "google-drive",
        "atlassian",
        "gitlab",
        "slack",
    ]
    assert get_entry("notion").auth_mode == AUTH_MODE_DCR
    assert get_entry("linear").auth_mode == AUTH_MODE_DCR
    assert get_entry("figma").auth_mode == AUTH_MODE_UNAVAILABLE
    assert get_entry("gmail").auth_mode == AUTH_MODE_PREREGISTERED
    assert get_entry("slack").provider == "slack"
    assert get_entry("gitlab").scopes == ("mcp",)
    # 没有 GitHub MCP 目录项：GitHub 仍是既有非 MCP 连接器
    assert get_entry("github") is None
    # 本轮不加入 Docs/Sheets/Slides/Tasks/Chat
    excluded_ids = (
        "google-docs",
        "google-sheets",
        "google-slides",
        "google-tasks",
        "google-chat",
    )
    for excluded in excluded_ids:
        assert get_entry(excluded) is None


def test_figma_is_unavailable_with_official_reason(tmp_path: Path) -> None:
    service = McpConnectorService(_settings(tmp_path), prober=_PublicProber())  # type: ignore[arg-type]
    items = service.list_all(None)["items"]
    figma = next(item for item in items if item["id"] == "figma")
    assert figma["status"] == "unavailable"
    assert figma["available"] is False
    assert "官方 MCP 目录" in figma["error"]
    assert "尚未获准" in figma["error"]
    assert figma["status"] != "coming_soon"


def test_google_and_slack_are_unavailable_without_credentials(tmp_path: Path) -> None:
    service = McpConnectorService(_settings(tmp_path), prober=_PublicProber())  # type: ignore[arg-type]
    items = service.list_all(None)["items"]
    for connector_id in ("gmail", "google-calendar", "google-drive", "slack"):
        item = next(entry for entry in items if entry["id"] == connector_id)
        assert item["status"] == "unavailable"
        assert item["available"] is False
        assert "应用凭据" in item["error"]


def test_google_style_public_probe_never_marks_catalog_connected(tmp_path: Path) -> None:
    """即使未认证 tools/list 返回 200，官方 Google 目录项也不能标 connected。"""
    settings = _settings(
        tmp_path,
        mcp_google_client_id="test-google-client-id",
        mcp_google_client_secret="test-google-client-secret",
    )
    service = McpConnectorService(settings, prober=_PublicProber())  # type: ignore[arg-type]
    items = service.list_all(None, connections=[])["items"]
    for connector_id in ("gmail", "google-calendar", "google-drive"):
        item = next(entry for entry in items if entry["id"] == connector_id)
        assert item["available"] is True
        assert item["status"] == "disconnected"
        assert item["status"] != "connected"


def test_connected_catalog_item_reports_tools_and_status(tmp_path: Path) -> None:
    service = McpConnectorService(_settings(tmp_path), prober=_PublicProber())  # type: ignore[arg-type]
    items = service.list_all(
        None,
        connections=[
            {
                "connector_id": "notion",
                "status": "connected",
                "tools": ["search", "fetch"],
                "account_label": "alice@example.com",
            },
            {
                "connector_id": "linear",
                "status": "needs_reauth",
                "tools": [],
                "error": "刷新令牌失败",
            },
        ],
    )["items"]
    notion = next(item for item in items if item["id"] == "notion")
    assert notion["status"] == "connected"
    assert notion["tools"] == ["search", "fetch"]
    assert notion["account"] == "alice@example.com"
    linear = next(item for item in items if item["id"] == "linear")
    assert linear["status"] == "needs_reauth"
    assert "刷新" in linear["error"]

"""连接器设置页：自定义 MCP 探测、持久化、运行时注入，以及与旧 action API 隔离。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.container import Container
from flux.core.agent_runtime.runtimes.base import (
    RUNTIME_CLAUDE_CODE,
    RUNTIME_CODEX,
)
from flux.core.agent_runtime.runtimes.cli import CliRuntime, _opencode_config
from flux.core.mcp_connectors import (
    McpConnectorService,
    validate_connector_name,
    validate_connector_url,
)
from flux.core.mcp_probe import McpProbeResult
from flux.errors import ConflictError, ValidationError


class _StubCloud:
    """公开连接器没有云端记录：删除请求成功但 removed=false。"""

    def __init__(self) -> None:
        self.deleted: list[str] = []

    async def list_connections(self) -> list[dict]:
        return []

    async def delete_connection(self, connector_id: str) -> dict[str, bool]:
        self.deleted.append(connector_id)
        return {"removed": False}


class _FakeProber:
    def __init__(self, *, ok: bool = True, error: str = "connection refused") -> None:
        self.ok = ok
        self.error = error
        self.calls: list[str] = []

    async def probe(self, url: str) -> McpProbeResult:
        self.calls.append(url)
        if self.ok:
            return McpProbeResult(
                ok=True,
                tools=("search", "fetch"),
                protocol_version="2025-06-18",
                server_name="fake",
            )
        return McpProbeResult(ok=False, error=self.error)


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        env="test",
        log_level="WARNING",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'mcp.db'}",
        mcp_connectors_file=str(tmp_path / "mcp-connectors.json"),
        claude_account_home=str(tmp_path / "claude-account"),
        codex_account_home=str(tmp_path / "codex-account"),
        dsh_mcp_url="http://127.0.0.1:8000/mcp",
        cloud_session_file=str(tmp_path / "cloud.json"),
        cloud_secret_key=None,
        mcp_oauth_redirect_uri="https://example.com/api/v1/mcp/oauth/callback",
    )


# --- 校验 ---


def test_name_and_url_validation() -> None:
    assert validate_connector_name("  我的 MCP  ") == "我的 MCP"
    assert validate_connector_url("https://example.com/mcp") == "https://example.com/mcp"
    with pytest.raises(ValidationError):
        validate_connector_name("   ")
    with pytest.raises(ValidationError):
        validate_connector_name("flux")
    with pytest.raises(ValidationError):
        validate_connector_url("ftp://example.com/mcp")
    with pytest.raises(ValidationError):
        validate_connector_url("https:///mcp")


# --- 服务：成功才保存 ---


def test_add_saves_only_after_successful_probe(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = McpConnectorService(_settings(tmp_path), prober=prober)  # type: ignore[arg-type]

    item = asyncio.run(service.add("  我的 MCP  ", "https://example.com/mcp"))

    assert item["status"] == "connected"
    assert item["name"] == "我的 MCP"
    assert item["tools"] == ["search", "fetch"]
    assert service.path.is_file()
    assert prober.calls == ["https://example.com/mcp"]


def test_add_failure_does_not_persist_or_mark_connected(tmp_path: Path) -> None:
    prober = _FakeProber(ok=False, error="连接超时（8 秒）")
    service = McpConnectorService(_settings(tmp_path), prober=prober)  # type: ignore[arg-type]

    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(service.add("坏掉的 MCP", "https://example.com/mcp"))

    assert "连接超时" in str(excinfo.value)
    assert not service.path.exists()
    assert service.list_custom() == []


def test_duplicate_name_is_rejected(tmp_path: Path) -> None:
    service = McpConnectorService(
        _settings(tmp_path),
        prober=_FakeProber(ok=True),  # type: ignore[arg-type]
    )
    asyncio.run(service.add("demo", "https://example.com/mcp"))
    with pytest.raises(ConflictError):
        asyncio.run(service.add("DEMO", "https://example.com/other"))


def test_probe_failure_marks_error_and_removes_from_injection(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = McpConnectorService(_settings(tmp_path), prober=prober)  # type: ignore[arg-type]
    item = asyncio.run(service.add("demo", "https://example.com/mcp"))
    assert service.servers() == {"demo": {"url": "https://example.com/mcp"}}

    prober.ok = False
    prober.error = "服务器要求认证（HTTP 401）"
    updated = asyncio.run(service.probe(item["id"]))
    assert updated["status"] == "error"
    assert "认证" in updated["error"]
    assert service.servers() == {}

    prober.ok = True
    recovered = asyncio.run(service.probe(item["id"]))
    assert recovered["status"] == "connected"
    assert service.servers() == {"demo": {"url": "https://example.com/mcp"}}


def test_remove_custom_connector(tmp_path: Path) -> None:
    cloud = _StubCloud()
    service = McpConnectorService(
        _settings(tmp_path),
        prober=_FakeProber(ok=True),  # type: ignore[arg-type]
        cloud=cloud,  # type: ignore[arg-type]
    )
    item = asyncio.run(service.add("demo", "https://example.com/mcp"))
    result = asyncio.run(service.remove(item["id"]))
    assert result["removed"] is True
    assert result["cloud_removed"] is False
    assert cloud.deleted == [item["id"]]
    assert service.list_custom() == []


def test_list_all_includes_github_and_official_catalog(tmp_path: Path) -> None:
    service = McpConnectorService(_settings(tmp_path), prober=_FakeProber())  # type: ignore[arg-type]
    items = service.list_all({"logged_in": True, "login": "qiuli55", "scopes": "repo, read:org"})[
        "items"
    ]
    github = next(item for item in items if item["id"] == "github")
    assert github["status"] == "connected"
    assert github["account"] == "qiuli55"
    # Figma 不再是 coming_soon：明确不可用，且不提供主路径连接
    figma = next(item for item in items if item["id"] == "figma")
    assert figma["status"] == "unavailable"
    assert figma["available"] is False
    assert "尚未获准" in (figma["error"] or "")
    # 未配置 Google / Slack 应用凭据时同样不可用
    for connector_id in ("gmail", "google-calendar", "google-drive", "slack"):
        item = next(entry for entry in items if entry["id"] == connector_id)
        assert item["status"] == "unavailable"
        assert "应用凭据" in (item["error"] or "")
    # 可 DCR 的目录项在未连接时是 disconnected，而不是 coming_soon
    notion = next(item for item in items if item["id"] == "notion")
    assert notion["status"] == "disconnected"
    assert notion["available"] is True


def test_github_missing_repo_scope_needs_reconnect(tmp_path: Path) -> None:
    service = McpConnectorService(_settings(tmp_path), prober=_FakeProber())  # type: ignore[arg-type]
    items = service.list_all({"logged_in": True, "login": "qiuli55", "scopes": "read:org"})["items"]
    github = next(item for item in items if item["id"] == "github")
    assert github["status"] == "needs_reauth"
    assert "repo" in github["error"]


# --- API ---


def test_api_add_probe_and_delete(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    container.mcp_connectors._prober = _FakeProber(ok=True)  # type: ignore[assignment]
    container.mcp_connectors._cloud = _StubCloud()  # type: ignore[assignment]

    listing = client.get("/api/v1/mcp-connectors")
    assert listing.status_code == 200
    names = [item["id"] for item in listing.json()["data"]["items"]]
    assert "github" in names
    assert "figma" in names

    created = client.post(
        "/api/v1/mcp-connectors",
        json={"name": "我的 MCP", "url": "https://example.com/mcp"},
    )
    assert created.status_code == 200
    item = created.json()["data"]
    assert item["status"] == "connected"
    assert item["tools"] == ["search", "fetch"]

    listing = client.get("/api/v1/mcp-connectors").json()["data"]["items"]
    assert any(entry["id"] == item["id"] for entry in listing)

    deleted = client.delete(f"/api/v1/mcp-connectors/{item['id']}")
    assert deleted.status_code == 200
    assert deleted.json()["data"]["removed"] is True


def test_api_probe_failure_returns_reason_and_does_not_save(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    container.mcp_connectors._prober = _FakeProber(ok=False, error="拒绝连接")  # type: ignore[assignment]

    response = client.post(
        "/api/v1/mcp-connectors",
        json={"name": "坏连接", "url": "https://example.com/mcp"},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["success"] is False
    assert "拒绝连接" in body["message"]
    assert not Path(container.settings.mcp_connectors_path).exists()


def test_api_reprobe_returns_error_status_without_500(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    prober = _FakeProber(ok=True)
    container.mcp_connectors._prober = prober  # type: ignore[assignment]
    item = client.post(
        "/api/v1/mcp-connectors",
        json={"name": "demo", "url": "https://example.com/mcp"},
    ).json()["data"]

    prober.ok = False
    prober.error = "tools/list 不支持"
    response = client.post(f"/api/v1/mcp-connectors/{item['id']}/probe")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "error"
    assert "tools/list" in data["error"]


def test_old_connector_action_api_is_untouched(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert "/api/v1/connectors/execute" in schema["paths"]
    # 设置页 API 是独立的路径，不复用旧 action 接口
    assert "/api/v1/mcp-connectors" in schema["paths"]


# --- 运行时注入 ---


class _FakeMcpService:
    def servers(self) -> dict[str, dict[str, str]]:
        return {"my-mcp": {"url": "https://example.com/mcp"}, "flux": {"url": "bad"}}


def _runtime(settings: Settings, runtime_id: str) -> CliRuntime:
    return CliRuntime(
        runtime_id=runtime_id,
        adapter=SimpleNamespace(),
        settings=settings,
        supervisor=SimpleNamespace(),
        container=SimpleNamespace(mcp_connectors=_FakeMcpService()),
    )


def test_codex_isolated_config_gets_custom_mcp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_home = tmp_path / "codex-user"
    user_home.mkdir()
    (user_home / "config.toml").write_text(
        '[mcp_servers.user-owned]\nurl = "https://user.example/mcp"\n', encoding="utf-8"
    )
    monkeypatch.setenv("FLUX_CODEX_USER_HOME", str(user_home))
    settings = _settings(tmp_path)
    run_dir = tmp_path / "run"

    _runtime(settings, RUNTIME_CODEX)._write_runtime_config(run_dir, "flux-token", "run-1")

    config = (run_dir / "codex-home" / "config.toml").read_text(encoding="utf-8")
    assert "[mcp_servers.user-owned]" in config
    assert "[mcp_servers.my-mcp]" in config
    assert 'url = "https://example.com/mcp"' in config
    # 保留名 flux 永远由 Flux 自己生成，自定义同名条目不能覆盖
    assert "[mcp_servers.flux]" in config
    assert '[mcp_servers."flux"]' not in config


def test_opencode_config_gets_custom_mcp_and_keeps_flux(tmp_path: Path) -> None:
    text = _opencode_config(
        "http://127.0.0.1:8000/mcp",
        "flux-token",
        "run-1",
        extra_mcp={"my-mcp": {"url": "https://example.com/mcp"}, "flux": {"url": "bad"}},
    )
    payload = json.loads(text)
    assert payload["mcp"]["flux"]["url"] == "http://127.0.0.1:8000/mcp"
    assert payload["mcp"]["my-mcp"]["url"] == "https://example.com/mcp"
    assert payload["mcp"]["my-mcp"]["type"] == "remote"


def test_claude_config_gets_custom_mcp_without_flux_token(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    _runtime(settings, RUNTIME_CLAUDE_CODE)._write_runtime_config(run_dir, None, "run-1")
    payload = json.loads((run_dir / "claude-mcp.json").read_text(encoding="utf-8"))
    assert "flux" not in payload["mcpServers"]
    assert payload["mcpServers"]["my-mcp"] == {
        "type": "http",
        "url": "https://example.com/mcp",
    }


def test_async_runtime_loader_uses_token_view() -> None:
    from flux.core.agent_runtime.runtimes.cli import _custom_mcp_servers_async

    class _TokenService:
        def servers(self) -> dict[str, dict[str, str]]:
            return {"public": {"url": "https://public.example.com/mcp"}}

        async def servers_with_tokens(self) -> dict[str, dict[str, object]]:
            return {
                "public": {"url": "https://public.example.com/mcp"},
                "Notion": {
                    "url": "https://mcp.notion.com/mcp",
                    "headers": {"Authorization": "Bearer test-token-value"},
                },
            }

    view = asyncio.run(_custom_mcp_servers_async(SimpleNamespace(mcp_connectors=_TokenService())))
    assert view["public"] == {"url": "https://public.example.com/mcp"}
    assert view["Notion"]["headers"]["Authorization"].startswith("Bearer ")


def test_oauth_mcp_headers_are_injected_into_isolated_configs(tmp_path: Path) -> None:
    """OAuth 连接器由 flux-server 写入 0600 隔离配置，令牌不下发到客户端界面。"""
    token = "oauth-access-token-for-injection-test"
    servers = {
        "Notion": {
            "url": "https://mcp.notion.com/mcp",
            "headers": {"Authorization": f"Bearer {token}"},
        }
    }

    _write_config_with_servers(tmp_path, RUNTIME_CLAUDE_CODE, servers)
    claude_payload = json.loads(
        (tmp_path / "claude-run" / "claude-mcp.json").read_text(encoding="utf-8")
    )
    notion = claude_payload["mcpServers"]["Notion"]
    assert notion["url"] == "https://mcp.notion.com/mcp"
    assert notion["headers"]["Authorization"].startswith("Bearer ")
    assert notion["headers"]["Authorization"].endswith(token[-8:])

    _write_config_with_servers(tmp_path, RUNTIME_CODEX, servers)
    codex_text = (tmp_path / "codex-run" / "codex-home" / "config.toml").read_text(encoding="utf-8")
    assert "[mcp_servers.Notion]" in codex_text
    assert "http_headers" in codex_text
    assert "Bearer " in codex_text

    _write_config_with_servers(tmp_path, "opencode", servers)
    opencode_payload = json.loads(
        (tmp_path / "opencode-run" / "opencode.json").read_text(encoding="utf-8")
    )
    assert opencode_payload["mcp"]["Notion"]["headers"]["Authorization"].startswith("Bearer ")


def _write_config_with_servers(tmp_path: Path, runtime_id: str, servers: dict) -> None:
    from flux.core.agent_runtime.runtimes.cli import RUNTIME_OPENCODE

    settings = _settings(tmp_path)
    run_map = {
        RUNTIME_CLAUDE_CODE: "claude-run",
        RUNTIME_CODEX: "codex-run",
        RUNTIME_OPENCODE: "opencode-run",
    }
    run_dir = tmp_path / run_map[runtime_id]
    run_dir.mkdir(parents=True, exist_ok=True)
    runtime = CliRuntime(
        runtime_id=runtime_id,
        adapter=SimpleNamespace(),
        settings=settings,
        supervisor=SimpleNamespace(),
        container=SimpleNamespace(mcp_connectors=_FakeMcpService()),
    )
    runtime._write_runtime_config(run_dir, "flux-token", "run-1", custom_mcp=servers)
    return run_dir

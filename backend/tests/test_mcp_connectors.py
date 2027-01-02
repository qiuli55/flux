"""连接器设置页：自定义 MCP 探测、持久化、运行时注入，以及与旧 action API 隔离。"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest

try:  # Python 3.11+ 标准库自带
    import tomllib
except ModuleNotFoundError:  # 3.10 用 tomli（见 pyproject 条件依赖）
    import tomli as tomllib

from fastapi.testclient import TestClient

from flux.config import Settings
from flux.container import Container
from flux.core.agent_runtime.runtimes.base import (
    RUNTIME_CLAUDE_CODE,
    RUNTIME_CODEX,
)
from flux.core.agent_runtime.runtimes.cli import CliRuntime, _opencode_config
from flux.core.key_vault.service import KeyVaultService
from flux.core.mcp_connectors import (
    McpConnectorService,
    validate_connector_name,
    validate_connector_url,
)
from flux.core.mcp_probe import McpProbeResult
from flux.errors import ConflictError, NotFoundError, ValidationError

SECRET = "sk-test-secret-1234"
#: < 16 位：hint 不显示末四位，只提示「已保存」。
SHORT_SECRET = "abcd1234"
#: 恰好 16 位：仍按末四位脱敏。
SECRET_16 = "abcdefghijklmnop"


class _FakeProber:
    def __init__(self, *, ok: bool = True, error: str = "connection refused") -> None:
        self.ok = ok
        self.error = error
        self.calls: list[str] = []
        self.headers: list[dict[str, str]] = []

    async def probe(self, url: str, *, headers: Mapping[str, str] | None = None) -> McpProbeResult:
        self.calls.append(url)
        self.headers.append(dict(headers or {}))
        if self.ok:
            return McpProbeResult(
                ok=True,
                tools=("search", "fetch"),
                protocol_version="2025-06-18",
                server_name="fake",
            )
        return McpProbeResult(ok=False, error=self.error)


class _InterleavingProber:
    """等两个探测都开始后再同时放行，用于制造确定性的并发交错。"""

    def __init__(self) -> None:
        self.calls = 0
        self._all_started = asyncio.Event()

    async def probe(self, url: str, *, headers: Mapping[str, str] | None = None) -> McpProbeResult:
        self.calls += 1
        if self.calls >= 2:
            self._all_started.set()
        await self._all_started.wait()
        return McpProbeResult(
            ok=True,
            tools=("search",),
            protocol_version="2025-06-18",
            server_name="interleaving",
        )


class _BlockingProber:
    """第一次探测会一直阻塞到测试显式放行，便于模拟探测期间的并发写。"""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def probe(self, url: str, *, headers: Mapping[str, str] | None = None) -> McpProbeResult:
        self.started.set()
        await self.release.wait()
        return McpProbeResult(ok=True, tools=("search",))


class _FirstCallBlockingProber:
    """首次探测阻塞（旧结果），之后的探测立即返回（update 用）。"""

    def __init__(self) -> None:
        self.calls = 0
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def probe(self, url: str, *, headers: Mapping[str, str] | None = None) -> McpProbeResult:
        self.calls += 1
        if self.calls == 1:
            self.started.set()
            await self.release.wait()
            return McpProbeResult(ok=False, error="旧探测结果")
        return McpProbeResult(ok=True, tools=("new-tool",))


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        env="test",
        log_level="WARNING",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'mcp.db'}",
        mcp_connectors_file=str(tmp_path / "mcp-connectors.json"),
        # 固定主密钥：认证密钥测试不读写开发机 ~/.flux
        key_vault_secret="flux-unit-test-master-key",
        key_vault_key_file=str(tmp_path / "key-vault.key"),
        claude_account_home=str(tmp_path / "claude-account"),
        codex_account_home=str(tmp_path / "codex-account"),
        dsh_mcp_url="http://127.0.0.1:8000/mcp",
    )


def _vault(tmp_path: Path) -> KeyVaultService:
    # seal_text/open_text 不访问数据库；这里只借同一把主密钥完成加密。
    return KeyVaultService(None, _settings(tmp_path))  # type: ignore[arg-type]


def _service(tmp_path: Path, prober: _FakeProber | None = None) -> McpConnectorService:
    return McpConnectorService(
        _settings(tmp_path),
        prober=prober or _FakeProber(),  # type: ignore[arg-type]
        key_vault=_vault(tmp_path),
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


def test_add_with_bearer_auth_encrypts_secret_and_probes_with_header(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)

    item = asyncio.run(
        service.add(
            "demo",
            "https://example.com/mcp",
            auth={"type": "bearer", "secret": SECRET},
        )
    )

    assert item["version"] == 1
    assert item["auth"] == {"type": "bearer", "saved": True, "hint": "••••1234"}
    assert SECRET not in json.dumps(item, ensure_ascii=False)
    assert prober.headers[-1] == {"Authorization": f"Bearer {SECRET}"}

    raw = service.path.read_text(encoding="utf-8")
    assert SECRET not in raw
    stored = json.loads(raw)["connectors"][0]
    assert stored["version"] == 1
    assert stored["auth"]["type"] == "bearer"
    assert stored["auth"]["secret"]
    assert stored["auth"]["hint"] == "••••1234"

    # 运行时视图解密后注入认证头；无明文出现在存储文件里。
    assert service.servers() == {
        "demo": {
            "url": "https://example.com/mcp",
            "headers": {"Authorization": f"Bearer {SECRET}"},
        }
    }


def test_add_with_auth_none_and_secret_is_rejected_before_probe(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)

    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(
            service.add(
                "demo",
                "https://example.com/mcp",
                auth={"type": "none", "secret": SECRET},
            )
        )

    assert str(excinfo.value) == "未启用认证时不能填写密钥"
    assert prober.calls == []
    assert not service.path.exists()

    # 仅空白去掉首尾后为空，视为没带密钥，允许继续。
    item = asyncio.run(
        service.add(
            "demo",
            "https://example.com/mcp",
            auth={"type": "none", "secret": "   "},
        )
    )
    assert item["auth"] == {"type": "none"}
    assert prober.calls == ["https://example.com/mcp"]


def test_add_with_auth_none_without_secret_succeeds(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)

    item = asyncio.run(
        service.add(
            "demo",
            "https://example.com/mcp",
            auth={"type": "none", "secret": None},
        )
    )

    assert item["auth"] == {"type": "none"}
    assert prober.headers[-1] == {}
    assert SECRET not in service.path.read_text(encoding="utf-8")
    assert service.servers() == {"demo": {"url": "https://example.com/mcp"}}


def test_add_short_secret_hint_does_not_expose_last_four(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)

    item = asyncio.run(
        service.add(
            "demo",
            "https://example.com/mcp",
            auth={"type": "bearer", "secret": SHORT_SECRET},
        )
    )

    assert item["auth"] == {"type": "bearer", "saved": True, "hint": "已保存"}
    assert SHORT_SECRET[-4:] not in item["auth"]["hint"]
    assert prober.headers[-1] == {"Authorization": f"Bearer {SHORT_SECRET}"}

    raw = service.path.read_text(encoding="utf-8")
    assert SHORT_SECRET not in raw
    stored = json.loads(raw)["connectors"][0]
    assert stored["auth"]["hint"] == "已保存"
    # 运行时仍能解密出完整密钥。
    assert service.servers()["demo"]["headers"]["Authorization"] == f"Bearer {SHORT_SECRET}"


def test_add_secret_exactly_16_still_masks_last_four(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)

    item = asyncio.run(
        service.add(
            "demo",
            "https://example.com/mcp",
            auth={"type": "bearer", "secret": SECRET_16},
        )
    )

    assert item["auth"] == {"type": "bearer", "saved": True, "hint": "••••mnop"}
    stored = json.loads(service.path.read_text(encoding="utf-8"))["connectors"][0]
    assert stored["auth"]["hint"] == "••••mnop"


def test_add_with_bearer_without_secret_is_rejected_before_probe(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)

    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(service.add("demo", "https://example.com/mcp", auth={"type": "bearer"}))

    assert "认证密钥" in str(excinfo.value)
    assert prober.calls == []
    assert not service.path.exists()


def test_add_with_bearer_probe_failure_does_not_persist(tmp_path: Path) -> None:
    prober = _FakeProber(ok=False, error="服务器拒绝认证")
    service = _service(tmp_path, prober)

    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(
            service.add(
                "demo",
                "https://example.com/mcp",
                auth={"type": "bearer", "secret": SECRET},
            )
        )

    assert "连接器测试失败" in str(excinfo.value)
    assert prober.headers[-1] == {"Authorization": f"Bearer {SECRET}"}
    assert not service.path.exists()
    assert service.list_custom() == []


def test_update_replaces_in_place_and_increments_version(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = asyncio.run(service.add("old", "https://example.com/old"))
    original_id = created["id"]

    updated = asyncio.run(
        service.update(
            original_id,
            expected_version=1,
            name="new",
            url="https://example.com/new",
            auth={"type": "bearer", "secret": SECRET},
        )
    )

    assert updated["id"] == original_id
    assert updated["version"] == 2
    assert updated["name"] == "new"
    assert updated["url"] == "https://example.com/new"
    assert updated["status"] == "connected"
    assert updated["auth"] == {"type": "bearer", "saved": True, "hint": "••••1234"}
    assert prober.calls[-1] == "https://example.com/new"
    assert prober.headers[-1] == {"Authorization": f"Bearer {SECRET}"}
    # 只有一条记录，没有「先新增再删除」。
    assert len(service.list_custom()) == 1
    assert SECRET not in service.path.read_text(encoding="utf-8")

    # 旧 expected_version 不能再次覆盖新配置。
    with pytest.raises(ConflictError):
        asyncio.run(service.update(original_id, expected_version=1, name="stale"))
    current = service.list_custom()[0]
    assert current["name"] == "new"
    assert current["version"] == 2


def test_update_probe_failure_keeps_old_configuration(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = asyncio.run(service.add("old", "https://example.com/old"))

    prober.ok = False
    prober.error = "拒绝连接"
    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(
            service.update(
                created["id"],
                expected_version=1,
                name="new",
                url="https://example.com/new",
                auth={"type": "bearer", "secret": SECRET},
            )
        )

    assert "拒绝连接" in str(excinfo.value)
    current = service.list_custom()[0]
    assert current["id"] == created["id"]
    assert current["name"] == "old"
    assert current["url"] == "https://example.com/old"
    assert current["version"] == 1
    assert current["status"] == "connected"
    assert current["auth"] == {"type": "none"}
    assert SECRET not in service.path.read_text(encoding="utf-8")


def test_update_rejects_builtin_unknown_and_conflicting_name(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    one = asyncio.run(service.add("one", "https://example.com/one"))
    two = asyncio.run(service.add("two", "https://example.com/two"))

    with pytest.raises(NotFoundError):
        asyncio.run(service.update("github", expected_version=1, name="x"))
    with pytest.raises(NotFoundError):
        asyncio.run(service.update("missing", expected_version=1, name="x"))

    calls_before = len(prober.calls)
    with pytest.raises(ConflictError):
        asyncio.run(service.update(two["id"], expected_version=1, name="ONE"))
    assert len(prober.calls) == calls_before  # 重名在探测前就被拒绝
    # 改成自己的当前同名（只改 url）是允许的。
    updated = asyncio.run(
        service.update(one["id"], expected_version=1, url="https://example.com/one-v2")
    )
    assert updated["name"] == "one"
    assert updated["version"] == 2


def test_update_bearer_without_new_secret_reuses_saved_key(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = asyncio.run(
        service.add(
            "demo",
            "https://example.com/mcp",
            auth={"type": "bearer", "secret": SECRET},
        )
    )

    # 只改名、不改地址：bearer 省略 secret 时沿用旧密钥。
    updated = asyncio.run(
        service.update(
            created["id"],
            expected_version=1,
            name="renamed",
            auth={"type": "bearer"},
        )
    )
    assert updated["version"] == 2
    assert updated["auth"]["type"] == "bearer"
    assert prober.headers[-1] == {"Authorization": f"Bearer {SECRET}"}
    assert service.servers()["renamed"]["headers"]["Authorization"] == f"Bearer {SECRET}"

    # auth.type=none 清除密钥，运行时不再注入 headers。
    cleared = asyncio.run(service.update(created["id"], expected_version=2, auth={"type": "none"}))
    assert cleared["version"] == 3
    assert cleared["auth"] == {"type": "none"}
    assert prober.headers[-1] == {}
    assert service.servers() == {"renamed": {"url": "https://example.com/mcp"}}


def test_update_with_auth_none_and_secret_is_rejected_and_keeps_old_config(
    tmp_path: Path,
) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = asyncio.run(
        service.add(
            "demo",
            "https://example.com/mcp",
            auth={"type": "bearer", "secret": SECRET},
        )
    )
    before = service.list_custom()[0]
    calls_before = len(prober.calls)

    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(
            service.update(
                created["id"],
                expected_version=1,
                name="new",
                url="https://example.com/new",
                auth={"type": "none", "secret": SECRET},
            )
        )

    assert str(excinfo.value) == "未启用认证时不能填写密钥"
    assert len(prober.calls) == calls_before
    current = service.list_custom()[0]
    assert current == before
    assert current["name"] == "demo"
    assert current["url"] == "https://example.com/mcp"
    assert current["version"] == 1
    assert current["auth"] == {"type": "bearer", "saved": True, "hint": "••••1234"}
    # 旧密钥仍然可用（没有被清除）。
    assert service.servers()["demo"]["headers"]["Authorization"] == f"Bearer {SECRET}"


def test_update_auth_none_with_null_secret_clears_saved_key(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = asyncio.run(
        service.add(
            "demo",
            "https://example.com/mcp",
            auth={"type": "bearer", "secret": SECRET},
        )
    )

    cleared = asyncio.run(
        service.update(
            created["id"],
            expected_version=1,
            auth={"type": "none", "secret": None},
        )
    )

    assert cleared["auth"] == {"type": "none"}
    assert prober.headers[-1] == {}
    assert service.servers() == {"demo": {"url": "https://example.com/mcp"}}
    assert (
        "secret"
        not in json.loads(service.path.read_text(encoding="utf-8"))["connectors"][0]["auth"]
    )


def test_update_to_short_secret_hides_last_four(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = asyncio.run(
        service.add(
            "demo",
            "https://example.com/mcp",
            auth={"type": "bearer", "secret": SECRET},
        )
    )

    updated = asyncio.run(
        service.update(
            created["id"],
            expected_version=1,
            auth={"type": "bearer", "secret": SHORT_SECRET},
        )
    )

    assert updated["auth"] == {"type": "bearer", "saved": True, "hint": "已保存"}
    assert SHORT_SECRET[-4:] not in updated["auth"]["hint"]
    assert prober.headers[-1] == {"Authorization": f"Bearer {SHORT_SECRET}"}
    raw = service.path.read_text(encoding="utf-8")
    assert SHORT_SECRET not in raw
    assert json.loads(raw)["connectors"][0]["auth"]["hint"] == "已保存"


def test_legacy_record_without_auth_or_version_loads_as_version_one(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    settings = _settings(tmp_path)
    settings.mcp_connectors_path.parent.mkdir(parents=True, exist_ok=True)
    settings.mcp_connectors_path.write_text(
        json.dumps(
            {
                "version": 1,
                "connectors": [
                    {
                        "id": "legacy-id",
                        "name": "legacy",
                        "url": "https://example.com/mcp",
                        "status": "connected",
                        "tools": ["search"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    service = McpConnectorService(settings, prober=prober, key_vault=_vault(tmp_path))

    item = service.list_custom()[0]
    assert item["version"] == 1
    assert item["auth"] == {"type": "none"}
    updated = asyncio.run(
        service.update("legacy-id", expected_version=1, url="https://example.com/v2")
    )
    assert updated["version"] == 2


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
    service = McpConnectorService(
        _settings(tmp_path),
        prober=_FakeProber(ok=True),  # type: ignore[arg-type]
    )
    item = asyncio.run(service.add("demo", "https://example.com/mcp"))
    removed = asyncio.run(service.remove(item["id"]))
    assert removed["removed"] is True
    assert service.list_custom() == []


def test_list_all_includes_github_and_coming_soon(tmp_path: Path) -> None:
    service = McpConnectorService(_settings(tmp_path), prober=_FakeProber())  # type: ignore[arg-type]
    items = service.list_all({"logged_in": True, "login": "qiuli55", "scopes": "repo, read:org"})[
        "items"
    ]
    github = next(item for item in items if item["id"] == "github")
    assert github["status"] == "connected"
    assert github["account"] == "qiuli55"
    figma = next(item for item in items if item["id"] == "figma")
    assert figma["status"] == "coming_soon"
    assert figma["available"] is False


def test_github_missing_repo_scope_needs_reconnect(tmp_path: Path) -> None:
    service = McpConnectorService(_settings(tmp_path), prober=_FakeProber())  # type: ignore[arg-type]
    items = service.list_all({"logged_in": True, "login": "qiuli55", "scopes": "read:org"})["items"]
    github = next(item for item in items if item["id"] == "github")
    assert github["status"] == "needs_reauth"
    assert "repo" in github["error"]


# --- 并发 ---


def test_concurrent_update_same_expected_version_has_single_winner(tmp_path: Path) -> None:
    service = _service(tmp_path)
    created = asyncio.run(service.add("demo", "https://example.com/mcp"))
    prober = _InterleavingProber()
    service._prober = prober  # type: ignore[assignment]

    async def run() -> list[object]:
        return await asyncio.gather(
            service.update(created["id"], expected_version=1, name="one"),
            service.update(created["id"], expected_version=1, name="two"),
            return_exceptions=True,
        )

    results = asyncio.run(run())
    successes = [item for item in results if isinstance(item, dict)]
    conflicts = [item for item in results if isinstance(item, ConflictError)]
    assert len(successes) == 1
    assert len(conflicts) == 1
    current = service.list_custom()[0]
    assert current["version"] == 2
    assert current["name"] in {"one", "two"}


def test_concurrent_add_same_name_keeps_single_record(tmp_path: Path) -> None:
    service = _service(tmp_path)
    service._prober = _InterleavingProber()  # type: ignore[assignment]

    async def run() -> list[object]:
        return await asyncio.gather(
            service.add("demo", "https://example.com/a"),
            service.add("DEMO", "https://example.com/b"),
            return_exceptions=True,
        )

    results = asyncio.run(run())
    assert len([item for item in results if isinstance(item, dict)]) == 1
    assert len([item for item in results if isinstance(item, ConflictError)]) == 1
    assert len(service.list_custom()) == 1
    stored = json.loads(service.path.read_text(encoding="utf-8"))["connectors"]
    assert len(stored) == 1


def test_update_during_probe_cannot_resurrect_removed_connector(tmp_path: Path) -> None:
    service = _service(tmp_path)
    created = asyncio.run(service.add("demo", "https://example.com/mcp"))
    prober = _BlockingProber()
    service._prober = prober  # type: ignore[assignment]

    async def run() -> None:
        update_task = asyncio.create_task(
            service.update(created["id"], expected_version=1, name="new")
        )
        await prober.started.wait()
        await service.remove(created["id"])
        prober.release.set()
        with pytest.raises(NotFoundError):
            await update_task

    asyncio.run(run())
    assert service.list_custom() == []
    stored = json.loads(service.path.read_text(encoding="utf-8"))["connectors"]
    assert stored == []


def test_probe_during_remove_raises_not_found_and_does_not_write_back(tmp_path: Path) -> None:
    service = _service(tmp_path)
    created = asyncio.run(service.add("demo", "https://example.com/mcp"))
    prober = _BlockingProber()
    service._prober = prober  # type: ignore[assignment]

    async def run() -> None:
        probe_task = asyncio.create_task(service.probe(created["id"]))
        await prober.started.wait()
        await service.remove(created["id"])
        prober.release.set()
        with pytest.raises(NotFoundError):
            await probe_task

    asyncio.run(run())
    assert service.list_custom() == []


def test_probe_result_discarded_when_update_wins(tmp_path: Path) -> None:
    service = _service(tmp_path)
    created = asyncio.run(service.add("demo", "https://example.com/mcp"))
    prober = _FirstCallBlockingProber()
    service._prober = prober  # type: ignore[assignment]

    async def run() -> dict[str, object]:
        probe_task = asyncio.create_task(service.probe(created["id"]))
        await prober.started.wait()
        await service.update(created["id"], expected_version=1, name="new")
        prober.release.set()
        return await probe_task

    probed = asyncio.run(run())
    # 旧探测结果被丢弃：返回的是 update 之后的当前记录，错误状态没有被写回。
    assert probed["name"] == "new"
    assert probed["version"] == 2
    assert probed["status"] == "connected"
    assert probed["tools"] == ["new-tool"]
    assert probed["error"] is None
    current = service.list_custom()[0]
    assert current["name"] == "new"
    assert current["version"] == 2
    assert current["status"] == "connected"


# --- 认证密钥边界 ---


@pytest.mark.parametrize(
    ("secret", "message"),
    [
        ("   ", "认证密钥不能全为空白字符"),
        ("\t\n", "认证密钥不能全为空白字符"),
        (" abc123", "认证密钥首尾不能有空格或换行"),
        ("abc123\n", "认证密钥首尾不能有空格或换行"),
        ("abc\nxyz", "认证密钥只能包含可打印的 ASCII 字符"),
        ("abc 123", "认证密钥只能包含可打印的 ASCII 字符"),
        ("密钥abc", "认证密钥只能包含可打印的 ASCII 字符"),
    ],
)
def test_add_rejects_invalid_secret_before_probe(tmp_path: Path, secret: str, message: str) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)

    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(
            service.add(
                "demo",
                "https://example.com/mcp",
                auth={"type": "bearer", "secret": secret},
            )
        )

    assert str(excinfo.value) == message
    assert secret not in str(excinfo.value)
    assert prober.calls == []
    assert not service.path.exists()


@pytest.mark.parametrize(
    ("secret", "message"),
    [
        ("   ", "认证密钥不能全为空白字符"),
        ("\t\n", "认证密钥不能全为空白字符"),
        (" abc123", "认证密钥首尾不能有空格或换行"),
        ("abc123\n", "认证密钥首尾不能有空格或换行"),
        ("abc\nxyz", "认证密钥只能包含可打印的 ASCII 字符"),
        ("abc 123", "认证密钥只能包含可打印的 ASCII 字符"),
        ("密钥abc", "认证密钥只能包含可打印的 ASCII 字符"),
    ],
)
def test_update_rejects_invalid_secret_and_keeps_old_config(
    tmp_path: Path, secret: str, message: str
) -> None:
    service = _service(tmp_path)
    created = asyncio.run(
        service.add(
            "demo",
            "https://example.com/mcp",
            auth={"type": "bearer", "secret": SECRET},
        )
    )
    prober = _FakeProber(ok=True)
    service._prober = prober  # type: ignore[assignment]
    before = service.list_custom()[0]

    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(
            service.update(
                created["id"],
                expected_version=1,
                url="https://example.com/new",
                auth={"type": "bearer", "secret": secret},
            )
        )

    assert str(excinfo.value) == message
    assert secret not in str(excinfo.value)
    assert prober.calls == []  # 非法密钥不触发探测
    assert service.list_custom()[0] == before  # 旧配置与旧密钥原样保留
    assert service.servers()["demo"]["headers"]["Authorization"] == f"Bearer {SECRET}"


# --- API ---


def test_api_add_probe_and_delete(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    container.mcp_connectors._prober = _FakeProber(ok=True)  # type: ignore[assignment]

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


def test_api_add_bearer_never_echoes_secret(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    prober = _FakeProber(ok=True)
    container.mcp_connectors._prober = prober  # type: ignore[assignment]

    response = client.post(
        "/api/v1/mcp-connectors",
        json={
            "name": "私有 MCP",
            "url": "https://example.com/mcp",
            "auth": {"type": "bearer", "secret": SECRET},
        },
    )
    assert response.status_code == 200
    assert SECRET not in response.text
    item = response.json()["data"]
    assert item["version"] == 1
    assert item["auth"] == {"type": "bearer", "saved": True, "hint": "••••1234"}
    assert prober.headers[-1] == {"Authorization": f"Bearer {SECRET}"}

    raw = Path(container.settings.mcp_connectors_path).read_text(encoding="utf-8")
    assert SECRET not in raw
    listing = client.get("/api/v1/mcp-connectors")
    assert SECRET not in listing.text
    custom = next(entry for entry in listing.json()["data"]["items"] if entry["id"] == item["id"])
    assert custom["auth"] == item["auth"]


def test_api_add_bearer_without_secret_returns_422_without_saving(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    container.mcp_connectors._prober = _FakeProber(ok=True)  # type: ignore[assignment]

    response = client.post(
        "/api/v1/mcp-connectors",
        json={
            "name": "私有 MCP",
            "url": "https://example.com/mcp",
            "auth": {"type": "bearer"},
        },
    )
    assert response.status_code == 422
    assert "认证密钥" in response.json()["message"]
    assert not Path(container.settings.mcp_connectors_path).exists()


def test_api_add_auth_none_with_secret_returns_422_without_probe_or_save(
    client: TestClient,
) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    prober = _FakeProber(ok=True)
    container.mcp_connectors._prober = prober  # type: ignore[assignment]

    response = client.post(
        "/api/v1/mcp-connectors",
        json={
            "name": "无认证 MCP",
            "url": "https://example.com/mcp",
            "auth": {"type": "none", "secret": SECRET},
        },
    )
    assert response.status_code == 422
    assert response.json()["message"] == "未启用认证时不能填写密钥"
    assert prober.calls == []
    assert not Path(container.settings.mcp_connectors_path).exists()


def test_api_add_auth_none_without_secret_succeeds(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    prober = _FakeProber(ok=True)
    container.mcp_connectors._prober = prober  # type: ignore[assignment]

    # Pydantic 未填 secret 时 model_dump() 得到 None，必须仍然合法。
    response = client.post(
        "/api/v1/mcp-connectors",
        json={
            "name": "无认证 MCP",
            "url": "https://example.com/mcp",
            "auth": {"type": "none", "secret": None},
        },
    )
    assert response.status_code == 200
    assert response.json()["data"]["auth"] == {"type": "none"}
    assert prober.headers[-1] == {}


def test_api_patch_auth_none_with_secret_returns_422_and_keeps_config(
    client: TestClient,
) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    prober = _FakeProber(ok=True)
    container.mcp_connectors._prober = prober  # type: ignore[assignment]
    created = client.post(
        "/api/v1/mcp-connectors",
        json={"name": "old", "url": "https://example.com/old"},
    ).json()["data"]
    calls_before = len(prober.calls)

    response = client.patch(
        f"/api/v1/mcp-connectors/{created['id']}",
        json={
            "expected_version": 1,
            "name": "new",
            "url": "https://example.com/new",
            "auth": {"type": "none", "secret": SECRET},
        },
    )
    assert response.status_code == 422
    assert response.json()["message"] == "未启用认证时不能填写密钥"
    assert len(prober.calls) == calls_before

    items = client.get("/api/v1/mcp-connectors").json()["data"]["items"]
    current = next(entry for entry in items if entry["id"] == created["id"])
    assert current["name"] == "old"
    assert current["url"] == "https://example.com/old"
    assert current["version"] == 1
    assert current["auth"] == {"type": "none"}


def test_api_add_short_secret_hint_is_saved_without_last_four(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    prober = _FakeProber(ok=True)
    container.mcp_connectors._prober = prober  # type: ignore[assignment]

    response = client.post(
        "/api/v1/mcp-connectors",
        json={
            "name": "短密钥 MCP",
            "url": "https://example.com/mcp",
            "auth": {"type": "bearer", "secret": SHORT_SECRET},
        },
    )
    assert response.status_code == 200
    assert response.json()["data"]["auth"] == {"type": "bearer", "saved": True, "hint": "已保存"}
    assert SHORT_SECRET not in response.text
    assert SHORT_SECRET[-4:] not in response.json()["data"]["auth"]["hint"]
    raw = Path(container.settings.mcp_connectors_path).read_text(encoding="utf-8")
    assert SHORT_SECRET not in raw


def test_api_patch_updates_in_place_and_checks_expected_version(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    prober = _FakeProber(ok=True)
    container.mcp_connectors._prober = prober  # type: ignore[assignment]
    created = client.post(
        "/api/v1/mcp-connectors",
        json={"name": "old", "url": "https://example.com/old"},
    ).json()["data"]

    patched = client.patch(
        f"/api/v1/mcp-connectors/{created['id']}",
        json={
            "expected_version": 1,
            "name": "new",
            "url": "https://example.com/new",
            "auth": {"type": "bearer", "secret": SECRET},
        },
    )
    assert patched.status_code == 200
    body = patched.json()["data"]
    assert body["id"] == created["id"]
    assert body["version"] == 2
    assert body["name"] == "new"
    assert body["url"] == "https://example.com/new"
    assert SECRET not in patched.text

    # 旧版本号再次提交：409，配置保持为已更新后的值。
    stale = client.patch(
        f"/api/v1/mcp-connectors/{created['id']}",
        json={"expected_version": 1, "name": "stale"},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "conflict"
    items = client.get("/api/v1/mcp-connectors").json()["data"]["items"]
    current = next(entry for entry in items if entry["id"] == created["id"])
    assert current["name"] == "new"
    assert current["version"] == 2


def test_api_patch_requires_expected_version(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    container.mcp_connectors._prober = _FakeProber(ok=True)  # type: ignore[assignment]
    created = client.post(
        "/api/v1/mcp-connectors",
        json={"name": "demo", "url": "https://example.com/mcp"},
    ).json()["data"]

    response = client.patch(f"/api/v1/mcp-connectors/{created['id']}", json={"name": "renamed"})
    assert response.status_code == 422
    assert response.json()["message"] == "请求参数校验失败"


def test_api_patch_builtin_and_unknown_return_404(client: TestClient) -> None:
    for connector_id in ("github", "does-not-exist"):
        response = client.patch(
            f"/api/v1/mcp-connectors/{connector_id}",
            json={"expected_version": 1, "name": "x"},
        )
        assert response.status_code == 404


def test_api_patch_failure_keeps_old_config(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    prober = _FakeProber(ok=True)
    container.mcp_connectors._prober = prober  # type: ignore[assignment]
    created = client.post(
        "/api/v1/mcp-connectors",
        json={"name": "old", "url": "https://example.com/old"},
    ).json()["data"]

    prober.ok = False
    prober.error = "拒绝连接"
    response = client.patch(
        f"/api/v1/mcp-connectors/{created['id']}",
        json={"expected_version": 1, "name": "new", "url": "https://example.com/new"},
    )
    assert response.status_code == 422
    assert response.json()["message"] == "连接器测试失败：拒绝连接"
    assert response.json()["data"]["url"] == "https://example.com/new"

    items = client.get("/api/v1/mcp-connectors").json()["data"]["items"]
    current = next(entry for entry in items if entry["id"] == created["id"])
    assert current["name"] == "old"
    assert current["url"] == "https://example.com/old"
    assert current["version"] == 1
    assert current["status"] == "connected"


def test_api_reprobe_uses_saved_bearer_secret(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    prober = _FakeProber(ok=True)
    container.mcp_connectors._prober = prober  # type: ignore[assignment]
    created = client.post(
        "/api/v1/mcp-connectors",
        json={
            "name": "demo",
            "url": "https://example.com/mcp",
            "auth": {"type": "bearer", "secret": SECRET},
        },
    ).json()["data"]

    response = client.post(f"/api/v1/mcp-connectors/{created['id']}/probe")
    assert response.status_code == 200
    assert prober.headers[-1] == {"Authorization": f"Bearer {SECRET}"}


SECRET_ECHO = "SECRET-ECHO-12345"


@pytest.mark.parametrize(
    ("secret", "message"),
    [
        ("\t \n", "认证密钥不能全为空白字符"),
        ("  SECRET-EDGE-SPACE  ", "认证密钥首尾不能有空格或换行"),
        ("SECRET-EDGE\nLINE", "认证密钥只能包含可打印的 ASCII 字符"),
        ("SECRET-EDGE-密钥", "认证密钥只能包含可打印的 ASCII 字符"),
    ],
)
def test_api_add_rejects_invalid_secret(client: TestClient, secret: str, message: str) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    prober = _FakeProber(ok=True)
    container.mcp_connectors._prober = prober  # type: ignore[assignment]

    response = client.post(
        "/api/v1/mcp-connectors",
        json={
            "name": "demo",
            "url": "https://example.com/mcp",
            "auth": {"type": "bearer", "secret": secret},
        },
    )

    assert response.status_code == 422
    assert response.json()["message"] == message
    assert secret not in response.text
    assert prober.calls == []
    assert not Path(container.settings.mcp_connectors_path).exists()


def test_api_patch_invalid_secret_keeps_old_config(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    prober = _FakeProber(ok=True)
    container.mcp_connectors._prober = prober  # type: ignore[assignment]
    created = client.post(
        "/api/v1/mcp-connectors",
        json={
            "name": "demo",
            "url": "https://example.com/mcp",
            "auth": {"type": "bearer", "secret": SECRET},
        },
    ).json()["data"]
    prober.calls.clear()

    response = client.patch(
        f"/api/v1/mcp-connectors/{created['id']}",
        json={
            "expected_version": 1,
            "url": "https://example.com/new",
            "auth": {"type": "bearer", "secret": "SECRET-EDGE\nLINE"},
        },
    )

    assert response.status_code == 422
    assert response.json()["message"] == "认证密钥只能包含可打印的 ASCII 字符"
    assert "SECRET-EDGE" not in response.text
    assert prober.calls == []
    current = next(
        item
        for item in client.get("/api/v1/mcp-connectors").json()["data"]["items"]
        if item["id"] == created["id"]
    )
    assert current["url"] == "https://example.com/mcp"
    assert current["version"] == 1
    assert current["auth"] == {"type": "bearer", "saved": True, "hint": "••••1234"}
    assert (
        container.mcp_connectors.servers()["demo"]["headers"]["Authorization"] == f"Bearer {SECRET}"
    )


def test_api_patch_missing_expected_version_does_not_echo_secret(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    container.mcp_connectors._prober = _FakeProber(ok=True)  # type: ignore[assignment]
    created = client.post(
        "/api/v1/mcp-connectors",
        json={"name": "demo", "url": "https://example.com/mcp"},
    ).json()["data"]

    response = client.patch(
        f"/api/v1/mcp-connectors/{created['id']}",
        json={
            "name": "renamed",
            "auth": {"type": "bearer", "secret": SECRET_ECHO},
        },
    )

    assert response.status_code == 422
    assert SECRET_ECHO not in response.text
    errors = response.json()["data"]
    assert any(error.get("loc") == ["body", "expected_version"] for error in errors)


def test_api_post_missing_url_redacts_secret_but_keeps_other_input(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    container.mcp_connectors._prober = _FakeProber(ok=True)  # type: ignore[assignment]

    response = client.post(
        "/api/v1/mcp-connectors",
        json={
            "name": "保留名字",
            "auth": {"type": "bearer", "secret": SECRET_ECHO},
        },
    )

    assert response.status_code == 422
    assert SECRET_ECHO not in response.text
    errors = response.json()["data"]
    url_error = next(error for error in errors if error.get("loc") == ["body", "url"])
    assert url_error["input"]["name"] == "保留名字"
    # auth 整个键（含其下 secret）都替换为占位符。
    assert url_error["input"]["auth"] == "[REDACTED]"


def test_api_secret_too_long_does_not_echo_secret(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    container.mcp_connectors._prober = _FakeProber(ok=True)  # type: ignore[assignment]
    secret = ("SECRET-ECHO-" * 400)[:4097]

    response = client.post(
        "/api/v1/mcp-connectors",
        json={
            "name": "demo",
            "url": "https://example.com/mcp",
            "auth": {"type": "bearer", "secret": secret},
        },
    )

    assert response.status_code == 422
    assert "SECRET-ECHO" not in response.text
    assert "SECRET-ECHO" not in json.dumps(response.json(), ensure_ascii=False)


def test_api_secret_with_newline_does_not_echo_secret(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    container.mcp_connectors._prober = _FakeProber(ok=True)  # type: ignore[assignment]

    response = client.post(
        "/api/v1/mcp-connectors",
        json={
            "name": "demo",
            "url": "https://example.com/mcp",
            "auth": {"type": "bearer", "secret": "SECRET-ECHO-LINE\nTAIL-UNIQUE"},
        },
    )

    assert response.status_code == 422
    assert "SECRET-ECHO-LINE" not in response.text
    assert "TAIL-UNIQUE" not in response.text


def test_api_secret_with_non_ascii_does_not_echo_secret(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    container.mcp_connectors._prober = _FakeProber(ok=True)  # type: ignore[assignment]

    response = client.post(
        "/api/v1/mcp-connectors",
        json={
            "name": "demo",
            "url": "https://example.com/mcp",
            "auth": {"type": "bearer", "secret": "SECRET-ECHO-密钥"},
        },
    )

    assert response.status_code == 422
    assert "SECRET-ECHO" not in response.text
    assert "SECRET-ECHO-密钥" not in response.text


def test_old_connector_action_api_is_untouched(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert "/api/v1/connectors/execute" in schema["paths"]
    # 设置页 API 是独立的路径，不复用旧 action 接口
    assert "/api/v1/mcp-connectors" in schema["paths"]


# --- 运行时注入 ---


class _FakeMcpService:
    def servers(self) -> dict[str, dict[str, str]]:
        return {"my-mcp": {"url": "https://example.com/mcp"}, "flux": {"url": "bad"}}


class _FakeAuthMcpService:
    def servers(self) -> dict[str, dict[str, object]]:
        return {
            "my-mcp": {
                "url": "https://example.com/mcp",
                "headers": {"Authorization": f"Bearer {SECRET}"},
            },
            "flux": {"url": "bad"},
        }


def _runtime(settings: Settings, runtime_id: str, service: object | None = None) -> CliRuntime:
    return CliRuntime(
        runtime_id=runtime_id,
        adapter=SimpleNamespace(),
        settings=settings,
        supervisor=SimpleNamespace(),
        container=SimpleNamespace(mcp_connectors=service or _FakeMcpService()),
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
    parsed = tomllib.loads(config)
    assert parsed["mcp_servers"]["my-mcp"] == {"url": "https://example.com/mcp"}
    assert "http_headers" not in parsed["mcp_servers"]["my-mcp"]


def test_codex_config_maps_bearer_headers_to_http_headers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_home = tmp_path / "codex-user"
    user_home.mkdir()
    (user_home / "config.toml").write_text("", encoding="utf-8")
    monkeypatch.setenv("FLUX_CODEX_USER_HOME", str(user_home))
    settings = _settings(tmp_path)
    run_dir = tmp_path / "run"

    _runtime(settings, RUNTIME_CODEX, _FakeAuthMcpService())._write_runtime_config(
        run_dir, "flux-token", "run-1"
    )

    config = (run_dir / "codex-home" / "config.toml").read_text(encoding="utf-8")
    parsed = tomllib.loads(config)
    assert parsed["mcp_servers"]["my-mcp"]["url"] == "https://example.com/mcp"
    assert parsed["mcp_servers"]["my-mcp"]["http_headers"] == {"Authorization": f"Bearer {SECRET}"}
    # 密钥只应出现在 http_headers，不应混进其它字段。
    assert "headers" not in parsed["mcp_servers"]["my-mcp"]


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
    assert "headers" not in payload["mcp"]["my-mcp"]


def test_opencode_config_injects_bearer_header(tmp_path: Path) -> None:
    text = _opencode_config(
        "http://127.0.0.1:8000/mcp",
        "flux-token",
        "run-1",
        extra_mcp={
            "my-mcp": {
                "url": "https://example.com/mcp",
                "headers": {"Authorization": f"Bearer {SECRET}"},
            }
        },
    )
    payload = json.loads(text)
    assert payload["mcp"]["my-mcp"]["headers"] == {"Authorization": f"Bearer {SECRET}"}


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


def test_claude_config_injects_bearer_header(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    _runtime(settings, RUNTIME_CLAUDE_CODE, _FakeAuthMcpService())._write_runtime_config(
        run_dir, None, "run-1"
    )
    payload = json.loads((run_dir / "claude-mcp.json").read_text(encoding="utf-8"))
    assert payload["mcpServers"]["my-mcp"] == {
        "type": "http",
        "url": "https://example.com/mcp",
        "headers": {"Authorization": f"Bearer {SECRET}"},
    }


# --- PATCH expected_version 严格类型 ---


@pytest.mark.parametrize("bad_version", [True, 1.9])
def test_update_rejects_non_int_expected_version_without_side_effects(
    tmp_path: Path, bad_version: object
) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = asyncio.run(service.add("demo", "https://example.com/mcp"))
    before_text = service.path.read_text(encoding="utf-8")
    calls_before = len(prober.calls)

    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(service.update(created["id"], expected_version=bad_version, name="x"))

    assert str(excinfo.value) == "expected_version 必须是整数"
    assert len(prober.calls) == calls_before  # 不探测
    assert service.path.read_text(encoding="utf-8") == before_text  # 不改文件


@pytest.mark.parametrize("bad_version", ["1", 1.0])
def test_api_patch_rejects_non_int_expected_version(
    client: TestClient, bad_version: object
) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    container.mcp_connectors._prober = _FakeProber(ok=True)  # type: ignore[assignment]
    created = client.post(
        "/api/v1/mcp-connectors",
        json={"name": "demo", "url": "https://example.com/mcp"},
    ).json()["data"]

    response = client.patch(
        f"/api/v1/mcp-connectors/{created['id']}",
        json={"expected_version": bad_version, "name": "renamed"},
    )
    assert response.status_code == 422

    items = client.get("/api/v1/mcp-connectors").json()["data"]["items"]
    current = next(entry for entry in items if entry["id"] == created["id"])
    assert current["name"] == "demo"
    assert current["version"] == 1


# --- 更换地址后不得沿用旧密钥 ---

_OLD_URL = "https://example.com/mcp"
_NEW_URL = "https://example.com/new"


def _add_bearer(service: McpConnectorService) -> dict[str, object]:
    return asyncio.run(service.add("demo", _OLD_URL, auth={"type": "bearer", "secret": SECRET}))


@pytest.mark.parametrize(
    "auth",
    [
        None,
        {"type": "bearer"},
        {"type": "bearer", "secret": None},
        {"type": "bearer", "secret": ""},
    ],
)
def test_update_url_change_without_new_secret_is_rejected(
    tmp_path: Path, auth: Mapping[str, object] | None
) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = _add_bearer(service)
    before = service.list_custom()[0]
    calls_before = len(prober.calls)

    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(service.update(created["id"], expected_version=1, url=_NEW_URL, auth=auth))

    assert "更换地址后请重新填写密钥" in str(excinfo.value)
    # 新地址从未被探测：旧密钥绝不会发往新地址。
    assert _NEW_URL not in prober.calls
    assert len(prober.calls) == calls_before
    assert service.list_custom()[0] == before


def test_update_rename_without_auth_keeps_saved_key(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = _add_bearer(service)

    updated = asyncio.run(service.update(created["id"], expected_version=1, name="renamed"))

    assert updated["name"] == "renamed"
    assert updated["version"] == 2
    assert prober.calls[-1] == _OLD_URL
    assert prober.headers[-1] == {"Authorization": f"Bearer {SECRET}"}


def test_update_url_change_without_saved_key_is_allowed(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = asyncio.run(service.add("demo", _OLD_URL))

    updated = asyncio.run(service.update(created["id"], expected_version=1, url=_NEW_URL))

    assert updated["url"] == _NEW_URL
    assert prober.calls[-1] == _NEW_URL
    assert prober.headers[-1] == {}
    assert service.servers() == {"demo": {"url": _NEW_URL}}


def test_update_url_change_with_new_secret_uses_new_key_only(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = _add_bearer(service)
    new_secret = "brand-new-secret-4321"

    updated = asyncio.run(
        service.update(
            created["id"],
            expected_version=1,
            url=_NEW_URL,
            auth={"type": "bearer", "secret": new_secret},
        )
    )

    assert updated["url"] == _NEW_URL
    assert prober.calls[-1] == _NEW_URL
    assert prober.headers[-1] == {"Authorization": f"Bearer {new_secret}"}
    assert service.servers()["demo"]["headers"]["Authorization"] == f"Bearer {new_secret}"


def test_update_url_change_to_none_does_not_send_old_key(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = _add_bearer(service)

    updated = asyncio.run(
        service.update(created["id"], expected_version=1, url=_NEW_URL, auth={"type": "none"})
    )

    assert updated["url"] == _NEW_URL
    assert updated["auth"] == {"type": "none"}
    assert prober.calls[-1] == _NEW_URL
    assert prober.headers[-1] == {}
    assert service.servers() == {"demo": {"url": _NEW_URL}}


def test_update_url_normalized_to_same_url_keeps_saved_key(tmp_path: Path) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = _add_bearer(service)

    updated = asyncio.run(service.update(created["id"], expected_version=1, url=f"  {_OLD_URL}  "))

    assert updated["url"] == _OLD_URL
    assert prober.calls[-1] == _OLD_URL
    assert prober.headers[-1] == {"Authorization": f"Bearer {SECRET}"}


def test_api_patch_url_change_without_new_secret_returns_422(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    prober = _FakeProber(ok=True)
    container.mcp_connectors._prober = prober  # type: ignore[assignment]
    created = client.post(
        "/api/v1/mcp-connectors",
        json={"name": "demo", "url": _OLD_URL, "auth": {"type": "bearer", "secret": SECRET}},
    ).json()["data"]
    calls_before = len(prober.calls)

    response = client.patch(
        f"/api/v1/mcp-connectors/{created['id']}",
        json={"expected_version": 1, "url": _NEW_URL},
    )
    assert response.status_code == 422
    assert "更换地址后请重新填写密钥" in response.json()["message"]
    assert SECRET not in response.text
    assert _NEW_URL not in prober.calls
    assert len(prober.calls) == calls_before

    items = client.get("/api/v1/mcp-connectors").json()["data"]["items"]
    current = next(entry for entry in items if entry["id"] == created["id"])
    assert current["url"] == _OLD_URL
    assert current["version"] == 1


@pytest.mark.parametrize("falsey", [0, False])
def test_update_falsey_secret_is_not_treated_as_missing(tmp_path: Path, falsey: object) -> None:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    created = _add_bearer(service)

    asyncio.run(
        service.update(
            created["id"],
            expected_version=1,
            auth={"type": "bearer", "secret": falsey},
        )
    )

    expected = str(falsey)
    assert prober.headers[-1] == {"Authorization": f"Bearer {expected}"}
    assert prober.headers[-1] != {"Authorization": f"Bearer {SECRET}"}


@pytest.mark.parametrize("falsey", [0, False])
def test_api_patch_falsey_secret_returns_422_and_keeps_config(
    client: TestClient, falsey: object
) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    container.mcp_connectors._prober = _FakeProber(ok=True)  # type: ignore[assignment]
    created = client.post(
        "/api/v1/mcp-connectors",
        json={"name": "demo", "url": _OLD_URL, "auth": {"type": "bearer", "secret": SECRET}},
    ).json()["data"]

    response = client.patch(
        f"/api/v1/mcp-connectors/{created['id']}",
        json={"expected_version": 1, "auth": {"type": "bearer", "secret": falsey}},
    )
    assert response.status_code == 422
    assert SECRET not in response.text

    items = client.get("/api/v1/mcp-connectors").json()["data"]["items"]
    current = next(entry for entry in items if entry["id"] == created["id"])
    assert current["version"] == 1
    assert current["auth"] == created["auth"]


# --- 凭据损坏 ---

_BAD_BASE64 = "!!!not-base64!!!"
_UNDECRYPTABLE = base64.b64encode(b"x" * 64).decode("ascii")


def _corrupt_sealed(service: McpConnectorService, connector_id: object, sealed: str) -> None:
    payload = json.loads(service.path.read_text(encoding="utf-8"))
    for item in payload["connectors"]:
        if item["id"] == connector_id:
            item["auth"]["secret"] = sealed
    service.path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _add_corrupted_pair(
    tmp_path: Path, sealed: str
) -> tuple[McpConnectorService, _FakeProber, dict[str, object], dict[str, object]]:
    prober = _FakeProber(ok=True)
    service = _service(tmp_path, prober)
    good = asyncio.run(service.add("good", "https://example.com/good"))
    bad = asyncio.run(
        service.add(
            "bad",
            "https://example.com/bad",
            auth={"type": "bearer", "secret": SECRET},
        )
    )
    _corrupt_sealed(service, bad["id"], sealed)
    return service, prober, good, bad


@pytest.mark.parametrize("sealed", [_BAD_BASE64, _UNDECRYPTABLE])
def test_servers_skips_corrupted_credential_and_marks_error(
    tmp_path: Path, sealed: str, caplog: pytest.LogCaptureFixture
) -> None:
    service, prober, _good, bad = _add_corrupted_pair(tmp_path, sealed)
    calls_before = len(prober.calls)

    with caplog.at_level(logging.WARNING):
        injected = service.servers()

    assert injected == {"good": {"url": "https://example.com/good"}}
    assert len(prober.calls) == calls_before  # 注入不重新探测

    current = next(item for item in service.list_custom() if item["id"] == bad["id"])
    assert current["status"] == "error"
    assert current["error"] == "凭据损坏，请重新填写"
    assert current["version"] == bad["version"]  # 不增加 version
    assert current["name"] == "bad"
    assert current["url"] == "https://example.com/bad"

    assert str(bad["id"]) in caplog.text
    assert sealed not in caplog.text
    assert SECRET not in caplog.text
    assert "https://example.com/bad" not in caplog.text


@pytest.mark.parametrize("sealed", [_BAD_BASE64, _UNDECRYPTABLE])
def test_list_all_marks_corrupted_credential_without_failing(tmp_path: Path, sealed: str) -> None:
    service, _prober, good, bad = _add_corrupted_pair(tmp_path, sealed)

    listing = service.list_all({"logged_in": False})
    ids = [item["id"] for item in listing["items"]]
    assert "github" in ids
    assert "figma" in ids
    assert good["id"] in ids

    bad_item = next(item for item in listing["items"] if item["id"] == bad["id"])
    assert bad_item["status"] == "error"
    assert bad_item["error"] == "凭据损坏，请重新填写"
    assert bad_item["version"] == bad["version"]


@pytest.mark.parametrize("sealed", [_BAD_BASE64, _UNDECRYPTABLE])
def test_corrupted_credential_probe_and_patch_return_422(tmp_path: Path, sealed: str) -> None:
    service, prober, _good, bad = _add_corrupted_pair(tmp_path, sealed)
    calls_before = len(prober.calls)

    with pytest.raises(ValidationError) as excinfo:
        asyncio.run(service.probe(bad["id"]))
    assert str(excinfo.value) == "凭据损坏，请重新填写"
    assert len(prober.calls) == calls_before

    for auth in (None, {"type": "bearer"}, {"type": "bearer", "secret": None}):
        with pytest.raises(ValidationError) as excinfo:
            asyncio.run(service.update(bad["id"], expected_version=1, auth=auth))
        assert str(excinfo.value) == "凭据损坏，请重新填写"
        assert len(prober.calls) == calls_before

    current = next(item for item in service.list_custom() if item["id"] == bad["id"])
    assert current["version"] == bad["version"]
    assert current["url"] == bad["url"]


@pytest.mark.parametrize("sealed", [_BAD_BASE64, _UNDECRYPTABLE])
def test_corrupted_credential_recovers_with_new_secret(tmp_path: Path, sealed: str) -> None:
    service, prober, _good, bad = _add_corrupted_pair(tmp_path, sealed)
    new_secret = "fresh-secret-9876"

    recovered = asyncio.run(
        service.update(
            bad["id"],
            expected_version=bad["version"],
            auth={"type": "bearer", "secret": new_secret},
        )
    )

    assert recovered["status"] == "connected"
    assert recovered["version"] == bad["version"] + 1
    assert prober.headers[-1] == {"Authorization": f"Bearer {new_secret}"}
    assert service.servers()["bad"]["headers"]["Authorization"] == f"Bearer {new_secret}"

    stored = json.loads(service.path.read_text(encoding="utf-8"))["connectors"]
    stored_bad = next(item for item in stored if item["id"] == bad["id"])
    assert stored_bad["auth"]["secret"] != sealed
    assert new_secret not in service.path.read_text(encoding="utf-8")


# --- 422 脱敏 ---


def test_api_validation_error_redacts_auth_string_and_list(client: TestClient) -> None:
    string_token = "AUTH-ECHO-STRING"
    list_token = "AUTH-ECHO-LIST"

    for auth in (string_token, [list_token]):
        response = client.post(
            "/api/v1/mcp-connectors",
            json={"name": "x", "url": "https://example.com/mcp", "auth": auth},
        )
        assert response.status_code == 422
        assert string_token not in response.text
        assert list_token not in response.text


def test_api_validation_error_redacts_uppercase_and_nested_secret(client: TestClient) -> None:
    body_secret = "UPPER-SECRET-ECHO"
    header_token = "HEADER-TOKEN-ECHO"

    response = client.patch(
        "/api/v1/mcp-connectors/whatever",
        json={
            "name": "x",
            "Secret": body_secret,
            "headers": {"Authorization": header_token},
        },
    )
    assert response.status_code == 422
    assert body_secret not in response.text
    assert header_token not in response.text


def test_api_keys_validation_error_redacts_api_key(client: TestClient) -> None:
    long_key = "KEY-ECHO-" + "x" * 5000
    too_long = client.post(
        "/api/v1/keys",
        json={"name": "k", "provider": "deepseek", "api_key": long_key},
    )
    assert too_long.status_code == 422
    assert long_key not in too_long.text

    missing_name = "KEY-ECHO-MISSING-NAME"
    no_name = client.post(
        "/api/v1/keys",
        json={"provider": "deepseek", "api_key": missing_name},
    )
    assert no_name.status_code == 422
    assert missing_name not in no_name.text


def test_api_github_token_validation_error_redacts_token(client: TestClient) -> None:
    long_token = "GITHUB-TOKEN-ECHO-" + "x" * 1100

    response = client.post("/api/v1/github/token", json={"token": long_token})
    assert response.status_code == 422
    assert long_token not in response.text

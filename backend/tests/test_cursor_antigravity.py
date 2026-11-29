"""Cursor / 谷歌 Antigravity：Adapter、官方 CLI 登录、runtime 事件与连接器。

不启动真实 `agent` / `agy`，也不访问 Cursor / Google 服务器：
- 探测与登录用临时目录里的假 CLI 脚本（真实子进程语义，但不是官方二进制）；
- 事件映射用 stream-json 夹具；
- API 用 FastAPI TestClient。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.container import Container
from flux.core.agent_runtime import browser_cli_account
from flux.core.agent_runtime.adapters import build_default_adapters
from flux.core.agent_runtime.adapters.antigravity import AntigravityAdapter
from flux.core.agent_runtime.adapters.cursor import CursorAdapter
from flux.core.agent_runtime.antigravity_account import (
    CONFIG as ANTIGRAVITY_CONFIG,
)
from flux.core.agent_runtime.antigravity_account import AntigravityAccountService
from flux.core.agent_runtime.browser_cli_account import (
    parse_login_url,
    parse_needs_code,
)
from flux.core.agent_runtime.cursor_account import CONFIG as CURSOR_CONFIG
from flux.core.agent_runtime.cursor_account import CursorAccountService
from flux.core.agent_runtime.model_catalog import default_model_for_runtime, models_for_runtime
from flux.core.agent_runtime.runtimes.base import (
    KNOWN_RUNTIMES,
    RUNTIME_ANTIGRAVITY,
    RUNTIME_CODEX,
    RUNTIME_CURSOR,
    RUNTIME_NATIVE_STREAMING,
)
from flux.core.agent_runtime.runtimes.cli import (
    EVENT_ERROR,
    EVENT_FINAL,
    EVENT_MESSAGE,
    EVENT_TOOL_CALL,
    EVENT_TOOL_RESULT,
    CliRuntime,
    _normalize_print_json_event,
    _print_json_events,
    build_cli_runtime,
)
from flux.core.mcp_connectors import McpConnectorService
from flux.errors import ConfigurationError

# ---------------------------------------------------------------- 夹具 / 假 CLI

_FAKE_CLI = """#!/usr/bin/env python3
import json
import sys
import time
from pathlib import Path

here = Path(__file__).resolve().parent
config_path = here / "fake-cli-config.json"
config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
state = Path(config.get("state") or (here / "state"))
args = sys.argv[1:]
mode = config.get("mode", "ok")
url = config.get("url", "https://cursor.com/loginDeepControl?challenge=abc")

if args and args[0] == "--version":
    print(config.get("version", "cursor-agent 1.2.3"))
elif args and args[0] == "status":
    if state.read_text().strip() == "yes":
        print("Logged in as user@example.com")
    else:
        print("Not logged in")
elif args and args[0] == "login":
    if mode == "slow":
        time.sleep(30)
    if mode == "fail":
        print(config.get("error", "login failed: cancelled"))
        sys.exit(1)
    print(f"Open {url} to continue")
    if mode == "code":
        print("Paste the authorization code:")
    sys.stdout.flush()
    if mode == "code":
        sys.stdin.readline()
    time.sleep(0.15)
    state.write_text("yes")
elif args and args[0] == "logout":
    state.write_text("no")
"""


def _fake_cli(tmp_path: Path) -> Path:
    """造一个两平台都能被直接启动的假 CLI。

    POSIX 靠 shebang + 可执行位；Windows 上无扩展名脚本不是有效可执行文件
    （CreateProcess 报 WinError 193），因此写一份 `.py` 脚本 + 一份 `.cmd` 包装，返回
    `.cmd` 路径——被测代码会经 `platforms.executable_argv` 用 `cmd.exe /c` 启动它。
    """
    path = tmp_path / "fake-agent"
    if os.name == "nt":
        script = path.with_suffix(".py")
        script.write_text(_FAKE_CLI, encoding="utf-8", newline="\n")
        wrapper = path.with_suffix(".cmd")
        # 与 test_cli_runtime 的 _write_script 同一模式：显式钉 UTF-8，避免 Windows 下
        # 子进程按 locale 读 stdin（含中文指令）时 UnicodeDecodeError。
        wrapper.write_text(
            f'@echo off\r\nset PYTHONUTF8=1\r\n"{sys.executable}" "{script}" %*\r\n',
            encoding="utf-8",
            newline="",
        )
        binary = wrapper
    else:
        path.write_text(_FAKE_CLI, encoding="utf-8")
        path.chmod(0o755)
        binary = path
    (tmp_path / "state").write_text("no", encoding="utf-8")
    (tmp_path / "fake-cli-config.json").write_text(
        json.dumps({"state": str(tmp_path / "state")}), encoding="utf-8"
    )
    return binary


def _set_fake_config(tmp_path: Path, **changes: object) -> None:
    """改假 CLI 的行为。

    登录 / Run 子进程现在走最小环境白名单，不再继承宿主机的 `FAKE_CLI_*` 变量；
    假 CLI 改为从自己目录下的 JSON 读取行为配置。
    """
    path = tmp_path / "fake-cli-config.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data.update(changes)
    path.write_text(json.dumps(data), encoding="utf-8")


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    base: dict[str, object] = {
        "env": "test",
        "log_level": "WARNING",
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'flux.db'}",
        "cursor_account_home": str(tmp_path / "cursor-account"),
        "antigravity_account_home": str(tmp_path / "antigravity-account"),
        "mcp_connectors_file": str(tmp_path / "mcp-connectors.json"),
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


@pytest.fixture()
def fake_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = _fake_cli(tmp_path)
    monkeypatch.setenv("FLUX_CURSOR_CLI_BINARY", str(path))
    monkeypatch.setenv("FLUX_ANTIGRAVITY_CLI_BINARY", str(path))
    return path


# ---------------------------------------------------------------- Adapter


def _probe_table(table: dict[tuple[str, ...], tuple[int, str]]):
    def _run(argv, *, timeout: float = 10.0):  # noqa: ANN001, ARG001
        key = tuple(argv[1:])
        if key in table:
            return table[key]
        raise AssertionError(f"未预设的探测命令：{argv}")

    return _run


def test_cursor_adapter_discovers_installed_and_logged_in() -> None:
    adapter = CursorAdapter(
        which=lambda _: "/usr/local/bin/agent",
        probe_runner=_probe_table(
            {
                ("--version",): (0, "cursor-agent 1.2.3"),
                ("status",): (0, "Logged in as user@example.com"),
            }
        ),
    )
    probe = adapter.discover()
    assert probe.status.value == "CONNECTED"
    assert probe.version == "1.2.3"
    assert probe.auth_status == "ok"
    # print 模式没有注入 Flux MCP：只声明真实具备的 stream 能力。
    assert probe.capabilities == ("stream",)


def test_antigravity_adapter_reports_missing_auth_without_pretending() -> None:
    adapter = AntigravityAdapter(
        which=lambda _: "/usr/local/bin/agy",
        probe_runner=_probe_table(
            {
                ("--version",): (0, "agy 0.9.0"),
                ("status",): (0, "Not logged in"),
            }
        ),
    )
    probe = adapter.discover()
    assert probe.status.value == "VERIFIED"
    assert probe.auth_status == "missing"
    assert probe.version == "0.9.0"


def test_antigravity_adapter_not_installed() -> None:
    adapter = AntigravityAdapter(which=lambda _: None)
    probe = adapter.discover()
    assert probe.status.value == "NOT_INSTALLED"
    assert probe.path is None


# ---------------------------------------------------------------- URL / 脱敏


def test_parse_login_url_only_accepts_official_domains() -> None:
    text = (
        "Open https://evil.example/login and then https://cursor.com/loginDeepControl?challenge=abc"
    )
    assert (
        parse_login_url(text, ("cursor.com", "cursor.sh"))
        == "https://cursor.com/loginDeepControl?challenge=abc"
    )
    assert parse_login_url("https://evil.example/login", ("cursor.com",)) == ""


@pytest.mark.parametrize(
    "url",
    [
        # userinfo 绕过：netloc 前半段像官方域，真正主机是 example.invalid
        "https://cursor.com:443@example.invalid/login",
        "https://cursor.com@example.invalid/login",
        # 明文 / 非 https
        "http://cursor.com/login",
        # 只相似、不是合法子域
        "https://cursor.com.example.invalid/login",
        # 另一个独立域名
        "https://evil.example/login",
    ],
)
def test_parse_login_url_rejects_cursor_bypasses(url: str) -> None:
    assert parse_login_url(f"Open {url} to continue", CURSOR_CONFIG.url_domains) == ""


@pytest.mark.parametrize(
    "url",
    [
        "https://accounts.google.com:443@example.invalid/x",
        "https://accounts.google.com@example.invalid/x",
        # 收窄后不再接受任意 google.com 子域
        "https://sites.google.com/evil-page",
        "https://mail.google.com/mail/u/0",
        "https://google.com/o/oauth2",
        "http://accounts.google.com/o/oauth2",
        "https://accounts.google.com.example.invalid/x",
    ],
)
def test_parse_login_url_rejects_antigravity_bypasses(url: str) -> None:
    assert parse_login_url(f"Open {url} to continue", ANTIGRAVITY_CONFIG.url_domains) == ""


@pytest.mark.parametrize(
    ("url", "domains"),
    [
        ("https://cursor.com/login?x=1", CURSOR_CONFIG.url_domains),
        ("https://www.cursor.com/login?x=1", CURSOR_CONFIG.url_domains),
        ("https://cursor.sh/login?x=1", CURSOR_CONFIG.url_domains),
        ("https://accounts.google.com/o/oauth2/v2/auth?x=1", ANTIGRAVITY_CONFIG.url_domains),
        ("https://auth.accounts.google.com/o/oauth2?x=1", ANTIGRAVITY_CONFIG.url_domains),
        ("https://antigravity.google/oauth?x=1", ANTIGRAVITY_CONFIG.url_domains),
    ],
)
def test_parse_login_url_accepts_official_hosts(url: str, domains: tuple[str, ...]) -> None:
    assert parse_login_url(f"Open {url} to continue", domains) == url


def test_antigravity_domains_do_not_include_bare_google_com() -> None:
    assert "google.com" not in ANTIGRAVITY_CONFIG.url_domains
    assert set(ANTIGRAVITY_CONFIG.url_domains) == {
        "accounts.google.com",
        "antigravity.google",
    }


def test_parse_needs_code_does_not_treat_url_code_as_prompt() -> None:
    assert parse_needs_code("Visit https://cursor.com/login?code=abc") is False
    assert parse_needs_code("Paste the authorization code from the browser") is True


def test_account_status_never_exposes_secrets(
    tmp_path: Path, fake_cli: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = CursorAccountService(_settings(tmp_path))
    payload = service.status()
    rendered = json.dumps(payload)
    for secret_key in ("access_token", "refresh_token", "cookie", "api_key", "CURSOR_API_KEY"):
        assert secret_key not in rendered
    assert payload["logged_in"] is False
    assert payload["binary_found"] is True


# ---------------------------------------------------------------- 登录流程


def _run(coro):
    return asyncio.run(coro)


def _wait_until(predicate, *, timeout: float = 2.0) -> bool:
    """轮询等待（仅用于跨线程的后台任务，例如 TestClient 的应用事件循环）。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


@pytest.mark.parametrize(
    ("service_cls", "url", "domains"),
    [
        (
            CursorAccountService,
            "https://cursor.com/loginDeepControl?challenge=abc",
            ("cursor.com",),
        ),
        (
            AntigravityAccountService,
            "https://accounts.google.com/o/oauth2/v2/auth?x=1",
            ("accounts.google.com",),
        ),
    ],
)
def test_start_login_returns_official_url_and_polls_to_success(
    tmp_path: Path,
    fake_cli: Path,
    service_cls,
    url: str,
    domains: tuple[str, ...],
) -> None:
    _set_fake_config(tmp_path, url=url)
    service = service_cls(_settings(tmp_path))

    async def scenario():
        session = await service.start_login()
        assert session["status"] in ("starting", "pending")
        assert session["url"].startswith("https://")
        assert any(domain in session["url"] for domain in domains)
        for _ in range(30):
            state = service.login_state(session["login_id"])
            if state["status"] not in ("starting", "pending"):
                return state
            await asyncio.sleep(0.05)
        raise AssertionError("登录没有收敛到终态")

    state = _run(scenario())
    assert state["status"] == "success"
    assert service.status()["logged_in"] is True
    assert service.marker_path.is_file()
    # 标记文件只说明「曾在 Flux 完成官方登录」，不含任何令牌。
    marker = json.loads(service.marker_path.read_text(encoding="utf-8"))
    assert set(marker) == {"runtime", "at"}


@pytest.mark.parametrize(
    ("service_cls", "expected_runtime_id"),
    [
        (CursorAccountService, "cursor"),
        (AntigravityAccountService, "antigravity"),
    ],
)
def test_login_success_activates_installation_with_runtime_id(
    tmp_path: Path,
    fake_cli: Path,
    service_cls,
    expected_runtime_id: str,
) -> None:
    """登录 success 后必须调用激活回调，并带上本 runtime 的 id。"""
    service = service_cls(_settings(tmp_path))
    activated: list[str] = []

    async def activate(runtime_id: str) -> None:
        activated.append(runtime_id)

    service.set_activation(activate)

    async def scenario():
        session = await service.start_login()
        state = None
        for _ in range(80):
            state = service.login_state(session["login_id"])
            if state["status"] not in ("starting", "pending"):
                break
            await asyncio.sleep(0.02)
        assert state is not None and state["status"] == "success"
        # 直接 await 激活 task，不靠固定 sleep。
        task = service._activation_task
        assert task is not None
        await asyncio.wait_for(task, timeout=2.0)
        return state

    _run(scenario())
    assert activated == [expected_runtime_id]


def test_concurrent_login_requests_share_one_official_process(
    tmp_path: Path, fake_cli: Path
) -> None:
    """并发 POST /login 只允许拉起一个官方登录进程，后到者复用 pending 会话。"""
    service = CursorAccountService(_settings(tmp_path))

    async def scenario():
        first, second = await asyncio.gather(service.start_login(), service.start_login())
        assert first["login_id"] == second["login_id"]
        assert len(service._logins) == 1
        for _ in range(80):
            state = service.login_state(first["login_id"])
            if state["status"] not in ("starting", "pending"):
                return state
            await asyncio.sleep(0.02)
        raise AssertionError("登录没有收敛到终态")

    state = _run(scenario())
    assert state["status"] == "success"


def test_finished_login_can_be_restarted(tmp_path: Path, fake_cli: Path) -> None:
    """锁不能让已结束的会话挡住下一次登录。"""
    service = CursorAccountService(_settings(tmp_path))

    async def finish(session):
        for _ in range(80):
            state = service.login_state(session["login_id"])
            if state["status"] not in ("starting", "pending"):
                return state
            await asyncio.sleep(0.02)
        raise AssertionError("登录没有收敛到终态")

    async def scenario():
        first = await service.start_login()
        first_state = await finish(first)
        assert first_state["status"] == "success"
        second = await service.start_login()
        assert second["login_id"] != first["login_id"]
        return await finish(second)

    state = _run(scenario())
    assert state["status"] == "success"


def test_login_failure_is_readable_and_not_marked_connected(tmp_path: Path, fake_cli: Path) -> None:
    _set_fake_config(tmp_path, mode="fail")
    service = CursorAccountService(_settings(tmp_path))

    async def scenario():
        session = await service.start_login()
        for _ in range(30):
            state = service.login_state(session["login_id"])
            if state["status"] not in ("starting", "pending"):
                return state
            await asyncio.sleep(0.05)
        raise AssertionError("登录没有收敛到终态")

    state = _run(scenario())
    assert state["status"] == "failed"
    assert "取消" in state["message"] or "failed" in state["message"].lower()
    assert service.status()["logged_in"] is False


def test_login_without_binary_explains_install_prerequisite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLUX_CURSOR_CLI_BINARY", str(tmp_path / "missing-agent"))
    service = CursorAccountService(_settings(tmp_path))
    with pytest.raises(ConfigurationError) as excinfo:
        _run(service.start_login())
    assert "安装" in str(excinfo.value)
    assert "Cursor" in str(excinfo.value)


def test_login_timeout_marks_failed(
    tmp_path: Path, fake_cli: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_fake_config(tmp_path, mode="slow")
    monkeypatch.setattr(browser_cli_account, "_PROMPT_TIMEOUT_SECONDS", 0.1)
    monkeypatch.setattr(browser_cli_account, "_LOGIN_MAX_SECONDS", 0.3)
    service = CursorAccountService(_settings(tmp_path))

    async def scenario():
        session = await service.start_login()
        assert session["status"] in ("starting", "pending")
        await asyncio.sleep(0.6)
        return service.login_state(session["login_id"])

    state = _run(scenario())
    assert state is not None
    assert state["status"] == "failed"
    assert "超时" in state["message"]


def test_submit_code_only_when_cli_asks(tmp_path: Path, fake_cli: Path) -> None:
    _set_fake_config(tmp_path, mode="code", url="https://cursor.com/login?x=1")
    service = CursorAccountService(_settings(tmp_path))

    async def scenario():
        session = await service.start_login()
        assert session["needs_code"] is True
        updated = await service.submit_code(session["login_id"], "abcd-1234")
        assert updated["needs_code"] is True
        for _ in range(30):
            state = service.login_state(session["login_id"])
            if state["status"] not in ("starting", "pending"):
                return state
            await asyncio.sleep(0.05)
        raise AssertionError("登录没有收敛到终态")

    state = _run(scenario())
    assert state["status"] == "success"


def test_logout_calls_official_cli_and_removes_marker(
    tmp_path: Path, fake_cli: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = CursorAccountService(_settings(tmp_path))

    async def login_then_logout():
        session = await service.start_login()
        for _ in range(30):
            if service.login_state(session["login_id"])["status"] == "success":
                break
            await asyncio.sleep(0.05)
        result = await service.logout()
        return result

    result = _run(login_then_logout())
    assert result["removed"] is True
    assert result["status"]["logged_in"] is False
    assert not service.marker_path.exists()


def test_stale_marker_is_surfaced_as_relogin_not_logged_in(tmp_path: Path, fake_cli: Path) -> None:
    service = CursorAccountService(_settings(tmp_path))
    service.home.mkdir(parents=True, exist_ok=True)
    service.marker_path.write_text('{"runtime": "cursor"}\n', encoding="utf-8")

    def _run_probe(argv, *, timeout: float = 10.0):  # noqa: ANN001, ARG001
        return 0, "Not logged in"

    service._probe = _run_probe  # type: ignore[assignment]
    payload = service.status()
    assert payload["logged_in"] is False
    assert payload["stale_login"] is True


# ---------------------------------------------------------------- 标记匹配 / 退出


def test_login_url_with_error_parameter_is_not_treated_as_failure(
    tmp_path: Path, fake_cli: Path
) -> None:
    """授权链接里的 `error=` 只是查询参数，不能把成功登录误判为失败。"""
    _set_fake_config(tmp_path, url="https://cursor.com/login?error=0&challenge=abc")
    service = CursorAccountService(_settings(tmp_path))

    async def scenario():
        session = await service.start_login()
        for _ in range(80):
            state = service.login_state(session["login_id"])
            if state["status"] not in ("starting", "pending"):
                return state
            await asyncio.sleep(0.02)
        raise AssertionError("登录没有收敛到终态")

    state = _run(scenario())
    assert state["status"] == "success"
    assert service.status()["logged_in"] is True


def test_settle_accepts_success_output_containing_error_substring(
    tmp_path: Path, fake_cli: Path
) -> None:
    """成功输出里出现 "errors" 之类的子串不应触发失败标记。"""
    service = CursorAccountService(_settings(tmp_path))
    service._probe = lambda argv, *, timeout=10.0: (0, "Logged in as user@example.com")  # noqa: ARG005
    session = browser_cli_account._LoginSession(login_id="unit", process=SimpleNamespace())
    session.output = "login success: no errors reported"
    service._settle(session, 0)
    assert session.status == "success"
    assert service.marker_path.is_file()


def test_probe_auth_requires_whole_word_success(tmp_path: Path, fake_cli: Path) -> None:
    """裸 "success" 标记需整词匹配，不能被 "successfully" 命中。"""
    service = CursorAccountService(_settings(tmp_path))
    service._probe = lambda argv, *, timeout=10.0: (0, "task completed successfully")  # noqa: ARG005
    assert service._probe_auth() == "unknown"

    service._probe = lambda argv, *, timeout=10.0: (0, "login successful")  # noqa: ARG005
    assert service._probe_auth() == "ok"


def _settle_session(output: str) -> browser_cli_account._LoginSession:
    session = browser_cli_account._LoginSession(login_id="unit", process=SimpleNamespace())
    session.output = output
    return session


def test_settle_requires_official_ok_before_writing_marker(tmp_path: Path, fake_cli: Path) -> None:
    """成功判定以官方 `status == "ok"` 为准：unknown 不得静默成功。"""
    service = CursorAccountService(_settings(tmp_path))
    activated: list[str] = []
    service.set_activation(lambda runtime: activated.append(runtime))
    service._probe = lambda argv, *, timeout=10.0: (0, "unrecognized account payload")  # noqa: ARG005

    session = _settle_session("login success: no errors reported")
    service._settle(session, 0)

    assert session.status == "failed"
    assert "无法确认" in session.message
    assert not service.marker_path.exists()
    assert activated == []
    assert service._activation_task is None


def test_settle_reports_missing_official_login_as_failure(tmp_path: Path, fake_cli: Path) -> None:
    service = CursorAccountService(_settings(tmp_path))
    service._probe = lambda argv, *, timeout=10.0: (0, "Not logged in")  # noqa: ARG005

    session = _settle_session("login success: no errors reported")
    service._settle(session, 0)

    assert session.status == "failed"
    assert "未登录" in session.message
    assert not service.marker_path.exists()


def test_settle_with_official_ok_writes_marker_and_activates(
    tmp_path: Path, fake_cli: Path
) -> None:
    service = CursorAccountService(_settings(tmp_path))
    activated: list[str] = []
    service.set_activation(lambda runtime: activated.append(runtime))
    service._probe = lambda argv, *, timeout=10.0: (0, "Logged in as user@example.com")  # noqa: ARG005

    async def scenario():
        session = _settle_session("login success: no errors reported")
        service._settle(session, 0)
        task = service._activation_task
        assert task is not None
        await asyncio.wait_for(task, timeout=2.0)
        return session

    session = _run(scenario())

    assert session.status == "success"
    assert service.marker_path.is_file()
    assert activated == ["cursor"]


def test_login_failure_summary_uses_configured_redaction_literals(
    tmp_path: Path, fake_cli: Path
) -> None:
    """失败摘要必须先走 #42 统一打码，再截断 / 去 URL。"""
    literal = "flux-redact-literal-DEMO-0001"
    session_token = "flux-session-token-DEMO-0002"  # 非 sk- / 非 JWT 形态
    _set_fake_config(
        tmp_path,
        mode="fail",
        error=f"login failed: {literal} {session_token}",
    )
    service = CursorAccountService(
        _settings(tmp_path, redaction_literals=f"{literal},{session_token}")
    )

    async def scenario():
        session = await service.start_login()
        for _ in range(30):
            state = service.login_state(session["login_id"])
            if state["status"] not in ("starting", "pending"):
                return state
            await asyncio.sleep(0.05)
        raise AssertionError("登录没有收敛到终态")

    state = _run(scenario())
    assert state["status"] == "failed"
    # 这就是 REST 响应里的 message。
    assert literal not in state["message"]
    assert session_token not in state["message"]

    direct = browser_cli_account._redact(
        f"login failed: {literal} {session_token}",
        literals=service._literals,
    )
    assert literal not in direct
    assert session_token not in direct


def test_logout_keeps_marker_when_official_logout_fails_and_status_unknown(
    tmp_path: Path, fake_cli: Path
) -> None:
    """官方 logout 失败且 status 为 unknown：标记兜底仍有效，不能删。"""
    service = CursorAccountService(_settings(tmp_path))
    service.home.mkdir(parents=True, exist_ok=True)
    service.marker_path.write_text('{"runtime": "cursor"}\n', encoding="utf-8")
    service._probe = _probe_table(  # type: ignore[assignment]
        {
            ("logout",): (1, "logout failed"),
            ("status",): (0, "unrecognized account payload"),
        }
    )

    result = _run(service.logout())
    assert result["removed"] is False
    assert service.marker_path.is_file()
    assert result["status"]["logged_in"] is True
    assert result["status"]["official_status"] == "unknown"


def test_logout_keeps_marker_when_official_status_still_logged_in(
    tmp_path: Path, fake_cli: Path
) -> None:
    service = CursorAccountService(_settings(tmp_path))
    service.home.mkdir(parents=True, exist_ok=True)
    service.marker_path.write_text('{"runtime": "cursor"}\n', encoding="utf-8")
    service._probe = _probe_table(  # type: ignore[assignment]
        {
            ("logout",): (1, "logout failed"),
            ("status",): (0, "Logged in as user@example.com"),
        }
    )

    result = _run(service.logout())
    assert result["removed"] is False
    assert service.marker_path.is_file()
    assert result["status"]["logged_in"] is True
    assert result["status"]["official_status"] == "ok"


def test_logout_clears_marker_when_status_reports_logged_out(
    tmp_path: Path, fake_cli: Path
) -> None:
    """官方 logout 失败但 status 明确已退出：标记该删。"""
    service = CursorAccountService(_settings(tmp_path))
    service.home.mkdir(parents=True, exist_ok=True)
    service.marker_path.write_text('{"runtime": "cursor"}\n', encoding="utf-8")
    service._probe = _probe_table(  # type: ignore[assignment]
        {
            ("logout",): (1, "logout failed"),
            ("status",): (0, "Not logged in"),
        }
    )

    result = _run(service.logout())
    assert result["removed"] is True
    assert not service.marker_path.exists()
    assert result["status"]["logged_in"] is False


# ---------------------------------------------------------------- 事件映射


def test_cursor_stream_json_maps_text_tool_and_result() -> None:
    assistant = {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "我先看下项目结构。"},
                {"type": "tool_use", "id": "c1", "name": "read", "input": {"path": "a.py"}},
            ],
        },
    }
    events = _print_json_events(assistant, "r1", RUNTIME_CURSOR)
    assert [event.type for event in events] == [EVENT_MESSAGE, EVENT_TOOL_CALL]
    assert events[0].data["text"].startswith("我先看下")
    assert events[1].data["name"] == "read"
    assert events[1].data["call_id"] == "c1"

    tool = {
        "type": "tool_call",
        "subtype": "completed",
        "call_id": "c1",
        "tool_call": {"readToolCall": {"args": {"path": "a.py"}, "result": "print(1)"}},
    }
    event = _normalize_print_json_event(tool, "r1", RUNTIME_CURSOR)
    assert event.type == EVENT_TOOL_RESULT
    assert event.data["status"] == "completed"
    assert "print(1)" in event.data["output"]


def test_antigravity_stream_json_maps_message_tools_and_usage() -> None:
    message = {"type": "message", "role": "assistant", "content": "改好了。"}
    event = _normalize_print_json_event(message, "r1", RUNTIME_ANTIGRAVITY)
    assert event.type == EVENT_MESSAGE
    assert event.data["text"] == "改好了。"

    tool = {
        "type": "tool_use",
        "tool_name": "shell",
        "tool_id": "t1",
        "parameters": {"command": "pytest -q"},
    }
    event = _normalize_print_json_event(tool, "r1", RUNTIME_ANTIGRAVITY)
    assert event.type == EVENT_TOOL_CALL
    assert event.data["name"] == "shell"
    assert "pytest -q" in event.data["detail"]

    result = {
        "type": "tool_result",
        "tool_id": "t1",
        "status": "success",
        "output": "10 passed",
    }
    event = _normalize_print_json_event(result, "r1", RUNTIME_ANTIGRAVITY)
    assert event.type == EVENT_TOOL_RESULT
    assert event.data["call_id"] == "t1"
    assert event.data["output"] == "10 passed"

    final = {
        "type": "result",
        "status": "success",
        "stats": {"input_tokens": 12, "output_tokens": 34},
    }
    event = _normalize_print_json_event(final, "r1", RUNTIME_ANTIGRAVITY)
    assert event.type == EVENT_FINAL
    assert event.data["usage"]["input"] == 12
    assert event.data["usage"]["output"] == 34


def test_result_text_is_used_when_cli_never_streamed() -> None:
    parsed = {"type": "result", "subtype": "success", "result": "最终答复"}
    event = _normalize_print_json_event(parsed, "r1", RUNTIME_CURSOR, streamed=False)
    assert event.type == EVENT_MESSAGE
    assert event.data["text"] == "最终答复"
    # 已经流过增量时不再重复整段结果
    event = _normalize_print_json_event(parsed, "r1", RUNTIME_CURSOR, streamed=True)
    assert event.type == EVENT_FINAL


def test_cursor_cumulative_text_is_deduped_to_deltas(tmp_path: Path) -> None:
    runtime = _cli_runtime(tmp_path, RUNTIME_CURSOR)
    runtime._last_text["r1"] = ""
    emitted: list[str] = []
    for text in ("你", "你好", "你好，世界"):
        events = runtime._dedupe_cumulative_text(
            _print_json_events(
                {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}},
                "r1",
                RUNTIME_CURSOR,
            ),
            "r1",
        )
        emitted.extend(str(event.data.get("text") or "") for event in events)
    assert "".join(emitted) == "你好，世界"


def test_cursor_error_event_is_not_swallowed() -> None:
    event = _normalize_print_json_event(
        {"type": "error", "message": "not logged in"}, "r1", RUNTIME_CURSOR
    )
    assert event.type == EVENT_ERROR
    assert "not logged in" in event.data["message"]


# ---------------------------------------------------------------- Runtime 登记 / argv


def _cli_runtime(tmp_path: Path, runtime_id: str) -> CliRuntime:
    adapter = SimpleNamespace(
        name=runtime_id,
        _path=f"/usr/local/bin/{runtime_id}",
        build_run_argv=lambda instruction, mode="normal": (
            f"/usr/local/bin/{runtime_id}",
            instruction,
        ),
    )
    return CliRuntime(
        runtime_id=runtime_id,
        adapter=adapter,
        settings=_settings(tmp_path),
        supervisor=SimpleNamespace(),
    )


@pytest.mark.parametrize("runtime_id", [RUNTIME_CURSOR, RUNTIME_ANTIGRAVITY])
def test_build_cli_runtime_resolves_new_adapters(tmp_path: Path, runtime_id: str) -> None:
    runtime = build_cli_runtime(
        runtime_id=runtime_id,
        adapters=build_default_adapters(),
        settings=_settings(tmp_path),
        supervisor=SimpleNamespace(),
    )
    assert runtime.runtime_id == runtime_id


@pytest.mark.parametrize("runtime_id", [RUNTIME_CURSOR, RUNTIME_ANTIGRAVITY])
def test_new_runtimes_are_registered_and_not_claiming_unverified_streaming(
    runtime_id: str,
) -> None:
    assert runtime_id in KNOWN_RUNTIMES
    assert runtime_id in RUNTIME_NATIVE_STREAMING
    if runtime_id == RUNTIME_ANTIGRAVITY:
        # 官方未承诺 token 级增量：如实标记，不冒充逐 token。
        assert RUNTIME_NATIVE_STREAMING[runtime_id] is False


def test_cursor_argv_has_print_stream_json_model_and_workspace(tmp_path: Path) -> None:
    runtime = _cli_runtime(tmp_path, RUNTIME_CURSOR)
    argv = runtime._build_argv("修一下", "normal", model="cursor-fast", workspace="/work/project")
    assert argv[0] == "/usr/local/bin/cursor"
    assert "--print" in argv
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert "--stream-partial-output" in argv
    assert argv[argv.index("--model") + 1] == "cursor-fast"
    assert argv[argv.index("--workspace") + 1] == "/work/project"
    assert argv[-1] == "修一下"


def test_antigravity_argv_has_print_stream_json(tmp_path: Path) -> None:
    runtime = _cli_runtime(tmp_path, RUNTIME_ANTIGRAVITY)
    argv = runtime._build_argv("修一下", "normal", workspace="/work/project")
    assert "--print" in argv
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    # 官方公开参数里没有 --workspace：只靠子进程 cwd，不臆造参数。
    assert "--workspace" not in argv
    assert argv[-1] == "修一下"


def test_new_runtimes_do_not_accept_vault_key_channel(tmp_path: Path) -> None:
    runtime = _cli_runtime(tmp_path, RUNTIME_CURSOR)
    channel = SimpleNamespace(provider="openai", api_key="sk-test", key_id="k1")
    with pytest.raises(ConfigurationError):
        runtime._write_runtime_config(tmp_path / "run", "token", "run-1", channel=channel)


@pytest.mark.parametrize("runtime_id", [RUNTIME_CURSOR, RUNTIME_ANTIGRAVITY])
@pytest.mark.parametrize("mode", ["plan", "normal", "full"])
def test_restricted_permission_modes_are_rejected_before_launch(
    tmp_path: Path, runtime_id: str, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """官方 CLI 没有可验证的只读 / 审批参数：受限模式必须在 prepare 阶段拒绝。"""
    runtime = _cli_runtime(tmp_path, runtime_id)
    launched: list[object] = []
    monkeypatch.setattr(
        runtime,
        "_build_argv",
        lambda *args, **kwargs: launched.append(args) or ("should-not-run",),
    )
    task = SimpleNamespace(permission_mode=mode)
    agent = SimpleNamespace(id_str="agent-1")

    with pytest.raises(ConfigurationError) as excinfo:
        _run(runtime.prepare(task=task, agent=agent, run_id="run-1", instruction="修一下"))

    message = str(excinfo.value)
    assert "暂不支持" in message
    assert "免审核" in message
    assert "官方 CLI" in message
    assert launched == []


@pytest.mark.parametrize("runtime_id", [RUNTIME_CURSOR, RUNTIME_ANTIGRAVITY])
def test_unattended_mode_still_builds_official_print_argv(tmp_path: Path, runtime_id: str) -> None:
    runtime = _cli_runtime(tmp_path, runtime_id)
    argv = runtime._build_argv("修一下", "unattended")
    assert "--print" in argv
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert argv[-1] == "修一下"


def test_login_env_is_minimal_whitelist(
    tmp_path: Path, fake_cli: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """登录子进程不能继承宿主机的其它密钥。"""
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "flux-fake-aws-secret")
    monkeypatch.setenv("UNRELATED_API_KEY", "flux-fake-other-key")
    monkeypatch.setenv("CURSOR_API_KEY", "flux-fake-cursor-key")
    monkeypatch.setenv("GEMINI_API_KEY", "flux-fake-gemini-key")
    service = CursorAccountService(_settings(tmp_path))

    env = service._login_env()

    assert env.get("PATH") == os.environ.get("PATH")
    assert env["NO_OPEN_BROWSER"] == "1"
    for key in (
        "AWS_SECRET_ACCESS_KEY",
        "UNRELATED_API_KEY",
        "CURSOR_API_KEY",
        "GEMINI_API_KEY",
    ):
        assert key not in env


@pytest.mark.parametrize("runtime_id", [RUNTIME_CURSOR, RUNTIME_ANTIGRAVITY])
def test_agent_runtime_env_is_minimal_whitelist(
    tmp_path: Path, runtime_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run 子进程同样只带最小环境；Flux 自己写入的变量仍会追加。"""
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "flux-fake-aws-secret")
    monkeypatch.setenv("UNRELATED_API_KEY", "flux-fake-other-key")
    runtime = _cli_runtime(tmp_path, runtime_id)

    env = runtime._base_env()
    env.update({"PWD": "/work/project", "FLUX_PERMISSION_MODE": "unattended"})

    assert env.get("PATH") == os.environ.get("PATH")
    assert env["PWD"] == "/work/project"
    assert env["FLUX_PERMISSION_MODE"] == "unattended"
    assert "AWS_SECRET_ACCESS_KEY" not in env
    assert "UNRELATED_API_KEY" not in env


def test_other_runtime_env_keeps_existing_os_environ_behavior(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """本次只收口 Cursor / Antigravity，不悄悄改变其它 runtime。"""
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "flux-fake-aws-secret")
    runtime = _cli_runtime(tmp_path, RUNTIME_CODEX)
    assert runtime._base_env().get("AWS_SECRET_ACCESS_KEY") == "flux-fake-aws-secret"


def test_model_catalog_only_uses_configured_ids() -> None:
    settings = Settings(cursor_model="cursor-fast", antigravity_model="")
    assert models_for_runtime(settings, RUNTIME_CURSOR) == ["cursor-fast"]
    assert default_model_for_runtime(settings, RUNTIME_CURSOR) == "cursor-fast"
    assert models_for_runtime(settings, RUNTIME_ANTIGRAVITY) == []
    assert default_model_for_runtime(settings, RUNTIME_ANTIGRAVITY) == ""


# ---------------------------------------------------------------- 连接器


def test_connector_list_contains_cursor_and_antigravity_with_honest_status(
    tmp_path: Path,
) -> None:
    service = McpConnectorService(_settings(tmp_path))
    items = service.list_all(
        {"logged_in": False},
        cursor_status={"logged_in": True, "stale_login": False},
        antigravity_status={"logged_in": False, "stale_login": True},
    )["items"]
    by_id = {item["id"]: item for item in items}
    assert by_id["cursor"]["status"] == "connected"
    assert by_id["cursor"]["available"] is True
    assert by_id["antigravity"]["status"] == "needs_reauth"
    assert "重新连接" in by_id["antigravity"]["error"]
    assert by_id["antigravity"]["available"] is True


def test_connector_api_lists_cursor_and_antigravity(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    probes: list[bool] = []

    def cursor_status(*, probe: bool = True):
        probes.append(probe)
        return {"logged_in": True, "stale_login": False}

    def antigravity_status(*, probe: bool = True):
        probes.append(probe)
        return {"logged_in": False, "stale_login": False}

    container.cursor_account = SimpleNamespace(status=cursor_status)
    container.antigravity_account = SimpleNamespace(status=antigravity_status)
    response = client.get("/api/v1/mcp-connectors")
    assert response.status_code == 200
    items = {item["id"]: item for item in response.json()["data"]["items"]}
    assert items["cursor"]["status"] == "connected"
    assert items["cursor"]["name"] == "Cursor"
    assert items["antigravity"]["status"] == "disconnected"
    assert items["antigravity"]["name"] == "谷歌 / Antigravity"
    # 列表接口不能每次同步拉起官方 CLI：两个 status 都必须传 probe=False。
    assert probes == [False, False]


def test_status_probe_false_does_not_call_official_cli(tmp_path: Path, fake_cli: Path) -> None:
    service = CursorAccountService(_settings(tmp_path))
    calls: list[tuple[str, ...]] = []

    def probe(argv, *, timeout: float = 10.0):  # noqa: ANN001, ARG001
        calls.append(tuple(argv))
        return 0, "Logged in as user@example.com"

    service._probe = probe  # type: ignore[assignment]
    payload = service.status(probe=False)

    assert calls == []
    assert payload["official_status"] == "unknown"
    assert payload["binary_found"] is True


# ---------------------------------------------------------------- 账号 API


def test_cursor_account_api_login_flow_and_no_secrets(client: TestClient, fake_cli: Path) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    # 激活回调会扫描全部本机 CLI；API 用例只验证登录契约，用记录器替换。
    activated: list[str] = []

    async def activate(runtime_id: str) -> None:
        activated.append(runtime_id)

    container.cursor_account.set_activation(activate)

    started = client.post("/api/v1/cursor-account/login")
    assert started.status_code == 200
    session = started.json()["data"]
    assert session["url"].startswith("https://cursor.com/")
    assert "access_token" not in json.dumps(session)

    state = None
    for _ in range(50):
        state = client.get(f"/api/v1/cursor-account/login/{session['login_id']}")
        assert state.status_code == 200
        if state.json()["data"]["status"] not in ("starting", "pending"):
            break
        time.sleep(0.05)
    assert state is not None
    assert state.json()["data"]["status"] == "success"
    # 登录 success 后必须真正触发「扫描 + 接入」回调，且 runtime_id 是 cursor。
    assert _wait_until(lambda: activated == ["cursor"]), activated

    status = client.get("/api/v1/cursor-account").json()["data"]
    assert status["logged_in"] is True
    assert status["auth_mode"] == "official-cli"
    assert "token" not in json.dumps(status).lower()

    assert client.get("/api/v1/cursor-account/login/not-exist").status_code == 404
    out = client.post("/api/v1/cursor-account/logout")
    assert out.status_code == 200
    assert out.json()["data"]["status"]["logged_in"] is False


def test_antigravity_account_api_status_shape(client: TestClient) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    container.antigravity_account = SimpleNamespace(
        status=lambda: {
            "logged_in": False,
            "auth_mode": None,
            "binary_found": False,
            "official_status": "missing",
            "stale_login": False,
            "pending_login": None,
        }
    )
    payload = client.get("/api/v1/antigravity-account").json()["data"]
    assert payload["logged_in"] is False
    assert payload["binary_found"] is False
    assert "token" not in json.dumps(payload).lower()

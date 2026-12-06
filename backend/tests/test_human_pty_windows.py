"""Human Terminal 的 Windows ConPTY 实现测试（只在 Windows 上执行）。

与 test_human_pty.py 的 POSIX 用例逐项对应：会话隔离、输入输出、API 只列 Human 会话、
WebSocket 往返、停止与孤儿回收；另外覆盖 Windows 特有的部分——Job 收编整棵进程树、
shell 自己退出后的终结、窗口尺寸真的传到控制台、中文输入输出不乱码。

断言都看「执行结果」而不是回显：命令行里放 cmd 的转义符 `^`，回显里带着它，
真正执行后的输出里没有，从而区分「命令被执行」与「只是被回显」。
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator

import pytest

from flux.container import Container
from flux.core.agent_runtime import platforms
from flux.core.terminal import conpty, windows_pty
from flux.core.terminal.windows_pty import WindowsHumanPtyService
from flux.enums import TerminalEventKind, TerminalSessionKind, TerminalSessionStatus
from flux.errors import ConflictError

pytestmark = pytest.mark.skipif(os.name != "nt", reason="ConPTY 只在 Windows 上可用")

CMD = [os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe")]


def _cmd_service(container: Container) -> WindowsHumanPtyService:
    """钉死 cmd.exe 的服务实例：启动快、输出确定，不受本机 PowerShell 配置影响。"""
    return WindowsHumanPtyService(
        container.terminal_repo,
        container.bus,
        workspace_root=container.settings.workspace_root,
        shell=CMD,
    )


async def _collect_until(stream: AsyncIterator[str], needle: str, timeout: float = 10) -> str:
    text = ""

    async def consume() -> None:
        nonlocal text
        async for chunk in stream:
            text += chunk
            if needle in text:
                return

    await asyncio.wait_for(consume(), timeout=timeout)
    return text


async def test_container_uses_conpty_on_windows(apply_container: Container) -> None:
    assert isinstance(apply_container.human_pty, WindowsHumanPtyService)


async def test_windows_terminal_runs_commands_and_streams_output(
    apply_container: Container,
) -> None:
    service = _cmd_service(apply_container)
    session = await service.create_session()
    try:
        assert session.kind == TerminalSessionKind.HUMAN.value
        stream = service.stream_output(session.id)
        consumer = asyncio.create_task(_collect_until(stream, "flux-conpty-check"))
        await asyncio.sleep(0.1)
        await service.send_input(session.id, "echo flux-con^pty-check\r")
        assert "flux-conpty-check" in await consumer
    finally:
        await service.stop(session.id, force=True)
        await service.shutdown()


async def test_default_shell_starts_interactively(apply_container: Container) -> None:
    """不钉 shell：走本机默认（PowerShell 优先），确认真实交互可用。

    只断言提示符出现（PowerShell 是 `PS ...>`，cmd 是 `...>`），不向默认 shell 发送命令：
    Windows PowerShell 的 PSReadLine 会把交互输入写进开发者真实的
    `ConsoleHost_history.txt`，自动化测试不该污染本机历史记录。
    """
    service = apply_container.human_pty
    session = await service.create_session(cols=500, rows=40)
    try:
        output = await _collect_until(service.stream_output(session.id), ">", timeout=30)
        assert ">" in output
    finally:
        await service.stop(session.id, force=True)


async def test_windows_terminal_handles_chinese_text(apply_container: Container) -> None:
    service = _cmd_service(apply_container)
    session = await service.create_session()
    try:
        consumer = asyncio.create_task(
            _collect_until(service.stream_output(session.id), "中文终端ok")
        )
        await asyncio.sleep(0.1)
        await service.send_input(session.id, "echo 中文终端^ok\r")
        assert "中文终端ok" in await consumer
    finally:
        await service.stop(session.id, force=True)
        await service.shutdown()


async def test_resize_reaches_the_console(apply_container: Container) -> None:
    service = _cmd_service(apply_container)
    session = await service.create_session()
    try:
        await service.resize(session.id, 137, 41)
        consumer = asyncio.create_task(_collect_until(service.stream_output(session.id), "137"))
        await asyncio.sleep(0.1)
        await service.send_input(session.id, "mode con\r")
        output = await consumer
        assert "137" in output
    finally:
        await service.stop(session.id, force=True)
        await service.shutdown()


async def test_stop_kills_the_whole_process_tree(apply_container: Container) -> None:
    service = _cmd_service(apply_container)
    session = await service.create_session()
    process = service._ptys[str(session.id)]
    # 后台子进程：shell 退出也不会带走它，只有 Job 能保证清理干净
    await service.send_input(session.id, "start /b ping -n 120 127.0.0.1 >nul\r")
    deadline = asyncio.get_running_loop().time() + 10
    while process.tree_size() < 2 and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.05)
    pids = process.process_ids()
    assert len(pids) >= 2, f"后台子进程没有起来：{pids}"

    stopped = await service.stop(session.id, force=False)

    assert stopped.status == TerminalSessionStatus.STOPPED.value
    assert [pid for pid in pids if platforms.is_alive(pid)] == []
    assert session.id not in {item.id for item in await service.list_sessions()}
    await service.shutdown()


async def test_shell_exit_finalizes_the_session(apply_container: Container) -> None:
    service = _cmd_service(apply_container)
    session = await service.create_session()
    received: list[str] = []

    async def consume() -> None:
        async for chunk in service.stream_output(session.id):
            received.append(chunk)

    consumer = asyncio.create_task(consume())
    await asyncio.sleep(0.1)
    await service.send_input(session.id, "exit\r")
    # 流在会话结束时自然收尾，不需要取消
    await asyncio.wait_for(consumer, timeout=10)

    current = await service.get_session(session.id)
    assert current.status == TerminalSessionStatus.STOPPED.value
    events = await apply_container.terminal_repo.list_events(session.id)
    kinds = [event.kind for event in events]
    assert kinds[0] == TerminalEventKind.SESSION_CREATED.value
    assert kinds[-1] == TerminalEventKind.SESSION_CLOSED.value
    with pytest.raises(ConflictError):
        await service.send_input(session.id, "echo late\r")


def test_windows_terminal_api_and_websocket_roundtrip(
    apply_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 默认 shell 可能是 PowerShell：它的 PSReadLine 会把输入写进开发者真实的
    # ConsoleHost_history.txt。接口测试钉死 cmd，既不污染本机历史，输出也更确定。
    monkeypatch.setattr(windows_pty, "default_shell_argv", lambda *_: CMD)
    created = apply_client.post("/api/v1/terminal/pty/sessions").json()
    assert created["success"] is True, created
    session_id = created["data"]["id"]

    agent = apply_client.post("/api/v1/terminal/sessions", json={}).json()
    human_ids = {
        item["id"] for item in apply_client.get("/api/v1/terminal/pty/sessions").json()["data"]
    }
    assert session_id in human_ids
    assert agent["data"]["id"] not in human_ids

    marker = "flux-ws-conpty"
    with apply_client.websocket_connect(
        f"/api/v1/terminal/pty/sessions/{session_id}/ws"
    ) as websocket:
        websocket.send_json({"type": "resize", "cols": 100, "rows": 30})
        websocket.send_json({"type": "input", "data": "echo flux-ws^-conpty\r"})
        chunks: list[str] = []
        for _ in range(400):
            message = websocket.receive_json()
            if message.get("type") == "output":
                chunks.append(str(message.get("data", "")))
            if marker in "".join(chunks):
                break
        assert marker in "".join(chunks)
        websocket.send_json({"type": "stop", "force": True})
        # 服务端在会话落库为 stopped 之后才发 closed；等到它再断开，
        # 否则 TestClient 退出时会取消仍在收尾的服务端处理。
        for _ in range(400):
            if websocket.receive_json().get("type") == "closed":
                break
        else:
            pytest.fail("停止后没有收到 closed 消息")

    detail = apply_client.get(f"/api/v1/terminal/pty/sessions/{session_id}").json()
    assert detail["data"]["status"] == TerminalSessionStatus.STOPPED.value


async def test_recovers_stale_sessions_from_previous_process(apply_container: Container) -> None:
    stale = await apply_container.terminal_repo.create_session(
        workspace_root=str(apply_container.settings.workspace_root),
        kind=TerminalSessionKind.HUMAN,
    )
    assert await apply_container.human_pty.recover_orphaned_sessions() == 1
    assert (
        await apply_container.human_pty.get_session(stale.id)
    ).status == TerminalSessionStatus.CLOSED.value


async def test_missing_shell_is_a_clear_conflict(apply_container: Container) -> None:
    service = WindowsHumanPtyService(
        apply_container.terminal_repo,
        apply_container.bus,
        workspace_root=apply_container.settings.workspace_root,
        shell=[r"C:\definitely\missing\shell.exe"],
    )
    with pytest.raises(ConflictError, match="无法启动终端"):
        await service.create_session()
    closed = await apply_container.terminal_repo.list_sessions(
        kind=TerminalSessionKind.HUMAN, status=TerminalSessionStatus.CLOSED
    )
    assert closed, "启动失败的会话必须落成 closed，不能留下 active 记录"
    assert await service.list_sessions() == []


async def test_shutdown_reaps_every_live_terminal(apply_container: Container) -> None:
    service = _cmd_service(apply_container)
    first = await service.create_session()
    second = await service.create_session()
    pids = [service._ptys[str(item.id)].pid for item in (first, second)]

    await service.shutdown()

    assert [pid for pid in pids if platforms.is_alive(pid)] == []
    for item in (first, second):
        status = (await service.get_session(item.id)).status
        assert status in {TerminalSessionStatus.STOPPED.value, TerminalSessionStatus.CLOSED.value}


def test_shell_environment_drops_bundle_internals(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conpty.sys, "_MEIPASS", r"C:\Flux\_internal", raising=False)
    env = conpty.shell_environment(
        {
            "PATH": r"C:\Windows",
            "_PYI_ARCHIVE_FILE": r"C:\Flux\flux-backend.exe",
            "_MEIPASS2": r"C:\Flux\_internal",
            "SSL_CERT_FILE": r"C:\Flux\_internal\certifi\cacert.pem",
            "USER_VALUE": "kept",
        }
    )
    assert env["PATH"] == r"C:\Windows"
    assert env["USER_VALUE"] == "kept"
    assert env["COLORTERM"] == "truecolor"
    assert "_PYI_ARCHIVE_FILE" not in env
    assert "_MEIPASS2" not in env
    assert "SSL_CERT_FILE" not in env


def test_default_shell_prefers_powershell(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        conpty.shutil, "which", lambda name: r"C:\Tools\pwsh.exe" if "pwsh" in name else None
    )
    assert conpty.default_shell_argv() == [r"C:\Tools\pwsh.exe", "-NoLogo"]
    assert conpty.command_label([r"C:\Tools\pwsh.exe", "-NoLogo"]) == r"C:\Tools\pwsh.exe"

    monkeypatch.setattr(conpty.shutil, "which", lambda _name: None)
    monkeypatch.setattr(conpty.os.path, "isfile", lambda _path: False)
    monkeypatch.setenv("ComSpec", r"C:\Windows\System32\cmd.exe")
    assert conpty.default_shell_argv() == [r"C:\Windows\System32\cmd.exe"]


def test_configured_shell_is_passed_verbatim() -> None:
    """FLUX_HUMAN_TERMINAL_SHELL 可带参数，原样作为命令行，不被拆开或重排。"""
    assert conpty.default_shell_argv("cmd.exe /q") == "cmd.exe /q"
    assert conpty.default_shell_argv("   "), "空白配置应回落到自动选择"
    assert conpty.command_label("cmd.exe /q") == "cmd.exe /q"
    assert conpty.command_label("") == ""


async def test_configured_shell_command_line_is_honored(apply_container: Container) -> None:
    service = WindowsHumanPtyService(
        apply_container.terminal_repo,
        apply_container.bus,
        workspace_root=apply_container.settings.workspace_root,
        shell="cmd.exe /q",
    )
    session = await service.create_session()
    try:
        consumer = asyncio.create_task(
            _collect_until(service.stream_output(session.id), "flux-configured-shell")
        )
        await asyncio.sleep(0.1)
        await service.send_input(session.id, "echo flux-configured^-shell" + chr(13))
        assert "flux-configured-shell" in await consumer
    finally:
        await service.stop(session.id, force=True)
        await service.shutdown()

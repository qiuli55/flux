"""Human Terminal 的 Windows 实现：ConPTY + Job Object。

接口与事件语义和 POSIX 版（`pty_service.HumanPtyService`）一致：会话落库、
created/closed 事件、单读者扇出、回放缓冲、并发终结都复用父类；只有「进程怎么起、
怎么读写、怎么确认杀干净」换成 Windows 原语（见 `conpty.py`）。

ConPTY 的输出由专用读线程交回事件循环（`call_soon_threadsafe`，保证先输出后 EOF 的顺序）；
停止的确认口径是「Job 里不再有存活进程」，与 POSIX 版确认整个进程组退出等价。
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from collections.abc import Callable, Sequence
from contextlib import suppress
from pathlib import Path

from flux.core.event.bus import EventBus
from flux.core.terminal.conpty import (
    ConPtyProcess,
    ConPtyUnavailableError,
    command_label,
    default_shell_argv,
    shell_environment,
)
from flux.core.terminal.pty_service import (
    DEFAULT_COLS,
    DEFAULT_ROWS,
    KILL_CONFIRM_SECONDS,
    STOP_GRACE_SECONDS,
    HumanPtyService,
)
from flux.core.terminal.repository import TerminalRepository
from flux.core.virtual_workspace.apply_engine import resolve_workspace_root
from flux.enums import TerminalEventKind, TerminalSessionKind, TerminalSessionStatus
from flux.errors import ConflictError
from flux.logging import get_logger
from flux.models.terminal import TerminalSession

logger = get_logger(__name__)

#: 停止确认的轮询步长（秒）；判定只是两次只读 Win32 调用，放在事件循环线程上即可
POLL_SECONDS = 0.05


class WindowsHumanPtyService(HumanPtyService):
    """用 ConPTY 托管交互式 shell（PowerShell 优先）。"""

    def __init__(
        self,
        repository: TerminalRepository,
        bus: EventBus | None = None,
        *,
        workspace_root: str | Path | None = None,
        shell: str | Sequence[str] | None = None,
    ) -> None:
        super().__init__(repository, bus, workspace_root=workspace_root)
        self._ptys: dict[str, ConPtyProcess] = {}
        self._eof: dict[str, asyncio.Event] = {}
        #: FLUX_HUMAN_TERMINAL_SHELL 配置值（可含参数）或测试钉死的命令；
        #: None = 每次创建时按本机安装情况选择
        self._shell = shell

    def _is_live(self, key: str) -> bool:
        return key in self._ptys

    async def create_session(
        self, *, cols: int = DEFAULT_COLS, rows: int = DEFAULT_ROWS
    ) -> TerminalSession:
        root = resolve_workspace_root(self._configured_root)
        session = await self._repo.create_session(
            workspace_root=str(root),
            run_id=None,
            kind=TerminalSessionKind.HUMAN,
        )
        key = str(session.id)
        loop = asyncio.get_running_loop()
        eof = asyncio.Event()
        command = self._shell or default_shell_argv()

        def deliver(callback: Callable[..., object], *args: object) -> None:
            # 应用退出时事件循环可能已关闭：此时丢弃输出即可，进程随 Job 一起回收
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(callback, *args)

        # 读线程在 spawn 返回前就可能交回首批输出（提示符、终端模式序列）；
        # 缓冲先建好，这些字节才会进回放而不是被丢掉。
        self._buffers[key] = bytearray()
        self._subscribers[key] = set()
        try:
            process = await asyncio.to_thread(
                ConPtyProcess.spawn,
                command,
                cwd=str(root),
                env=shell_environment(),
                cols=cols,
                rows=rows,
                on_output=lambda data: deliver(self._publish_output, key, data),
                on_closed=lambda: deliver(eof.set),
            )
        except (ConPtyUnavailableError, OSError) as exc:
            self._buffers.pop(key, None)
            self._subscribers.pop(key, None)
            await self._repo.set_status(session.id, TerminalSessionStatus.CLOSED)
            raise ConflictError(
                f"无法启动终端：{exc}",
                details={"session_id": key, "shell": command_label(command)},
            ) from exc
        except BaseException:
            self._buffers.pop(key, None)
            self._subscribers.pop(key, None)
            await self._repo.set_status(session.id, TerminalSessionStatus.CLOSED)
            raise

        self._ptys[key] = process
        self._eof[key] = eof

        # 与 POSIX 版同序：先落 session.created，再开始等 EOF，
        # 即使 shell 秒退，事件流里也不会出现 closed 早于 created。
        try:
            await self._emit(session.id, TerminalEventKind.SESSION_CREATED)
        except Exception:
            await self._discard(key)
            with suppress(Exception):
                await self._repo.set_status(session.id, TerminalSessionStatus.CLOSED)
            raise

        self._reader_tasks[key] = asyncio.create_task(
            self._await_eof(key, eof), name=f"flux-pty-{key}"
        )
        return session

    async def send_input(self, session_id: str | uuid.UUID, data: str) -> None:
        key = str(session_id)
        process = self._ptys.get(key)
        if process is None or key in self._closed:
            raise ConflictError("终端会话已结束", details={"session_id": key})
        if not data:
            return
        payload = data.encode("utf-8", errors="replace")
        lock = self._write_locks.setdefault(key, asyncio.Lock())
        async with lock:
            try:
                await asyncio.to_thread(process.write, payload)
            except OSError as exc:
                raise ConflictError("终端输入写入失败", details={"session_id": key}) from exc

    async def resize(self, session_id: str | uuid.UUID, cols: int, rows: int) -> None:
        key = str(session_id)
        process = self._ptys.get(key)
        if process is None or key in self._closed:
            raise ConflictError("终端会话已结束", details={"session_id": key})
        cols = max(20, min(int(cols), 500))
        rows = max(5, min(int(rows), 200))
        try:
            await asyncio.to_thread(process.resize, cols, rows)
        except OSError as exc:
            raise ConflictError("终端会话已结束", details={"session_id": key}) from exc

    async def stop(self, session_id: str | uuid.UUID, *, force: bool = False) -> TerminalSession:
        key = str(session_id)
        process = self._ptys.get(key)
        if process is None:
            finalizer = self._finalizers.get(key)
            if finalizer is not None and not finalizer.done():
                with suppress(asyncio.CancelledError):
                    await asyncio.shield(finalizer)
            return await self.get_session(session_id)

        if not force:
            # 温和停止：关伪控制台 → 控制台客户端收到 CTRL_CLOSE_EVENT，有机会自己收尾
            self._close_console_in_background(process)
            await self._wait_until(lambda: not process.is_running(), STOP_GRACE_SECONDS)

        def tree_gone() -> bool:
            # 每轮都重发终止：与 POSIX 版重发 SIGKILL 同理，覆盖终止发出后才派生的成员
            process.terminate_tree()
            return not process.is_running() and process.tree_size() == 0

        if not await self._wait_until(tree_gone, KILL_CONFIRM_SECONDS):
            logger.warning(
                "Human Terminal 进程树未能确认退出 session=%s 残留=%s",
                key,
                process.process_ids(),
            )
            raise ConflictError(
                "无法确认 Human Terminal 进程树已退出",
                details={"session_id": key, "pid": process.pid},
            )
        await self._finish(key)
        return await self.get_session(session_id)

    async def shutdown(self) -> None:
        for key in list(self._ptys):
            try:
                await self.stop(key, force=True)
            except Exception:
                await self._discard(key)
                with suppress(Exception):
                    await self._repo.set_status(key, TerminalSessionStatus.CLOSED)

    async def _await_eof(self, key: str, eof: asyncio.Event) -> None:
        await eof.wait()
        await self._finish(key)

    async def _finalize(self, key: str) -> None:
        try:
            async with self._lock:
                if key in self._closed and key not in self._ptys:
                    return
                self._closed.add(key)
                process = self._ptys.pop(key, None)
                reader = self._reader_tasks.pop(key, None)
                subscribers = self._subscribers.pop(key, set())
                self._eof.pop(key, None)
                self._buffers.pop(key, None)
                self._write_locks.pop(key, None)

            # 只取消不等待：等 EOF 的任务收尾时会 await 本次终结，互等会死锁
            if reader is not None and reader is not asyncio.current_task():
                reader.cancel()
            try:
                if process is not None:
                    # shell 自己退出时，它留在后台的子进程随会话结束（等价于终端挂断）
                    try:
                        await asyncio.to_thread(process.release)
                    except Exception:
                        logger.exception("释放 ConPTY 资源失败 session=%s", key)
                await self._record_closed(key)
            finally:
                # 先落库再通知订阅者：客户端一收到流结束就刷新列表/详情，看到的必须已是 stopped
                for queue in subscribers:
                    with suppress(asyncio.QueueFull):
                        queue.put_nowait(None)
        finally:
            self._finalizers.pop(key, None)

    async def _discard(self, key: str) -> None:
        """创建中途失败的清理：不落 closed 事件，只确保进程与句柄回收。"""
        self._closed.add(key)
        process = self._ptys.pop(key, None)
        self._eof.pop(key, None)
        self._buffers.pop(key, None)
        self._subscribers.pop(key, None)
        self._write_locks.pop(key, None)
        if process is not None:
            with suppress(Exception):
                await asyncio.to_thread(process.release)

    @staticmethod
    def _close_console_in_background(process: ConPtyProcess) -> None:
        # ClosePseudoConsole 可能等 conhost 收尾；用守护线程，不占默认线程池也不阻塞停止流程
        threading.Thread(
            target=process.close_console,
            name=f"flux-conpty-stop-{process.pid}",
            daemon=True,
        ).start()

    @staticmethod
    async def _wait_until(predicate: Callable[[], bool], timeout: float) -> bool:
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            if predicate():
                return True
            if asyncio.get_running_loop().time() >= deadline:
                return False
            await asyncio.sleep(POLL_SECONDS)

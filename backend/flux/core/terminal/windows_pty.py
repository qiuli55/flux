"""ConPTY-backed Windows shell for Human Terminal."""

from __future__ import annotations

import os
from contextlib import suppress
from pathlib import Path

import win32api
import win32con
from winpty import PTY, Backend, WinptyError

from flux.core.windows_job import WindowsJob, system_dll_search


class WindowsPty:
    def __init__(self, cwd: str, cols: int, rows: int) -> None:
        self._terminal = PTY(cols, rows, backend=Backend.ConPTY)
        self._job = WindowsJob()
        # The interactive shell runs without registry AutoRun commands so it
        # cannot start user-configured children before it joins this session's job.
        shell = Path(os.environ["SYSTEMROOT"]) / "System32" / "cmd.exe"
        try:
            with system_dll_search():
                if not self._terminal.spawn(str(shell), cmdline=" /D", cwd=cwd):
                    raise OSError("无法启动 Windows 交互终端")
            self.pid = self._terminal.pid
            handle = win32api.OpenProcess(
                win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, self.pid
            )
            try:
                try:
                    self._job.assign(int(handle))
                except Exception:
                    with suppress(OSError):
                        win32api.TerminateProcess(handle, 1)
                    raise
            finally:
                handle.Close()
        except Exception:
            self._job.close()
            raise

    def read(self) -> bytes | None:
        """Nonblocking read: None is EOF and empty bytes mean no output yet."""
        terminal = self._terminal
        if terminal is None:
            return None
        try:
            if data := terminal.read(blocking=False):
                return data.encode("utf-8", errors="replace")
        except WinptyError as exc:
            if terminal.iseof() or not terminal.isalive():
                return None
            raise OSError("无法读取 Windows 终端输出") from exc
        return None if terminal.iseof() or not terminal.isalive() else b""

    def write(self, data: str) -> None:
        terminal = self._terminal
        if terminal is None:
            raise OSError("终端已关闭")
        try:
            terminal.write(data)
        except WinptyError as exc:
            raise OSError("无法写入 Windows 终端") from exc

    def resize(self, cols: int, rows: int) -> None:
        terminal = self._terminal
        if terminal is None:
            raise OSError("终端已关闭")
        try:
            terminal.set_size(cols, rows)
        except WinptyError as exc:
            raise OSError("无法调整 Windows 终端尺寸") from exc

    def close(self) -> None:
        self._job.close()
        self._terminal = None

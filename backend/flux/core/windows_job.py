"""Native Windows process containment for Flux-owned commands and terminals."""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, suppress

import win32api
import win32con
import win32event
import win32job
from pywintypes import error as Win32Error

_SPAWN_LOCK = threading.Lock()


class WindowsJob:
    """Terminate only the processes assigned to this job, even after its leader exits."""

    def __init__(self) -> None:
        self._handle = win32job.CreateJobObject(None, "")
        limits = win32job.QueryInformationJobObject(
            self._handle, win32job.JobObjectExtendedLimitInformation
        )
        limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(
            self._handle, win32job.JobObjectExtendedLimitInformation, limits
        )

    def assign(self, process: int) -> None:
        win32job.AssignProcessToJobObject(self._handle, process)

    def close(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            with ExitStack() as members:
                processes = []
                for pid in win32job.QueryInformationJobObject(
                    handle, win32job.JobObjectBasicProcessIdList
                ):
                    with suppress(Win32Error):
                        process = win32api.OpenProcess(
                            win32con.SYNCHRONIZE | win32con.PROCESS_QUERY_LIMITED_INFORMATION,
                            False, pid,
                        )
                        members.callback(process.Close)
                        if win32job.IsProcessInJob(process, handle):
                            processes.append(process)
                win32job.TerminateJobObject(handle, 1)
                deadline = time.monotonic() + 1.0
                for process in processes:
                    remaining = max(0, int((deadline - time.monotonic()) * 1000))
                    win32event.WaitForSingleObject(process, remaining)
        except Win32Error:
            # Kill-on-close still applies if the explicit termination or poll fails.
            pass
        finally:
            handle.Close()


@contextmanager
def system_dll_search() -> Iterator[None]:
    """Launch external programs without inheriting PyInstaller's DLL search directory."""
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled is None:
        yield
        return
    with _SPAWN_LOCK:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        if not kernel.SetDllDirectoryW(None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            if not kernel.SetDllDirectoryW(ctypes.c_wchar_p(bundled)):
                raise ctypes.WinError(ctypes.get_last_error())

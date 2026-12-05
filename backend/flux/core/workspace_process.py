"""Run a local Git or project-test command with a bounded Windows process tree."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path


def run_workspace_command(
    command: str | Sequence[str], *, cwd: Path, timeout: float, shell: bool = False
) -> subprocess.CompletedProcess[str]:
    if sys.platform == "win32":
        return _run_windows(command, cwd, timeout, shell)
    return subprocess.run(
        command, cwd=cwd, timeout=timeout, shell=shell,
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )


def _run_windows(
    command: str | Sequence[str], cwd: Path, timeout: float, shell: bool
) -> subprocess.CompletedProcess[str]:
    import _winapi
    import math
    import msvcrt
    import tempfile
    from contextlib import ExitStack

    import win32con
    import win32process

    from flux.core.windows_job import WindowsJob, system_dll_search

    commandline = command if isinstance(command, str) else subprocess.list2cmdline(command)
    application = None
    if shell:
        application = os.environ.get("COMSPEC") or str(
            Path(os.environ["SYSTEMROOT"]) / "System32" / "cmd.exe"
        )
        commandline = f'"{application}" /c "{commandline}"'

    # Regular files let us collect output even if a descendant inherited stdout.
    # A timed-out pipe reader on Windows otherwise has to wait for that descendant.
    with ExitStack() as resources:
        stdin = resources.enter_context(open(os.devnull, "rb"))
        stdout = resources.enter_context(tempfile.TemporaryFile())
        stderr = resources.enter_context(tempfile.TemporaryFile())
        current = _winapi.GetCurrentProcess()
        handles = []
        for stream in (stdin, stdout, stderr):
            handle = _winapi.DuplicateHandle(
                current, msvcrt.get_osfhandle(stream.fileno()), current, 0, True,
                _winapi.DUPLICATE_SAME_ACCESS,
            )
            handles.append(handle)
            resources.callback(_winapi.CloseHandle, handle)
        startup = subprocess.STARTUPINFO(
            dwFlags=subprocess.STARTF_USESTDHANDLES,
            hStdInput=handles[0], hStdOutput=handles[1], hStdError=handles[2],
            lpAttributeList={"handle_list": handles},
        )
        job = WindowsJob()
        resources.callback(job.close)
        # Do not let a shell or Git hook spawn descendants before joining our job.
        with system_dll_search():
            process, thread, _, _ = _winapi.CreateProcess(
                application, commandline, None, None, True,
                win32con.CREATE_SUSPENDED | subprocess.CREATE_NO_WINDOW,
                None, str(cwd), startup,
            )
            resources.callback(_winapi.CloseHandle, process)
            resources.callback(_winapi.CloseHandle, thread)
        try:
            job.assign(process)
            win32process.ResumeThread(thread)
        except Exception:
            _winapi.TerminateProcess(process, 1)
            raise
        milliseconds = min(0xFFFFFFFE, max(0, math.ceil(timeout * 1000)))
        waited = _winapi.WaitForSingleObject(process, milliseconds)
        job.close()
        output, errors = (_read_output(stream) for stream in (stdout, stderr))
        if waited == _winapi.WAIT_TIMEOUT:
            raise subprocess.TimeoutExpired(command, timeout, output=output, stderr=errors)
        return subprocess.CompletedProcess(
            command, _winapi.GetExitCodeProcess(process), output, errors
        )


def _read_output(stream) -> str:
    stream.seek(0)
    return stream.read().decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")

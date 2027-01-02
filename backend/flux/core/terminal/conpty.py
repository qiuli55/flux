"""Windows ConPTY 原语：一个 shell 挂在伪控制台上，并关进「句柄关闭即全杀」的 Job。

POSIX 侧的 Human Terminal 用 `pty.fork()`；Windows 没有 fork/pty，等价物是 ConPTY
（Windows 10 1809+）：`CreatePseudoConsole` 把两条匿名管道接成终端——shell 的 VT
输出从 output 管道读出，xterm 发来的按键（同样是 VT 序列）写进 input 管道。

进程树清理不靠逐个 taskkill：shell 以 CREATE_SUSPENDED 创建，放进带
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE 的 Job 后才恢复运行，它派生的子进程都会留在 Job 里。
`TerminateJobObject` 一次杀干净；Flux 进程意外退出时，内核关闭 Job 句柄也会兜底清理，
不会留下孤儿 shell。

线程模型：读管道是阻塞调用，每个进程配一条专用读线程（会话活多久就阻塞多久，
绝不能占默认线程池）；另一条看护线程等 shell 退出后关闭伪控制台，让读线程拿到 EOF。
本模块不碰 asyncio，回调在读线程里执行，调用方自己负责切回事件循环。
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from flux.logging import get_logger

logger = get_logger(__name__)

READ_CHUNK = 64 * 1024
#: 管道缓冲大小只是建议值；放大一些，`type 大文件` 这类刷屏输出少几次上下文切换
PIPE_BUFFER = 64 * 1024
#: 看护线程轮询 shell 是否退出的间隔（秒）；也是 release() 等它收尾的上限量级
EXIT_POLL_SECONDS = 0.25

_PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_CREATE_SUSPENDED = 0x00000004
_STARTF_USESTDHANDLES = 0x00000100
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JOB_BASIC_ACCOUNTING = 1
_JOB_PROCESS_ID_LIST = 3
_JOB_EXTENDED_LIMIT = 9
_WAIT_OBJECT_0 = 0
_INFINITE = 0xFFFFFFFF
_ERROR_INVALID_HANDLE = 6
_ERROR_BROKEN_PIPE = 109
_ERROR_INSUFFICIENT_BUFFER = 122
_ERROR_NO_DATA = 232
_ERROR_OPERATION_ABORTED = 995
#: 读到这些错误码说明另一端已关闭，按 EOF 处理
_EOF_ERRORS = frozenset(
    {_ERROR_BROKEN_PIPE, _ERROR_NO_DATA, _ERROR_INVALID_HANDLE, _ERROR_OPERATION_ABORTED}
)


class ConPtyUnavailableError(OSError):
    """宿主不支持 ConPTY（非 Windows，或早于 Windows 10 1809）。"""


def default_shell_argv(configured: str | None = None) -> list[str] | str:
    """Human Terminal 的 shell：显式配置优先，否则 PowerShell 7 → Windows PowerShell → cmd。

    配置值原样交给 CreateProcessW（可带参数，如 `pwsh.exe -NoLogo`），不做拆分与改写。
    不读 `SHELL`：它在 Windows 上通常未设置，即便设置了也多半是 MSYS 的 POSIX 路径，
    CreateProcess 起不来。
    """
    if configured and configured.strip():
        return configured.strip()
    pwsh = shutil.which("pwsh.exe") or shutil.which("pwsh")
    if pwsh:
        return [pwsh, "-NoLogo"]
    system_root = os.environ.get("SYSTEMROOT") or r"C:\Windows"
    powershell = os.path.join(
        system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"
    )
    if os.path.isfile(powershell):
        return [powershell, "-NoLogo"]
    return [os.environ.get("COMSPEC") or os.path.join(system_root, "System32", "cmd.exe")]


def command_label(command: Sequence[str] | str) -> str:
    """给日志/错误用的 shell 名称（配置值只取第一个词）。"""
    return command if isinstance(command, str) else (command[0] if command else "")


def shell_environment(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """给用户 shell 的环境：继承 Flux 进程环境，去掉打包运行时的内部变量。

    冻结版（PyInstaller）会给自身进程注入 `_PYI_*` 等变量，并可能把证书等路径指向
    包内目录；它们漏进用户 shell 会让用户在终端里启动的其他程序行为异常。
    """
    env = dict(os.environ if environ is None else environ)
    bundle = getattr(sys, "_MEIPASS", None)
    for key in list(env):
        value = env[key]
        if key.startswith(("_PYI_", "_MEIPASS")) or (bundle and value.startswith(bundle)):
            del env[key]
    env.setdefault("COLORTERM", "truecolor")
    return env


def _environment_block(env: Mapping[str, str]) -> Any:
    """CreateProcessW 的 Unicode 环境块：`k=v\\0...\\0\\0`，按名称不区分大小写排序。"""
    entries = sorted(
        (
            (key, value)
            for key, value in env.items()
            if key and "=" not in key and "\0" not in key and "\0" not in value
        ),
        key=lambda item: item[0].upper(),
    )
    text = "".join(f"{key}={value}\0" for key, value in entries) + "\0"
    if len(text) < 2:
        text = "\0\0"
    return ctypes.create_unicode_buffer(text, len(text))


class _Win32:
    """按需加载的 kernel32 绑定；用独立的 WinDLL 实例，argtypes 不影响别处。"""

    _instance: _Win32 | None = None

    def __init__(self) -> None:
        from ctypes import wintypes  # noqa: PLC0415 - 仅 Windows 分支导入

        self.wintypes = wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = wintypes.HANDLE
        dword = wintypes.DWORD
        bool_ = wintypes.BOOL
        void_p = ctypes.c_void_p
        size_t = ctypes.c_size_t

        class COORD(ctypes.Structure):
            _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]

        class STARTUPINFOW(ctypes.Structure):
            _fields_ = [
                ("cb", dword),
                ("lpReserved", wintypes.LPWSTR),
                ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR),
                ("dwX", dword),
                ("dwY", dword),
                ("dwXSize", dword),
                ("dwYSize", dword),
                ("dwXCountChars", dword),
                ("dwYCountChars", dword),
                ("dwFillAttribute", dword),
                ("dwFlags", dword),
                ("wShowWindow", wintypes.WORD),
                ("cbReserved2", wintypes.WORD),
                ("lpReserved2", void_p),
                ("hStdInput", handle),
                ("hStdOutput", handle),
                ("hStdError", handle),
            ]

        class STARTUPINFOEXW(ctypes.Structure):
            _fields_ = [("StartupInfo", STARTUPINFOW), ("lpAttributeList", void_p)]

        class PROCESS_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("hProcess", handle),
                ("hThread", handle),
                ("dwProcessId", dword),
                ("dwThreadId", dword),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                (name, ctypes.c_ulonglong)
                for name in (
                    "ReadOperationCount",
                    "WriteOperationCount",
                    "OtherOperationCount",
                    "ReadTransferCount",
                    "WriteTransferCount",
                    "OtherTransferCount",
                )
            ]

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", dword),
                ("MinimumWorkingSetSize", size_t),
                ("MaximumWorkingSetSize", size_t),
                ("ActiveProcessLimit", dword),
                ("Affinity", size_t),
                ("PriorityClass", dword),
                ("SchedulingClass", dword),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", size_t),
                ("JobMemoryLimit", size_t),
                ("PeakProcessMemoryUsed", size_t),
                ("PeakJobMemoryUsed", size_t),
            ]

        class JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("TotalUserTime", ctypes.c_int64),
                ("TotalKernelTime", ctypes.c_int64),
                ("ThisPeriodTotalUserTime", ctypes.c_int64),
                ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                ("TotalPageFaultCount", dword),
                ("TotalProcesses", dword),
                ("ActiveProcesses", dword),
                ("TotalTerminatedProcesses", dword),
            ]

        class JOBOBJECT_BASIC_PROCESS_ID_LIST(ctypes.Structure):
            _fields_ = [
                ("NumberOfAssignedProcesses", dword),
                ("NumberOfProcessIdsInList", dword),
                ("ProcessIdList", size_t * 256),
            ]

        self.COORD = COORD
        self.STARTUPINFOEXW = STARTUPINFOEXW
        self.PROCESS_INFORMATION = PROCESS_INFORMATION
        self.JOB_LIMITS = JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        self.JOB_ACCOUNTING = JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
        self.JOB_PROCESS_IDS = JOBOBJECT_BASIC_PROCESS_ID_LIST

        def bind(name: str, restype: Any, *argtypes: Any) -> Any:
            function = getattr(kernel32, name)
            function.restype = restype
            function.argtypes = argtypes
            return function

        try:
            self.CreatePseudoConsole = bind(
                "CreatePseudoConsole",
                ctypes.c_long,
                COORD,
                handle,
                handle,
                dword,
                ctypes.POINTER(void_p),
            )
        except AttributeError as exc:
            raise ConPtyUnavailableError(
                "当前 Windows 版本不支持 ConPTY，Human Terminal 需要 Windows 10 1809 或更新版本"
            ) from exc
        self.ResizePseudoConsole = bind("ResizePseudoConsole", ctypes.c_long, void_p, COORD)
        self.ClosePseudoConsole = bind("ClosePseudoConsole", None, void_p)
        self.CreatePipe = bind(
            "CreatePipe", bool_, ctypes.POINTER(handle), ctypes.POINTER(handle), void_p, dword
        )
        self.InitializeProcThreadAttributeList = bind(
            "InitializeProcThreadAttributeList",
            bool_,
            void_p,
            dword,
            dword,
            ctypes.POINTER(size_t),
        )
        self.UpdateProcThreadAttribute = bind(
            "UpdateProcThreadAttribute",
            bool_,
            void_p,
            dword,
            size_t,
            void_p,
            size_t,
            void_p,
            void_p,
        )
        self.DeleteProcThreadAttributeList = bind("DeleteProcThreadAttributeList", None, void_p)
        self.CreateProcessW = bind(
            "CreateProcessW",
            bool_,
            wintypes.LPCWSTR,
            wintypes.LPWSTR,
            void_p,
            void_p,
            bool_,
            dword,
            void_p,
            wintypes.LPCWSTR,
            ctypes.POINTER(STARTUPINFOEXW),
            ctypes.POINTER(PROCESS_INFORMATION),
        )
        self.CreateJobObjectW = bind("CreateJobObjectW", handle, void_p, wintypes.LPCWSTR)
        self.SetInformationJobObject = bind(
            "SetInformationJobObject", bool_, handle, ctypes.c_int, void_p, dword
        )
        self.QueryInformationJobObject = bind(
            "QueryInformationJobObject",
            bool_,
            handle,
            ctypes.c_int,
            void_p,
            dword,
            ctypes.POINTER(dword),
        )
        self.AssignProcessToJobObject = bind("AssignProcessToJobObject", bool_, handle, handle)
        self.TerminateJobObject = bind("TerminateJobObject", bool_, handle, wintypes.UINT)
        self.TerminateProcess = bind("TerminateProcess", bool_, handle, wintypes.UINT)
        self.ResumeThread = bind("ResumeThread", dword, handle)
        self.WaitForSingleObject = bind("WaitForSingleObject", dword, handle, dword)
        self.ReadFile = bind(
            "ReadFile", bool_, handle, void_p, dword, ctypes.POINTER(dword), void_p
        )
        self.WriteFile = bind(
            "WriteFile", bool_, handle, void_p, dword, ctypes.POINTER(dword), void_p
        )
        self.CloseHandle = bind("CloseHandle", bool_, handle)

    @classmethod
    def load(cls) -> _Win32:
        if os.name != "nt":
            raise ConPtyUnavailableError("ConPTY 只在 Windows 上可用")
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def close(self, handle: Any) -> None:
        if handle:
            self.CloseHandle(handle)

    def pipe(self) -> tuple[Any, Any]:
        read = self.wintypes.HANDLE()
        write = self.wintypes.HANDLE()
        # 不可继承（lpPipeAttributes=NULL）：只有伪控制台持有对端，shell 拿不到原始管道
        if not self.CreatePipe(ctypes.byref(read), ctypes.byref(write), None, PIPE_BUFFER):
            raise ctypes.WinError(ctypes.get_last_error())
        return read, write


class ConPtyProcess:
    """一个挂在 ConPTY 上的 shell 进程（及其全部子孙进程）。

    只能经 `spawn()` 创建。读线程与退出看护线程在 spawn 时启动；`on_output` 在读线程里
    被调用（每次一块原始 UTF-8 字节），输出管道读到 EOF 后 `on_closed` 恰好调用一次。
    """

    def __init__(
        self,
        win: _Win32,
        on_output: Callable[[bytes], None],
        on_closed: Callable[[], None],
    ) -> None:
        self._win = win
        self._on_output = on_output
        self._on_closed = on_closed
        #: 保护 hpc / process / job 句柄的读写；Win32 调用都很短，可以在锁内完成
        self._lock = threading.Lock()
        #: 串行化输入写入，并保证释放后不会拿已关闭（可能被复用）的句柄写
        self._io_lock = threading.Lock()
        self._released = False
        self._eof = threading.Event()
        self._hpc: Any = None
        self._job: Any = None
        self._process: Any = None
        self._in_write: Any = None
        self._out_read: Any = None
        self._reader: threading.Thread | None = None
        self._watcher: threading.Thread | None = None
        self.pid = 0

    @classmethod
    def spawn(
        cls,
        argv: Sequence[str] | str,
        *,
        cwd: str,
        env: Mapping[str, str],
        cols: int,
        rows: int,
        on_output: Callable[[bytes], None],
        on_closed: Callable[[], None],
    ) -> ConPtyProcess:
        if not argv:
            raise ValueError("argv 不能为空")
        win = _Win32.load()
        self = cls(win, on_output, on_closed)
        in_read, in_write = win.pipe()
        try:
            out_read, out_write = win.pipe()
        except OSError:
            win.close(in_read)
            win.close(in_write)
            raise
        hpc = ctypes.c_void_p()
        result = win.CreatePseudoConsole(
            win.COORD(_clamp(cols, 20, 500), _clamp(rows, 5, 200)),
            in_read,
            out_write,
            0,
            ctypes.byref(hpc),
        )
        # 伪控制台已复制了它需要的两端；这里不关，输出管道永远等不到 EOF
        win.close(in_read)
        win.close(out_write)
        if result != 0:
            win.close(in_write)
            win.close(out_read)
            raise OSError(f"CreatePseudoConsole 失败（HRESULT 0x{result & 0xFFFFFFFF:08X}）")
        self._hpc = hpc
        self._in_write = in_write
        self._out_read = out_read

        try:
            self._create_process(argv, cwd, env)
        except BaseException:
            win.ClosePseudoConsole(hpc)
            self._hpc = None
            win.close(in_write)
            win.close(out_read)
            raise

        self._reader = threading.Thread(
            target=self._pump, name=f"flux-conpty-read-{self.pid}", daemon=True
        )
        self._watcher = threading.Thread(
            target=self._watch_exit, name=f"flux-conpty-exit-{self.pid}", daemon=True
        )
        self._reader.start()
        self._watcher.start()
        return self

    def _create_process(self, argv: Sequence[str] | str, cwd: str, env: Mapping[str, str]) -> None:
        win = self._win
        size = ctypes.c_size_t(0)
        # 第一次调用只为取所需缓冲大小，按约定返回失败 + ERROR_INSUFFICIENT_BUFFER
        win.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        if size.value == 0:
            raise ctypes.WinError(ctypes.get_last_error() or _ERROR_INSUFFICIENT_BUFFER)
        attributes = ctypes.create_string_buffer(size.value)
        if not win.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            # 注意：伪控制台属性的 lpValue 传的是 HPCON 本身，不是它的地址
            if not win.UpdateProcThreadAttribute(
                attributes,
                0,
                _PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE,
                self._hpc,
                ctypes.sizeof(ctypes.c_void_p),
                None,
                None,
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            startup = win.STARTUPINFOEXW()
            startup.StartupInfo.cb = ctypes.sizeof(win.STARTUPINFOEXW)
            # 显式声明「标准句柄为空」：Flux 自己的 stdio 是给桌面壳的管道，
            # 不这样做 shell 可能继承它们，输出就绕过伪控制台流失了
            startup.StartupInfo.dwFlags = _STARTF_USESTDHANDLES
            startup.lpAttributeList = ctypes.cast(attributes, ctypes.c_void_p)
            info = win.PROCESS_INFORMATION()
            # 配置值原样作为命令行（可含参数）；argv 列表按 Windows 引号规则拼接
            line = argv if isinstance(argv, str) else subprocess.list2cmdline(list(argv))
            command_line = ctypes.create_unicode_buffer(line)
            environment = _environment_block(env)
            flags = _EXTENDED_STARTUPINFO_PRESENT | _CREATE_UNICODE_ENVIRONMENT | _CREATE_SUSPENDED
            if not win.CreateProcessW(
                None,
                command_line,
                None,
                None,
                False,
                flags,
                ctypes.cast(environment, ctypes.c_void_p),
                cwd,
                ctypes.byref(startup),
                ctypes.byref(info),
            ):
                error = ctypes.get_last_error()
                raise OSError(
                    error,
                    f"无法启动终端 shell：{command_label(argv)}（{ctypes.FormatError(error)}）",
                )
        finally:
            win.DeleteProcThreadAttributeList(attributes)

        self._process = info.hProcess
        self.pid = int(info.dwProcessId)
        self._job = self._create_job(info.hProcess)
        win.ResumeThread(info.hThread)
        win.close(info.hThread)

    def _create_job(self, process: Any) -> Any:
        """建 Job 并收编 shell；失败则退回 taskkill /T 清理（不阻止终端可用）。"""
        win = self._win
        job = win.CreateJobObjectW(None, None)
        if not job:
            logger.warning("CreateJobObject 失败，Human Terminal 退回 taskkill 清理进程树")
            return None
        limits = win.JOB_LIMITS()
        limits.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        configured = win.SetInformationJobObject(
            job, _JOB_EXTENDED_LIMIT, ctypes.byref(limits), ctypes.sizeof(limits)
        )
        if not configured or not win.AssignProcessToJobObject(job, process):
            logger.warning(
                "Human Terminal 无法放入 Job（error=%s），退回 taskkill 清理进程树",
                ctypes.get_last_error(),
            )
            win.close(job)
            return None
        return job

    # --- 线程 ---

    def _pump(self) -> None:
        win = self._win
        buffer = ctypes.create_string_buffer(READ_CHUNK)
        read = win.wintypes.DWORD(0)
        try:
            while True:
                if not win.ReadFile(self._out_read, buffer, READ_CHUNK, ctypes.byref(read), None):
                    error = ctypes.get_last_error()
                    if error not in _EOF_ERRORS:
                        logger.warning("读取 ConPTY 输出失败 pid=%s error=%s", self.pid, error)
                    break
                if read.value:
                    try:
                        self._on_output(buffer.raw[: read.value])
                    except Exception:
                        logger.exception("ConPTY 输出回调失败 pid=%s", self.pid)
        finally:
            self._eof.set()
            try:
                self._on_closed()
            except Exception:
                logger.exception("ConPTY 关闭回调失败 pid=%s", self.pid)

    def _watch_exit(self) -> None:
        """shell 退出后伪控制台仍然活着，必须由我们关闭，读线程才会读到 EOF。"""
        timeout = int(EXIT_POLL_SECONDS * 1000)
        while True:
            with self._lock:
                process = self._process
                if self._released or process is None:
                    return
                exited = self._win.WaitForSingleObject(process, 0) == _WAIT_OBJECT_0
            if exited:
                self.close_console()
                return
            # 在锁外等：release() 需要拿锁；超时很短，release 最多等它一个周期
            self._win.WaitForSingleObject(process, timeout)

    # --- 操作 ---

    def write(self, data: bytes) -> None:
        """阻塞写入键盘输入；会话已结束时抛 OSError。"""
        win = self._win
        written = win.wintypes.DWORD(0)
        view = memoryview(data)
        with self._io_lock:
            # 释放后句柄值可能被系统复用，绝不能拿旧值写
            if self._in_write is None:
                raise OSError(_ERROR_INVALID_HANDLE, "终端会话已结束")
            while view:
                chunk = bytes(view[:READ_CHUNK])
                if not win.WriteFile(
                    self._in_write, chunk, len(chunk), ctypes.byref(written), None
                ):
                    raise ctypes.WinError(ctypes.get_last_error())
                if written.value <= 0:
                    raise OSError(_ERROR_BROKEN_PIPE, "终端输入写入没有进展")
                view = view[written.value :]

    def resize(self, cols: int, rows: int) -> None:
        with self._lock:
            if self._hpc is None:
                raise OSError(_ERROR_INVALID_HANDLE, "终端会话已结束")
            result = self._win.ResizePseudoConsole(
                self._hpc, self._win.COORD(_clamp(cols, 20, 500), _clamp(rows, 5, 200))
            )
        if result != 0:
            raise OSError(f"ResizePseudoConsole 失败（HRESULT 0x{result & 0xFFFFFFFF:08X}）")

    def is_running(self) -> bool:
        """shell 本身是否还在（只读判定）。"""
        with self._lock:
            if self._process is None:
                return False
            return self._win.WaitForSingleObject(self._process, 0) != _WAIT_OBJECT_0

    def tree_size(self) -> int:
        """Job 里仍存活的进程数；没有 Job 时只能按 shell 本身判定。"""
        with self._lock:
            job = self._job
            if job is None:
                process = self._process
                if process is None:
                    return 0
                return int(self._win.WaitForSingleObject(process, 0) != _WAIT_OBJECT_0)
            info = self._win.JOB_ACCOUNTING()
            if not self._win.QueryInformationJobObject(
                job, _JOB_BASIC_ACCOUNTING, ctypes.byref(info), ctypes.sizeof(info), None
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            return int(info.ActiveProcesses)

    def process_ids(self) -> list[int]:
        """Job 内当前进程的 pid 列表（诊断与测试用）。"""
        with self._lock:
            if self._job is None:
                return [self.pid] if self._process is not None else []
            listing = self._win.JOB_PROCESS_IDS()
            if not self._win.QueryInformationJobObject(
                self._job, _JOB_PROCESS_ID_LIST, ctypes.byref(listing), ctypes.sizeof(listing), None
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            count = min(int(listing.NumberOfProcessIdsInList), len(listing.ProcessIdList))
            return [int(listing.ProcessIdList[index]) for index in range(count)]

    def terminate_tree(self) -> None:
        """强制结束 shell 与它的全部子孙进程（幂等，可重复调用）。"""
        with self._lock:
            job = self._job
            process = self._process
            if job is not None:
                self._win.TerminateJobObject(job, 1)
                return
            if process is None:
                return
            self._win.TerminateProcess(process, 1)
        # 没有 Job 的退化路径：taskkill /T 带走子树（与 Agent Terminal 的清理口径一致）
        from flux.core.agent_runtime import platforms  # noqa: PLC0415

        platforms.kill_group(self.pid)

    def close_console(self) -> None:
        """关闭伪控制台（幂等）。可能阻塞到 conhost 退出，切勿在读线程里调用。"""
        with self._lock:
            hpc = self._hpc
            self._hpc = None
        if hpc is not None:
            # 控制台客户端会收到 CTRL_CLOSE_EVENT；读线程仍在抽空输出，关闭不会卡死
            self._win.ClosePseudoConsole(hpc)

    def wait_closed(self, timeout: float | None = None) -> bool:
        """等输出管道读到 EOF（伪控制台已经真正关闭）。"""
        return self._eof.wait(timeout)

    def release(self, timeout: float = 5.0) -> None:
        """会话结束：杀掉进程树、关闭伪控制台、回收线程与全部句柄（幂等，阻塞有上限）。"""
        with self._lock:
            if self._released:
                return
            self._released = True
        self.terminate_tree()
        # ClosePseudoConsole 理论上可能等 conhost 很久；放进独立线程，卡住也只漏一条守护线程
        closer = threading.Thread(target=self.close_console, name=f"flux-conpty-close-{self.pid}")
        closer.daemon = True
        closer.start()
        closer.join(timeout)
        if self._reader is not None:
            self._reader.join(timeout)
        if self._watcher is not None:
            self._watcher.join(EXIT_POLL_SECONDS * 4)
        with self._io_lock:
            in_write = self._in_write
            self._in_write = None
        self._win.close(in_write)
        if self._reader is not None and self._reader.is_alive():
            # 读线程还卡在 ReadFile 上：此时关输出句柄有被复用的风险，宁可泄漏这一个句柄
            logger.warning("ConPTY 读线程未在 %.1fs 内退出 pid=%s，保留其句柄", timeout, self.pid)
        else:
            self._win.close(self._out_read)
        self._out_read = None
        with self._lock:
            process, job = self._process, self._job
            self._process = None
            self._job = None
        self._win.close(process)
        # KILL_ON_JOB_CLOSE：关 Job 句柄本身就是最后一道全杀
        self._win.close(job)


def _clamp(value: int, low: int, high: int) -> int:
    with contextlib.suppress(TypeError, ValueError):
        return max(low, min(int(value), high))
    return low


__all__ = [
    "ConPtyProcess",
    "ConPtyUnavailableError",
    "command_label",
    "default_shell_argv",
    "shell_environment",
]

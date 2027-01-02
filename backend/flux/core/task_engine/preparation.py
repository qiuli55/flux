"""Bounded local reference index. No interpreter, shell, model, network or agent tools."""

import hashlib
import os
import re
import stat
import time
from contextlib import ExitStack
from pathlib import PurePosixPath

PATH = re.compile(r"(?<![\w./-])[\w-]+(?:/[\w-]+)*\.(?:py|kt|java|go|js|ts|tsx|rs|md|cpp|cs)\b")
SYMBOL = re.compile(
    r"^[ \t]*(?:async +)?(?:class|def|fun|function|interface|struct|fn) +(\w+)", re.M
)


def _windows_readonly(root, parts):
    """Validate the actual open file handle before reading any bytes (including junctions)."""
    import ctypes
    import msvcrt
    from ctypes import wintypes
    from pathlib import Path

    base = Path(root).resolve(strict=True)
    path = base.joinpath(*parts)
    for component in (path, *path.parents):
        if component == base:
            break
        if component.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError("reparse point")
    fd = os.open(path, os.O_RDONLY | os.O_BINARY)
    try:
        get_path = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
        get_path.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
        get_path.restype = wintypes.DWORD
        buf = ctypes.create_unicode_buffer(32768)
        size = get_path(msvcrt.get_osfhandle(fd), buf, len(buf), 0)
        if not 0 < size < len(buf):
            raise OSError("cannot validate handle")
        actual = buf.value.removeprefix("\\\\?\\")
        if os.path.normcase(actual) != os.path.normcase(str(path)):
            raise OSError("unexpected file target")
        return fd
    except BaseException:
        os.close(fd)
        raise


def inspect_file(root, name, prior):
    # Open each component relative to a pinned directory, never follow links.
    if not root or not PATH.fullmatch(name):
        return None
    parts = PurePosixPath(name).parts
    if len(parts) > 12:
        return None
    with ExitStack() as stack:
        if os.name == "nt":
            f = _windows_readonly(root, parts)
        else:
            directory = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            fd = os.open(root, directory)
            stack.callback(os.close, fd)
            for part in parts[:-1]:
                fd = os.open(part, directory, dir_fd=fd)
                stack.callback(os.close, fd)
            f = os.open(parts[-1], os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
        stack.callback(os.close, f)
        info = os.fstat(f)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 262144:
            return None
        raw = os.read(f, 262145)
        if len(raw) != info.st_size:
            return None
        digest = hashlib.sha256(raw).hexdigest()
        if prior.get("sha256") == digest:
            return prior
        return dict(
            sha256=digest,
            headings=re.findall(r"^#{1,4} ([^\n]{1,80})$", raw.decode(errors="replace"), re.M)[:6]
            if name.endswith(".md")
            else [],
            symbols=[m[:80] for m in SYMBOL.findall(raw.decode(errors="replace"))[:12]],
        )


def plan(root, content, old=None):
    files = {}
    deadline = time.monotonic() + 1
    references = list(dict.fromkeys(PATH.findall(content)))
    if not references:
        references = ["README.md", "docs/README.md"]
    for name in references[:8]:
        if time.monotonic() > deadline or len(name) > 240:
            break
        try:
            item = inspect_file(root, name, (old or {}).get("files", {}).get(name, {}))
        except OSError:
            continue
        if item:
            files[name] = item
    return {
        "files": files,
        "plan": "核对上一轮产物，检查引用文件中的接口与调用方，再按本轮要求执行并验证。",
    }

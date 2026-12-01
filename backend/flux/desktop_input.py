"""本机桌面输入注入（R8）：只使用标准库 + 平台原生 API，不引入原生依赖。

输入是一段 JSON（stdin），输出也是一段 JSON（stdout）：
    {"action": "click", "region": {...}, "x": 10, "y": 20}
成功回 {"ok": true, ...}，失败回 {"ok": false, "message": "中文原因"} 并以非零码退出。

Agent 的坐标一律是**相对分享范围**的；这里会再次夹紧，并按平台换算成绝对坐标。
没有显示服务器 / 平台 API 不可用时明确失败，绝不返回成功。

正式安装包由 PyInstaller 打出的 ``flux-backend --desktop-input`` 进入本模块；
开发机可直接运行 ``backend/desktop_entry.py --desktop-input``。Linux 定位窗口使用
X11 ctypes（XQueryTree / 窗口标题 / 几何），**不要求用户自行安装 xdotool**；
xdotool 只在整个 X11 路径都失败时作为最后备选。
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import shutil
import subprocess
import sys
from typing import Any


def _fail(message: str) -> None:
    print(json.dumps({"ok": False, "message": message}, ensure_ascii=False))
    raise SystemExit(1)


def _clamp(value: Any, low: int, high: int) -> int:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = low
    if not math.isfinite(number):
        number = low
    return min(max(low, int(round(number))), high)


def _region(payload: dict[str, Any]) -> dict[str, Any]:
    region = payload.get("region")
    if not isinstance(region, dict):
        _fail("没有可用的分享范围，桌面输入已拒绝。")
    width = int(region.get("width") or 0)
    height = int(region.get("height") or 0)
    if width <= 0 or height <= 0:
        _fail("分享范围尺寸无效，桌面输入已拒绝。")
    scale = float(region.get("scale_factor") or 1.0)
    if not math.isfinite(scale) or scale <= 0:
        scale = 1.0
    return {
        "x": int(region.get("x") or 0),
        "y": int(region.get("y") or 0),
        "width": width,
        "height": height,
        "scale": scale,
        "kind": str(region.get("kind") or "screen"),
        "label": str(region.get("label") or ""),
    }


def _local_point(payload: dict[str, Any], region: dict[str, Any]) -> tuple[int, int]:
    x = _clamp(payload.get("x"), 0, region["width"] - 1)
    y = _clamp(payload.get("y"), 0, region["height"] - 1)
    return x, y


# --------------------------------------------------------------------------- #
# Windows：SendInput
# --------------------------------------------------------------------------- #


def _windows_click(x: int, y: int, button: str) -> None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    with contextlib.suppress(Exception):
        user32.SetProcessDPIAware()
    user32.SetCursorPos(int(x), int(y))

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
        ]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("mi", MOUSEINPUT)]

    buttons = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
    down, up = buttons.get(button, buttons["left"])
    for flag in (down, up):
        event = INPUT(type=0, mi=MOUSEINPUT(0, 0, 0, flag, 0, None))
        user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT))


def _windows_scroll(delta_x: int, delta_y: int) -> None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
        ]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("mi", MOUSEINPUT)]

    if delta_y:
        amount = int(-delta_y) & 0xFFFFFFFF
        event = INPUT(type=0, mi=MOUSEINPUT(0, 0, amount, 0x0800, 0, None))
        user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT))
    if delta_x:
        amount = int(-delta_x) & 0xFFFFFFFF
        event = INPUT(type=0, mi=MOUSEINPUT(0, 0, amount, 0x01000, 0, None))
        user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT))


def _windows_type(text: str) -> None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
        ]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("ki", KEYBDINPUT)]

    for char in text:
        code = ord(char)
        for flag in (0x0004, 0x0004 | 0x0002):  # KEYDOWN / KEYUP | UNICODE
            event = INPUT(type=1, ki=KEYBDINPUT(0, code, flag, 0, None))
            user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT))


def _windows_key(key: str) -> None:
    import ctypes

    user32 = ctypes.windll.user32
    codes = {
        "enter": 0x0D,
        "tab": 0x09,
        "escape": 0x1B,
        "esc": 0x1B,
        "space": 0x20,
        "backspace": 0x08,
        "delete": 0x2E,
        "up": 0x26,
        "down": 0x28,
        "left": 0x25,
        "right": 0x27,
        "home": 0x24,
        "end": 0x23,
        "pageup": 0x21,
        "pagedown": 0x22,
    }
    vk = codes.get(key.lower())
    if vk is None:
        _fail(f"Windows 暂不支持这个按键：{key}")
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)


def _windows_window_rect(label: str) -> tuple[int, int] | None:
    if not label:
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found: list[tuple[int, int]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_proc(hwnd: int, _lparam: int) -> bool:  # noqa: ANN001
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if label.lower() in buffer.value.lower() and user32.IsWindowVisible(hwnd):
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            found.append((rect.left, rect.top))
            return False
        return True

    user32.EnumWindows(enum_proc, 0)
    return found[0] if found else None


# --------------------------------------------------------------------------- #
# Linux：X11 / XTest
# --------------------------------------------------------------------------- #


def _linux_display() -> str:
    display = os.environ.get("DISPLAY")
    if not display:
        _fail("当前会话找不到显示服务器（DISPLAY 未设置），无法执行桌面输入。")
    return display


def _x11():
    import ctypes

    _linux_display()
    try:
        xlib = ctypes.cdll.LoadLibrary("libX11.so.6")
        xtst = ctypes.cdll.LoadLibrary("libXtst.so.6")
    except OSError:
        _fail("当前系统缺少 X11 / XTest 库，无法执行桌面输入。")
    xlib.XOpenDisplay.restype = ctypes.c_void_p
    display = xlib.XOpenDisplay(None)
    if not display:
        _fail("无法连接 X11 显示服务器，桌面输入未执行。")
    return ctypes, xlib, xtst, display


def _linux_click(x: int, y: int, button: str) -> None:
    ctypes, xlib, xtst, display = _x11()
    xtst.XTestFakeMotionEvent(display, -1, int(x), int(y), 0)
    number = {"left": 1, "middle": 2, "right": 3}.get(button, 1)
    xtst.XTestFakeButtonEvent(display, number, 1, 0)
    xtst.XTestFakeButtonEvent(display, number, 0, 0)
    xlib.XFlush(display)


def _linux_scroll(delta_x: int, delta_y: int) -> None:
    ctypes, xlib, xtst, display = _x11()
    button = 4 if delta_y < 0 else 5
    for _ in range(min(20, max(1, abs(int(delta_y)) // 100))):
        xtst.XTestFakeButtonEvent(display, button, 1, 0)
        xtst.XTestFakeButtonEvent(display, button, 0, 0)
    if delta_x:
        button = 6 if delta_x < 0 else 7
        xtst.XTestFakeButtonEvent(display, button, 1, 0)
        xtst.XTestFakeButtonEvent(display, button, 0, 0)
    xlib.XFlush(display)


def _linux_type(text: str) -> None:
    ctypes, xlib, xtst, display = _x11()
    xlib.XStringToKeysym.restype = ctypes.c_ulong
    xlib.XKeysymToKeycode.restype = ctypes.c_ubyte
    for char in text:
        if ord(char) > 127:
            _fail("Linux 当前会话无法输入非 ASCII 文本，桌面输入未完整执行。")
        keysym = xlib.XStringToKeysym(char.encode("utf-8"))
        if not keysym:
            _fail(f"Linux 无法映射字符：{char}")
        keycode = xlib.XKeysymToKeycode(display, keysym)
        xtst.XTestFakeKeyEvent(display, keycode, 1, 0)
        xtst.XTestFakeKeyEvent(display, keycode, 0, 0)
    xlib.XFlush(display)


def _linux_key(key: str) -> None:
    ctypes, xlib, xtst, display = _x11()
    names = {
        "enter": "Return",
        "return": "Return",
        "tab": "Tab",
        "escape": "Escape",
        "esc": "Escape",
        "space": "space",
        "backspace": "BackSpace",
        "delete": "Delete",
        "up": "Up",
        "down": "Down",
        "left": "Left",
        "right": "Right",
        "home": "Home",
        "end": "End",
        "pageup": "Page_Up",
        "pagedown": "Page_Down",
    }
    name = names.get(key.lower())
    if name is None:
        _fail(f"Linux 暂不支持这个按键：{key}")
    xlib.XStringToKeysym.restype = ctypes.c_ulong
    xlib.XKeysymToKeycode.restype = ctypes.c_ubyte
    keysym = xlib.XStringToKeysym(name.encode("utf-8"))
    keycode = xlib.XKeysymToKeycode(display, keysym)
    xtst.XTestFakeKeyEvent(display, keycode, 1, 0)
    xtst.XTestFakeKeyEvent(display, keycode, 0, 0)
    xlib.XFlush(display)


# --- X11 窗口树定位（ctypes，不依赖 xdotool） --- #


def match_window_title(label: str, titles: list[str]) -> int | None:
    """在窗口标题里找出被分享的那一个；不确定时返回 ``None``。

    先做忽略大小写的精确匹配；没有精确匹配才退回子串匹配，且只有唯一命中才算数。
    多个候选时不猜（猜错会把点击落到别的窗口上）。
    """

    wanted = label.strip().lower()
    if not wanted:
        return None
    exact = [index for index, title in enumerate(titles) if title.strip().lower() == wanted]
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None
    partial = [index for index, title in enumerate(titles) if wanted in title.strip().lower()]
    return partial[0] if len(partial) == 1 else None


class _XWindowAttributes:
    """按 Xlib ``XWindowAttributes`` 的字段顺序声明，只读取 map_state。"""

    def __init__(self, ctypes: Any) -> None:
        self._ctype = type(
            "XWindowAttributes",
            (ctypes.Structure,),
            {
                "_fields_": [
                    ("x", ctypes.c_int),
                    ("y", ctypes.c_int),
                    ("width", ctypes.c_int),
                    ("height", ctypes.c_int),
                    ("border_width", ctypes.c_int),
                    ("depth", ctypes.c_int),
                    ("visual", ctypes.c_void_p),
                    ("root", ctypes.c_ulong),
                    ("class", ctypes.c_int),
                    ("bit_gravity", ctypes.c_int),
                    ("win_gravity", ctypes.c_int),
                    ("backing_store", ctypes.c_int),
                    ("backing_planes", ctypes.c_ulong),
                    ("backing_pixel", ctypes.c_ulong),
                    ("save_under", ctypes.c_int),
                    ("colormap", ctypes.c_ulong),
                    ("map_installed", ctypes.c_int),
                    ("map_state", ctypes.c_int),
                    ("all_event_masks", ctypes.c_long),
                    ("your_event_mask", ctypes.c_long),
                    ("do_not_propagate_mask", ctypes.c_long),
                    ("override_redirect", ctypes.c_int),
                    ("screen", ctypes.c_void_p),
                ],
            },
        )


def _configure_x11(ctypes: Any, xlib: Any) -> None:
    """声明用到函数的参数 / 返回类型，避免默认 c_int 截断 64 位句柄。"""

    c_void_p = ctypes.c_void_p
    c_ulong = ctypes.c_ulong
    c_int = ctypes.c_int
    c_uint = ctypes.c_uint
    xlib.XOpenDisplay.restype = c_void_p
    xlib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    xlib.XCloseDisplay.argtypes = [c_void_p]
    xlib.XDefaultRootWindow.restype = c_ulong
    xlib.XDefaultRootWindow.argtypes = [c_void_p]
    xlib.XInternAtom.restype = c_ulong
    xlib.XInternAtom.argtypes = [c_void_p, ctypes.c_char_p, c_int]
    xlib.XQueryTree.restype = c_int
    xlib.XQueryTree.argtypes = [
        c_void_p,
        c_ulong,
        ctypes.POINTER(c_ulong),
        ctypes.POINTER(c_ulong),
        ctypes.POINTER(ctypes.POINTER(c_ulong)),
        ctypes.POINTER(c_uint),
    ]
    xlib.XGetWindowAttributes.restype = c_int
    xlib.XGetWindowAttributes.argtypes = [c_void_p, c_ulong, c_void_p]
    xlib.XTranslateCoordinates.restype = c_int
    xlib.XTranslateCoordinates.argtypes = [
        c_void_p,
        c_ulong,
        c_ulong,
        c_int,
        c_int,
        ctypes.POINTER(c_int),
        ctypes.POINTER(c_int),
        ctypes.POINTER(c_ulong),
    ]
    xlib.XGetWindowProperty.restype = c_int
    xlib.XGetWindowProperty.argtypes = [
        c_void_p,
        c_ulong,
        c_ulong,
        ctypes.c_long,
        ctypes.c_long,
        c_int,
        c_ulong,
        ctypes.POINTER(c_ulong),
        ctypes.POINTER(c_int),
        ctypes.POINTER(c_ulong),
        ctypes.POINTER(c_ulong),
        ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)),
    ]
    xlib.XFetchName.restype = c_int
    xlib.XFetchName.argtypes = [c_void_p, c_ulong, ctypes.POINTER(ctypes.c_char_p)]
    xlib.XFree.argtypes = [c_void_p]


def _x11_query_display() -> tuple[Any, Any, Any] | None:
    """打开一个只用于查询窗口几何的 X11 连接；失败返回 ``None``（不直接退出）。"""

    import ctypes

    if not os.environ.get("DISPLAY"):
        return None
    try:
        xlib = ctypes.cdll.LoadLibrary("libX11.so.6")
    except OSError:
        return None
    _configure_x11(ctypes, xlib)
    display = xlib.XOpenDisplay(None)
    if not display:
        return None
    return ctypes, xlib, display


def _x11_window_title(ctypes: Any, xlib: Any, display: Any, window: int) -> str:
    utf8 = xlib.XInternAtom(display, b"UTF8_STRING", False)
    net_wm_name = xlib.XInternAtom(display, b"_NET_WM_NAME", False)
    actual_type = ctypes.c_ulong()
    actual_format = ctypes.c_int()
    nitems = ctypes.c_ulong()
    bytes_after = ctypes.c_ulong()
    prop = ctypes.POINTER(ctypes.c_ubyte)()
    status = xlib.XGetWindowProperty(
        display,
        window,
        net_wm_name,
        0,
        1024,
        False,
        utf8,
        ctypes.byref(actual_type),
        ctypes.byref(actual_format),
        ctypes.byref(nitems),
        ctypes.byref(bytes_after),
        ctypes.byref(prop),
    )
    if status == 0 and prop:
        try:
            raw = ctypes.string_at(prop, nitems.value)
            return raw.decode("utf-8", "replace")
        finally:
            xlib.XFree(prop)
    name = ctypes.c_char_p()
    if xlib.XFetchName(display, window, ctypes.byref(name)) and name.value:
        try:
            return name.value.decode("utf-8", "replace")
        finally:
            xlib.XFree(ctypes.cast(name, ctypes.c_void_p))
    return ""


def _x11_windows(ctypes: Any, xlib: Any, display: Any) -> list[tuple[str, int, int]]:
    """遍历窗口树，返回 ``(标题, 绝对 x, 绝对 y)``（只含可显示的窗口）。"""

    root = xlib.XDefaultRootWindow(display)
    attributes_type = _XWindowAttributes(ctypes)
    windows: list[tuple[str, int, int]] = []
    seen: set[int] = set()
    stack = [int(root)]
    while stack:
        parent = stack.pop()
        root_return = ctypes.c_ulong()
        parent_return = ctypes.c_ulong()
        children = ctypes.POINTER(ctypes.c_ulong)()
        count = ctypes.c_uint(0)
        status = xlib.XQueryTree(
            display,
            parent,
            ctypes.byref(root_return),
            ctypes.byref(parent_return),
            ctypes.byref(children),
            ctypes.byref(count),
        )
        if not status:
            continue
        try:
            for index in range(count.value):
                window = int(children[index])
                if window in seen:
                    continue
                seen.add(window)
                stack.append(window)
                attributes = attributes_type._ctype()
                if not xlib.XGetWindowAttributes(display, window, ctypes.byref(attributes)):
                    continue
                # IsViewable = 2：只认真正显示在屏幕上的窗口。
                if attributes.map_state != 2 or attributes.override_redirect:
                    continue
                title = _x11_window_title(ctypes, xlib, display, window)
                if not title.strip():
                    continue
                dest_x = ctypes.c_int(0)
                dest_y = ctypes.c_int(0)
                child = ctypes.c_ulong(0)
                if not xlib.XTranslateCoordinates(
                    display,
                    window,
                    root,
                    0,
                    0,
                    ctypes.byref(dest_x),
                    ctypes.byref(dest_y),
                    ctypes.byref(child),
                ):
                    continue
                windows.append((title, int(dest_x.value), int(dest_y.value)))
        finally:
            if children:
                xlib.XFree(children)
    return windows


def _linux_window_origin(label: str) -> tuple[int, int] | None:
    """按窗口标题找到窗口左上角的绝对坐标；找不到就返回 ``None``。

    主路径是打包进本模块的 X11 ctypes（窗口树 + `_NET_WM_NAME` + 坐标换算）；
    xdotool 只在 X11 路径不可用 / 无匹配时作为最后备选，绝不是前提。
    """

    if not label:
        return None
    queried = _x11_query_display()
    if queried is not None:
        ctypes, xlib, display = queried
        try:
            windows = _x11_windows(ctypes, xlib, display)
            index = match_window_title(label, [title for title, _, _ in windows])
            if index is not None:
                _, x, y = windows[index]
                return x, y
        except Exception:  # noqa: BLE001 - X11 查询失败时还有最后备选
            pass
        finally:
            xlib.XCloseDisplay(display)
    return _xdotool_window_origin(label)


def _xdotool_window_origin(label: str) -> tuple[int, int] | None:
    """最后备选：用户恰好装了 xdotool 时用它兜底；没装就直接返回 ``None``。"""

    if not label or not shutil.which("xdotool"):
        return None
    try:
        found = subprocess.run(
            ["xdotool", "search", "--name", label], capture_output=True, text=True, timeout=2
        )
        window = next((line for line in found.stdout.splitlines() if line.strip()), "")
        if not window:
            return None
        geo = subprocess.run(
            ["xdotool", "getwindowgeometry", "--shell", window],
            capture_output=True,
            text=True,
            timeout=2,
        )
        values = dict(line.split("=", 1) for line in geo.stdout.splitlines() if "=" in line)
        return int(values["X"]), int(values["Y"])
    except Exception:  # noqa: BLE001 - 备选路径失败按找不到处理
        return None


# --------------------------------------------------------------------------- #
# macOS：Quartz
# --------------------------------------------------------------------------- #


def _mac_quartz():
    import ctypes
    import ctypes.util

    path = ctypes.util.find_library("ApplicationServices") or ctypes.util.find_library(
        "CoreGraphics"
    )
    if not path:
        _fail("当前 macOS 找不到 CoreGraphics，无法执行桌面输入。")
    return ctypes, ctypes.cdll.LoadLibrary(path)


def _mac_click(x: int, y: int, button: str) -> None:
    ctypes, quartz = _mac_quartz()
    point = ctypes.c_void_p * 2
    location = point(ctypes.c_void_p(int(x)), ctypes.c_void_p(int(y)))
    down = 1 if button == "left" else 3 if button == "right" else 2
    up = 2 if button == "left" else 4 if button == "right" else 3
    for event_type in (down, up):
        event = quartz.CGEventCreateMouseEvent(None, event_type, location, 0)
        quartz.CGEventPost(0, event)
        quartz.CFRelease(event)


def _mac_type(text: str) -> None:
    ctypes, quartz = _mac_quartz()
    for char in text:
        event = quartz.CGEventCreateKeyboardEvent(None, 0, True)
        buffer = ctypes.create_string_buffer(char.encode("utf-16-le"))
        quartz.CGEventKeyboardSetUnicodeString(event, len(char), buffer)
        quartz.CGEventPost(0, event)
        quartz.CFRelease(event)
        event = quartz.CGEventCreateKeyboardEvent(None, 0, False)
        quartz.CGEventKeyboardSetUnicodeString(event, len(char), buffer)
        quartz.CGEventPost(0, event)
        quartz.CFRelease(event)


def _mac_scroll(delta_x: int, delta_y: int) -> None:
    ctypes, quartz = _mac_quartz()
    event = quartz.CGEventCreateScrollWheelEvent(None, 0, 2, int(delta_y), int(delta_x))
    quartz.CGEventPost(0, event)
    quartz.CFRelease(event)


def _mac_key(_key: str) -> None:
    _fail("macOS 当前版本尚未映射该按键；文本输入请改用 type 动作。")


# --------------------------------------------------------------------------- #


def main() -> None:
    """从 stdin 读一条 JSON 动作，执行后向 stdout 写结果（``--desktop-input`` 入口）。"""

    raw = sys.stdin.read()
    try:
        payload = json.loads(raw or "{}")
    except json.JSONDecodeError:
        _fail("桌面输入参数不是合法 JSON。")
    if not isinstance(payload, dict):
        _fail("桌面输入参数格式不正确。")
    action = str(payload.get("action") or "")
    region = _region(payload)
    platform = sys.platform

    if action == "click":
        x, y = _local_point(payload, region)
        if region["kind"] == "window":
            if platform == "linux":
                origin = _linux_window_origin(region["label"])
            elif platform == "win32":
                origin = _windows_window_rect(region["label"])
            else:
                origin = None
            if origin is None:
                who = "Linux" if platform == "linux" else "当前系统"
                _fail(f"找不到被分享窗口的位置，无法在{who}上执行点击。")
            ax = origin[0] + int(x * region["scale"])
            ay = origin[1] + int(y * region["scale"])
        elif platform in {"win32", "linux"}:
            # Windows SendInput / X11 用物理像素；Electron 的分享范围是 DIP。
            ax = int((region["x"] + x) * region["scale"])
            ay = int((region["y"] + y) * region["scale"])
        else:
            # macOS Quartz 用点（DIP）。
            ax, ay = region["x"] + x, region["y"] + y
        button = str(payload.get("button") or "left")
        if platform == "win32":
            _windows_click(ax, ay, button)
        elif platform == "darwin":
            _mac_click(ax, ay, button)
        else:
            _linux_click(ax, ay, button)
        print(json.dumps({"ok": True, "action": "click", "x": x, "y": y}, ensure_ascii=False))
        return

    if action == "type":
        text = str(payload.get("text") or "")
        if not text:
            _fail("要输入的文本不能为空。")
        if platform == "win32":
            _windows_type(text)
        elif platform == "darwin":
            _mac_type(text)
        else:
            _linux_type(text)
        print(json.dumps({"ok": True, "action": "type", "length": len(text)}, ensure_ascii=False))
        return

    if action == "key":
        key = str(payload.get("key") or "")
        if not key:
            _fail("按键不能为空。")
        if platform == "win32":
            _windows_key(key)
        elif platform == "darwin":
            _mac_key(key)
        else:
            _linux_key(key)
        print(json.dumps({"ok": True, "action": "key", "key": key}, ensure_ascii=False))
        return

    if action == "scroll":
        dx = int(payload.get("delta_x") or 0)
        dy = int(payload.get("delta_y") or 0)
        if platform == "win32":
            _windows_scroll(dx, dy)
        elif platform == "darwin":
            _mac_scroll(dx, dy)
        else:
            _linux_scroll(dx, dy)
        print(json.dumps({"ok": True, "action": "scroll"}, ensure_ascii=False))
        return

    _fail(f"未知的桌面输入动作：{action or '（空）'}")


if __name__ == "__main__":
    main()

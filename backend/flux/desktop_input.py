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
    kind = str(region.get("kind") or "screen")
    if kind not in {"window", "screen", "region"}:
        _fail("分享类型无效：只支持窗口 / 屏幕 / 区域，桌面输入已拒绝。")
    scale = float(region.get("scale_factor") or 1.0)
    if not math.isfinite(scale) or scale <= 0:
        scale = 1.0
    return {
        "x": int(region.get("x") or 0),
        "y": int(region.get("y") or 0),
        "width": width,
        "height": height,
        "scale": scale,
        "kind": kind,
        "label": str(region.get("label") or ""),
    }


def _local_point(payload: dict[str, Any], region: dict[str, Any]) -> tuple[int, int]:
    x = _clamp(payload.get("x"), 0, region["width"] - 1)
    y = _clamp(payload.get("y"), 0, region["height"] - 1)
    return x, y


def _region_point(payload: dict[str, Any], region: dict[str, Any]) -> tuple[int, int]:
    """键盘 / 滚轮的锚点：有 x/y 就夹紧，缺哪个就用该轴的中心。"""
    center_x = region["width"] // 2
    center_y = region["height"] // 2
    raw_x = payload.get("x")
    raw_y = payload.get("y")
    x = center_x if raw_x is None else _clamp(raw_x, 0, region["width"] - 1)
    y = center_y if raw_y is None else _clamp(raw_y, 0, region["height"] - 1)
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


def _windows_find_window(label: str) -> int | None:
    """按标题找第一个可见窗口的 HWND；找不到返回 ``None``。"""

    if not label:
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_proc(hwnd: int, _lparam: int) -> bool:  # noqa: ANN001
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if label.lower() in buffer.value.lower() and user32.IsWindowVisible(hwnd):
            found.append(int(hwnd))
            return False
        return True

    user32.EnumWindows(enum_proc, 0)
    return int(found[0]) if found else None


def _windows_window_rect(label: str) -> tuple[int, int] | None:
    hwnd = _windows_find_window(label)
    if hwnd is None:
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top


def _windows_activate_window(label: str) -> bool:
    """把被分享的窗口激活到前台；无法确认激活时返回 ``False``。"""

    hwnd = _windows_find_window(label)
    if hwnd is None:
        return False
    import ctypes

    user32 = ctypes.windll.user32
    with contextlib.suppress(Exception):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    with contextlib.suppress(Exception):
        user32.BringWindowToTop(hwnd)
    with contextlib.suppress(Exception):
        return bool(user32.SetForegroundWindow(hwnd))
    return False


def _windows_move_pointer(x: int, y: int) -> bool:
    import ctypes

    try:
        return bool(ctypes.windll.user32.SetCursorPos(int(x), int(y)))
    except Exception:  # noqa: BLE001 - 移动失败按未完成处理
        return False


def _windows_foreground_rect() -> tuple[int, int, int, int] | None:
    """当前前台窗口的屏幕矩形 ``(left, top, right, bottom)``（物理像素）。"""

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def _windows_focus_at_point(x: int, y: int) -> bool:
    """把指针移到目标点，并激活该点所在的窗口。"""

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    if not _windows_move_pointer(x, y):
        return False
    hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not hwnd:
        return False
    with contextlib.suppress(Exception):
        user32.SetForegroundWindow(hwnd)
    return True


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
    xlib.XRaiseWindow.restype = c_int
    xlib.XRaiseWindow.argtypes = [c_void_p, c_ulong]
    xlib.XSetInputFocus.restype = c_int
    xlib.XSetInputFocus.argtypes = [c_void_p, c_ulong, c_int, c_ulong]
    xlib.XGetInputFocus.restype = c_int
    xlib.XGetInputFocus.argtypes = [
        c_void_p,
        ctypes.POINTER(c_ulong),
        ctypes.POINTER(c_int),
    ]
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


def _x11_windows(ctypes: Any, xlib: Any, display: Any) -> list[tuple[str, int, int, int, int, int]]:
    """遍历窗口树，返回 ``(标题, 窗口 id, 绝对 x, 绝对 y, 宽, 高)``（只含可显示窗口）。"""

    root = xlib.XDefaultRootWindow(display)
    attributes_type = _XWindowAttributes(ctypes)
    windows: list[tuple[str, int, int, int, int, int]] = []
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
                windows.append(
                    (
                        title,
                        window,
                        int(dest_x.value),
                        int(dest_y.value),
                        int(attributes.width),
                        int(attributes.height),
                    )
                )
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
            index = match_window_title(label, [title for title, *_ in windows])
            if index is not None:
                _, _, x, y, _, _ = windows[index]
                return x, y
        except Exception:  # noqa: BLE001 - X11 查询失败时还有最后备选
            pass
        finally:
            xlib.XCloseDisplay(display)
    return _xdotool_window_origin(label)


def _linux_activate_window(label: str) -> bool:
    """激活被分享的 X11 窗口；定位或激活失败返回 ``False``。"""

    if not label:
        return False
    queried = _x11_query_display()
    if queried is not None:
        ctypes, xlib, display = queried
        try:
            windows = _x11_windows(ctypes, xlib, display)
            index = match_window_title(label, [title for title, *_ in windows])
            if index is not None:
                window = windows[index][1]
                xlib.XRaiseWindow(display, window)
                xlib.XSetInputFocus(display, window, 1, 0)  # RevertToPointerRoot / CurrentTime
                xlib.XFlush(display)
                return True
        except Exception:  # noqa: BLE001 - X11 激活失败时还有 xdotool 备选
            pass
        finally:
            xlib.XCloseDisplay(display)
    if not shutil.which("xdotool"):
        return False
    try:
        result = subprocess.run(
            ["xdotool", "search", "--name", label, "windowactivate"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        return result.returncode == 0
    except Exception:  # noqa: BLE001 - 备选路径失败按未激活处理
        return False


def _linux_move_pointer(x: int, y: int) -> bool:
    """把指针移到绝对坐标；没有 X11 / XTest 时返回 ``False``。"""

    queried = _x11_query_display()
    if queried is None:
        return False
    ctypes, xlib, display = queried
    try:
        xtst = ctypes.cdll.LoadLibrary("libXtst.so.6")
        xtst.XTestFakeMotionEvent.restype = ctypes.c_int
        xtst.XTestFakeMotionEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_ulong,
        ]
        xtst.XTestFakeMotionEvent(display, -1, int(x), int(y), 0)
        xlib.XFlush(display)
        return True
    except Exception:  # noqa: BLE001 - 移动失败按未完成处理
        return False
    finally:
        xlib.XCloseDisplay(display)


def _x11_window_at_point(ctypes: Any, xlib: Any, display: Any, x: int, y: int) -> int | None:
    root = xlib.XDefaultRootWindow(display)
    dest_x = ctypes.c_int(0)
    dest_y = ctypes.c_int(0)
    child = ctypes.c_ulong(0)
    status = xlib.XTranslateCoordinates(
        display,
        root,
        root,
        int(x),
        int(y),
        ctypes.byref(dest_x),
        ctypes.byref(dest_y),
        ctypes.byref(child),
    )
    if not status or not child.value:
        return None
    return int(child.value)


def _linux_focus_at_point(x: int, y: int) -> bool:
    """把指针移到目标点，并激活该点所在的 X11 窗口。"""

    if not _linux_move_pointer(x, y):
        return False
    queried = _x11_query_display()
    if queried is None:
        return False
    ctypes, xlib, display = queried
    try:
        window = _x11_window_at_point(ctypes, xlib, display, x, y)
        if window is None:
            return False
        xlib.XRaiseWindow(display, window)
        xlib.XSetInputFocus(display, window, 1, 0)
        xlib.XFlush(display)
        return True
    except Exception:  # noqa: BLE001 - 聚焦失败按未完成处理
        return False
    finally:
        xlib.XCloseDisplay(display)


def _linux_focused_rect() -> tuple[int, int, int, int] | None:
    """当前 X11 焦点窗口的屏幕矩形 ``(left, top, right, bottom)``（物理像素）。"""

    queried = _x11_query_display()
    if queried is None:
        return None
    ctypes, xlib, display = queried
    try:
        focus = ctypes.c_ulong(0)
        revert = ctypes.c_int(0)
        xlib.XGetInputFocus(display, ctypes.byref(focus), ctypes.byref(revert))
        # PointerRoot = 1 / None = 0：没有可确认的焦点窗口。
        if focus.value in (0, 1):
            return None
        attributes = _XWindowAttributes(ctypes)._ctype()
        if not xlib.XGetWindowAttributes(display, focus.value, ctypes.byref(attributes)):
            return None
        root = xlib.XDefaultRootWindow(display)
        dest_x = ctypes.c_int(0)
        dest_y = ctypes.c_int(0)
        child = ctypes.c_ulong(0)
        if not xlib.XTranslateCoordinates(
            display,
            focus.value,
            root,
            0,
            0,
            ctypes.byref(dest_x),
            ctypes.byref(dest_y),
            ctypes.byref(child),
        ):
            return None
        left, top = int(dest_x.value), int(dest_y.value)
        return left, top, left + int(attributes.width), top + int(attributes.height)
    except Exception:  # noqa: BLE001 - 查询失败按无法确认处理
        return None
    finally:
        xlib.XCloseDisplay(display)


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


def _mac_move_pointer(x: int, y: int) -> bool:
    """把指针移到绝对点（Quartz 坐标，DIP）。"""

    try:
        ctypes, quartz = _mac_quartz()
    except SystemExit:
        return False

    class CGPoint(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

    try:
        quartz.CGWarpMouseCursorPosition.restype = ctypes.c_int
        quartz.CGWarpMouseCursorPosition.argtypes = [CGPoint]
        return quartz.CGWarpMouseCursorPosition(CGPoint(float(x), float(y))) == 0
    except Exception:  # noqa: BLE001 - 移动失败按未完成处理
        return False


def _mac_key(_key: str) -> None:
    _fail("macOS 当前版本尚未映射该按键；文本输入请改用 type 动作。")


# --------------------------------------------------------------------------- #
# 执行前准备：type / key / scroll 和 click 一样必须限制在分享范围内
# --------------------------------------------------------------------------- #

_ACTION_VERBS = {"click": "点击", "type": "键盘输入", "key": "按键", "scroll": "滚轮"}


def _platform_name(platform: str) -> str:
    return {"win32": "Windows", "darwin": "macOS", "linux": "Linux"}.get(platform, "当前系统")


def _window_origin_for(platform: str, label: str) -> tuple[int, int] | None:
    """按平台定位被分享的窗口；没有窗口定位实现的平台返回 ``None``。"""

    try:
        if platform == "linux":
            return _linux_window_origin(label)
        if platform == "win32":
            return _windows_window_rect(label)
    except Exception:  # noqa: BLE001 - 定位失败按找不到处理
        return None
    return None


def _activate_window(platform: str, label: str) -> bool:
    """按平台激活被分享的窗口；无法确认激活返回 ``False``。"""

    try:
        if platform == "linux":
            return _linux_activate_window(label)
        if platform == "win32":
            return _windows_activate_window(label)
    except Exception:  # noqa: BLE001 - 激活失败按未完成处理
        return False
    return False


def _move_pointer(platform: str, x: int, y: int) -> bool:
    try:
        if platform == "win32":
            return _windows_move_pointer(x, y)
        if platform == "darwin":
            return _mac_move_pointer(x, y)
        if platform == "linux":
            return _linux_move_pointer(x, y)
    except Exception:  # noqa: BLE001 - 移动失败按未完成处理
        return False
    return False


def _focus_at_point(platform: str, x: int, y: int) -> bool:
    """把指针移到目标点并激活该点所在窗口；无法确认返回 ``False``。"""

    try:
        if platform == "win32":
            return _windows_focus_at_point(x, y)
        if platform == "linux":
            return _linux_focus_at_point(x, y)
    except Exception:  # noqa: BLE001 - 激活失败按未完成处理
        return False
    return False


def _focused_window_rect(platform: str) -> tuple[int, int, int, int] | None:
    """当前前台 / 焦点窗口的矩形；没有可靠实现时返回 ``None``。"""

    try:
        if platform == "win32":
            return _windows_foreground_rect()
        if platform == "linux":
            return _linux_focused_rect()
    except Exception:  # noqa: BLE001 - 查询失败按无法确认处理
        return None
    return None


def _absolute_point(
    region: dict[str, Any],
    x: int,
    y: int,
    platform: str,
    origin: tuple[int, int] | None = None,
) -> tuple[int, int]:
    """把相对分享范围的坐标换算成平台注入用的绝对坐标。"""

    if origin is not None:
        return origin[0] + int(x * region["scale"]), origin[1] + int(y * region["scale"])
    if platform in {"win32", "linux"}:
        # Windows SendInput / X11 用物理像素；Electron 的分享范围是 DIP。
        return (
            int((region["x"] + x) * region["scale"]),
            int((region["y"] + y) * region["scale"]),
        )
    # macOS Quartz 用点（DIP）。
    return region["x"] + x, region["y"] + y


def _region_physical_bounds(region: dict[str, Any], platform: str) -> tuple[int, int, int, int]:
    """分享范围在注入坐标系里的绝对矩形 ``(left, top, right, bottom)``。"""

    if platform in {"win32", "linux"}:
        scale = region["scale"]
        left = int(region["x"] * scale)
        top = int(region["y"] * scale)
        right = int((region["x"] + region["width"]) * scale)
        bottom = int((region["y"] + region["height"]) * scale)
        return left, top, right, bottom
    return (
        region["x"],
        region["y"],
        region["x"] + region["width"],
        region["y"] + region["height"],
    )


def _rect_inside_bounds(
    rect: tuple[int, int, int, int],
    bounds: tuple[int, int, int, int],
    tolerance: int = 2,
) -> bool:
    left, top, right, bottom = rect
    if right <= left or bottom <= top:
        return False
    bound_left, bound_top, bound_right, bound_bottom = bounds
    return (
        left >= bound_left - tolerance
        and top >= bound_top - tolerance
        and right <= bound_right + tolerance
        and bottom <= bound_bottom + tolerance
    )


def _require_window_origin(region: dict[str, Any], platform: str, verb: str) -> tuple[int, int]:
    """为点击定位被分享的窗口；定位不到就中文失败，不注入。"""

    label = region["label"].strip()
    if not label:
        _fail(f"被分享的窗口没有可用标题，无法把{verb}限制在分享范围内，操作未执行。")
    if platform not in {"linux", "win32"}:
        _fail(
            f"{_platform_name(platform)} 暂不支持定位被分享的窗口，"
            f"无法把{verb}限制在分享范围内，操作未执行。"
        )
    origin = _window_origin_for(platform, label)
    if origin is None:
        _fail(f"找不到被分享的窗口，无法把{verb}限制在分享范围内，操作未执行。")
    return origin


def _require_window_target(region: dict[str, Any], platform: str, verb: str) -> tuple[int, int]:
    """激活并再次确认被分享的窗口仍在；确认失败就中文失败，不注入。"""

    _require_window_origin(region, platform, verb)
    label = region["label"].strip()
    if not _activate_window(platform, label):
        _fail(f"无法激活被分享的窗口，无法确认{verb}落在分享范围内，操作未执行。")
    confirmed = _window_origin_for(platform, label)
    if confirmed is None:
        _fail(f"激活后找不到被分享的窗口，无法确认{verb}落在分享范围内，操作未执行。")
    return confirmed


def _require_keyboard_target(
    region: dict[str, Any],
    platform: str,
    x: int,
    y: int,
    verb: str,
) -> None:
    """键盘输入前确认当前目标窗口在分享范围内；无法确认就中文失败。"""

    if platform not in {"linux", "win32"}:
        _fail(f"{_platform_name(platform)} 暂不支持确认前台窗口是否在分享范围内，{verb}未执行。")
    if not _focus_at_point(platform, x, y):
        _fail(f"无法激活分享范围内的输入目标，无法把{verb}限制在分享范围内，操作未执行。")
    rect = _focused_window_rect(platform)
    if rect is None:
        _fail(f"无法确认当前输入目标是否在分享范围内，{verb}未执行。")
    if not _rect_inside_bounds(rect, _region_physical_bounds(region, platform)):
        _fail(f"当前输入目标不在你分享的范围内，无法把{verb}限制在分享范围内，操作未执行。")


def prepare_input(payload: dict[str, Any], platform: str | None = None) -> dict[str, Any]:
    """校验分享范围，并把 type / key / scroll 也收进分享范围。

    返回执行所需的动作、范围和绝对坐标；任何无法限制在范围内的情况都直接
    中文失败（``SystemExit``），调用方不会继续注入。
    """

    platform = platform or sys.platform
    action = str(payload.get("action") or "")
    verb = _ACTION_VERBS.get(action)
    if verb is None:
        _fail(f"未知的桌面输入动作：{action or '（空）'}")
    region = _region(payload)
    if action == "type" and not str(payload.get("text") or ""):
        _fail("要输入的文本不能为空。")
    if action == "key" and not str(payload.get("key") or ""):
        _fail("按键不能为空。")

    if action == "click":
        # 点击保持「坐标先夹紧再换算」，窗口 kind 只定位、不额外激活。
        x, y = _local_point(payload, region)
        origin = (
            _require_window_origin(region, platform, verb) if region["kind"] == "window" else None
        )
        return {
            "action": action,
            "region": region,
            "x": x,
            "y": y,
            "absolute": _absolute_point(region, x, y, platform, origin),
        }

    x, y = _region_point(payload, region)
    if region["kind"] == "window":
        # 窗口 kind：先定位并激活被分享窗口，再确认仍能定位到；键盘输入的目标就是它。
        origin = _require_window_target(region, platform, verb)
        absolute = _absolute_point(region, x, y, platform, origin)
        if action == "scroll" and not _move_pointer(platform, absolute[0], absolute[1]):
            _fail("无法把鼠标指针移进分享范围内，滚轮操作未执行。")
        return {
            "action": action,
            "region": region,
            "x": x,
            "y": y,
            "absolute": absolute,
        }

    absolute = _absolute_point(region, x, y, platform, None)
    if action == "scroll":
        # 滚轮：先把指针放进范围内，放不进去就不滚。
        if not _move_pointer(platform, absolute[0], absolute[1]):
            _fail("无法把鼠标指针移进分享范围内，滚轮操作未执行。")
    else:
        # 键盘：激活该点所在窗口，并确认前台窗口确实在分享范围内。
        _require_keyboard_target(region, platform, absolute[0], absolute[1], verb)
    return {
        "action": action,
        "region": region,
        "x": x,
        "y": y,
        "absolute": absolute,
    }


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
    platform = sys.platform
    # 所有动作都在这里统一校验分享范围，并把 keyboard / scroll 也限制在范围内；
    # 任何无法限制的情况都会在注入前中文失败。
    prepared = prepare_input(payload, platform)
    action = prepared["action"]
    ax, ay = prepared["absolute"]

    if action == "click":
        button = str(payload.get("button") or "left")
        if platform == "win32":
            _windows_click(ax, ay, button)
        elif platform == "darwin":
            _mac_click(ax, ay, button)
        else:
            _linux_click(ax, ay, button)
        print(
            json.dumps(
                {"ok": True, "action": "click", "x": prepared["x"], "y": prepared["y"]},
                ensure_ascii=False,
            )
        )
        return

    if action == "type":
        text = str(payload.get("text") or "")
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

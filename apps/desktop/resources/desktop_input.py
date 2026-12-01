#!/usr/bin/env python3
"""本机桌面输入注入（R8）：只使用标准库 + 平台原生 API，不引入原生 npm 依赖。

输入是一段 JSON（stdin），输出也是一段 JSON（stdout）：
    {"action": "click", "region": {...}, "x": 10, "y": 20}
成功回 {"ok": true, ...}，失败回 {"ok": false, "message": "中文原因"} 并以非零码退出。

Agent 的坐标一律是**相对分享范围**的；这里会再次夹紧，并按平台换算成绝对坐标。
没有显示服务器 / 平台 API 不可用时明确失败，绝不返回成功。
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
from typing import Any


def _fail(message: str) -> "None":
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
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass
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

    down, up = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}.get(
        button, (0x0002, 0x0004)
    )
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


def _linux_window_origin(label: str) -> tuple[int, int] | None:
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
        values = dict(
            line.split("=", 1) for line in geo.stdout.splitlines() if "=" in line
        )
        return int(values["X"]), int(values["Y"])
    except Exception:
        return None


# --------------------------------------------------------------------------- #
# macOS：Quartz
# --------------------------------------------------------------------------- #


def _mac_quartz():
    import ctypes
    import ctypes.util

    path = ctypes.util.find_library("ApplicationServices") or ctypes.util.find_library("CoreGraphics")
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
        if region["kind"] == "window" and platform == "linux":
            origin = _linux_window_origin(region["label"])
            if origin is None:
                _fail("找不到被分享窗口的位置，无法在 Linux 上执行点击。")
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

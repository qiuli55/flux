"""设计稿预览截图：单画板 HTML → headless Chromium → PNG。

浏览器是渲染权威基准（见 design_render），预览图不另写绘制逻辑：把单块画板渲染成
无演示页框的整页 HTML，再让本机 Chromium 按 1:1 像素截图。PNG 只落在本机缓存目录，
不进数据库；同设计稿同版本同画板同倍率复用上一次的结果。
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from flux.logging import get_logger

from .design_render import render_capture_html

logger = get_logger(__name__)

#: 默认 2 倍像素：手机上放大看细节够清楚，体积又不至于太大。
DEFAULT_SCALE = 2.0
MAX_SCALE = 3.0

#: 单次截图上限：正常 1–2 秒，留足冷启动余量。
_CAPTURE_TIMEOUT_SECONDS = 20.0

#: 缓存保留上限：7 天、最多 300 张，避免预览图无限堆积。
_CACHE_TTL_SECONDS = 7 * 24 * 3600
_CACHE_MAX_FILES = 300

#: 截图临时目录 / 半成品文件的清理阈值。远大于 20 秒截图超时，不会误删进行中的目录。
_STALE_WORK_SECONDS = 10 * 60

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

#: 等页面 load 事件的上限，与原 ``--virtual-time-budget=1500`` 等效。
_LOAD_EVENT_TIMEOUT_SECONDS = 1.5
#: 等 Chrome 写好 DevToolsActivePort 的上限（整体仍受 ``_CAPTURE_TIMEOUT_SECONDS`` 约束）。
_DEBUG_PORT_TIMEOUT_SECONDS = 8.0

_BIN_NAMES = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome")
_EXTRA_BIN_DIRS = (Path("/usr/local/bin"), Path("/usr/bin"), Path("/snap/bin"))

_ID_SAFE_RE = re.compile(r"[^a-zA-Z0-9_-]+")


class PreviewUnavailable(RuntimeError):
    """本机没有可用的 Chromium 或截图进程失败；路由层翻成 503。"""


class _BrowserStartupUnavailable(PreviewUnavailable):
    """Chromium failed before opening its DevTools endpoint."""


def find_chromium() -> str | None:
    """找可用的 Chromium：环境变量优先，其次 PATH，最后几个常见 bin 目录。"""
    override = os.environ.get("FLUX_CHROMIUM_BIN")
    if override:
        return override if Path(override).is_file() else None
    for name in _BIN_NAMES:
        found = shutil.which(name)
        if found:
            return found
    for directory in _EXTRA_BIN_DIRS:
        for name in _BIN_NAMES:
            candidate = directory / name
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return None


def default_cache_dir() -> Path:
    """缓存目录：snap 版 Chromium 只能读写自己的用户目录，root 的 ~/.cache 读不到。"""
    snap_common = Path.home() / "snap" / "chromium" / "common"
    base = snap_common if snap_common.is_dir() else Path(tempfile.gettempdir())
    return base / "flux-previews"


async def render_preview_png(
    design: dict[str, Any],
    *,
    screen: str | None = None,
    scale: float = DEFAULT_SCALE,
    refresh: bool = False,
    cache_dir: Path | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """渲染单块画板为 PNG，返回 (PNG 字节, 画板与截图元信息)。

    找不到画板抛 ValueError（调用方当参数错误处理）；截图不可用抛 PreviewUnavailable。
    """
    scale = max(1.0, min(float(scale), MAX_SCALE))
    built = render_capture_html(design, screen=screen)
    if built is None:
        raise ValueError("没有这块画板")
    markup, meta = built
    target_dir = cache_dir or default_cache_dir()
    png_path = _cache_path(target_dir, design, meta, scale, markup)
    if not refresh and png_path.is_file():
        return png_path.read_bytes(), {**meta, "scale": scale, "cached": True}

    executable = find_chromium()
    if executable is None:
        raise PreviewUnavailable("本机没有可用的 Chromium，无法生成预览图")
    png = await _capture(executable, target_dir, markup, meta, scale)
    png_path.parent.mkdir(parents=True, exist_ok=True)
    # 原子替换：并发请求同一画板时不会读到半张图；tmp 名唯一，避免互相踩踏。
    _atomic_write_bytes(png_path, png)
    _prune_cache(target_dir)
    return png, {**meta, "scale": scale, "cached": False}


async def capture_html_png(
    markup: str,
    *,
    width: int,
    height: int,
    scale: float = 1.0,
    cache_dir: Path | None = None,
    extra_args: tuple[str, ...] = (),
) -> bytes:
    """把任意 HTML 按指定视口截成 PNG。

    页面缩略图与设计稿预览共用同一套 Chromium 原语（``find_chromium`` /
    headless 截图 / ``PreviewUnavailable``），避免再养一套浏览器驱动。缓存键
    与落盘由调用方负责。
    """
    target_dir = cache_dir or default_cache_dir()
    executable = find_chromium()
    if executable is None:
        raise PreviewUnavailable("本机没有可用的 Chromium，无法生成预览图")
    meta = {"w": max(1, int(width)), "h": max(1, int(height))}
    return await _capture(
        executable,
        target_dir,
        markup,
        meta,
        max(1.0, float(scale)),
        extra_args=extra_args,
    )


def _cache_path(
    cache_dir: Path,
    design: dict[str, Any],
    meta: dict[str, Any],
    scale: float,
    markup: str,
) -> Path:
    design_id = _ID_SAFE_RE.sub("-", str(design.get("id") or "design")).strip("-") or "design"
    screen_id = _ID_SAFE_RE.sub("-", str(meta.get("id") or "0")).strip("-") or "0"
    version = design.get("version")
    # 始终混入渲染内容摘要：即使同版本号下仅替换了 image.src 或间距，也绝不会命中旧 PNG 缓存。
    digest = hashlib.sha1(markup.encode("utf-8")).hexdigest()[:10]
    version_tag = f"v{version}-{digest}" if version else f"h{digest}"
    scale_tag = f"{scale:g}".replace(".", "_")
    return cache_dir / f"{design_id}-{version_tag}-{screen_id}-x{scale_tag}.png"


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """同目录唯一临时名 + 原子替换；失败时清掉 tmp，不留下半成品。"""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(path)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


def _prune_cache(cache_dir: Path) -> None:
    """清理过期或超量的预览图；失败不影响本次出图。

    除 ``*.png`` 外，还清理上次异常退出留下的 ``capture-*`` 工作目录和 ``*.tmp``
    半成品：只删修改时间超过 10 分钟的，远大于截图超时，不会误删进行中的目录。
    """
    now = time.time()
    try:
        entries = sorted(
            ((path.stat().st_mtime, path) for path in cache_dir.glob("*.png")),
            reverse=True,
        )
        leftovers = list(cache_dir.iterdir())
    except OSError:
        return

    for path in leftovers:
        name = path.name
        is_work_dir = name.startswith("capture-") and path.is_dir()
        if not is_work_dir and not name.endswith(".tmp"):
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if now - mtime <= _STALE_WORK_SECONDS:
            continue
        if is_work_dir:
            shutil.rmtree(path, ignore_errors=True)
        else:
            with contextlib.suppress(OSError):
                path.unlink()

    for index, (mtime, path) in enumerate(entries):
        if index < _CACHE_MAX_FILES and now - mtime <= _CACHE_TTL_SECONDS:
            continue
        with contextlib.suppress(OSError):
            path.unlink()


async def _capture(
    executable: str,
    cache_dir: Path,
    markup: str,
    meta: dict[str, Any],
    scale: float,
    *,
    extra_args: tuple[str, ...] = (),
) -> bytes:
    """通过 CDP 把 HTML 塞进 about:blank 再截图，不经过 file:// 页面。

    整体（启动、连接、等待、截图）都受 ``_CAPTURE_TIMEOUT_SECONDS`` 约束；无论
    成功、失败还是取消，都会杀掉整个浏览器进程组并删除临时工作目录。
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="capture-", dir=cache_dir))

    async def _run() -> bytes:
        for attempt in range(2):
            profile = work / f"profile-{attempt}"
            proc = await _spawn_chromium(executable, profile, extra_args)
            try:
                return await _screenshot_over_cdp(proc, profile, markup, meta, scale)
            except _BrowserStartupUnavailable:
                if attempt == 1:
                    raise
                logger.warning("Chromium 调试端口未就绪，使用独立配置目录重试一次")
            finally:
                await _end_process_tree(proc)
        raise AssertionError("unreachable Chromium startup state")

    try:
        return await asyncio.wait_for(_run(), timeout=_CAPTURE_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        logger.warning("预览截图超时，已结束浏览器进程组")
        raise PreviewUnavailable("预览截图超时") from None
    finally:
        await _remove_work_dir(work)


async def _spawn_chromium(
    executable: str,
    profile: Path,
    extra_args: tuple[str, ...],
) -> asyncio.subprocess.Process:
    """启动仅本机可连的 headless Chromium；子进程单独成组，便于整组回收。"""
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return await asyncio.create_subprocess_exec(
        executable,
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        "--hide-scrollbars",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-dev-shm-usage",
        "--remote-debugging-port=0",
        "--remote-debugging-address=127.0.0.1",
        *extra_args,
        f"--user-data-dir={profile}",
        "about:blank",
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        **kwargs,
    )


async def _end_process_tree(proc: asyncio.subprocess.Process) -> None:
    """结束 Chromium 及其所有子孙进程；忽略已经退出的情况。"""
    if proc.returncode is None:
        if os.name == "nt":
            # 按 PID 杀整棵进程树；绝不能用 /IM（会误杀同名的其他浏览器）。
            try:
                taskkill = await asyncio.create_subprocess_exec(
                    "taskkill",
                    "/T",
                    "/F",
                    "/PID",
                    str(proc.pid),
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await taskkill.wait()
            except OSError:
                logger.debug("taskkill 不可用，退回 kill 主进程")
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
    with contextlib.suppress(Exception):
        await asyncio.wait_for(proc.wait(), timeout=5.0)


async def _remove_work_dir(work: Path) -> None:
    """删除截图工作目录；Windows 上文件可能短暂被占用，重试几次。"""
    for attempt in range(5):
        shutil.rmtree(work, ignore_errors=True)
        if not work.exists():
            return
        await asyncio.sleep(0.1 * (attempt + 1))
    logger.warning("截图工作目录清理失败：%s", work)


async def _wait_devtools_port(proc: asyncio.subprocess.Process, profile: Path) -> tuple[int, str]:
    """轮询 DevToolsActivePort：第一行端口，第二行浏览器 ws 路径。"""
    port_file = profile / "DevToolsActivePort"
    loop = asyncio.get_running_loop()
    deadline = loop.time() + _DEBUG_PORT_TIMEOUT_SECONDS
    while loop.time() < deadline:
        if proc.returncode is not None:
            raise _BrowserStartupUnavailable(f"Chromium 启动退出（{proc.returncode}）")
        try:
            lines = port_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        if len(lines) >= 2:
            try:
                port = int(lines[0].strip())
            except ValueError:
                port = 0
            path = lines[1].strip()
            if port > 0 and path.startswith("/"):
                return port, path
        await asyncio.sleep(0.05)
    raise _BrowserStartupUnavailable("预览截图失败：浏览器调试端口未就绪")


def _load_websockets() -> Any:
    """懒导入 websockets；缺库时安全降级为 PreviewUnavailable。"""
    try:
        import websockets
    except Exception as exc:  # pragma: no cover - 依赖缺失时的保护分支
        raise PreviewUnavailable("本机缺少 websockets，无法生成预览图") from exc
    return websockets


class _CDPConnection:
    """极简 CDP 客户端：命令按 id 匹配响应，事件进队列，Fetch 暂停立即处理。"""

    def __init__(self, ws: Any) -> None:
        self._ws = ws
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._reader = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        try:
            async for raw in self._ws:
                try:
                    message = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if "id" in message:
                    future = self._pending.pop(int(message["id"]), None)
                    if future is not None and not future.done():
                        future.set_result(message)
                elif message.get("method") == "Fetch.requestPaused":
                    # 不能在这里 await 发命令，否则读循环被自己阻塞。
                    asyncio.create_task(self._handle_request_paused(message))
                else:
                    self._events.put_nowait(message)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(exc)
            self._pending.clear()
        finally:
            self._events.put_nowait(None)

    async def send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        self._next_id += 1
        command_id = self._next_id
        message: dict[str, Any] = {"id": command_id, "method": method, "params": params or {}}
        if session_id is not None:
            message["sessionId"] = session_id
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[command_id] = future
        await self._ws.send(json.dumps(message))
        response = await future
        error = response.get("error")
        if error:
            detail = error.get("message") if isinstance(error, dict) else error
            raise PreviewUnavailable(f"浏览器协议 {method} 失败：{detail}")
        return response.get("result") or {}

    async def wait_event(self, method: str, timeout: float) -> dict[str, Any] | None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                return None
            try:
                message = await asyncio.wait_for(self._events.get(), timeout=remaining)
            except asyncio.TimeoutError:
                return None
            if message is None:
                return None
            if message.get("method") == method:
                return message

    async def _handle_request_paused(self, message: dict[str, Any]) -> None:
        await _respond_to_fetch_paused(self.send, message)

    async def close(self) -> None:
        if not self._reader.done():
            self._reader.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self._reader


async def _respond_to_fetch_paused(
    send: Any,
    message: dict[str, Any],
) -> None:
    """Fetch.requestPaused 的统一口径：只放行 data:，其余（网络 / file:// / 本地路径）全部拦下。"""
    params = message.get("params") or {}
    request_id = params.get("requestId")
    if not request_id:
        return
    request = params.get("request") or {}
    url = str(request.get("url") or "")
    session_id = message.get("sessionId")
    try:
        if url.startswith("data:"):
            await send("Fetch.continueRequest", {"requestId": request_id}, session_id)
        else:
            await send(
                "Fetch.failRequest",
                {"requestId": request_id, "errorReason": "BlockedByClient"},
                session_id,
            )
    except Exception:
        logger.debug("处理被拦截请求失败 url=%s", url)


def _png_pixel_size(png: bytes) -> tuple[int, int] | None:
    if len(png) < 24 or not png.startswith(_PNG_SIGNATURE):
        return None
    return struct.unpack(">II", png[16:24])


async def _screenshot_over_cdp(
    proc: asyncio.subprocess.Process,
    profile: Path,
    markup: str,
    meta: dict[str, Any],
    scale: float,
) -> bytes:
    expected_w = max(1, round(max(1, int(meta["w"])) * scale))
    expected_h = max(1, round(max(1, int(meta["h"])) * scale))
    port, ws_path = await _wait_devtools_port(proc, profile)
    websockets = _load_websockets()
    uri = f"ws://127.0.0.1:{port}{ws_path}"
    data: Any = None
    try:
        async with websockets.connect(uri, max_size=None, open_timeout=5.0) as ws:
            conn = _CDPConnection(ws)
            try:
                target = await conn.send("Target.createTarget", {"url": "about:blank"})
                target_id = target["targetId"]
                attached = await conn.send(
                    "Target.attachToTarget",
                    {"targetId": target_id, "flatten": True},
                )
                session_id = attached["sessionId"]
                # 先开 Fetch 再写内容：导航、iframe、img、link、fetch/XHR 全部经此拦截。
                await conn.send(
                    "Fetch.enable",
                    {"patterns": [{"urlPattern": "*"}]},
                    session_id,
                )
                await conn.send(
                    "Emulation.setDeviceMetricsOverride",
                    {
                        "width": max(1, int(meta["w"])),
                        "height": max(1, int(meta["h"])),
                        "deviceScaleFactor": scale,
                        "mobile": False,
                    },
                    session_id,
                )
                await conn.send("Page.enable", {}, session_id)
                tree = await conn.send("Page.getFrameTree", {}, session_id)
                frame_id = tree["frameTree"]["frame"]["id"]
                await conn.send(
                    "Page.setDocumentContent",
                    {"frameId": frame_id, "html": markup},
                    session_id,
                )
                await conn.wait_event("Page.loadEventFired", _LOAD_EVENT_TIMEOUT_SECONDS)
                shot = await conn.send(
                    "Page.captureScreenshot",
                    {"format": "png", "captureBeyondViewport": False},
                    session_id,
                )
                data = shot.get("data")
            finally:
                await conn.close()
    except PreviewUnavailable:
        raise
    except Exception as exc:
        logger.warning("预览截图失败：%s", exc)
        raise PreviewUnavailable("预览截图失败") from exc

    if not isinstance(data, str):
        raise PreviewUnavailable("预览截图失败")
    try:
        png = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise PreviewUnavailable("预览截图失败") from None
    actual = _png_pixel_size(png)
    if actual != (expected_w, expected_h):
        logger.warning("预览截图尺寸不符：期望 %sx%s，实际 %s", expected_w, expected_h, actual)
        raise PreviewUnavailable("预览截图尺寸不符")
    return png

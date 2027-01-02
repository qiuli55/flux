"""交互页面列表缩略图：页面首屏 HTML → headless Chromium → PNG（磁盘缓存）。

与设计稿预览同源：复用 ``design_preview.find_chromium`` 与
``capture_html_png``，不另起浏览器驱动。列表接口只给 URL，真正截图发生在这里；
同一 artifact id + 版本 + 内容摘要直接命中缓存。PNG 只落本机缓存目录，不进数据库。
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from pathlib import Path

from flux.logging import get_logger

from .design_preview import (
    PreviewUnavailable,
    _atomic_write_bytes,
    _prune_cache,
    capture_html_png,
    default_cache_dir,
)

logger = get_logger(__name__)

#: 手机列表卡视口 390×546（5:7）；2 倍像素输出 780×1092，足够清晰。
THUMBNAIL_WIDTH = 390
THUMBNAIL_HEIGHT = 546
THUMBNAIL_SCALE = 2.0

#: 同时渲染的 Chromium 上限：列表滚动时可能有很多页面同时请求缩略图。
RENDER_CONCURRENCY = 2
#: 失败负缓存时长；期内同 key 不再起 Chromium（refresh=true 也不能绕过）。
NEGATIVE_CACHE_SECONDS = 60.0
#: 单飞 / 负缓存字典的上限，避免异常输入把进程内存撑大。
MAX_TRACKED_KEYS = 256

_ID_SAFE_RE = re.compile(r"[^a-zA-Z0-9_-]+")

#: 信号量、进行中的渲染、负缓存都按当前事件循环懒建 / 清理。
_semaphore: asyncio.Semaphore | None = None
_semaphore_loop: asyncio.AbstractEventLoop | None = None
_inflight: dict[str, asyncio.Future[tuple[bytes, dict[str, object]]]] = {}
_negative_until: dict[str, float] = {}


def _now() -> float:
    return time.monotonic()


def _render_semaphore() -> asyncio.Semaphore:
    """懒创建信号量；事件循环变了就重建，避免 3.10 下跨 loop 绑定。"""
    global _semaphore, _semaphore_loop
    loop = asyncio.get_running_loop()
    if _semaphore is None or _semaphore_loop is not loop:
        _semaphore = asyncio.Semaphore(RENDER_CONCURRENCY)
        _semaphore_loop = loop
    return _semaphore


def reset_thumbnail_state() -> None:
    """清空单飞 / 负缓存 / 信号量；测试夹具用，避免用例互相污染。"""
    global _semaphore, _semaphore_loop
    for future in _inflight.values():
        if not future.done():
            future.cancel()
    _inflight.clear()
    _negative_until.clear()
    _semaphore = None
    _semaphore_loop = None


def _trim_tracking() -> None:
    while len(_negative_until) > MAX_TRACKED_KEYS:
        _negative_until.pop(next(iter(_negative_until)), None)
    while len(_inflight) > MAX_TRACKED_KEYS:
        _inflight.pop(next(iter(_inflight)), None)


def _recent_failure(key: str) -> bool:
    until = _negative_until.get(key)
    if until is None:
        return False
    if _now() < until:
        return True
    _negative_until.pop(key, None)
    return False


#: 纵深防御：即使 CDP 的 Fetch 拦截失效，也阻断后台联网与所有外部域名解析，
#: 避免作者页面把请求打到外部站点；实际拦截以 CDP 为准（仅放行 data:）。
_OFFLINE_ARGS = (
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-sync",
    "--disable-extensions",
    "--no-pings",
    "--host-resolver-rules=MAP * ~NOTFOUND",
)


def page_thumbnail_dir(configured: str | None = None) -> Path:
    """缩略图缓存目录；``configured`` 沿用设计稿预览的缓存根目录。"""
    if configured:
        return Path(configured).expanduser() / "page-thumbnails"
    return default_cache_dir() / "page-thumbnails"


def page_thumbnail_cache_path(
    cache_dir: Path,
    artifact_id: str,
    version: int,
    content: str,
) -> Path:
    """缓存键：artifact id + 版本 + 内容摘要，避免内容变了还命中旧图。"""
    safe_id = _ID_SAFE_RE.sub("-", str(artifact_id)).strip("-") or "page"
    digest = hashlib.sha1((content or "").encode("utf-8")).hexdigest()[:10]
    return cache_dir / f"page-{safe_id}-v{int(version)}-h{digest}.png"


def page_thumbnail_url(artifact_id: str, *, api_prefix: str = "/api/v1") -> str:
    """列表项里的缩略图地址；鉴权走现有 /api/v1 依赖，令牌不进 URL。"""
    base = (api_prefix or "/api/v1").rstrip("/")
    return f"{base}/artifacts/{artifact_id}/thumbnail.png"


async def _render_and_cache(
    artifact_id: str,
    content: str,
    target_dir: Path,
    png_path: Path,
) -> tuple[bytes, dict[str, object]]:
    """在信号量内真正起 Chromium 截图，再落盘缓存。"""
    async with _render_semaphore():
        png = await capture_html_png(
            content,
            width=THUMBNAIL_WIDTH,
            height=THUMBNAIL_HEIGHT,
            scale=THUMBNAIL_SCALE,
            cache_dir=target_dir,
            extra_args=_OFFLINE_ARGS,
        )
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write_bytes(png_path, png)
        _prune_cache(target_dir)
    except OSError:
        # 缓存写不进去不影响本次出图；下次再试。
        logger.warning("页面缩略图缓存写入失败 artifact=%s", artifact_id)
    return png, {
        "width": THUMBNAIL_WIDTH,
        "height": THUMBNAIL_HEIGHT,
        "scale": THUMBNAIL_SCALE,
        "cached": False,
    }


async def render_page_thumbnail_png(
    artifact_id: str,
    version: int,
    content: str,
    *,
    refresh: bool = False,
    cache_dir: Path | None = None,
) -> tuple[bytes, dict[str, object]]:
    """渲染页面首屏 PNG；Chromium 不可用或截图失败抛 ``PreviewUnavailable``。

    - 并发上限：全局信号量限制同时渲染的 Chromium 数。
    - 单飞：同一缓存 key 的并发请求只渲染一次，共享结果或异常（``refresh`` 也加入）。
    - 负缓存：失败后 60 秒内同 key 直接失败，不再起 Chromium；``refresh`` 不能绕过。
    """
    target_dir = cache_dir or page_thumbnail_dir(None)
    png_path = page_thumbnail_cache_path(target_dir, artifact_id, version, content)
    key = str(png_path)
    if _recent_failure(key):
        raise PreviewUnavailable("缩略图刚渲染失败过，请稍后重试")

    if not refresh and png_path.is_file():
        try:
            cached = png_path.read_bytes()
        except OSError:
            cached = b""
        if cached:
            return cached, {
                "width": THUMBNAIL_WIDTH,
                "height": THUMBNAIL_HEIGHT,
                "scale": THUMBNAIL_SCALE,
                "cached": True,
            }
        logger.warning("页面缩略图缓存为空或读取失败，重新渲染 artifact=%s", artifact_id)

    loop = asyncio.get_running_loop()
    existing = _inflight.get(key)
    if existing is not None:
        # 共享进行中的渲染；shield 防止单个等待者被取消时连带取消整次渲染。
        return await asyncio.shield(existing)

    future: asyncio.Future[tuple[bytes, dict[str, object]]] = loop.create_future()
    _inflight[key] = future
    _trim_tracking()
    try:
        result = await _render_and_cache(artifact_id, content, target_dir, png_path)
    except PreviewUnavailable as exc:
        _negative_until[key] = _now() + NEGATIVE_CACHE_SECONDS
        _trim_tracking()
        if not future.done():
            future.set_exception(exc)
            # 标记异常已被读取，避免没有第二个等待者时 asyncio 打日志。
            future.exception()
        raise
    except asyncio.CancelledError:
        if not future.done():
            future.cancel()
        raise
    except BaseException as exc:
        if not future.done():
            future.set_exception(exc)
            future.exception()
        raise
    else:
        if not future.done():
            future.set_result(result)
        return result
    finally:
        _inflight.pop(key, None)


__all__ = [
    "NEGATIVE_CACHE_SECONDS",
    "RENDER_CONCURRENCY",
    "THUMBNAIL_HEIGHT",
    "THUMBNAIL_SCALE",
    "THUMBNAIL_WIDTH",
    "PreviewUnavailable",
    "page_thumbnail_cache_path",
    "page_thumbnail_dir",
    "page_thumbnail_url",
    "render_page_thumbnail_png",
    "reset_thumbnail_state",
]

"""交互页面列表缩略图：页面首屏 HTML → headless Chromium → PNG（磁盘缓存）。

与设计稿预览同源：复用 ``design_preview.find_chromium`` 与
``capture_html_png``，不另起浏览器驱动。列表接口只给 URL，真正截图发生在这里；
同一 artifact id + 版本 + 内容摘要直接命中缓存。PNG 只落本机缓存目录，不进数据库。
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from flux.logging import get_logger

from .design_preview import (
    PreviewUnavailable,
    _prune_cache,
    capture_html_png,
    default_cache_dir,
)

logger = get_logger(__name__)

#: 手机列表卡视口 390×546（5:7）；2 倍像素输出 780×1092，足够清晰。
THUMBNAIL_WIDTH = 390
THUMBNAIL_HEIGHT = 546
THUMBNAIL_SCALE = 2.0

_ID_SAFE_RE = re.compile(r"[^a-zA-Z0-9_-]+")

#: 页面缩略图是离线 file:// 渲染：阻断后台联网与所有外部域名解析，
#: 避免作者页面把请求打到外部站点；data: URI 内联资源仍可显示。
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


async def render_page_thumbnail_png(
    artifact_id: str,
    version: int,
    content: str,
    *,
    refresh: bool = False,
    cache_dir: Path | None = None,
) -> tuple[bytes, dict[str, object]]:
    """渲染页面首屏 PNG；Chromium 不可用或截图失败抛 ``PreviewUnavailable``。"""
    target_dir = cache_dir or page_thumbnail_dir(None)
    png_path = page_thumbnail_cache_path(target_dir, artifact_id, version, content)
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
        tmp = png_path.with_name(png_path.name + ".tmp")
        tmp.write_bytes(png)
        tmp.replace(png_path)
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


__all__ = [
    "THUMBNAIL_HEIGHT",
    "THUMBNAIL_SCALE",
    "THUMBNAIL_WIDTH",
    "PreviewUnavailable",
    "page_thumbnail_cache_path",
    "page_thumbnail_dir",
    "page_thumbnail_url",
    "render_page_thumbnail_png",
]

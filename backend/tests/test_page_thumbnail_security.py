"""页面缩略图的安全与调度保证。

覆盖三件事：
1. 截图不再经过 ``file://``：CDP 的 Fetch 拦截把 ``file://`` / 网络 / 本地路径
   全部拦下，只放行 ``data:`` 内联内容（产品裁定 8）。
2. 视口 390×546、2 倍图，PNG 实际像素 780×1092（产品裁定 7）。
3. 渲染的并发上限、同 key 单飞、失败负缓存，以及超时后进程树 / 临时目录的清理。

本机没有 Chromium 时跳过真实截图用例；纯单元用例仍然执行。
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import os
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

import pytest

from flux.core import design_preview
from flux.core import page_thumbnail as page_thumbnail_module
from flux.core.design_preview import (
    PreviewUnavailable,
    _prune_cache,
    _respond_to_fetch_paused,
    capture_html_png,
    find_chromium,
)
from flux.core.page_thumbnail import (
    NEGATIVE_CACHE_SECONDS,
    RENDER_CONCURRENCY,
    render_page_thumbnail_png,
    reset_thumbnail_state,
)


def _chromium_can_capture() -> bool:
    """Chromium 是否真的能起 headless 并写出 DevToolsActivePort。

    `find_chromium()` 只说明"二进制在"，CI runner 上常出现二进制存在但沙箱 / 缺库
    导致起不来（表现为 `浏览器调试端口未就绪`）。这类环境不是产品回归，
    应跳过真实截图用例，而不是把环境问题报成红。
    """
    executable = find_chromium()
    if executable is None:
        return False
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp) / "profile"
        proc = subprocess.Popen(
            [
                executable,
                "--headless",
                "--no-sandbox",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-dev-shm-usage",
                "--remote-debugging-port=0",
                "--remote-debugging-address=127.0.0.1",
                f"--user-data-dir={profile}",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            port_file = profile / "DevToolsActivePort"
            deadline = time.time() + 10.0
            while time.time() < deadline:
                if port_file.is_file():
                    try:
                        lines = port_file.read_text(encoding="utf-8").splitlines()
                    except OSError:
                        lines = []
                    if len(lines) >= 2 and lines[1].startswith("/"):
                        return True
                if proc.poll() is not None:
                    return False
                time.sleep(0.05)
            return False
        finally:
            with contextlib.suppress(OSError):
                proc.kill()
            with contextlib.suppress(Exception):
                proc.wait(timeout=5)


needs_chromium = pytest.mark.skipif(
    not _chromium_can_capture(),
    reason="本机没有可用的 Chromium（或无法启动 headless 调试端口），跳过真实截图用例",
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@pytest.fixture(autouse=True)
def _clean_render_state():
    """每个用例前后清空单飞 / 负缓存 / 信号量，避免跨事件循环污染。"""
    reset_thumbnail_state()
    yield
    reset_thumbnail_state()


def _png_chunk(kind: bytes, body: bytes) -> bytes:
    payload = kind + body
    return (
        struct.pack(">I", len(body)) + payload + struct.pack(">I", zlib.crc32(payload) & 0xFFFFFFFF)
    )


def _make_red_png() -> bytes:
    """用标准库生成 1×1 纯红 PNG（不依赖 Pillow）。"""
    raw = b"\x00\xff\x00\x00"  # filter=0 + RGB(255,0,0)
    return (
        PNG_SIGNATURE
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + _png_chunk(b"IDAT", zlib.compress(raw))
        + _png_chunk(b"IEND", b"")
    )


def _png_size(png: bytes) -> tuple[int, int]:
    assert png.startswith(PNG_SIGNATURE)
    return struct.unpack(">II", png[16:24])


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _decode_png(png: bytes) -> tuple[int, int, list[tuple[int, int, int, int]]]:
    """只解 8bit 非隔行 PNG（Chrome 截图即此格式），支持 filter 0–4。"""
    assert png.startswith(PNG_SIGNATURE)
    pos = 8
    width = height = depth = color_type = None
    idat = b""
    while pos < len(png):
        length = struct.unpack(">I", png[pos : pos + 4])[0]
        kind = png[pos + 4 : pos + 8]
        body = png[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", body)
            assert depth == 8 and interlace == 0
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break

    assert width is not None and height is not None and color_type is not None
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color_type]
    stride = width * channels
    raw = zlib.decompress(idat)
    pixels: list[tuple[int, int, int, int]] = []
    previous = bytearray(stride)
    offset = 0
    for _ in range(height):
        filter_type = raw[offset]
        offset += 1
        line = bytearray(raw[offset : offset + stride])
        offset += stride
        for index in range(stride):
            left = line[index - channels] if index >= channels else 0
            up = previous[index]
            up_left = previous[index - channels] if index >= channels else 0
            if filter_type == 1:
                line[index] = (line[index] + left) & 0xFF
            elif filter_type == 2:
                line[index] = (line[index] + up) & 0xFF
            elif filter_type == 3:
                line[index] = (line[index] + (left + up) // 2) & 0xFF
            elif filter_type == 4:
                line[index] = (line[index] + _paeth(left, up, up_left)) & 0xFF
            else:
                assert filter_type == 0
        for x in range(width):
            pixel = line[x * channels : (x + 1) * channels]
            if color_type == 6:
                pixels.append((pixel[0], pixel[1], pixel[2], pixel[3]))
            elif color_type == 2:
                pixels.append((pixel[0], pixel[1], pixel[2], 255))
            elif color_type == 0:
                pixels.append((pixel[0], pixel[0], pixel[0], 255))
            else:
                pixels.append((pixel[0], pixel[0], pixel[0], pixel[1]))
        previous = line
    return width, height, pixels


def _red_pixels(png: bytes) -> int:
    _, _, pixels = _decode_png(png)
    return sum(1 for r, g, b, a in pixels if r >= 200 and g <= 60 and b <= 60 and a >= 128)


async def _capture(markup: str, cache_dir: Path) -> bytes:
    return await capture_html_png(
        markup,
        width=120,
        height=120,
        scale=1.0,
        cache_dir=cache_dir,
    )


@pytest.mark.parametrize("case", ["iframe", "img", "link", "relative"])
@needs_chromium
async def test_external_subresources_are_blocked(tmp_path: Path, case: str) -> None:
    """file://、本地路径与相对路径都不能把内容带进截图（产品裁定 8）。"""
    red_png = _make_red_png()
    secret_html = tmp_path / "secret.html"
    secret_html.write_text(
        '<html><body style="margin:0;background:#ff0000">RED</body></html>',
        encoding="utf-8",
    )
    secret_png = tmp_path / "secret.png"
    secret_png.write_bytes(red_png)
    secret_css = tmp_path / "secret.css"
    secret_css.write_text("html,body{margin:0;background:#ff0000}", encoding="utf-8")

    if case == "iframe":
        markup = (
            '<html><body style="margin:0">'
            f'<iframe src="{secret_html.as_uri()}" '
            'style="width:100vw;height:100vh;border:0"></iframe></body></html>'
        )
    elif case == "img":
        markup = (
            '<html><body style="margin:0">'
            f'<img src="{secret_png.as_uri()}" style="width:100vw;height:100vh">'
            "</body></html>"
        )
    elif case == "link":
        markup = (
            "<html><head>"
            f'<link rel="stylesheet" href="{secret_css.as_uri()}">'
            '</head><body style="margin:0">X</body></html>'
        )
    else:
        # 相对路径在 about:blank 的页面 origin 下解析不到本机文件。
        markup = (
            '<html><body style="margin:0">'
            '<img src="secret.png" style="width:100vw;height:100vh"></body></html>'
        )

    png = await _capture(markup, tmp_path / "cache")
    assert _red_pixels(png) == 0


@needs_chromium
async def test_data_uri_inline_image_still_renders(tmp_path: Path) -> None:
    """对照组：data: 内联图片允许显示，证明上面的红色检测确实有效。"""
    encoded = base64.b64encode(_make_red_png()).decode("ascii")
    markup = (
        '<html><body style="margin:0">'
        f'<img src="data:image/png;base64,{encoded}" '
        'style="width:100vw;height:100vh"></body></html>'
    )
    png = await _capture(markup, tmp_path / "cache")
    assert _red_pixels(png) > 0


@needs_chromium
async def test_thumbnail_png_is_780_by_1092(tmp_path: Path) -> None:
    """产品裁定 7：视口 390×546、2 倍图，实际像素 780×1092。"""
    png, meta = await render_page_thumbnail_png(
        "artifact-1",
        1,
        "<html><body><h1>Hi</h1></body></html>",
        cache_dir=tmp_path,
    )
    assert meta["width"] == 390
    assert meta["height"] == 546
    assert meta["scale"] == 2.0
    assert _png_size(png) == (780, 1092)


async def test_fetch_paused_blocks_file_and_network_but_allows_data() -> None:
    """假的 CDP 连接：requestPaused 对 file:// / http(s) 都发 failRequest。"""
    sent: list[tuple[str, dict, str | None]] = []

    async def fake_send(method, params=None, session_id=None):
        sent.append((method, params or {}, session_id))

    blocked = [
        "file:///etc/passwd",
        "file:///tmp/secret.html",
        "http://example.com/a.png",
        "https://example.com/a.png",
    ]
    for url in blocked:
        sent.clear()
        await _respond_to_fetch_paused(
            fake_send,
            {
                "sessionId": "session-1",
                "params": {"requestId": "req-1", "request": {"url": url}},
            },
        )
        assert sent == [
            (
                "Fetch.failRequest",
                {"requestId": "req-1", "errorReason": "BlockedByClient"},
                "session-1",
            )
        ]

    sent.clear()
    await _respond_to_fetch_paused(
        fake_send,
        {
            "sessionId": "session-1",
            "params": {
                "requestId": "req-2",
                "request": {"url": "data:image/png;base64,AAAA"},
            },
        },
    )
    assert sent == [("Fetch.continueRequest", {"requestId": "req-2"}, "session-1")]


async def test_same_key_concurrent_requests_render_once(tmp_path: Path, monkeypatch) -> None:
    calls = {"count": 0}

    async def fake_capture(markup, **kwargs):
        calls["count"] += 1
        await asyncio.sleep(0.05)
        return PNG_SIGNATURE + b"fake"

    monkeypatch.setattr(page_thumbnail_module, "capture_html_png", fake_capture)
    results = await asyncio.gather(
        *[
            render_page_thumbnail_png("artifact-1", 1, "<html>x</html>", cache_dir=tmp_path)
            for _ in range(5)
        ]
    )
    assert calls["count"] == 1
    assert all(result[0] == PNG_SIGNATURE + b"fake" for result in results)


async def test_different_keys_respect_render_concurrency(tmp_path: Path, monkeypatch) -> None:
    active = {"now": 0, "peak": 0}

    async def fake_capture(markup, **kwargs):
        active["now"] += 1
        active["peak"] = max(active["peak"], active["now"])
        try:
            await asyncio.sleep(0.05)
            return PNG_SIGNATURE + b"fake"
        finally:
            active["now"] -= 1

    monkeypatch.setattr(page_thumbnail_module, "capture_html_png", fake_capture)
    await asyncio.gather(
        *[
            render_page_thumbnail_png(
                f"artifact-{index}", 1, f"<html>{index}</html>", cache_dir=tmp_path
            )
            for index in range(6)
        ]
    )
    assert active["peak"] == RENDER_CONCURRENCY


async def test_failure_is_negatively_cached_and_expires(tmp_path: Path, monkeypatch) -> None:
    clock = {"now": 1000.0}
    monkeypatch.setattr(page_thumbnail_module, "_now", lambda: clock["now"])
    calls = {"count": 0}

    async def failing_capture(markup, **kwargs):
        calls["count"] += 1
        raise PreviewUnavailable("截图失败")

    monkeypatch.setattr(page_thumbnail_module, "capture_html_png", failing_capture)

    with pytest.raises(PreviewUnavailable):
        await render_page_thumbnail_png("artifact-1", 1, "<html>x</html>", cache_dir=tmp_path)
    # 负缓存期内：普通请求与 refresh=true 都不再起 Chromium。
    with pytest.raises(PreviewUnavailable):
        await render_page_thumbnail_png("artifact-1", 1, "<html>x</html>", cache_dir=tmp_path)
    with pytest.raises(PreviewUnavailable):
        await render_page_thumbnail_png(
            "artifact-1", 1, "<html>x</html>", cache_dir=tmp_path, refresh=True
        )
    assert calls["count"] == 1

    # 超过 60 秒后允许重试。
    clock["now"] += NEGATIVE_CACHE_SECONDS + 1
    with pytest.raises(PreviewUnavailable):
        await render_page_thumbnail_png("artifact-1", 1, "<html>x</html>", cache_dir=tmp_path)
    assert calls["count"] == 2


@pytest.mark.skipif(os.name == "nt", reason="假 Chromium 脚本依赖 POSIX shebang 与进程组")
async def test_timeout_kills_process_tree_and_cleans_work_dir(tmp_path: Path, monkeypatch) -> None:
    child_pid_file = tmp_path / "child.pid"
    fake = tmp_path / "fake-chromium"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import os, subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
        "with open(os.environ['FAKE_CHROMIUM_CHILD_PID_FILE'], 'w') as handle:\n"
        "    handle.write(str(child.pid))\n"
        "time.sleep(120)\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    monkeypatch.setenv("FAKE_CHROMIUM_CHILD_PID_FILE", str(child_pid_file))
    monkeypatch.setattr(design_preview, "find_chromium", lambda: str(fake))
    monkeypatch.setattr(design_preview, "_CAPTURE_TIMEOUT_SECONDS", 1.0)
    cache_dir = tmp_path / "cache"

    with pytest.raises(PreviewUnavailable):
        await capture_html_png(
            "<html>x</html>",
            width=100,
            height=100,
            scale=1.0,
            cache_dir=cache_dir,
        )

    # 临时工作目录必须清干净，不留 capture-*。
    assert list(cache_dir.glob("capture-*")) == []

    for _ in range(100):
        if child_pid_file.exists():
            break
        await asyncio.sleep(0.02)
    assert child_pid_file.exists()
    child_pid = int(child_pid_file.read_text(encoding="utf-8"))

    for _ in range(100):
        try:
            os.kill(child_pid, 0)
        except ProcessLookupError:
            break
        await asyncio.sleep(0.02)
    else:
        pytest.fail("超时后子进程仍在运行，进程组没有被整组结束")


def test_prune_removes_only_stale_work_dirs_and_temp_files(tmp_path: Path) -> None:
    stale_dir = tmp_path / "capture-old"
    stale_dir.mkdir()
    fresh_dir = tmp_path / "capture-new"
    fresh_dir.mkdir()
    stale_tmp = tmp_path / "old.png.tmp"
    stale_tmp.write_bytes(b"x")
    fresh_tmp = tmp_path / "new.png.tmp"
    fresh_tmp.write_bytes(b"x")
    old_time = time.time() - 11 * 60
    os.utime(stale_dir, (old_time, old_time))
    os.utime(stale_tmp, (old_time, old_time))

    _prune_cache(tmp_path)

    assert not stale_dir.exists()
    assert not stale_tmp.exists()
    assert fresh_dir.exists()
    assert fresh_tmp.exists()

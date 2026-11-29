#!/usr/bin/env python3
"""Flux IDE 上游依赖（VSCodium / 中文语言包）的供应链助手。

bash 与 PowerShell 构建脚本共用这一个助手，避免两套校验逻辑：

    # 解析 lock（不再请求 GitHub / Open VSX 的 latest）
    python3 scripts/flux_ide_upstream.py resolve --rid win32-x64 --field url
    python3 scripts/flux_ide_upstream.py resolve --rid linux-x64 --field version
    python3 scripts/flux_ide_upstream.py resolve --langpack --field sha256

    # 下载并强制校验 SHA-256（只允许 HTTPS 官方主机，可跟随 GitHub 官方重定向）
    python3 scripts/flux_ide_upstream.py download --rid win32-x64 --out /tmp/vscodium.zip
    python3 scripts/flux_ide_upstream.py download --langpack --out /tmp/langpack.vsix

    # 校验本地已有的包（VSCODIUM_ARCHIVE / VSCODE_LANGUAGE_PACK_VSIX）
    python3 scripts/flux_ide_upstream.py verify --rid win32-x64 --file /tmp/vscodium.zip
    python3 scripts/flux_ide_upstream.py verify --langpack --file /tmp/langpack.vsix

    # 稳定打包（固定条目顺序 / 时间戳 / 权限元数据）+ 生成 SHA256SUMS
    python3 scripts/flux_ide_upstream.py pack --format zip --stage build/.../flux-ide --out release/flux-ide-win32-x64.zip
    python3 scripts/flux_ide_upstream.py pack --format tar.gz --stage build/.../flux-ide --out release/flux-ide-linux-x64.tar.gz
    python3 scripts/flux_ide_upstream.py sums --file release/flux-ide-win32-x64.zip --out release/flux-ide-win32-x64.SHA256SUMS

    # 只替换 Windows 应用主图标，保留语言 / 文件类型图标
    python3 scripts/flux_ide_upstream.py replace-win32-icons --dir <win32 资源目录> --icon apps/vscode-extension/media/icons/flux-ide.ico

设计要点：
- lock 是唯一可信来源；URL 的 scheme 必须是 https，主机与路径必须匹配官方发布地址。
- GitHub release 允许 302 到 objects.githubusercontent.com / release-assets.githubusercontent.com /
  github-releases.githubusercontent.com，其它主机一律拒绝。
- 语言包的初始 URL 仍然只允许 open-vsx.org；下载时允许它 302 到 Open VSX / Eclipse
  官方内容 CDN openvsx.eclipsecontent.org（HTTPS），其它主机一律拒绝。
- 下载 / 本地包都会核对 SHA-256；不匹配时打印期望值与实际值（只打印哈希，不涉及任何密钥）。
- 不打印、不读取任何证书或密钥。
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import os
import shutil
import stat
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LOCK = Path(__file__).resolve().parent / "flux_ide_upstream_lock.json"

VSCODIUM_HOST = "github.com"
VSCODIUM_PATH_PREFIX = "/VSCodium/vscodium/releases/download/"
LANGPACK_HOST = "open-vsx.org"

# GitHub release 下载常见重定向目标；只允许这些官方 GitHub 域名。
ALLOWED_REDIRECT_HOSTS = frozenset(
    {
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
        "github-releases.githubusercontent.com",
    }
)

# 语言包的初始 URL 仍然只允许 open-vsx.org（见 validate_source_url）；
# open-vsx.org 会 302 到 Open VSX / Eclipse Foundation 的官方内容 CDN，
# 因此重定向只额外放行 openvsx.eclipsecontent.org（仍必须是 HTTPS）。
# 不要把它混进上面的 GitHub 主机集合。
ALLOWED_LANGPACK_REDIRECT_HOSTS = frozenset(
    {
        LANGPACK_HOST,
        "openvsx.eclipsecontent.org",
    }
)

# 应用主图标：只替换这两个（大小写不敏感），另放 flux-ide.ico；
# python.ico / javascript.ico / c.ico 等文件类型图标必须原样保留。
APP_ICON_NAMES = frozenset({"code.ico", "default.ico"})
FLUX_ICON_NAME = "flux-ide.ico"

USER_AGENT = "flux-ide-build/1"
CHUNK = 1024 * 1024


class UpstreamError(Exception):
    """lock、URL、哈希或打包参数不合法。"""


# --------------------------------------------------------------------------- lock


def load_lock(path: Path | str = DEFAULT_LOCK) -> dict[str, Any]:
    lock_path = Path(path)
    try:
        import json

        with lock_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError as exc:
        raise UpstreamError(f"找不到上游 lock：{lock_path}") from exc
    except ValueError as exc:
        raise UpstreamError(f"上游 lock 不是合法 JSON：{lock_path}：{exc}") from exc
    if not isinstance(data, dict):
        raise UpstreamError(f"上游 lock 顶层必须是对象：{lock_path}")
    return data


def vscodium_asset(rid: str, lock: dict[str, Any] | None = None) -> dict[str, str]:
    data = lock or load_lock()
    vscodium = data.get("vscodium") or {}
    assets = vscodium.get("assets") or {}
    asset = assets.get(rid)
    if not isinstance(asset, dict):
        raise UpstreamError(f"lock 中没有 VSCodium 资产：{rid}")
    resolved = {
        "version": str(vscodium.get("version") or ""),
        "url": str(asset.get("url") or ""),
        "sha256": str(asset.get("sha256") or ""),
    }
    if not resolved["version"] or not resolved["url"] or not resolved["sha256"]:
        raise UpstreamError(f"lock 中 VSCodium 资产字段不完整：{rid}")
    return resolved


def language_pack(lock: dict[str, Any] | None = None) -> dict[str, str]:
    data = lock or load_lock()
    pack = data.get("languagePack") or {}
    resolved = {
        "version": str(pack.get("version") or ""),
        "url": str(pack.get("url") or ""),
        "sha256": str(pack.get("sha256") or ""),
    }
    if not resolved["version"] or not resolved["url"] or not resolved["sha256"]:
        raise UpstreamError("lock 中语言包字段不完整")
    return resolved


# --------------------------------------------------------------------------- URL


def _parsed_https(url: str) -> urllib.parse.SplitResult:
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError as exc:
        raise UpstreamError(f"下载 URL 无法解析：{url}") from exc
    if parsed.scheme.lower() != "https":
        raise UpstreamError(f"下载 URL 必须使用 https：{url}")
    if not parsed.hostname:
        raise UpstreamError(f"下载 URL 缺少主机名：{url}")
    if parsed.username or parsed.password:
        raise UpstreamError(f"下载 URL 不能包含用户名 / 密码：{url}")
    return parsed


def validate_source_url(url: str, kind: str) -> None:
    """校验 lock 中的初始下载地址。kind 为 vscodium 或 langpack。"""
    parsed = _parsed_https(url)
    host = parsed.hostname.lower().rstrip(".") if parsed.hostname else ""
    if kind == "vscodium":
        if host != VSCODIUM_HOST:
            raise UpstreamError(f"VSCodium 下载主机必须是 {VSCODIUM_HOST}：{url}")
        if not parsed.path.startswith(VSCODIUM_PATH_PREFIX):
            raise UpstreamError(
                f"VSCodium 下载路径必须以 {VSCODIUM_PATH_PREFIX} 开头：{url}"
            )
    elif kind == "langpack":
        if host != LANGPACK_HOST:
            raise UpstreamError(f"语言包下载主机必须是 {LANGPACK_HOST}：{url}")
    else:
        raise UpstreamError(f"未知的上游类型：{kind}")


def validate_redirect_url(
    url: str, allowed_hosts: frozenset[str] = ALLOWED_REDIRECT_HOSTS
) -> None:
    parsed = _parsed_https(url)
    host = parsed.hostname.lower().rstrip(".") if parsed.hostname else ""
    if host not in allowed_hosts:
        raise UpstreamError(f"重定向到了未授权主机：{host}（{url}）")


# --------------------------------------------------------------------------- hash


def sha256_file(path: Path | str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_file(path: Path | str, expected: str, label: str) -> str:
    file_path = Path(path)
    if not file_path.is_file():
        raise UpstreamError(f"{label} 不存在：{file_path}")
    actual = sha256_file(file_path)
    if actual.lower() != expected.lower():
        raise UpstreamError(
            f"{label} SHA-256 校验失败\n"
            f"  期望: {expected}\n"
            f"  实际: {actual}\n"
            f"  文件: {file_path}"
        )
    print(f"[通过] {label} SHA-256 = {actual}")
    return actual


# --------------------------------------------------------------------------- download


class _ValidatingRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_hosts: frozenset[str]) -> None:
        super().__init__()
        self.allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        validate_redirect_url(newurl, self.allowed_hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download_once(url: str, out: Path, allowed_hosts: frozenset[str]) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    opener = urllib.request.build_opener(_ValidatingRedirect(allowed_hosts))
    try:
        with opener.open(request, timeout=180) as response:
            validate_redirect_url(response.geturl(), allowed_hosts)
            with out.open("wb") as fh:
                shutil.copyfileobj(response, fh, CHUNK)
    except urllib.error.URLError as exc:
        raise UpstreamError(f"下载失败：{url}：{exc}") from exc


def download(kind: str, rid: str | None, out: Path | str, lock: dict[str, Any] | None = None) -> Path:
    data = lock or load_lock()
    asset = vscodium_asset(rid, data) if kind == "vscodium" else language_pack(data)
    assert rid is not None or kind == "langpack"
    validate_source_url(asset["url"], kind)
    destination = Path(out)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".part")
    if temporary.exists():
        temporary.unlink()
    print(f"下载 {asset['url']}")
    allowed_hosts = (
        ALLOWED_REDIRECT_HOSTS if kind == "vscodium" else ALLOWED_LANGPACK_REDIRECT_HOSTS
    )
    _download_once(asset["url"], temporary, allowed_hosts)
    label = f"VSCodium {asset['version']} ({rid})" if kind == "vscodium" else f"中文语言包 {asset['version']}"
    verify_file(temporary, asset["sha256"], label)
    temporary.replace(destination)
    print(f"已保存 {destination}")
    return destination


# --------------------------------------------------------------------------- packing


def _source_date_epoch() -> int:
    raw = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            raise UpstreamError("SOURCE_DATE_EPOCH 必须是整数") from None
    # 1980-01-01T00:00:00Z：zip 能表示的最早时间，也是可复现构建的常用默认值。
    return 315532800


def _zip_date_time() -> tuple[int, int, int, int, int, int]:
    stamp = max(_source_date_epoch(), 315532800)
    parts = time.gmtime(stamp)[:6]
    return (parts[0], parts[1], parts[2], parts[3], parts[4], parts[5])


def _iter_entries(stage: Path) -> list[tuple[str, Path, bool]]:
    base = stage.parent
    items: list[tuple[str, Path, bool]] = []
    for root, dirs, files in os.walk(stage):
        dirs.sort()
        for name in dirs:
            full = Path(root) / name
            items.append((full.relative_to(base).as_posix() + "/", full, True))
        for name in sorted(files):
            full = Path(root) / name
            items.append((full.relative_to(base).as_posix(), full, False))
    items.sort(key=lambda item: item[0])
    return items


def create_zip(stage: Path | str, out: Path | str) -> Path:
    stage_path = Path(stage).resolve()
    if not stage_path.is_dir():
        raise UpstreamError(f"待打包目录不存在：{stage_path}")
    destination = Path(out)
    destination.parent.mkdir(parents=True, exist_ok=True)
    date_time = _zip_date_time()
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for arcname, full, is_dir in _iter_entries(stage_path):
            info = zipfile.ZipInfo(arcname, date_time=date_time)
            info.create_system = 3
            if is_dir:
                info.external_attr = (0o40755 & 0xFFFF) << 16 | 0x10
                info.compress_type = zipfile.ZIP_STORED
                archive.writestr(info, b"")
                continue
            mode = stat.S_IMODE(full.stat().st_mode) or 0o644
            info.external_attr = (0o100000 | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            with archive.open(info, "w") as dst, full.open("rb") as src:
                shutil.copyfileobj(src, dst, CHUNK)
    return destination


def create_tar_gz(stage: Path | str, out: Path | str) -> Path:
    stage_path = Path(stage).resolve()
    if not stage_path.is_dir():
        raise UpstreamError(f"待打包目录不存在：{stage_path}")
    destination = Path(out)
    destination.parent.mkdir(parents=True, exist_ok=True)
    mtime = _source_date_epoch()
    with destination.open("wb") as raw:
        # gzip 头部的 mtime 也必须固定，否则同一份内容每次哈希都不同。
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as archive:
                for arcname, full, is_dir in _iter_entries(stage_path):
                    info = archive.gettarinfo(str(full), arcname=arcname)
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    info.mtime = mtime
                    if is_dir:
                        archive.addfile(info)
                        continue
                    with full.open("rb") as fh:
                        archive.addfile(info, fh)
    return destination


def write_sums(files: Iterable[Path | str], out: Path | str) -> Path:
    destination = Path(out)
    lines: list[str] = []
    for item in files:
        file_path = Path(item)
        if not file_path.is_file():
            raise UpstreamError(f"待计算 SHA256SUMS 的文件不存在：{file_path}")
        lines.append(f"{sha256_file(file_path)}  {file_path.name}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"已生成 {destination}")
    return destination


# --------------------------------------------------------------------------- icons


def replace_win32_icons(directory: Path | str, icon: Path | str) -> list[str]:
    """只替换 Windows 应用主图标（code.ico / default.ico，大小写不敏感）。

    语言 / 文件类型图标（python.ico、javascript.ico、c.ico 等）必须原样保留。
    返回被替换的文件名，便于构建日志与单测。
    """
    directory_path = Path(directory)
    icon_path = Path(icon)
    if not directory_path.is_dir():
        raise UpstreamError(f"win32 资源目录不存在：{directory_path}")
    if not icon_path.is_file():
        raise UpstreamError(f"应用图标不存在：{icon_path}")
    payload = icon_path.read_bytes()
    replaced: list[str] = []
    for item in sorted(directory_path.iterdir()):
        if (
            item.is_file()
            and item.suffix.lower() == ".ico"
            and item.name.lower() in APP_ICON_NAMES
        ):
            item.write_bytes(payload)
            replaced.append(item.name)
    (directory_path / FLUX_ICON_NAME).write_bytes(payload)
    return replaced


# --------------------------------------------------------------------------- CLI


def _resolve(args: argparse.Namespace) -> int:
    lock = load_lock(args.lock)
    if args.langpack:
        asset = language_pack(lock)
        kind = "langpack"
    else:
        asset = vscodium_asset(args.rid, lock)
        kind = "vscodium"
    validate_source_url(asset["url"], kind)
    print(asset[args.field])
    return 0


def _verify(args: argparse.Namespace) -> int:
    lock = load_lock(args.lock)
    if args.langpack:
        asset = language_pack(lock)
        label = f"中文语言包 {asset['version']}"
    else:
        asset = vscodium_asset(args.rid, lock)
        label = f"VSCodium {asset['version']} ({args.rid})"
    verify_file(args.file, asset["sha256"], label)
    return 0


def _download(args: argparse.Namespace) -> int:
    download(
        "langpack" if args.langpack else "vscodium",
        None if args.langpack else args.rid,
        args.out,
        load_lock(args.lock),
    )
    return 0


def _pack(args: argparse.Namespace) -> int:
    if args.format == "zip":
        destination = create_zip(args.stage, args.out)
    else:
        destination = create_tar_gz(args.stage, args.out)
    print(f"已生成 {destination}")
    return 0


def _icons(args: argparse.Namespace) -> int:
    replaced = replace_win32_icons(args.dir, args.icon)
    print(f"已替换应用主图标：{', '.join(replaced) if replaced else '（目录中无 code.ico/default.ico）'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Flux IDE 上游依赖供应链助手")
    parser.add_argument("--lock", default=str(DEFAULT_LOCK), help="上游 lock JSON（默认 scripts/flux_ide_upstream_lock.json）")
    sub = parser.add_subparsers(dest="command", required=True)

    resolve = sub.add_parser("resolve", help="从 lock 解析 URL / SHA-256 / 版本")
    group = resolve.add_mutually_exclusive_group(required=True)
    group.add_argument("--rid", choices=("win32-x64", "linux-x64", "linux-arm64"))
    group.add_argument("--langpack", action="store_true")
    resolve.add_argument("--field", choices=("url", "sha256", "version"), default="url")
    resolve.set_defaults(func=_resolve)

    verify = sub.add_parser("verify", help="校验本地包 SHA-256")
    group = verify.add_mutually_exclusive_group(required=True)
    group.add_argument("--rid", choices=("win32-x64", "linux-x64", "linux-arm64"))
    group.add_argument("--langpack", action="store_true")
    verify.add_argument("--file", required=True)
    verify.set_defaults(func=_verify)

    download_parser = sub.add_parser("download", help="下载并强制校验 SHA-256")
    group = download_parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--rid", choices=("win32-x64", "linux-x64", "linux-arm64"))
    group.add_argument("--langpack", action="store_true")
    download_parser.add_argument("--out", required=True)
    download_parser.set_defaults(func=_download)

    pack = sub.add_parser("pack", help="用固定参数打包 zip / tar.gz")
    pack.add_argument("--format", choices=("zip", "tar.gz"), required=True)
    pack.add_argument("--stage", required=True)
    pack.add_argument("--out", required=True)
    pack.set_defaults(func=_pack)

    sums = sub.add_parser("sums", help="生成标准 sha256sum 格式的 SHA256SUMS")
    sums.add_argument("--file", action="append", required=True)
    sums.add_argument("--out", required=True)
    sums.set_defaults(func=lambda args: (write_sums(args.file, args.out), 0)[1])

    icons = sub.add_parser("replace-win32-icons", help="只替换 Windows 应用主图标")
    icons.add_argument("--dir", required=True)
    icons.add_argument("--icon", required=True)
    icons.set_defaults(func=_icons)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except UpstreamError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

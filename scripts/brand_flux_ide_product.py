#!/usr/bin/env python3
"""把 VSCodium 发行版的 product.json 深度品牌化为 Flux IDE。

用法:
    python3 scripts/brand_flux_ide_product.py <product.json> \
        [--platform linux|win32|darwin] [--defaults scripts/flux_ide_defaults.json]

设计要点:
- 幂等：重复运行结果一致，不会叠加改动。
- 对缺失字段安全：只改存在的键；身份/注册表类关键字段缺失时会补上。
- 保留 Open VSX 的 extensionsGallery（否则用户无法安装扩展）。
- 去掉指向 VS Code / VSCodium / Visual Studio 的推广、反馈、视频、社交链接。
- 不打印任何密钥（本脚本只处理产品元数据，不读取环境密钥）。
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import sys
import urllib.parse
from pathlib import Path
from typing import Any

FLUX_REPO = "https://github.com/qiuli55/flux"
FLUX_ISSUES = "https://github.com/qiuli55/flux/issues"

# 这些键是 VSCodium / VS Code 的推广、反馈、视频、社交入口；直接删除。
PROMO_KEYS = (
    "tipsAndTricksUrl",
    "newsletterSignupUrl",
    "twitterUrl",
    "youtubeUrl",
    "introductoryVideosUrl",
    "requestFeatureUrl",
    "releaseNotesUrl",
    "updateUrl",
    "privacyStatementUrl",
)

# 文档 / 许可证 / 反馈类保留，但改成 Flux 自己的仓库。
DOC_KEYS = ("documentationUrl", "reportIssueUrl", "licenseUrl")

# 这些键是原版推荐扩展列表，清空以免弹「安装 VS Code 推荐扩展」。
RECOMMENDATION_KEYS = (
    "extensionTips",
    "extensionImportantTips",
    "exeBasedExtensionTips",
    "keymapExtensionTips",
    "webExtensionTips",
    "configBasedExtensionTips",
)

# 这些键没有 Flux 自己的下载源，直接删除；不要改写成 VSCodium 的地址。
FORBIDDEN_KEYS = ("downloadUrl", "serverDownloadUrlTemplate")

FORBIDDEN_DOMAINS = (
    "vscodium.com",
    "visualstudio.com",
    "code.visualstudio.com",
    "github.com/vscodium",
    "github.com/microsoft/vscode",
)

# FLUX_IDE_UPDATE_URL 只接受可信的 HTTPS 发布源；以下域名一律拒绝。
UPDATE_FORBIDDEN_HOSTS = ("vscodium.com", "visualstudio.com", "microsoft.com")


def _contains_forbidden(value: str) -> bool:
    """大小写不敏感地判断字符串是否仍指向被禁域名。"""
    lowered = value.lower()
    return any(domain in lowered for domain in FORBIDDEN_DOMAINS)


def _drop_links_containing_forbidden(node: Any, path: tuple[str, ...] = ()) -> Any:
    """递归删除字符串值仍指向 VSCodium / Visual Studio / VS Code 的键或数组元素。

    - dict：删除值命中的键。
    - list：删除命中的字符串元素，dict / list 元素继续递归。
    - 不动 extensionsGallery 这类必须保留的对象（已在上面校正为 Open VSX）。
    """
    if isinstance(node, dict):
        cleaned: dict[str, Any] = {}
        for key, value in node.items():
            if key in FORBIDDEN_KEYS:
                continue
            if isinstance(value, str) and _contains_forbidden(value):
                # 指向厂商站点的链接一律删掉；extensionsGallery 已在上面校正为 Open VSX
                continue
            cleaned[key] = _drop_links_containing_forbidden(value, path + (key,))
        return cleaned
    if isinstance(node, list):
        cleaned_items: list[Any] = []
        for item in node:
            if isinstance(item, str) and _contains_forbidden(item):
                continue
            cleaned_items.append(_drop_links_containing_forbidden(item, path))
        return cleaned_items
    return node


def validate_update_url(value: str) -> str:
    """校验 FLUX_IDE_UPDATE_URL / --update-url，返回可写入 product.json 的地址。

    只接受显式配置的可信 HTTPS 发布源：
    - scheme 必须是 https，必须有主机名，不能带用户名 / 密码；
    - 拒绝回环 / 私网 / 链路本地 / 保留地址；
    - 拒绝 VSCodium / Visual Studio / Microsoft（含 Marketplace）等被禁域名。
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError("更新地址为空")
    raw = value.strip()
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme.lower() != "https":
        raise ValueError("更新地址必须使用 https")
    if not parsed.hostname:
        raise ValueError("更新地址缺少主机名")
    if parsed.username or parsed.password:
        raise ValueError("更新地址不能包含用户名或密码")

    host = parsed.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
        raise ValueError(f"更新地址不能指向本机 / 本地域：{host}")

    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_unspecified
        or address.is_reserved
    ):
        raise ValueError(f"更新地址不能指向回环 / 私网 / 链路本地地址：{host}")

    for domain in UPDATE_FORBIDDEN_HOSTS:
        if host == domain or host.endswith("." + domain):
            raise ValueError(f"更新地址不能指向被禁域名：{host}")
    return raw


def brand(
    data: dict[str, Any],
    platform: str,
    defaults: dict[str, Any] | None,
    update_url: str | None = None,
) -> dict[str, Any]:
    # ---- 应用身份 ----
    data["nameShort"] = "Flux IDE"
    data["nameLong"] = "Flux IDE"
    data["applicationName"] = "flux-ide"
    data["dataFolderName"] = ".flux-ide"
    data["linuxIconName"] = "flux-ide"
    data["enableTelemetry"] = False

    # Windows 注册表 / 快捷方式 / 互斥量 / AppUserModelId
    data["win32MutexName"] = "fluxide"
    data["win32DirName"] = "Flux IDE"
    data["win32NameVersion"] = "Flux IDE"
    data["win32RegValueName"] = "FluxIDE"
    data["win32AppUserModelId"] = "Flux.IDE"
    data["win32ShellNameShort"] = "Flux IDE"
    data["win32x64UserAppId"] = "Flux.IDE"

    # 跨平台协议与远程服务身份
    data["darwinBundleIdentifier"] = "com.flux.ide"
    data["urlProtocol"] = "flux-ide"
    data["serverApplicationName"] = "flux-ide-server"
    data["serverDataFolderName"] = ".flux-ide-server"
    if "tunnelApplicationName" in data:
        data["tunnelApplicationName"] = "flux-ide-tunnel"

    # ---- 文档 / 反馈 ----
    for key in DOC_KEYS:
        data[key] = FLUX_ISSUES if key == "reportIssueUrl" else FLUX_REPO
    for key in PROMO_KEYS:
        data.pop(key, None)

    # ---- 下载源 ----
    # 当前没有 Flux 自己的下载源，直接删除；不要改写成 VSCodium 的下载模板。
    for key in FORBIDDEN_KEYS:
        data.pop(key, None)

    # ---- 更新通道 ----
    # 默认保持手动更新且不写 updateUrl；仅当构建脚本显式传入可信 HTTPS 地址时才写入。
    data.pop("updateUrl", None)
    if update_url:
        data["updateUrl"] = validate_update_url(update_url)

    # ---- 推荐扩展列表 ----
    for key in RECOMMENDATION_KEYS:
        if key in data:
            data[key] = {}

    # ---- 保留 Open VSX，缺失时补默认值 ----
    gallery = data.get("extensionsGallery")
    if not isinstance(gallery, dict):
        gallery = {}
        data["extensionsGallery"] = gallery
    open_vsx = {
        "serviceUrl": "https://open-vsx.org/vscode/gallery",
        "itemUrl": "https://open-vsx.org/vscode/item",
        "resourceUrlTemplate": "https://open-vsx.org/vscode/universe/{publisher}/{name}/{version}/{path}",
    }
    for key, value in open_vsx.items():
        current = gallery.get(key)
        # 缺失、类型不对或仍指向 Microsoft Marketplace 时，统一落到 Open VSX
        if not isinstance(current, str) or any(
            domain in current.lower() for domain in FORBIDDEN_DOMAINS
        ):
            gallery[key] = value

    # ---- 默认设置（主题 / 字体 / 中文 / 去欢迎 / 去遥测） ----
    if defaults:
        current = data.get("configurationDefaults")
        if not isinstance(current, dict):
            current = {}
            data["configurationDefaults"] = current
        current.update(defaults)

    # ---- 清掉残留的厂商推广链接 ----
    cleaned = _drop_links_containing_forbidden(data)
    if isinstance(cleaned, dict):
        data = cleaned

    return data


def _configure_stdio() -> None:
    """让 stdout/stderr 在 Windows 控制台（默认 cp1252）上也能输出中文。

    reconfigure 不可用或失败时保持原状，绝不让编码问题导致脚本崩溃。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def main(argv: list[str]) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description="把 product.json 品牌化为 Flux IDE")
    parser.add_argument("product", help="staged product.json 路径")
    parser.add_argument("--platform", choices=("linux", "win32", "darwin"), default=None,
                        help="目标平台（仅用于日志，所有平台标识都会写入）")
    parser.add_argument("--defaults", default=None, help="默认设置 JSON（configurationDefaults）")
    parser.add_argument(
        "--update-url",
        default=None,
        help="可选的 Flux 更新源（必须是可信 https:// URL；不传则保持手动更新、不写 updateUrl）",
    )
    args = parser.parse_args(argv)

    product_path = Path(args.product)
    if not product_path.is_file():
        print(f"品牌化失败：找不到 product.json：{product_path}", file=sys.stderr)
        return 1

    try:
        with product_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        print(f"品牌化失败：product.json 不是合法 JSON：{exc}", file=sys.stderr)
        return 1

    if not isinstance(data, dict):
        print("品牌化失败：product.json 顶层必须是对象", file=sys.stderr)
        return 1

    defaults: dict[str, Any] | None = None
    if args.defaults:
        defaults_path = Path(args.defaults)
        if not defaults_path.is_file():
            print(f"品牌化失败：找不到默认设置文件：{defaults_path}", file=sys.stderr)
            return 1
        try:
            with defaults_path.open("r", encoding="utf-8") as fh:
                loaded = json.load(fh)
        except json.JSONDecodeError as exc:
            print(f"品牌化失败：默认设置文件不是合法 JSON：{exc}", file=sys.stderr)
            return 1
        if not isinstance(loaded, dict):
            print("品牌化失败：默认设置文件顶层必须是对象", file=sys.stderr)
            return 1
        defaults = loaded

    update_url: str | None = None
    if args.update_url:
        try:
            update_url = validate_update_url(args.update_url)
        except ValueError as exc:
            print(f"品牌化失败：FLUX_IDE_UPDATE_URL 不可信：{exc}", file=sys.stderr)
            return 1

    branded = brand(data, args.platform or "linux", defaults, update_url=update_url)

    with product_path.open("w", encoding="utf-8") as fh:
        json.dump(branded, fh, ensure_ascii=False, separators=(",", ":"))
        fh.write("\n")

    print(f"product.json 已品牌化为 Flux IDE（{args.platform or '通用'}）：{product_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

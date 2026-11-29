#!/usr/bin/env python3
"""校验 Flux IDE 品牌化产物与源文件的一致性。

本地直接运行（仓库根）:
    python3 scripts/check_flux_ide_branding.py

覆盖:
1. 主题 JSON 合法；所有 *shadow* 令牌透明；无渐变 / 非透明阴影字符串；关键工作台色严格匹配。
2. `package.json` 的 configurationDefaults 与 scripts/flux_ide_defaults.json 完全一致。
3. 品牌化脚本对最小 product.json 幂等运行后身份字段正确、无厂商推广链接、保留 Open VSX。
4. 图标文件齐全；欢迎页 CSS 与 IdeLauncher 的约定存在。
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "apps/vscode-extension"
THEME = EXT / "themes/flux-dark-color-theme.json"
PKG = EXT / "package.json"
DEFAULTS = ROOT / "scripts/flux_ide_defaults.json"
BRAND = ROOT / "scripts/brand_flux_ide_product.py"
ICONS = EXT / "media/icons"
WELCOME = EXT / "src/welcome.ts"
LAUNCHER = ROOT / "apps/desktop-avalonia/Services/IdeLauncher.cs"

EXPECTED_BACKGROUNDS = {
    "activityBar.background": "#090b0d",
    "sideBar.background": "#090b0d",
    "panel.background": "#090b0d",
    "statusBar.background": "#090b0d",
    "editorGroupHeader.tabsBackground": "#090b0d",
    "editor.background": "#0b0e11",
    "terminal.background": "#0b0e11",
    "titleBar.activeBackground": "#050608",
    "input.background": "#101418",
    "dropdown.background": "#101418",
    "quickInput.background": "#101418",
}

EXPECTED_ACCENTS = {
    "activityBarBadge.background": "#3df5a8",
    "button.background": "#3df5a8",
    "badge.background": "#3df5a8",
    "progressBar.background": "#3df5a8",
    "focusBorder": "#3df5a85c",
}

REQUIRED_DEFAULTS = {
    "workbench.colorTheme": "Flux Dark",
    "workbench.preferredDarkColorTheme": "Flux Dark",
    "workbench.preferredLightColorTheme": "Flux Dark",
    "window.autoDetectColorScheme": False,
    "window.autoDetectHighContrast": False,
    "window.title": "${dirty}${activeEditorShort}${separator}Flux IDE",
    "workbench.startupEditor": "none",
    "workbench.tips.enabled": False,
    "workbench.welcomePage.walkthroughs.openOnInstall": False,
    "telemetry.telemetryLevel": "off",
    "update.mode": "manual",
    "editor.fontFamily": "Cascadia Mono, Consolas, 'Courier New', monospace",
    "terminal.integrated.fontFamily": "Cascadia Mono, Consolas, 'Courier New', monospace",
}

FORBIDDEN_DOMAINS = (
    "vscodium.com",
    "visualstudio.com",
    "code.visualstudio.com",
    "github.com/vscodium",
    "github.com/microsoft/vscode",
)


class CheckFailed(Exception):
    pass


def load_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError as exc:
        raise CheckFailed(f"找不到文件：{path}") from exc
    except json.JSONDecodeError as exc:
        raise CheckFailed(f"不是合法 JSON：{path}：{exc}") from exc


def check_theme() -> None:
    theme = load_json(THEME)
    text = THEME.read_text(encoding="utf-8").lower()
    for banned in ("gradient", "box-shadow", "text-shadow", "drop-shadow"):
        if banned in text:
            raise CheckFailed(f"主题里不应出现 {banned}")

    colors = theme.get("colors")
    if not isinstance(colors, dict):
        raise CheckFailed("主题缺少 colors 对象")

    for key, value in colors.items():
        if "shadow" in key.lower():
            if str(value).lower() != "#00000000":
                raise CheckFailed(f"{key} 必须是透明 #00000000，实际 {value}")
            if "shadow" in key.lower() and str(value) != "#00000000":
                # 保留显式检查，避免大小写写法被绕过
                raise CheckFailed(f"{key} 阴影必须写成小写 #00000000")

    for key, expected in EXPECTED_BACKGROUNDS.items():
        actual = colors.get(key)
        if actual != expected:
            raise CheckFailed(f"{key} 应为 {expected}，实际 {actual}")

    for key, expected in EXPECTED_ACCENTS.items():
        actual = colors.get(key)
        if actual != expected:
            raise CheckFailed(f"{key} 应为 {expected}，实际 {actual}")

    # 常用工作台令牌必须齐全，避免漏配回落到默认深灰
    required_tokens = (
        "foreground",
        "descriptionForeground",
        "errorForeground",
        "icon.foreground",
        "focusBorder",
        "titleBar.activeBackground",
        "commandCenter.background",
        "activityBar.background",
        "sideBar.background",
        "editorGroupHeader.tabsBackground",
        "tab.activeBackground",
        "statusBar.background",
        "panel.background",
        "terminal.background",
        "input.background",
        "inputOption.activeBackground",
        "inputValidation.errorBorder",
        "dropdown.background",
        "quickInput.background",
        "list.activeSelectionBackground",
        "notifications.background",
        "button.background",
        "badge.background",
        "progressBar.background",
        "editorSuggestWidget.background",
        "editorWidget.background",
        "editorHoverWidget.background",
        "editorGroup.border",
        "minimap.background",
        "breadcrumb.background",
        "toolbar.background",
        "sideBarStickyScroll.shadow",
        "panelStickyScroll.shadow",
    )
    missing = [token for token in required_tokens if token not in colors]
    if missing:
        raise CheckFailed("主题缺少令牌：" + "、".join(missing))


def check_defaults() -> None:
    defaults = load_json(DEFAULTS)
    pkg = load_json(PKG)
    contributed = pkg.get("contributes", {}).get("configurationDefaults")
    if not isinstance(contributed, dict):
        raise CheckFailed("package.json 缺少 contributes.configurationDefaults")
    if contributed != defaults:
        only_pkg = set(contributed) - set(defaults)
        only_file = set(defaults) - set(contributed)
        raise CheckFailed(
            "package.json configurationDefaults 与 scripts/flux_ide_defaults.json 不一致"
            f"（仅 package.json: {sorted(only_pkg)}；仅默认文件: {sorted(only_file)}）"
        )
    for key, expected in REQUIRED_DEFAULTS.items():
        if defaults.get(key) != expected:
            raise CheckFailed(f"默认设置 {key} 应为 {expected!r}，实际 {defaults.get(key)!r}")


def run_brand(product: Path, platform: str = "win32") -> dict[str, Any]:
    result = subprocess.run(
        [
            sys.executable,
            str(BRAND),
            str(product),
            "--platform",
            platform,
            "--defaults",
            str(DEFAULTS),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if result.returncode != 0:
        raise CheckFailed(f"品牌化脚本运行失败：{result.stderr.strip() or result.stdout.strip()}")
    return load_json(product)


def check_branding_script(stub: dict[str, Any]) -> None:
    with tempfile.TemporaryDirectory(prefix="flux-brand-check-") as tmp:
        product = Path(tmp) / "product.json"
        product.write_text(json.dumps(stub, ensure_ascii=False), encoding="utf-8")

        branded = run_brand(product)

        if branded.get("nameShort") != "Flux IDE" or branded.get("nameLong") != "Flux IDE":
            raise CheckFailed("品牌化后 nameShort/nameLong 不是 Flux IDE")
        if branded.get("applicationName") != "flux-ide":
            raise CheckFailed("品牌化后 applicationName 不是 flux-ide")
        if branded.get("dataFolderName") != ".flux-ide":
            raise CheckFailed("品牌化后 dataFolderName 不是 .flux-ide")
        if branded.get("enableTelemetry") is not False:
            raise CheckFailed("品牌化后 enableTelemetry 必须为 false")

        serialized = json.dumps(branded, ensure_ascii=False).lower()
        for domain in FORBIDDEN_DOMAINS:
            if domain in serialized:
                raise CheckFailed(f"品牌化后仍残留厂商链接：{domain}")

        gallery = branded.get("extensionsGallery", {})
        if "open-vsx.org" not in str(gallery.get("serviceUrl", "")):
            raise CheckFailed("extensionsGallery 必须保留 Open VSX")

        merged = branded.get("configurationDefaults", {})
        if merged.get("workbench.colorTheme") != "Flux Dark":
            raise CheckFailed("品牌化后 configurationDefaults 没有合并默认主题")
        if merged.get("editor.fontFamily") != REQUIRED_DEFAULTS["editor.fontFamily"]:
            raise CheckFailed("品牌化后 configurationDefaults 字体不正确")

        before = json.dumps(branded, sort_keys=True, ensure_ascii=False)
        again = run_brand(product)
        after = json.dumps(again, sort_keys=True, ensure_ascii=False)
        if before != after:
            raise CheckFailed("品牌化脚本不是幂等的")

        # 缺字段的最小对象也不能崩
        minimal = Path(tmp) / "minimal.json"
        minimal.write_text("{}", encoding="utf-8")
        result = run_brand(minimal, "linux")
        if result.get("applicationName") != "flux-ide":
            raise CheckFailed("品牌化脚本对空 product.json 处理不正确")


def check_assets() -> None:
    for name in ("flux-ide.ico", "flux-ide-16.png", "flux-ide-256.png", "flux-ide-512.png"):
        if not (ICONS / name).is_file():
            raise CheckFailed(f"缺少图标：{ICONS / name}")

    welcome = WELCOME.read_text(encoding="utf-8").lower()
    for banned in ("box-shadow", "linear-gradient", "radial-gradient", "text-shadow", "drop-shadow"):
        if banned in welcome:
            raise CheckFailed(f"欢迎页不应出现 {banned}")

    launcher = LAUNCHER.read_text(encoding="utf-8")
    if '"--locale=zh-cn"' not in launcher:
        raise CheckFailed("IdeLauncher.cs 启动参数里缺少 --locale=zh-cn")

    pkg = load_json(PKG)
    views = pkg.get("contributes", {}).get("views", {}).get("flux", [])
    if not any(view.get("id") == "fluxWelcome" and view.get("type") == "webview" for view in views):
        raise CheckFailed("package.json 缺少 fluxWelcome webview 视图")
    commands = {item.get("command") for item in pkg.get("contributes", {}).get("commands", [])}
    if "flux.openDesktop" not in commands:
        raise CheckFailed("package.json 缺少 flux.openDesktop 命令")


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


def main() -> int:
    _configure_stdio()
    stub = {
        "nameShort": "VSCodium",
        "nameLong": "VSCodium",
        "applicationName": "codium",
        "dataFolderName": ".vscode-oss",
        "enableTelemetry": True,
        "win32MutexName": "vscodium",
        "darwinBundleIdentifier": "com.vscodium",
        "urlProtocol": "vscodium",
        "documentationUrl": "https://vscodium.com",
        "licenseUrl": "https://github.com/VSCodium/vscodium/blob/master/LICENSE",
        "privacyStatementUrl": "https://privacy.microsoft.com/",
        "requestFeatureUrl": "https://github.com/VSCodium/vscodium/issues",
        "introductoryVideosUrl": "https://www.youtube.com/watch?v=x",
        "twitterUrl": "https://twitter.com/vscodium",
        "tipsAndTricksUrl": "https://vscodium.com/#tips",
        "extensionTips": {"foo": {"id": "bar"}},
        "extensionsGallery": {
            "serviceUrl": "https://marketplace.visualstudio.com/_apis/public/gallery",
            "itemUrl": "https://marketplace.visualstudio.com/items",
        },
        "configurationDefaults": {"editor.fontSize": 14, "workbench.startupEditor": "welcomePage"},
    }

    try:
        check_theme()
        print("[通过] 主题令牌 / 阴影 / 去渐变")
        check_defaults()
        print("[通过] 默认设置与 package.json 一致")
        check_branding_script(stub)
        print("[通过] 品牌化脚本（身份 / 去痕 / Open VSX / 幂等）")
        check_assets()
        print("[通过] 图标、欢迎视图与 IdeLauncher 约定")
    except CheckFailed as exc:
        print(f"[失败] {exc}", file=sys.stderr)
        return 1

    print("Flux IDE 品牌化校验全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""校验 Flux IDE 品牌化产物与源文件的一致性。

本地直接运行（仓库根）:
    python3 scripts/check_flux_ide_branding.py
    python3 scripts/check_flux_ide_branding.py --artifact <解压后的 Flux IDE 目录>

覆盖:
1. 主题 JSON 合法；所有 *shadow* 令牌透明；无渐变 / 非透明阴影字符串；关键工作台色严格匹配。
2. `package.json` 的 configurationDefaults 与 scripts/flux_ide_defaults.json 完全一致。
3. 品牌化脚本对真实 VSCodium product.json 字段（downloadUrl / serverDownloadUrlTemplate /
   extensionAllowedBadgeProviders）幂等去痕，且更新通道只接受可信 HTTPS 地址。
4. 上游 lock 钉死官方版本与 SHA-256，构建脚本不再请求 latest。
5. 图标文件齐全（8 个 PNG + ICO）；win32 只替换应用主图标，保留语言 / 文件类型图标。
6. 欢迎页 CSP / nonce / 动作白名单 / HTML 转义的纯逻辑单测在 `npm test` 中覆盖；
   这里只做源码约定检查。
7. `--artifact <目录>`：对实际解压产物复查禁用域名、下载模板、文件类型图标与 bin 副本。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import brand_flux_ide_product as brand_mod  # noqa: E402
import flux_ide_upstream as upstream  # noqa: E402

EXT = ROOT / "apps/vscode-extension"
THEME = EXT / "themes/flux-dark-color-theme.json"
PKG = EXT / "package.json"
DEFAULTS = SCRIPTS / "flux_ide_defaults.json"
BRAND = SCRIPTS / "brand_flux_ide_product.py"
LOCK = SCRIPTS / "flux_ide_upstream_lock.json"
ICONS = EXT / "media/icons"
WELCOME = EXT / "src/welcome.ts"
WELCOME_CORE = EXT / "src/welcomeCore.ts"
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

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)

EXPECTED_VSCODIUM_VERSION = "1.143.17232"
EXPECTED_VSCODIUM_ASSETS = {
    "win32-x64": (
        "https://github.com/VSCodium/vscodium/releases/download/1.143.17232/"
        "VSCodium-win32-x64-1.143.17232.zip",
        "a1090868af8ac0ac04c22d79fdd02246fa115a78daf38a741d8db06df1753c1d",
    ),
    "linux-x64": (
        "https://github.com/VSCodium/vscodium/releases/download/1.143.17232/"
        "VSCodium-linux-x64-1.143.17232.tar.gz",
        "ca1895aa040bd91a09c709d79eac7862d8c1aa0237fdc25b503deeb8bcd87efd",
    ),
    "linux-arm64": (
        "https://github.com/VSCodium/vscodium/releases/download/1.143.17232/"
        "VSCodium-linux-arm64-1.143.17232.tar.gz",
        "9f270ae242561812acd02be9cf5c13c848da359b356327adfe44b815a9532309",
    ),
}
EXPECTED_LANGPACK = (
    "1.131.0",
    "https://open-vsx.org/api/MS-CEINTL/vscode-language-pack-zh-hans/1.131.0/"
    "file/MS-CEINTL.vscode-language-pack-zh-hans-1.131.0.vsix",
    "7ffc9dbe980f95942ed56752c1d6ca5f40855013aedd34cf40257929be4d1895",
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
            if str(value) != "#00000000":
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

    if pkg.get("icon") != "media/icons/flux-ide-128.png":
        raise CheckFailed("package.json 的 icon 必须指向 media/icons/flux-ide-128.png")
    test_script = str(pkg.get("scripts", {}).get("test", ""))
    if ".test-dist/tests" not in test_script and "run-tests.js" not in test_script:
        raise CheckFailed("package.json 的 npm test 必须自动发现 .test-dist/tests 下的全部测试")


def _run_brand(
    product: Path,
    platform: str = "win32",
    extra: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(BRAND),
            str(product),
            "--platform",
            platform,
            "--defaults",
            str(DEFAULTS),
            *extra,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def run_brand(
    product: Path,
    platform: str = "win32",
    extra: tuple[str, ...] = (),
) -> dict[str, Any]:
    result = _run_brand(product, platform, extra)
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

        # 7.3：真实 VSCodium product.json 字段必须被清理（大小写不敏感 + 递归数组）。
        for key in brand_mod.FORBIDDEN_KEYS:
            if key in branded:
                raise CheckFailed(f"品牌化后仍保留 {key}")
        if "updateUrl" in branded:
            raise CheckFailed("未显式配置更新源时不应写入 updateUrl")

        badges = branded.get("extensionAllowedBadgeProviders")
        if not isinstance(badges, list):
            raise CheckFailed("extensionAllowedBadgeProviders 应保留为数组")
        if badges != ["open-vsx.org", "badgen.net"]:
            raise CheckFailed(f"badge 数组只应保留无害项，实际：{badges}")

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

        # 7.2：显式可信 HTTPS 更新源才写入 updateUrl。
        trusted = "https://updates.flux.example/ide"
        updated_product = Path(tmp) / "update.json"
        updated_product.write_text(json.dumps(stub, ensure_ascii=False), encoding="utf-8")
        updated = run_brand(updated_product, extra=("--update-url", trusted))
        if updated.get("updateUrl") != trusted:
            raise CheckFailed("显式传入可信更新源时 updateUrl 未被写入")

        for bad in (
            "http://updates.flux.example/ide",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "https://user:pass@updates.flux.example/ide",
            "https://vscodium.com/updates",
            "https://marketplace.visualstudio.com/_apis/public/gallery",
            "https://microsoft.com/updates",
            "https://127.0.0.1/updates",
            "https://192.168.1.10/updates",
            "https://[::1]/updates",
            "https://localhost/updates",
        ):
            broken_product = Path(tmp) / "bad-update.json"
            broken_product.write_text(json.dumps(stub, ensure_ascii=False), encoding="utf-8")
            result = _run_brand(broken_product, extra=("--update-url", bad))
            if result.returncode == 0:
                raise CheckFailed(f"不可信更新源未被拒绝：{bad}")
            try:
                brand_mod.validate_update_url(bad)
            except ValueError:
                pass
            else:
                raise CheckFailed(f"validate_update_url 未拒绝：{bad}")

        if brand_mod.validate_update_url(trusted) != trusted:
            raise CheckFailed("validate_update_url 未接受可信 HTTPS 更新源")

        # 缺字段的最小对象也不能崩
        minimal = Path(tmp) / "minimal.json"
        minimal.write_text("{}", encoding="utf-8")
        result = run_brand(minimal, "linux")
        if result.get("applicationName") != "flux-ide":
            raise CheckFailed("品牌化脚本对空 product.json 处理不正确")


def check_upstream_lock() -> None:
    lock = load_json(LOCK)
    vscodium = lock.get("vscodium") or {}
    if vscodium.get("version") != EXPECTED_VSCODIUM_VERSION:
        raise CheckFailed(
            f"lock 中 VSCodium 版本应为 {EXPECTED_VSCODIUM_VERSION}，实际 {vscodium.get('version')}"
        )
    assets = vscodium.get("assets") or {}
    for rid, (url, sha) in EXPECTED_VSCODIUM_ASSETS.items():
        asset = assets.get(rid) or {}
        if asset.get("url") != url or asset.get("sha256") != sha:
            raise CheckFailed(f"lock 中 {rid} 的 URL / SHA-256 与官方 sidecar 不一致")
        try:
            upstream.validate_source_url(url, "vscodium")
        except upstream.UpstreamError as exc:
            raise CheckFailed(str(exc)) from exc

    version, url, sha = EXPECTED_LANGPACK
    pack = lock.get("languagePack") or {}
    if pack.get("version") != version or pack.get("url") != url or pack.get("sha256") != sha:
        raise CheckFailed("lock 中中文语言包的版本 / URL / SHA-256 与官方 sidecar 不一致")
    try:
        upstream.validate_source_url(url, "langpack")
    except upstream.UpstreamError as exc:
        raise CheckFailed(str(exc)) from exc
    if "1.131.0" not in str(pack.get("note", "")) and "缺" not in str(pack.get("note", "")):
        raise CheckFailed("lock 中应注明语言包版本与底座不匹配、可能缺译文")

    # GitHub release 允许官方重定向；其它主机必须拒绝。
    for allowed in (
        "https://github.com/VSCodium/vscodium/releases/download/x",
        "https://objects.githubusercontent.com/x",
        "https://release-assets.githubusercontent.com/x",
        "https://github-releases.githubusercontent.com/x",
    ):
        try:
            upstream.validate_redirect_url(allowed)
        except upstream.UpstreamError as exc:
            raise CheckFailed(f"应允许 GitHub 官方重定向主机：{allowed}") from exc
    for bad in ("https://evil.example/x", "http://objects.githubusercontent.com/x"):
        try:
            upstream.validate_redirect_url(bad)
        except upstream.UpstreamError:
            pass
        else:
            raise CheckFailed(f"不应允许非官方重定向主机：{bad}")
    # 语言包：初始 URL 仍只允许 open-vsx.org，重定向额外允许官方内容 CDN。
    langpack_redirects = upstream.ALLOWED_LANGPACK_REDIRECT_HOSTS
    if "open-vsx.org" not in langpack_redirects:
        raise CheckFailed("语言包重定向应允许 open-vsx.org")
    if "openvsx.eclipsecontent.org" not in langpack_redirects:
        raise CheckFailed("语言包重定向应允许 openvsx.eclipsecontent.org")
    if "openvsx.eclipsecontent.org" in upstream.ALLOWED_REDIRECT_HOSTS:
        raise CheckFailed("Eclipse CDN 不应混入 VSCodium 的 GitHub 重定向 allowlist")
    for allowed in (
        "https://open-vsx.org/x",
        "https://open-vsx.org/api/MS-CEINTL/vscode-language-pack-zh-hans/1.131.0/file/"
        "MS-CEINTL.vscode-language-pack-zh-hans-1.131.0.vsix",
        "https://openvsx.eclipsecontent.org/MS-CEINTL/vscode-language-pack-zh-hans/1.131.0/"
        "MS-CEINTL.vscode-language-pack-zh-hans-1.131.0.vsix",
    ):
        try:
            upstream.validate_redirect_url(allowed, langpack_redirects)
        except upstream.UpstreamError as exc:
            raise CheckFailed(f"语言包重定向应允许官方主机：{allowed}") from exc
    for bad in (
        "https://evil.example/x",
        "https://openvsx.eclipsecontent.org.evil.example/x",
        "http://openvsx.eclipsecontent.org/x",
        "http://open-vsx.org/x",
    ):
        try:
            upstream.validate_redirect_url(bad, langpack_redirects)
        except upstream.UpstreamError:
            pass
        else:
            raise CheckFailed(f"语言包重定向不应允许非官方主机 / http：{bad}")


def check_supply_chain_scripts() -> None:
    for name in ("build_flux_ide.sh", "build_flux_ide_win.ps1"):
        path = SCRIPTS / name
        text = path.read_text(encoding="utf-8")
        # 注释里可以说明「不再请求 latest」，实际代码行不允许出现。
        code = "\n".join(
            line for line in text.splitlines() if not line.lstrip().startswith("#")
        )
        for banned in ("releases/latest", "language-pack-zh-hans/latest", "zh-hans/latest"):
            if banned in code:
                raise CheckFailed(f"{name} 仍在请求 latest：{banned}")
        if "flux_ide_upstream.py" not in code:
            raise CheckFailed(f"{name} 没有通过共享助手 scripts/flux_ide_upstream.py 校验上游")
        if "SHA256SUMS" not in code:
            raise CheckFailed(f"{name} 没有生成 SHA256SUMS")

    windows = (SCRIPTS / "build_flux_ide_win.ps1").read_text(encoding="utf-8")
    if "Compress-Archive" in windows:
        raise CheckFailed("Windows 打包不应使用带入时间戳的 Compress-Archive")
    shell = (SCRIPTS / "build_flux_ide.sh").read_text(encoding="utf-8")
    if "zip -qr" in shell or "-czf" in shell:
        raise CheckFailed("Linux 打包不应使用未固定元数据的 zip / tar 命令")


def check_assets() -> None:
    for size in ICON_SIZES:
        name = f"flux-ide-{size}.png"
        if not (ICONS / name).is_file():
            raise CheckFailed(f"缺少图标：{ICONS / name}")
    if not (ICONS / "flux-ide.ico").is_file():
        raise CheckFailed(f"缺少图标：{ICONS / 'flux-ide.ico'}")

    welcome = WELCOME.read_text(encoding="utf-8")
    lowered = welcome.lower()
    for banned in ("box-shadow", "linear-gradient", "radial-gradient", "text-shadow", "drop-shadow"):
        if banned in lowered:
            raise CheckFailed(f"欢迎页不应出现 {banned}")
    if "Math.random" in welcome:
        raise CheckFailed("欢迎页 nonce 不能再用 Math.random()")
    if "welcomeCore" not in welcome:
        raise CheckFailed("欢迎页应复用 src/welcomeCore.ts 的纯逻辑")

    core = WELCOME_CORE.read_text(encoding="utf-8")
    if "crypto.randomBytes" not in core:
        raise CheckFailed("welcomeCore.ts 的 nonce 必须使用 crypto.randomBytes")
    if "default-src 'none'" not in core:
        raise CheckFailed("welcomeCore.ts 必须生成 default-src 'none' 的 CSP")

    launcher = LAUNCHER.read_text(encoding="utf-8")
    if '"--locale=zh-cn"' not in launcher:
        raise CheckFailed("IdeLauncher.cs 启动参数里缺少 --locale=zh-cn")
    if "flux-ide/bin/flux-ide.exe" in launcher:
        raise CheckFailed("IdeLauncher.cs 不应再探测 flux-ide/bin/flux-ide.exe")

    pkg = load_json(PKG)
    views = pkg.get("contributes", {}).get("views", {}).get("flux", [])
    if not any(view.get("id") == "fluxWelcome" and view.get("type") == "webview" for view in views):
        raise CheckFailed("package.json 缺少 fluxWelcome webview 视图")
    commands = {item.get("command") for item in pkg.get("contributes", {}).get("commands", [])}
    if "flux.openDesktop" not in commands:
        raise CheckFailed("package.json 缺少 flux.openDesktop 命令")


def check_win32_icon_replacement() -> None:
    app_icon = (ICONS / "flux-ide.ico").read_bytes()
    with tempfile.TemporaryDirectory(prefix="flux-icon-check-") as tmp:
        directory = Path(tmp)
        (directory / "code.ico").write_bytes(b"original-code")
        (directory / "DEFAULT.ICO").write_bytes(b"original-default")
        (directory / "python.ico").write_bytes(b"python-icon")
        (directory / "javascript.ico").write_bytes(b"javascript-icon")
        (directory / "c.ico").write_bytes(b"c-icon")

        try:
            upstream.replace_win32_icons(directory, ICONS / "flux-ide.ico")
        except upstream.UpstreamError as exc:
            raise CheckFailed(str(exc)) from exc

        if (directory / "code.ico").read_bytes() != app_icon:
            raise CheckFailed("code.ico 未被替换为应用主图标")
        if (directory / "DEFAULT.ICO").read_bytes() != app_icon:
            raise CheckFailed("DEFAULT.ICO 未被大小写不敏感地替换为应用主图标")
        if (directory / "flux-ide.ico").read_bytes() != app_icon:
            raise CheckFailed("flux-ide.ico 未写入资源目录")
        for name, payload in (
            ("python.ico", b"python-icon"),
            ("javascript.ico", b"javascript-icon"),
            ("c.ico", b"c-icon"),
        ):
            if (directory / name).read_bytes() != payload:
                raise CheckFailed(f"{name} 不应被覆盖为应用图标")


def _find_product(artifact: Path) -> Path:
    preferred = (
        artifact / "flux-ide/resources/app/product.json",
        artifact / "resources/app/product.json",
        artifact / "product.json",
    )
    for path in preferred:
        if path.is_file():
            return path
    matches = sorted(artifact.rglob("product.json"))
    if matches:
        return matches[0]
    raise CheckFailed(f"产物中找不到 product.json：{artifact}")


def check_artifact(artifact: Path) -> None:
    if not artifact.is_dir():
        raise CheckFailed(f"--artifact 目录不存在：{artifact}")

    product = _find_product(artifact)
    data = load_json(product)
    if not isinstance(data, dict):
        raise CheckFailed(f"产物 product.json 顶层不是对象：{product}")
    for key in brand_mod.FORBIDDEN_KEYS:
        if key in data:
            raise CheckFailed(f"产物 product.json 仍保留 {key}")
    if "updateUrl" in data:
        try:
            brand_mod.validate_update_url(str(data["updateUrl"]))
        except ValueError as exc:
            raise CheckFailed(f"产物 product.json 的 updateUrl 不可信：{exc}") from exc

    serialized = json.dumps(data, ensure_ascii=False).lower()
    for domain in FORBIDDEN_DOMAINS:
        if domain in serialized:
            raise CheckFailed(f"产物 product.json 仍含被禁域名：{domain}")

    app_icon = (ICONS / "flux-ide.ico").read_bytes()
    app_names = set(upstream.APP_ICON_NAMES) | {upstream.FLUX_ICON_NAME}
    win_dirs = [path for path in artifact.rglob("win32") if path.is_dir()]
    for directory in win_dirs:
        for icon in directory.glob("*.ico"):
            lowered = icon.name.lower()
            payload = icon.read_bytes()
            if lowered in app_names:
                if lowered != upstream.FLUX_ICON_NAME and payload != app_icon:
                    raise CheckFailed(f"应用主图标未被替换：{icon}")
                continue
            if payload == app_icon:
                raise CheckFailed(f"文件类型图标被错误覆盖为应用图标：{icon}")

    for exe in artifact.rglob("flux-ide.exe"):
        if exe.parent.name.lower() == "bin":
            raise CheckFailed(f"产物不应再包含 bin/flux-ide.exe 副本：{exe}")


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


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description="校验 Flux IDE 品牌化与供应链约定")
    parser.add_argument(
        "--artifact",
        default=None,
        help="解压后的 Flux IDE 产物目录；额外复查 product.json / 图标 / bin 副本",
    )
    args = parser.parse_args(argv)

    # 7.3 的测试桩：使用真实 VSCodium product.json 的字段形状与大小写变体，
    # 但不整文件拷贝官方产物。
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
        "downloadUrl": "https://github.com/VSCodium/vscodium/releases",
        "serverDownloadUrlTemplate": (
            "https://github.com/VSCodium/vscodium/releases/download/1.143.17232/"
            "vscodium-reh-${os}-${arch}-1.143.17232.tar.gz"
        ),
        "extensionAllowedBadgeProviders": [
            "marketplace.visualstudio.com",
            "visualstudio.com",
            "open-vsx.org",
            "badgen.net",
        ],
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
        print("[通过] 品牌化脚本（身份 / 去痕 / 数组过滤 / 更新通道 / Open VSX / 幂等）")
        check_upstream_lock()
        print("[通过] 上游 lock（VSCodium / 中文语言包版本与 SHA-256）")
        check_supply_chain_scripts()
        print("[通过] 构建脚本不再请求 latest、统一走供应链助手与 SHA256SUMS")
        check_assets()
        print("[通过] 图标、欢迎页、IdeLauncher 约定")
        check_win32_icon_replacement()
        print("[通过] win32 只替换应用主图标，保留文件类型图标")
        if args.artifact:
            check_artifact(Path(args.artifact))
            print(f"[通过] 解压产物复检：{args.artifact}")
    except CheckFailed as exc:
        print(f"[失败] {exc}", file=sys.stderr)
        return 1

    print("Flux IDE 品牌化校验全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env bash
# 组装 Flux IDE：VSCodium 底座 + Flux 扩展预装。
#
# 用法:
#   bash scripts/build_flux_ide.sh [linux-x64|linux-arm64|win32-x64]
#   VSCODIUM_TARBALL=/path/vscodium.tar.gz bash scripts/build_flux_ide.sh linux-x64       # 本地 Linux 包，不联网
#   VSCODIUM_ARCHIVE=/path/vscodium-win32-x64.zip bash scripts/build_flux_ide.sh win32-x64 # 本地 Windows 包，不联网
#
# 产物: apps/vscode-extension/release/flux-ide-<rid>.tar.gz（Linux）/ flux-ide-<rid>.zip（Windows）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EXT="$ROOT/apps/vscode-extension"
RID="${1:-linux-x64}"
WORK="$ROOT/build/flux-ide-$RID"
STAGE="$WORK/flux-ide"
RELEASE="$EXT/release"
VSIX="$EXT/flux-vscode-0.1.0.vsix"
VSCODIUM_TAG=1.143.17232

case "$RID" in
  linux-x64|linux-arm64) ASSET="$RID"; ARCHIVE="tar.gz" ;;
  win32-x64) ASSET="$RID"; ARCHIVE="zip" ;;
  *) echo "不支持的平台: $RID（只交付 linux-x64 / linux-arm64 / win32-x64）" >&2; exit 1 ;;
esac

echo "== 1/5 构建扩展 =="
cd "$EXT"
npm ci --no-audit --no-fund
npm run build
npm run package

echo "== 2/5 准备 VSCodium 底座 =="
rm -rf "$STAGE"
mkdir -p "$STAGE"
SRC="${VSCODIUM_ARCHIVE:-${VSCODIUM_TARBALL:-}}"
if [ -z "$SRC" ]; then
  NAME="VSCodium-$ASSET-$VSCODIUM_TAG.$ARCHIVE"
  URL="https://github.com/VSCodium/vscodium/releases/download/$VSCODIUM_TAG/$NAME"
  echo "下载 $URL"
  curl -fsSL --retry 2 "$URL" -o "$WORK/$NAME"
  curl -fsSL --retry 2 "$URL.sha256" -o "$WORK/$NAME.sha256"
  (cd "$WORK" && sha256sum -c "$NAME.sha256")
  SRC="$WORK/$NAME"
else
  echo "使用本地底座包: $SRC"
fi
if [ "$ARCHIVE" = "zip" ]; then
  unzip -q "$SRC" -d "$STAGE"
else
  tar -xzf "$SRC" -C "$STAGE" --strip-components=1
fi

echo "== 3/5 预装扩展 =="
mkdir -p "$WORK/user-data"
if [ "$ARCHIVE" = "zip" ]; then
  # Linux 无法执行 Windows 版 codium，直接把 vsix 解包进 extensions 目录，
  # Windows 首次启动时会扫描并登记该扩展。
  rm -rf "$WORK/vsix-unpack"
  mkdir -p "$WORK/vsix-unpack" "$STAGE/extensions/flux.flux-vscode-0.1.0"
  unzip -q "$VSIX" "extension/*" -d "$WORK/vsix-unpack"
  cp -a "$WORK/vsix-unpack/extension/." "$STAGE/extensions/flux.flux-vscode-0.1.0/"
else
  mkdir -p "$WORK/extensions"
  "$STAGE/bin/codium" \
    --no-sandbox \
    --user-data-dir "$WORK/user-data" \
    --extensions-dir "$WORK/extensions" \
    --install-extension "$VSIX" --force
  rm -rf "$STAGE/extensions"
  cp -r "$WORK/extensions" "$STAGE/extensions"
fi

echo "== 4/5 品牌化 =="
for icon in out/media/vscode-icon.svg out/media/code-icon.svg out/vs/workbench/browser/media/code-icon.svg; do
  path="$STAGE/resources/app/$icon"
  if [ -f "$path" ]; then
    cp "$ROOT/apps/web-dashboard/public/brand/flux-mark.svg" "$path"
  fi
done
PRODUCT="$STAGE/product.json"
if [ ! -f "$PRODUCT" ]; then
  PRODUCT="$STAGE/resources/app/product.json"
fi
python3 - "$PRODUCT" "$ARCHIVE" <<'PY'
import json, sys
path, archive = sys.argv[1], sys.argv[2]
with open(path) as fh:
    data = json.load(fh)
data["nameShort"] = "Flux IDE"
data["nameLong"] = "Flux IDE"
data["applicationName"] = "flux-ide"
data["dataFolderName"] = ".flux-ide"
if archive == "tar.gz":
    data["linuxIconName"] = "flux-ide"

# 开箱即用的 Flux 外观：默认 Flux Dark 主题 + 字号/行高/连字等配色与排版
defaults = data.setdefault("configurationDefaults", {})
defaults.update(
    {
        "workbench.colorTheme": "Flux Dark",
        "workbench.preferredDarkColorTheme": "Flux Dark",
        "workbench.preferredLightColorTheme": "Flux Dark",
        "window.autoDetectColorScheme": False,
        "window.autoDetectHighContrast": False,
        "workbench.startupEditor": "none",
        "workbench.tips.enabled": False,
        "workbench.editor.tabSizing": "shrink",
        "workbench.tree.indent": 14,
        "workbench.tree.renderIndentGuides": "onHover",
        "editor.fontFamily": "'JetBrains Mono', 'SF Mono', 'Cascadia Code', Menlo, Consolas, 'Noto Sans Mono CJK SC', monospace",
        "editor.fontSize": 13,
        "editor.fontLigatures": True,
        "editor.lineHeight": 1.7,
        "editor.letterSpacing": 0.2,
        "editor.cursorBlinking": "smooth",
        "editor.cursorSmoothCaretAnimation": "on",
        "editor.smoothScrolling": True,
        "editor.padding.top": 12,
        "editor.padding.bottom": 12,
        "editor.bracketPairColorization.enabled": True,
        "editor.guides.bracketPairs": "active",
        "editor.stickyScroll.enabled": True,
        "editor.inlineSuggest.enabled": True,
        "terminal.integrated.fontFamily": "'JetBrains Mono', 'SF Mono', Menlo, Consolas, monospace",
        "terminal.integrated.fontSize": 12,
        "terminal.integrated.lineHeight": 1.35,
    }
)
with open(path, "w") as fh:
    json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
print("product.json 已改为 Flux IDE")
PY
if [ "$ARCHIVE" = "zip" ]; then
  BRAND="$ROOT/apps/desktop/resources/icons"
  cp "$BRAND/flux.ico" "$STAGE/resources/app/resources/win32/code.ico"
  node "$ROOT/scripts/brand-windows-ide.mjs" "$STAGE/VSCodium.exe" "$BRAND/flux.ico"
  cat > "$STAGE/bin/flux-ide.cmd" <<'CMD'
@echo off
setlocal
set VSCODE_DEV=
"%~dp0..\VSCodium.exe" %*
endlocal
CMD
else
  cp "$ROOT/apps/desktop/resources/icons/flux.png" "$STAGE/resources/app/resources/linux/code.png"
  ln -sf ../codium "$STAGE/bin/flux-ide"
fi

echo "== 5/5 打包 =="
mkdir -p "$RELEASE"
if [ "$ARCHIVE" = "zip" ]; then
  rm -f "$RELEASE/flux-ide-$RID.zip"
  (cd "$WORK" && zip -qr "$RELEASE/flux-ide-$RID.zip" flux-ide)
  echo "已生成 $RELEASE/flux-ide-$RID.zip"
  echo "运行: 解压后双击 flux-ide\\bin\\flux-ide.cmd（或 VSCodium.exe）"
else
  tar -C "$WORK" -czf "$RELEASE/flux-ide-$RID.tar.gz" flux-ide
  echo "已生成 $RELEASE/flux-ide-$RID.tar.gz"
  echo "运行: tar -xzf flux-ide-$RID.tar.gz && ./flux-ide/bin/flux-ide"
fi

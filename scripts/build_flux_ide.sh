#!/usr/bin/env bash
# 组装 Flux IDE：VSCodium 底座 + Flux 扩展 + 中文语言包 + Flux 品牌化。
#
# 用法:
#   bash scripts/build_flux_ide.sh [linux-x64|linux-arm64|win32-x64]
#   VSCODIUM_TARBALL=/path/vscodium.tar.gz bash scripts/build_flux_ide.sh linux-x64       # 本地 Linux 包，不联网
#   VSCODIUM_ARCHIVE=/path/vscodium-win32-x64.zip bash scripts/build_flux_ide.sh win32-x64 # 本地 Windows 包，不联网
#   VSCODE_LANGUAGE_PACK_VSIX=/path/langpack.vsix ...                                     # 离线中文语言包
#
# 产物: apps/vscode-extension/release/flux-ide-<rid>.tar.gz（Linux）/ flux-ide-<rid>.zip（Windows）
#
# 目录契约（与 apps/desktop-avalonia/Services/IdeLauncher.cs 对齐）:
#   flux-ide/VSCodium.exe              # Windows 主程序，保留文件名
#   flux-ide/bin/flux-ide.exe          # Windows 可执行入口（VSCodium.exe 的副本）
#   flux-ide/bin/flux-ide.cmd          # Windows 手工启动入口（带 --locale=zh-cn）
#   flux-ide/bin/flux-ide              # Linux 包装脚本（带 --locale=zh-cn）
#   flux-ide/resources/app/product.json # 已品牌化
#   flux-ide/extensions/               # Flux 扩展 + 中文语言包
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EXT="$ROOT/apps/vscode-extension"
RID="${1:-linux-x64}"
WORK="$ROOT/build/flux-ide-$RID"
STAGE="$WORK/flux-ide"
RELEASE="$EXT/release"
VSIX="$EXT/flux-vscode-0.1.0.vsix"
ICONS="$EXT/media/icons"
DEFAULTS="$ROOT/scripts/flux_ide_defaults.json"
BRAND="$ROOT/scripts/brand_flux_ide_product.py"
LANGPACK_ID="MS-CEINTL.vscode-language-pack-zh-hans"
LANGPACK_API="https://open-vsx.org/api/MS-CEINTL/vscode-language-pack-zh-hans/latest"

case "$RID" in
  linux-x64|linux-arm64) ASSET="$RID"; ARCHIVE="tar.gz"; PLATFORM="linux" ;;
  win32-x64) ASSET="$RID"; ARCHIVE="zip"; PLATFORM="win32" ;;
  *) echo "不支持的平台: $RID（只交付 linux-x64 / linux-arm64 / win32-x64）" >&2; exit 1 ;;
esac

fail() {
  echo "错误：$*" >&2
  exit 1
}

echo "== 1/7 构建扩展 =="
cd "$EXT"
npm ci --no-audit --no-fund
npm run build
npm run package

echo "== 2/7 准备 VSCodium 底座 =="
rm -rf "$STAGE"
mkdir -p "$STAGE"
SRC="${VSCODIUM_ARCHIVE:-${VSCODIUM_TARBALL:-}}"
if [ -n "$SRC" ]; then
  [ -f "$SRC" ] || fail "本地底座包不存在：$SRC"
  echo "使用本地底座包: $SRC"
  if [ "$ARCHIVE" = "zip" ]; then
    unzip -q "$SRC" -d "$STAGE"
  else
    tar -xzf "$SRC" -C "$STAGE" --strip-components=1
  fi
elif [ "$ARCHIVE" = "zip" ]; then
  TAG="$(curl -fsSL https://api.github.com/repos/VSCodium/vscodium/releases/latest \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')" \
    || fail "获取 VSCodium 最新版本失败，请检查网络或用 VSCODIUM_ARCHIVE 指定本地包"
  URL="https://github.com/VSCodium/vscodium/releases/download/$TAG/VSCodium-$ASSET-$TAG.zip"
  echo "下载 $URL"
  curl -fL "$URL" -o "$WORK/vscodium-$RID.zip" || fail "下载 VSCodium 失败：$URL"
  unzip -q "$WORK/vscodium-$RID.zip" -d "$STAGE"
else
  URL="https://github.com/VSCodium/vscodium/releases/latest/download/VSCodium-$ASSET.tar.gz"
  echo "下载 $URL"
  curl -fL "$URL" | tar -xz -C "$STAGE" --strip-components=1 \
    || fail "下载或解压 VSCodium 失败：$URL"
fi

# Windows 的 zip 可能自带一层顶层目录（VSCodium-win32-x64-<tag>/），统一摊平。
normalize_stage() {
  if [ -e "$STAGE/bin/codium" ] || [ -e "$STAGE/VSCodium.exe" ]; then
    return
  fi
  local entries=("$STAGE"/*)
  if [ "${#entries[@]}" -eq 1 ] && [ -d "${entries[0]}" ]; then
    local inner="${entries[0]}"
    shopt -s dotglob nullglob
    mv "$inner"/* "$STAGE"/
    rmdir "$inner"
    shopt -u dotglob nullglob
    echo "已摊平底座顶层目录: $(basename "$inner")"
  fi
}
normalize_stage

if [ "$ARCHIVE" = "zip" ] && [ ! -e "$STAGE/VSCodium.exe" ]; then
  fail "VSCodium 底座解压后找不到 VSCodium.exe"
fi
if [ "$ARCHIVE" = "tar.gz" ] && [ ! -e "$STAGE/bin/codium" ]; then
  fail "VSCodium 底座解压后找不到 bin/codium"
fi

echo "== 3/7 准备中文语言包（Open VSX） =="
LANGPACK="${VSCODE_LANGUAGE_PACK_VSIX:-}"
if [ -z "$LANGPACK" ]; then
  LANGPACK="$WORK/vscode-language-pack-zh-hans.vsix"
  if [ ! -f "$LANGPACK" ]; then
    META="$WORK/langpack.json"
    echo "从 Open VSX 获取中文语言包: $LANGPACK_ID"
    curl -fsSL "$LANGPACK_API" -o "$META" \
      || fail "下载中文语言包元数据失败（Open VSX）：$LANGPACK_API；可设置 VSCODE_LANGUAGE_PACK_VSIX 指定本地 vsix"
    DOWNLOAD_URL="$(python3 - "$META" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    meta = json.load(fh)
print((meta.get("files") or {}).get("download") or "")
PY
)"
    [ -n "$DOWNLOAD_URL" ] || fail "Open VSX 元数据里没有中文语言包下载地址"
    echo "下载 $DOWNLOAD_URL"
    curl -fL "$DOWNLOAD_URL" -o "$LANGPACK" \
      || fail "下载中文语言包失败：$DOWNLOAD_URL；可设置 VSCODE_LANGUAGE_PACK_VSIX 指定本地 vsix"
  fi
fi
[ -f "$LANGPACK" ] || fail "中文语言包 vsix 不存在：$LANGPACK"

LANGPACK_VERSION="$(unzip -p "$LANGPACK" extension/package.json \
  | python3 -c 'import json,sys; print(json.load(sys.stdin).get("version", "0.0.0"))')" \
  || fail "读取中文语言包版本失败：$LANGPACK"

echo "== 4/7 预装扩展 =="
mkdir -p "$WORK/user-data"
if [ "$ARCHIVE" = "zip" ]; then
  # Linux 上无法执行 Windows 版 codium，直接把 vsix 解包进 extensions 目录，
  # Windows 首次启动时会扫描并登记这些扩展。
  unpack_vsix() {
    local vsix="$1" dest="$2" tmp="$3"
    rm -rf "$tmp"
    mkdir -p "$tmp" "$dest"
    unzip -q "$vsix" "extension/*" -d "$tmp" || fail "解包 vsix 失败：$vsix"
    cp -a "$tmp/extension/." "$dest/"
  }
  unpack_vsix "$VSIX" "$STAGE/extensions/flux.flux-vscode-0.1.0" "$WORK/vsix-unpack"
  unpack_vsix "$LANGPACK" \
    "$STAGE/extensions/ms-ceintl.vscode-language-pack-zh-hans-$LANGPACK_VERSION" \
    "$WORK/vsix-unpack-lang"
  echo "已预装 Flux 扩展与中文语言包（$LANGPACK_VERSION）"
else
  mkdir -p "$WORK/extensions"
  "$STAGE/bin/codium" \
    --no-sandbox \
    --user-data-dir "$WORK/user-data" \
    --extensions-dir "$WORK/extensions" \
    --install-extension "$VSIX" --force
  "$STAGE/bin/codium" \
    --no-sandbox \
    --user-data-dir "$WORK/user-data" \
    --extensions-dir "$WORK/extensions" \
    --install-extension "$LANGPACK" --force
  rm -rf "$STAGE/extensions"
  cp -r "$WORK/extensions" "$STAGE/extensions"
  echo "已预装 Flux 扩展与中文语言包（$LANGPACK_VERSION）"
fi

echo "== 5/7 品牌化 product.json =="
PRODUCT="$STAGE/resources/app/product.json"
if [ ! -f "$PRODUCT" ]; then
  PRODUCT="$STAGE/product.json"
fi
[ -f "$PRODUCT" ] || fail "在底座里找不到 product.json"
python3 "$BRAND" "$PRODUCT" --platform "$PLATFORM" --defaults "$DEFAULTS"

echo "== 6/7 替换图标并写入启动入口 =="
replace_icons() {
  local file base
  # Windows .ico
  for dir in "$STAGE/resources/app/resources/win32" "$STAGE/resources/win32"; do
    [ -d "$dir" ] || continue
    while IFS= read -r -d '' file; do
      cp "$ICONS/flux-ide.ico" "$file"
    done < <(find "$dir" -maxdepth 1 -type f -name '*.ico' -print0)
    cp "$ICONS/flux-ide.ico" "$dir/flux-ide.ico"
  done

  # Linux png / svg
  for dir in "$STAGE/resources/app/resources/linux" "$STAGE/resources/linux"; do
    [ -d "$dir" ] || continue
    while IFS= read -r -d '' file; do
      base="$(basename "$file")"
      case "$base" in
        *16*) cp "$ICONS/flux-ide-16.png" "$file" ;;
        *24*) cp "$ICONS/flux-ide-24.png" "$file" ;;
        *32*) cp "$ICONS/flux-ide-32.png" "$file" ;;
        *48*) cp "$ICONS/flux-ide-48.png" "$file" ;;
        *64*) cp "$ICONS/flux-ide-64.png" "$file" ;;
        *128*) cp "$ICONS/flux-ide-128.png" "$file" ;;
        *256*) cp "$ICONS/flux-ide-256.png" "$file" ;;
        *) cp "$ICONS/flux-ide-512.png" "$file" ;;
      esac
    done < <(find "$dir" -maxdepth 1 -type f -name '*.png' -print0)
    while IFS= read -r -d '' file; do
      cp "$EXT/media/flux.svg" "$file"
    done < <(find "$dir" -maxdepth 1 -type f -name '*.svg' -print0)
    cp "$ICONS/flux-ide-512.png" "$dir/flux-ide.png"
  done

  cp "$ICONS/flux-ide-512.png" "$STAGE/flux-ide.png"
}
replace_icons

mkdir -p "$STAGE/bin"
if [ "$ARCHIVE" = "zip" ]; then
  # IdeLauncher 直接探测 bin/flux-ide.exe，必须是真实可执行文件（复制 Electron 主程序）。
  cp "$STAGE/VSCodium.exe" "$STAGE/bin/flux-ide.exe"
  cat > "$STAGE/bin/flux-ide.cmd" <<'CMD'
@echo off
setlocal
set VSCODE_DEV=
"%~dp0..\VSCodium.exe" --locale=zh-cn %*
endlocal
CMD
  echo "已写入 bin/flux-ide.exe 与 bin/flux-ide.cmd"
else
  # IdeLauncher 探测 bin/flux-ide 与 bin/codium；包装脚本带 --locale=zh-cn。
  cat > "$STAGE/bin/flux-ide" <<'SH'
#!/usr/bin/env bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -x "$HERE/codium" ]; then
  exec "$HERE/codium" --locale=zh-cn "$@"
fi
exec "$HERE/../codium" --locale=zh-cn "$@"
SH
  chmod +x "$STAGE/bin/flux-ide"
  echo "已写入 bin/flux-ide 包装脚本"
fi

echo "== 7/7 打包 =="
mkdir -p "$RELEASE"
if [ "$ARCHIVE" = "zip" ]; then
  OUT="$RELEASE/flux-ide-$RID.zip"
  rm -f "$OUT"
  if command -v zip >/dev/null 2>&1; then
    (cd "$WORK" && zip -qr "$OUT" flux-ide)
  else
    python3 - "$STAGE" "$OUT" <<'PY'
import os, sys, zipfile
stage, out = sys.argv[1], sys.argv[2]
base = os.path.dirname(stage)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
    for root, _dirs, files in os.walk(stage):
        for name in files:
            path = os.path.join(root, name)
            zf.write(path, os.path.relpath(path, base))
PY
  fi
  echo "已生成 $OUT"
  echo "运行: 解压后双击 flux-ide\\bin\\flux-ide.cmd（或 VSCodium.exe）"
else
  OUT="$RELEASE/flux-ide-$RID.tar.gz"
  tar -C "$WORK" -czf "$OUT" flux-ide
  echo "已生成 $OUT"
  echo "运行: tar -xzf flux-ide-$RID.tar.gz && ./flux-ide/bin/flux-ide"
fi

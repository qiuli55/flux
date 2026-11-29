#!/usr/bin/env bash
# 组装 Flux IDE：VSCodium 底座 + Flux 扩展 + 中文语言包 + Flux 品牌化。
#
# 用法:
#   bash scripts/build_flux_ide.sh [linux-x64|linux-arm64|win32-x64]
#   VSCODIUM_TARBALL=/path/vscodium.tar.gz bash scripts/build_flux_ide.sh linux-x64       # 本地 Linux 包，不联网
#   VSCODIUM_ARCHIVE=/path/vscodium-win32-x64.zip bash scripts/build_flux_ide.sh win32-x64 # 本地 Windows 包，不联网
#   VSCODE_LANGUAGE_PACK_VSIX=/path/langpack.vsix ...                                     # 离线中文语言包
#   FLUX_IDE_UPDATE_URL=https://updates.example/flux-ide bash scripts/build_flux_ide.sh ... # 可选，可信 HTTPS 更新源
#
# 供应链:
#   版本 / 下载地址 / SHA-256 全部来自 scripts/flux_ide_upstream_lock.json，
#   由 scripts/flux_ide_upstream.py 统一下载、校验、稳定打包并生成 SHA256SUMS。
#   不再请求 GitHub releases/latest 或 Open VSX /latest。
#
# 产物:
#   apps/vscode-extension/release/flux-ide-<rid>.tar.gz（Linux）/ flux-ide-<rid>.zip（Windows）
#   apps/vscode-extension/release/flux-ide-<rid>.SHA256SUMS
#
# 目录契约（与 apps/desktop-avalonia/Services/IdeLauncher.cs 对齐）:
#   flux-ide/VSCodium.exe              # Windows 主程序，保留文件名（IdeLauncher 第一候选）
#   flux-ide/bin/flux-ide.cmd          # Windows 手工启动入口（带 --locale=zh-cn）
#   flux-ide/bin/flux-ide              # Linux 包装脚本（带 --locale=zh-cn）
#   flux-ide/resources/app/product.json # 已品牌化
#   flux-ide/extensions/               # Flux 扩展 + 中文语言包
#
# 注意：CI 构建产物未签名，仅供内测验收，不可直接作为正式发行包外发。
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
UPSTREAM="$ROOT/scripts/flux_ide_upstream.py"
PYTHON="${PYTHON:-python3}"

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
VERSION="$("$PYTHON" "$UPSTREAM" resolve --rid "$RID" --field version)" \
  || fail "读取上游 lock 失败"
URL="$("$PYTHON" "$UPSTREAM" resolve --rid "$RID" --field url)" \
  || fail "读取上游 lock 失败"
echo "VSCodium $VERSION（$RID）"

rm -rf "$STAGE"
mkdir -p "$STAGE"
SRC="${VSCODIUM_ARCHIVE:-${VSCODIUM_TARBALL:-}}"
if [ -n "$SRC" ]; then
  [ -f "$SRC" ] || fail "本地底座包不存在：$SRC"
  echo "使用本地底座包: $SRC"
  "$PYTHON" "$UPSTREAM" verify --rid "$RID" --file "$SRC" \
    || fail "本地底座包 SHA-256 校验失败：$SRC"
  if [ "$ARCHIVE" = "zip" ]; then
    unzip -q "$SRC" -d "$STAGE"
  else
    tar -xzf "$SRC" -C "$STAGE" --strip-components=1
  fi
else
  ARCHIVE_PATH="$WORK/vscodium-$RID.$ARCHIVE"
  "$PYTHON" "$UPSTREAM" download --rid "$RID" --out "$ARCHIVE_PATH" \
    || fail "下载或校验 VSCodium 失败：$URL"
  if [ "$ARCHIVE" = "zip" ]; then
    unzip -q "$ARCHIVE_PATH" -d "$STAGE"
  else
    tar -xzf "$ARCHIVE_PATH" -C "$STAGE" --strip-components=1
  fi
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
LANGPACK_VERSION_LOCK="$("$PYTHON" "$UPSTREAM" resolve --langpack --field version)" \
  || fail "读取语言包 lock 失败"
LANGPACK_URL="$("$PYTHON" "$UPSTREAM" resolve --langpack --field url)" \
  || fail "读取语言包 lock 失败"
echo "中文语言包 $LANGPACK_VERSION_LOCK（注意：Open VSX 暂无 1.143 匹配包，可能缺部分译文）"

LANGPACK="${VSCODE_LANGUAGE_PACK_VSIX:-}"
if [ -z "$LANGPACK" ]; then
  LANGPACK="$WORK/vscode-language-pack-zh-hans.vsix"
  if [ ! -f "$LANGPACK" ]; then
    "$PYTHON" "$UPSTREAM" download --langpack --out "$LANGPACK" \
      || fail "下载或校验中文语言包失败：$LANGPACK_URL；可设置 VSCODE_LANGUAGE_PACK_VSIX 指定本地 vsix"
  fi
else
  "$PYTHON" "$UPSTREAM" verify --langpack --file "$LANGPACK" \
    || fail "本地中文语言包 SHA-256 校验失败：$LANGPACK"
fi
[ -f "$LANGPACK" ] || fail "中文语言包 vsix 不存在：$LANGPACK"

LANGPACK_VERSION="$(unzip -p "$LANGPACK" extension/package.json \
  | "$PYTHON" -c 'import json,sys; print(json.load(sys.stdin).get("version", "0.0.0"))')" \
  || fail "读取中文语言包版本失败：$LANGPACK"
if [ "$LANGPACK_VERSION" != "$LANGPACK_VERSION_LOCK" ]; then
  fail "中文语言包版本与 lock 不一致：lock=$LANGPACK_VERSION_LOCK 实际=$LANGPACK_VERSION"
fi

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
BRAND_ARGS=(--platform "$PLATFORM" --defaults "$DEFAULTS")
if [ -n "${FLUX_IDE_UPDATE_URL:-}" ]; then
  # 只有显式配置时才写入 updateUrl；品牌化脚本会校验必须是可信 HTTPS 地址。
  BRAND_ARGS+=(--update-url "$FLUX_IDE_UPDATE_URL")
  echo "更新通道: $FLUX_IDE_UPDATE_URL"
else
  echo "更新通道: 手动更新（未配置 FLUX_IDE_UPDATE_URL，不写 updateUrl）"
fi
"$PYTHON" "$BRAND" "$PRODUCT" "${BRAND_ARGS[@]}" || fail "product.json 品牌化失败"

echo "== 6/7 替换图标并写入启动入口 =="
# Windows：只替换应用主图标（code.ico / default.ico）并另放 flux-ide.ico，
# 保留 python.ico / javascript.ico / c.ico 等文件类型图标。
for dir in "$STAGE/resources/app/resources/win32" "$STAGE/resources/win32"; do
  [ -d "$dir" ] || continue
  "$PYTHON" "$UPSTREAM" replace-win32-icons --dir "$dir" --icon "$ICONS/flux-ide.ico" \
    || fail "替换 win32 应用主图标失败：$dir"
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

mkdir -p "$STAGE/bin"
if [ "$ARCHIVE" = "zip" ]; then
  # 不再复制 bin/flux-ide.exe：它是缺少 resources/ 与 ffmpeg.dll 的主程序副本。
  # 手工入口只保留 flux-ide.cmd，IdeLauncher 直接探测 flux-ide/VSCodium.exe。
  cat > "$STAGE/bin/flux-ide.cmd" <<'CMD'
@echo off
setlocal
set VSCODE_DEV=
"%~dp0..\VSCodium.exe" --locale=zh-cn %*
endlocal
CMD
  echo "已写入 bin/flux-ide.cmd"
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

echo "== 7/7 打包（固定条目顺序 / 时间戳） =="
if [ -n "${FLUX_IDE_SIGNING_CERT:-}" ] || [ -n "${FLUX_IDE_SIGNING_KEY:-}" ]; then
  echo "检测到 FLUX_IDE_SIGNING_CERT / FLUX_IDE_SIGNING_KEY；当前阶段尚未实现自动签名，产物仍未签名。"
else
  echo "未配置签名证书，跳过签名（CI 产物未签名，仅供内测验收，不可外发）。"
fi
mkdir -p "$RELEASE"
if [ "$ARCHIVE" = "zip" ]; then
  OUT="$RELEASE/flux-ide-$RID.zip"
  "$PYTHON" "$UPSTREAM" pack --format zip --stage "$STAGE" --out "$OUT" \
    || fail "打包 zip 失败"
  echo "运行: 解压后双击 flux-ide\\bin\\flux-ide.cmd（或 VSCodium.exe）"
else
  OUT="$RELEASE/flux-ide-$RID.tar.gz"
  "$PYTHON" "$UPSTREAM" pack --format tar.gz --stage "$STAGE" --out "$OUT" \
    || fail "打包 tar.gz 失败"
  echo "运行: tar -xzf flux-ide-$RID.tar.gz && ./flux-ide/bin/flux-ide"
fi
SUMS="$RELEASE/flux-ide-$RID.SHA256SUMS"
"$PYTHON" "$UPSTREAM" sums --file "$OUT" --out "$SUMS" || fail "生成 SHA256SUMS 失败"
echo "已生成 $OUT 与 $SUMS（CI 产物未签名，仅供内测验收）"

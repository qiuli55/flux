#!/usr/bin/env bash
# Stage the Code - OSS web host and workspace extension for the Electron installer.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET="${1:?Usage: build_flux_ide_web.sh <linux-x64|linux-arm64|win32-x64|darwin-x64|darwin-arm64>}"
case "$TARGET" in linux-x64|linux-arm64|win32-x64|darwin-x64|darwin-arm64) ;; *) exit 2 ;; esac
VERSION=1.143.17232
NAME="vscodium-reh-web-$TARGET-$VERSION.tar.gz"
EXT="$ROOT/apps/vscode-extension"
DEST="$ROOT/apps/desktop/runtime/ide-web"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/flux-ide-web.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

SOURCE="${VSCODIUM_WEB_ARCHIVE:-}"
if [ -z "$SOURCE" ]; then
  URL="https://github.com/VSCodium/vscodium/releases/download/$VERSION/$NAME"
  curl -fsSL --retry 2 "$URL" -o "$WORK/$NAME"
  curl -fsSL --retry 2 "$URL.sha256" -o "$WORK/$NAME.sha256"
  (
    cd "$WORK"
    if command -v sha256sum >/dev/null; then
      sha256sum -c "$NAME.sha256"
    else
      shasum -a 256 -c "$NAME.sha256"
    fi
  )
  SOURCE="$WORK/$NAME"
fi
mkdir "$WORK/runtime"
tar -xzf "$SOURCE" -C "$WORK/runtime" --strip-components=1

npm --prefix "$EXT" ci --no-audit --no-fund
npm --prefix "$EXT" run build
npm --prefix "$EXT" run package
if command -v unzip >/dev/null; then
  unzip -q "$EXT/flux-vscode-0.1.0.vsix" 'extension/*' -d "$WORK"
else
  python -m zipfile -e "$EXT/flux-vscode-0.1.0.vsix" "$WORK"
fi
mv "$WORK/extension" "$WORK/runtime/extensions/flux.flux-vscode"
cp "$ROOT/apps/desktop/resources/icons/flux.ico" "$WORK/runtime/resources/server/favicon.ico"
cp "$ROOT/apps/desktop/resources/icons/flux.png" "$WORK/runtime/resources/server/code-192.png"
cp "$ROOT/apps/desktop/resources/icons/flux.png" "$WORK/runtime/resources/server/code-512.png"
for icon in out/media/code-icon.svg out/vs/workbench/browser/media/code-icon.svg; do
  cp "$ROOT/apps/web-dashboard/public/brand/flux-mark.svg" "$WORK/runtime/$icon"
done
node --input-type=module - "$WORK/runtime" <<'JS'
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
const root = process.argv[2];
const productPath = join(root, "product.json");
const product = JSON.parse(readFileSync(productPath, "utf8"));
product.nameShort = product.nameLong = "Flux IDE";
writeFileSync(productPath, JSON.stringify(product));
const manifestPath = join(root, "extensions/flux.flux-vscode/package.json");
const manifest = JSON.parse(readFileSync(manifestPath, "utf8"));
Object.assign(manifest.contributes.configurationDefaults, {
  "workbench.colorTheme": "Flux Paper",
  "workbench.editor.useModal": "off",
  "workbench.secondarySideBar.defaultVisibility": "hidden",
});
writeFileSync(manifestPath, JSON.stringify(manifest));
JS
mkdir -p "$(dirname "$DEST")"
rm -rf "$DEST"
mv "$WORK/runtime" "$DEST"
echo "Code - OSS runtime staged at $DEST"

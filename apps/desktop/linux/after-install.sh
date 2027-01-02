#!/bin/sh
set -e

APP_DIR="/opt/Flux"
EXEC_NAME="flux-desktop"

# Link the executable onto PATH (replaces electron-builder's default after-install symlink).
if [ -x "${APP_DIR}/${EXEC_NAME}" ]; then
  ln -sf "${APP_DIR}/${EXEC_NAME}" "/usr/bin/${EXEC_NAME}"
fi

# Ensure Electron's SUID chrome-sandbox has root ownership and mode 4755 so the
# app launches cleanly on kernels/distros that restrict unprivileged user
# namespaces (e.g. Ubuntu 24.04 AppArmor default).
if [ -f "${APP_DIR}/chrome-sandbox" ]; then
  chown root:root "${APP_DIR}/chrome-sandbox" || true
  chmod 4755 "${APP_DIR}/chrome-sandbox" || true
fi

# Refresh desktop/icon/mime caches when available.
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications || true
fi
if command -v update-mime-database >/dev/null 2>&1; then
  update-mime-database /usr/share/mime || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi

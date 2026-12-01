#!/usr/bin/env bash
# FE-20：检查合并后的 debug Manifest 不含位置权限（BAN-LOCATION / ENGINEERING 5.7）。
#
# 用法：
#   scripts/check-manifest-permissions.sh                 # 先跑 processDebugMainManifest 再检查
#   scripts/check-manifest-permissions.sh <manifest.xml>  # 直接检查指定文件（自测/CI 复用）
#
# 依赖传入的位置权限应在 :app 的 AndroidManifest.xml 里用 tools:node="remove" 移除；
# 本脚本只做最终防线，任一位置权限出现即退出非 0。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
BANNED_PATTERN='android\.permission\.(ACCESS_FINE_LOCATION|ACCESS_COARSE_LOCATION)'

usage() {
    echo "用法: $0 [合并后的 AndroidManifest.xml]" >&2
}

main() {
    if [[ $# -gt 1 ]]; then
        usage
        return 2
    fi

    local manifest="${1:-}"
    if [[ -z "${manifest}" ]]; then
        # 生成或复用合并后的 Manifest。
        (cd "${PROJECT_DIR}" && ./gradlew :app:processDebugMainManifest --no-daemon)

        # AGP 8.7 的输出目录形如
        # app/build/intermediates/merged_manifest/debug/processDebugMainManifest/AndroidManifest.xml
        # 或 merged_manifests/debug/processDebugMainManifest/AndroidManifest.xml。
        manifest="$(find "${PROJECT_DIR}/app/build/intermediates" -type f -name AndroidManifest.xml \
            \( -path '*merged_manifest*debug*' -o -path '*merged_manifests*debug*' \) \
            -print 2>/dev/null | head -n 1 || true)"
    fi

    if [[ -z "${manifest}" || ! -f "${manifest}" ]]; then
        echo "失败：找不到合并后的 Manifest。" >&2
        return 1
    fi

    echo "检查合并后 Manifest: ${manifest}"
    if grep -Eq "${BANNED_PATTERN}" "${manifest}"; then
        echo "失败：合并后 Manifest 含有位置权限（BAN-LOCATION）。" >&2
        grep -En "${BANNED_PATTERN}" "${manifest}" >&2 || true
        return 1
    fi

    echo "通过：合并后 Manifest 不含 ACCESS_FINE_LOCATION / ACCESS_COARSE_LOCATION。"
    return 0
}

main "$@"

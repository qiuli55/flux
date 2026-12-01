#!/usr/bin/env bash
# FE-20：归档 release 的 R8 mapping（mapping.txt 等）。
#
# 用法：
#   scripts/archive-mapping.sh <目标目录>
#   scripts/archive-mapping.sh <目标目录> <mapping 源目录>
#
# 默认源目录为 app/build/outputs/mapping/release；目标目录不存在时自动创建。
# 不读取 keystore，不涉及签名。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
DEFAULT_MAPPING_DIR="${PROJECT_DIR}/app/build/outputs/mapping/release"

usage() {
    echo "用法: $0 <目标目录> [mapping 源目录]" >&2
    echo "  默认 mapping 源目录: ${DEFAULT_MAPPING_DIR}" >&2
}

if [[ $# -lt 1 || $# -gt 2 ]]; then
    usage
    exit 2
fi

DEST_DIR="$1"
MAPPING_DIR="${2:-${DEFAULT_MAPPING_DIR}}"

if [[ ! -d "${MAPPING_DIR}" ]]; then
    echo "失败：mapping 目录不存在：${MAPPING_DIR}" >&2
    echo "请先运行 ./gradlew :app:minifyReleaseWithR8 或 :app:assembleRelease。" >&2
    exit 1
fi

if [[ ! -f "${MAPPING_DIR}/mapping.txt" ]]; then
    echo "失败：${MAPPING_DIR} 下没有 mapping.txt。" >&2
    exit 1
fi

mkdir -p "${DEST_DIR}"
cp -a "${MAPPING_DIR}/." "${DEST_DIR}/"

echo "已归档 mapping："
echo "  源目录: ${MAPPING_DIR}"
echo "  目标目录: ${DEST_DIR}"
echo "  文件:"
find "${DEST_DIR}" -maxdepth 1 -type f -printf '    %f\n' | sort

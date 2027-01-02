#!/usr/bin/env bash
# FE-20：release APK 证书指纹校验。
#
# 用法：
#   scripts/verify-apk-signature.sh <apk>
#
# 用 apksigner verify --print-certs 读取签名证书 SHA-256，与官方前缀
# ec560d8d7ae3 比对（公钥指纹不是秘密；ENGINEERING 5.7）。
# 脚本只读 APK，不接触 keystore，也不打印任何口令。
set -euo pipefail

# 官方分发证书 SHA-256 前缀（与 0.9.20 / vc1005 同一把证书）。
EXPECTED_SHA256_PREFIX="${FLUX_CERT_SHA256_PREFIX:-ec560d8d7ae3}"

# 从 apksigner 输出中解析 Signer #1 的 SHA-256，统一成小写、无冒号。
parse_sha256() {
    awk -F': ' '/Signer #1 certificate SHA-256 digest/ { print $2; exit }' \
        | tr -d ':[:space:]' \
        | tr 'A-F' 'a-f'
}

# 纯比较函数，便于自测。
cert_matches() {
    local actual="$1"
    local expected_prefix="$2"
    [[ -n "${actual}" && -n "${expected_prefix}" && "${actual}" == "${expected_prefix}"* ]]
}

usage() {
    echo "用法: $0 <apk>" >&2
}

main() {
    if [[ $# -ne 1 ]]; then
        usage
        return 2
    fi

    local apk="$1"
    if [[ ! -f "${apk}" ]]; then
        echo "失败：APK 不存在：${apk}" >&2
        return 2
    fi

    local sdk_root="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
    local apksigner="${APKSIGNER:-${sdk_root}/build-tools/34.0.0/apksigner}"
    if [[ -z "${sdk_root}" && -z "${APKSIGNER:-}" ]]; then
        echo "失败：未设置 ANDROID_HOME / ANDROID_SDK_ROOT，也找不到 apksigner。" >&2
        return 2
    fi
    if [[ ! -x "${apksigner}" ]]; then
        echo "失败：apksigner 不可执行：${apksigner}" >&2
        return 2
    fi

    local output
    if ! output="$("${apksigner}" verify --print-certs "${apk}" 2>&1)"; then
        echo "失败：apksigner 校验未通过：" >&2
        echo "${output}" >&2
        return 1
    fi

    local sha256
    sha256="$(printf '%s\n' "${output}" | parse_sha256)"
    if [[ -z "${sha256}" ]]; then
        echo "失败：未能从 apksigner 输出解析证书 SHA-256。" >&2
        return 1
    fi

    echo "APK: ${apk}"
    echo "证书 SHA-256: ${sha256}"
    echo "期望前缀: ${EXPECTED_SHA256_PREFIX}"

    if cert_matches "${sha256}" "${EXPECTED_SHA256_PREFIX}"; then
        echo "通过：签名证书与官方前缀一致。"
        return 0
    fi

    echo "失败：签名证书与官方前缀不一致（不得分发）。" >&2
    return 1
}

# 被测试脚本 source 时不执行 main。
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi

#!/usr/bin/env bash
# verify-apk-signature.sh 的自测：只测纯解析/比较函数，不需要真实 APK 或 keystore。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# shellcheck source=verify-apk-signature.sh
source "${SCRIPT_DIR}/verify-apk-signature.sh"

failures=0

assert_eq() {
    local expected="$1"
    local actual="$2"
    local label="$3"
    if [[ "${expected}" == "${actual}" ]]; then
        echo "通过：${label}"
    else
        echo "失败：${label}（期望 ${expected}，实际 ${actual}）" >&2
        failures=$((failures + 1))
    fi
}

assert_ok() {
    local label="$1"
    shift
    if "$@"; then
        echo "通过：${label}"
    else
        echo "失败：${label}" >&2
        failures=$((failures + 1))
    fi
}

assert_fail() {
    local label="$1"
    shift
    if "$@"; then
        echo "失败：${label}（本应返回非 0）" >&2
        failures=$((failures + 1))
    else
        echo "通过：${label}"
    fi
}

# 1) 解析 apksigner 输出：大写、带冒号 -> 小写、无冒号。
sample=$'Signer #1 certificate DN: CN=Android Debug\nSigner #1 certificate SHA-256 digest: EC:56:0D:8D:7A:E3:11:22:33:44:55:66:77:88:99:AA:BB:CC:DD:EE:FF:00:11:22:33:44:55:66:77:88:99\nSigner #1 certificate SHA-1 digest: 00:11'
parsed="$(printf '%s\n' "${sample}" | parse_sha256)"
assert_eq "ec560d8d7ae3112233445566778899aabbccddeeff00112233445566778899" "${parsed}" "解析 SHA-256"

# 2) 指纹比对：一致 / 不一致。
assert_ok "官方前缀匹配" cert_matches "${parsed}" "ec560d8d7ae3"
assert_fail "非官方前缀不匹配" cert_matches "00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff" "ec560d8d7ae3"
assert_fail "空指纹不匹配" cert_matches "" "ec560d8d7ae3"

# 3) 参数错误 / 文件不存在时 main 返回非 0。
assert_fail "缺少参数" main
assert_fail "APK 不存在" main "/nonexistent/app-release.apk"

if [[ ${failures} -ne 0 ]]; then
    echo "自测失败：${failures} 项" >&2
    exit 1
fi
echo "自测全部通过。"

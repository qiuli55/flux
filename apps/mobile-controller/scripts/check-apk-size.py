#!/usr/bin/env python3
"""FE-20：release APK 体积检查。

用法：
    scripts/check-apk-size.py <apk> [--max-mb 150]

输出 APK 总大小与按 ABI 的分布（lib/<abi>/** 的压缩后大小）。
超过上限时退出码为 1；否则为 0。ENGINEERING 5.7 约定 release APK <= 150 MB，
且 release 只出 arm64-v8a。
"""

from __future__ import annotations

import argparse
import os
import sys
import zipfile
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence


@dataclass
class ApkSizeReport:
    path: str
    total_bytes: int
    abi_bytes: Dict[str, int]

    @property
    def total_mb(self) -> float:
        return self.total_bytes / (1024 * 1024)

    @property
    def abis(self) -> List[str]:
        return sorted(self.abi_bytes)


def analyze_apk(apk_path: str) -> ApkSizeReport:
    """统计 APK 文件大小与各 ABI 的压缩后大小（不修改 APK）。"""
    if not os.path.isfile(apk_path):
        raise FileNotFoundError(f"APK 不存在：{apk_path}")

    abi_bytes: Dict[str, int] = {}
    with zipfile.ZipFile(apk_path) as apk:
        for info in apk.infolist():
            # lib/<abi>/<name>.so
            parts = info.filename.split("/")
            if len(parts) >= 3 and parts[0] == "lib" and parts[1]:
                abi_bytes[parts[1]] = abi_bytes.get(parts[1], 0) + info.compress_size

    return ApkSizeReport(
        path=apk_path,
        total_bytes=os.path.getsize(apk_path),
        abi_bytes=abi_bytes,
    )


def exceeds_limit(report: ApkSizeReport, max_mb: float) -> bool:
    return report.total_mb > max_mb


def format_report(report: ApkSizeReport, max_mb: float) -> str:
    lines = [
        f"APK: {report.path}",
        f"APK 大小: {report.total_mb:.2f} MB（上限 {max_mb:.2f} MB）",
    ]
    if report.abi_bytes:
        lines.append("ABI 分布（lib/<abi>/ 压缩后大小）:")
        total_abi = sum(report.abi_bytes.values())
        for abi in report.abis:
            size = report.abi_bytes[abi]
            share = (size / total_abi * 100) if total_abi else 0.0
            lines.append(f"  {abi}: {size / (1024 * 1024):.2f} MB（{share:.1f}%）")
        others = [abi for abi in report.abis if abi != "arm64-v8a"]
        if others:
            lines.append(f"  非 arm64-v8a ABI: {', '.join(others)}")
        else:
            lines.append("  非 arm64-v8a ABI: 无")
    else:
        lines.append("ABI 分布: 无 lib/<abi>/ 条目（纯 Java/Kotlin 包）")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="检查 release APK 体积（FE-20）")
    parser.add_argument("apk", help="APK 文件路径")
    parser.add_argument(
        "--max-mb",
        type=float,
        default=150.0,
        help="体积上限（MB），默认 150",
    )
    args = parser.parse_args(argv)

    try:
        report = analyze_apk(args.apk)
    except (FileNotFoundError, zipfile.BadZipFile) as error:
        print(f"失败：{error}", file=sys.stderr)
        return 2

    print(format_report(report, args.max_mb))
    if exceeds_limit(report, args.max_mb):
        print(
            f"失败：APK 体积 {report.total_mb:.2f} MB 超过上限 {args.max_mb:.2f} MB。",
            file=sys.stderr,
        )
        return 1

    print("通过：APK 体积在上限内。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

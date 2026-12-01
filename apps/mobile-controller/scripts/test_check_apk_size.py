#!/usr/bin/env python3
"""check-apk-size.py 的自测样例（不依赖真实 APK）。

运行：python3 scripts/test_check_apk_size.py
"""

from __future__ import annotations

import importlib.util
import io
import os
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout

# 脚本文件名带连字符（check-apk-size.py），用 importlib 按路径加载；
# 必须先注册到 sys.modules，dataclass 才能解析模块类型。
_MODULE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "check-apk-size.py")
_spec = importlib.util.spec_from_file_location("check_apk_size", _MODULE_PATH)
assert _spec is not None and _spec.loader is not None
check_apk_size = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = check_apk_size
_spec.loader.exec_module(check_apk_size)


def make_fake_apk(path: str, entries: dict[str, int]) -> None:
    """生成只含指定条目的 zip，用作 APK 替身。"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as apk:
        for name, size in entries.items():
            apk.writestr(name, b"x" * size)


class CheckApkSizeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.apk = os.path.join(self.temp_dir.name, "app-release.apk")
        make_fake_apk(
            self.apk,
            {
                "lib/arm64-v8a/libwhisper.so": 4096,
                "lib/armeabi-v7a/libwhisper.so": 2048,
                "classes.dex": 1024,
                "AndroidManifest.xml": 128,
            },
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_analyze_reports_total_and_abi_distribution(self) -> None:
        report = check_apk_size.analyze_apk(self.apk)
        self.assertEqual(os.path.getsize(self.apk), report.total_bytes)
        self.assertEqual(["arm64-v8a", "armeabi-v7a"], report.abis)
        # 每个 ABI 只统计 lib/<abi>/ 下的条目，classes.dex 不计入。
        self.assertGreater(report.abi_bytes["arm64-v8a"], 0)
        self.assertGreater(report.abi_bytes["armeabi-v7a"], 0)
        self.assertLess(report.abi_bytes["armeabi-v7a"], report.abi_bytes["arm64-v8a"])

    def test_report_marks_non_arm64_abi(self) -> None:
        report = check_apk_size.analyze_apk(self.apk)
        text = check_apk_size.format_report(report, 150.0)
        self.assertIn("arm64-v8a", text)
        self.assertIn("非 arm64-v8a ABI: armeabi-v7a", text)

    def test_limit_failure_returns_nonzero(self) -> None:
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = check_apk_size.main([self.apk, "--max-mb", "0.000001"])
        self.assertEqual(1, code)
        self.assertIn("超过上限", stderr.getvalue())
        self.assertIn("ABI 分布", stdout.getvalue())

    def test_limit_pass_returns_zero(self) -> None:
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = check_apk_size.main([self.apk, "--max-mb", "150"])
        self.assertEqual(0, code)
        self.assertIn("通过", stdout.getvalue())

    def test_missing_apk_returns_nonzero(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = check_apk_size.main([os.path.join(self.temp_dir.name, "nope.apk")])
        self.assertEqual(2, code)


if __name__ == "__main__":
    unittest.main(verbosity=2)

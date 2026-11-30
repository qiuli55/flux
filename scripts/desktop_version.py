"""桌面端版本号解析与校验（单一版本源）。

产品基线在 ``apps/mobile-controller/app/build.gradle.kts`` 的 ``versionName``。
CI / 打包脚本从那里读取后注入 ``FLUX_APP_VERSION``；本模块提供跨平台的纯函数，
让「缺失 / 1.0.0 占位必须失败」的规则可以在 Linux 上直接跑单测，而不是只靠人工。

用法：
    python scripts/desktop_version.py --from-gradle apps/mobile-controller/app/build.gradle.kts
    python scripts/desktop_version.py --validate 0.9.20
    python scripts/desktop_version.py --file-version 0.9.20   # -> 0.9.20.0
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

#: SDK 默认 / 占位版本，绝不允许作为交付版本。
PLACEHOLDER_VERSIONS = frozenset({"1.0.0", "1.0.0.0"})

#: 产品版本必须是三段数字（0.9.20）。Windows 文件版本再由它补一段 .0。
_APP_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")

_GRADLE_VERSION_NAME_RE = re.compile(r'^\s*versionName\s*=\s*"([^"]+)"', re.MULTILINE)


def read_gradle_version_name(path: str | Path) -> str:
    """从 Gradle 构建文件读取 ``versionName``（空值 / 缺失都报错）。"""
    text = Path(path).read_text(encoding="utf-8")
    match = _GRADLE_VERSION_NAME_RE.search(text)
    if match is None:
        raise ValueError(f"未能从 {path} 读取 versionName")
    value = match.group(1).strip()
    if not value:
        raise ValueError(f"{path} 的 versionName 为空")
    return value


def resolve_app_version(raw: str | None) -> str:
    """校验并返回三段产品版本；缺失、空白、占位或格式错误都抛 ``ValueError``。"""
    value = (raw or "").strip()
    if not value:
        raise ValueError(
            "FLUX_APP_VERSION 未设置。请从 apps/mobile-controller/app/build.gradle.kts "
            "的 versionName 读取后注入，不能使用默认值。"
        )
    if value in PLACEHOLDER_VERSIONS:
        raise ValueError(f"FLUX_APP_VERSION 不能使用 {value} 占位，必须与产品基线一致。")
    if not _APP_VERSION_RE.match(value):
        raise ValueError(f"FLUX_APP_VERSION 必须是三段数字版本（例如 0.9.20），当前为：{value}")
    return value


def to_file_version(app_version: str) -> str:
    """把三段产品版本转成 Windows 四段文件版本：``0.9.20`` -> ``0.9.20.0``。"""
    return f"{resolve_app_version(app_version)}.0"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="解析 / 校验 Flux 桌面端版本号")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--from-gradle", type=Path, help="从 build.gradle.kts 读取 versionName")
    group.add_argument("--validate", metavar="VERSION", help="校验 FLUX_APP_VERSION 的值")
    group.add_argument("--file-version", metavar="VERSION", help="输出 Windows 四段文件版本")
    args = parser.parse_args(argv)

    try:
        if args.from_gradle is not None:
            print(resolve_app_version(read_gradle_version_name(args.from_gradle)))
        elif args.validate is not None:
            print(resolve_app_version(args.validate))
        else:
            print(to_file_version(args.file_version))
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

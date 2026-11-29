"""桌面端版本号解析 / 校验（`scripts/desktop_version.py`）。

Windows 打包脚本依赖这组规则拒绝「缺失 / 1.0.0 占位」的版本。
把纯逻辑放在可导入的脚本里，就能在 Linux 上直接跑回归，而不是只靠人工检查。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "scripts" / "desktop_version.py"
_GRADLE = _REPO_ROOT / "apps" / "mobile-controller" / "app" / "build.gradle.kts"


def _load_desktop_version() -> ModuleType:
    spec = importlib.util.spec_from_file_location("desktop_version", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


desktop_version = _load_desktop_version()


def test_reads_product_baseline_from_gradle() -> None:
    """versionName 是唯一版本源；当前基线必须是三段数字版本。"""
    version = desktop_version.read_gradle_version_name(_GRADLE)

    assert version == "0.9.20"
    assert desktop_version.resolve_app_version(version) == version


@pytest.mark.parametrize("raw", [None, "", "   ", "1.0.0", "1.0.0.0"])
def test_rejects_missing_or_placeholder(raw: str | None) -> None:
    """缺失、空白与 SDK 默认占位版本必须失败（打包脚本不再默默回退）。"""
    with pytest.raises(ValueError):
        desktop_version.resolve_app_version(raw)


@pytest.mark.parametrize("raw", ["0.9", "0.9.20.0", "v0.9.20", "0.9.20-beta", "0.9 .20"])
def test_rejects_malformed_versions(raw: str) -> None:
    with pytest.raises(ValueError):
        desktop_version.resolve_app_version(raw)


def test_file_version_is_four_segments() -> None:
    """Windows 文件版本资源是四段数字：0.9.20 -> 0.9.20.0。"""
    assert desktop_version.to_file_version("0.9.20") == "0.9.20.0"
    with pytest.raises(ValueError):
        desktop_version.to_file_version("1.0.0")

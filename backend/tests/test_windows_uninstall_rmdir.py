"""Windows 卸载删除本地数据时不得跟随目录联接/软链。

NSIS 的卸载脚本对三个固定目录使用 `cmd /C rmdir /s /q`，Windows 的
`rmdir /s` 遇到目录联接或目录软链只删除链接本身。本测试在 Windows 上用
真实的 `mklink /J` 验证这一行为，并确认脚本里实际使用的命令形式。

非 Windows 环境直接跳过；CI 的 backend-windows job 会在 windows-latest 上运行。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="需要 Windows 的 mklink /J 与 rmdir /s 语义",
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_INSTALLER_NSH = _REPO_ROOT / "apps" / "desktop" / "nsis" / "installer.nsh"


def _rmdir_command_from_script() -> str:
    """从 installer.nsh 提取卸载器实际使用的递归删除命令形式。"""
    text = _INSTALLER_NSH.read_text(encoding="utf-8")
    match = re.search(r"!define\s+FLUX_RMDIR_CMD\s+`([^`]*)`", text)
    assert match, "installer.nsh 应定义 FLUX_RMDIR_CMD"
    command = match.group(1)
    assert "rmdir /s /q" in command
    return command


def _make_junction(link: Path, target: Path) -> None:
    subprocess.run(
        ["cmd", "/C", "mklink", "/J", str(link), str(target)],
        check=True,
        capture_output=True,
        text=True,
    )


def test_rmdir_s_removes_junction_and_symlink_without_following_target(tmp_path: Path) -> None:
    assert "rmdir /s /q" in _rmdir_command_from_script()

    outside = tmp_path / "outside" / "skills"
    outside.mkdir(parents=True)
    keep = outside / "keep.txt"
    keep.write_text("外部目录内容", encoding="utf-8")

    data_flux = tmp_path / "data" / ".flux"
    run = data_flux / "dsh" / "runs" / "task-1" / "codex-home"
    run.mkdir(parents=True)

    junction = run / "junction-skills"
    _make_junction(junction, outside)

    symlink = run / "symlink-skills"
    try:
        os.symlink(outside, symlink, target_is_directory=True)
    except (OSError, NotImplementedError):
        # 目录软链可能因权限不足而不可用；目录联接已覆盖核心场景。
        symlink = None

    # 与 NSIS 中 `cmd /C rmdir /s /q "<path>"` 完全一致。
    subprocess.run(
        ["cmd", "/C", "rmdir", "/s", "/q", str(data_flux)],
        check=True,
        capture_output=True,
        text=True,
    )

    assert not data_flux.exists()
    assert keep.read_text(encoding="utf-8") == "外部目录内容"
    if symlink is not None:
        assert not symlink.exists()


def test_top_level_junction_is_removed_as_a_link_only(tmp_path: Path) -> None:
    """路径本身是联接时，NSIS 的 RMDir（不带 /r）只删链接，目标保留。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    keep = outside / "keep.txt"
    keep.write_text("外部目录内容", encoding="utf-8")

    link = tmp_path / "data-link"
    _make_junction(link, outside)

    try:
        os.rmdir(link)
    except OSError:
        # 某些文件系统/权限下用 cmd 的 rmdir（同样不带 /s）模拟 NSIS RMDir。
        subprocess.run(
            ["cmd", "/C", "rmdir", str(link)],
            check=True,
            capture_output=True,
            text=True,
        )

    assert not link.exists()
    assert keep.read_text(encoding="utf-8") == "外部目录内容"

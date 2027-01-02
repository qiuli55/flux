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
_SYSTEM_DIR = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32"


def _rmdir_command_from_script() -> str:
    """从 installer.nsh 提取卸载器实际使用的递归删除命令形式。

    脚本把目标路径经 FLUX_RMDIR_TARGET 环境变量交给 cmd，命令里只保留
    `%FLUX_RMDIR_TARGET%`；这里把 `$SYSDIR` 换成真实路径，还原出 nsExec 实际
    执行的命令字符串。
    """
    text = _INSTALLER_NSH.read_text(encoding="utf-8")
    match = re.search(r"!define\s+FLUX_RMDIR_CMD\s+`([^`]*)`", text)
    assert match, "installer.nsh 应定义 FLUX_RMDIR_CMD"
    command = match.group(1)
    assert "rmdir /s /q" in command
    call = re.search(r"nsExec::Exec\s+'\$\{FLUX_RMDIR_CMD\} \"%FLUX_RMDIR_TARGET%\"'", text)
    assert call, "installer.nsh 应通过 %FLUX_RMDIR_TARGET% 传递删除目标"
    return f'{command.replace("$SYSDIR", str(_SYSTEM_DIR))} "%FLUX_RMDIR_TARGET%"'


def _run_rmdir(target: Path) -> None:
    """按脚本里的命令形式执行删除，路径只经环境变量传入。

    args 是字符串且 shell=False：Windows 上会原样交给 CreateProcess，与 NSIS
    nsExec 启动 cmd 的方式一致，不额外套一层 cmd 去解析引号。
    """
    env = {**os.environ, "FLUX_RMDIR_TARGET": str(target)}
    subprocess.run(
        _rmdir_command_from_script(),
        shell=False,
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )


def _make_junction(link: Path, target: Path) -> None:
    # Use one expansion, just like the real uninstall command. Interpolating a
    # path into /C makes mklink expand a literal %TEMP% before the test begins.
    cmd = _SYSTEM_DIR / "cmd.exe"
    subprocess.run(
        f'"{cmd}" /D /V:OFF /C mklink /J "%FLUX_TEST_LINK%" "%FLUX_TEST_TARGET%"',
        shell=False,
        env={**os.environ, "FLUX_TEST_LINK": str(link), "FLUX_TEST_TARGET": str(target)},
        check=True,
        capture_output=True,
    )
    assert link.samefile(target)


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

    # 与 NSIS 中 `cmd /C rmdir /s /q "%FLUX_RMDIR_TARGET%"` 完全一致。
    _run_rmdir(data_flux)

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


def test_rmdir_target_with_percent_sequence_is_not_expanded_again(tmp_path: Path) -> None:
    """路径经环境变量传给 cmd 后只展开一次：目录名里的 %TEMP% 必须保持字面量。

    cmd 即使在引号里也会展开 %VAR%。如果直接把路径拼进命令，`a%TEMP%b` 会被
    改写成另一条路径；改走环境变量后，变量值本身不会再被 cmd 扫描。
    """
    outside = tmp_path / "outside"
    outside.mkdir()
    keep = outside / "keep.txt"
    keep.write_text("外部目录内容", encoding="utf-8")

    target = tmp_path / "a%TEMP%b"
    target.mkdir()
    (target / "data.txt").write_text("data", encoding="utf-8")
    _make_junction(target / "junction", outside)

    _run_rmdir(target)

    assert not target.exists()
    assert keep.read_text(encoding="utf-8") == "外部目录内容"


def test_literal_percent_paths_leave_expanded_neighbor_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLUX_TEST_PART", "expanded")
    target = tmp_path / "data & %FLUX_TEST_PART%"
    neighbor = tmp_path / "data & expanded"
    outside = tmp_path / "keep %FLUX_TEST_PART%"
    for directory in (target, neighbor, outside):
        directory.mkdir()
        (directory / "sample.txt").write_text(directory.name, encoding="utf-8")
    _make_junction(target / "junction", outside)

    _run_rmdir(target)

    assert not target.exists()
    for directory in (neighbor, outside):
        assert (directory / "sample.txt").read_text(encoding="utf-8") == directory.name


def test_windows_skills_copy_skips_junction_to_outside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows 复制 skills 时，指向目录之外的联接只跳过，绝不复制目标内容。"""
    from flux.core.agent_runtime.runtimes import cli as cli_mod

    monkeypatch.setattr(cli_mod, "_should_copy_user_skills", lambda: True)

    user_home = tmp_path / "user-codex"
    skills = user_home / "skills"
    (skills / "demo").mkdir(parents=True)
    (skills / "demo" / "SKILL.md").write_text("内部技能", encoding="utf-8")

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("外部内容", encoding="utf-8")
    _make_junction(skills / "outside-link", outside)

    home = tmp_path / "codex-home"
    home.mkdir()
    cli_mod._link_user_assets(user_home, home)

    copied = home / "skills"
    assert (copied / "demo" / "SKILL.md").read_text(encoding="utf-8") == "内部技能"
    assert not (copied / "outside-link").exists()
    assert not any(path.name == "secret.txt" for path in copied.rglob("*"))

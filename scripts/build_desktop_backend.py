"""Freeze the backend on the target OS before packaging the Electron app."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    work = root / ".cache" / "pyinstaller"
    work.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name",
        "flux-backend",
        "--distpath",
        str(root / "apps" / "desktop" / "runtime"),
        "--workpath",
        str(work / "work"),
        "--specpath",
        str(work),
        "--paths",
        str(root / "backend"),
        "--add-data",
        f"{root / 'backend' / 'migrations'}{os.pathsep}migrations",
        "--collect-all",
        "flux",
        "--collect-all",
        "deepseek_harness",
        "--collect-all",
        "deepseek_harness_runtime",
        "--collect-all",
        "uvicorn",
        "--hidden-import",
        "sqlalchemy.dialects.sqlite.aiosqlite",
        "--hidden-import",
        "sqlalchemy.dialects.postgresql.asyncpg",
        "--hidden-import",
        "aiosqlite",
        # desktop_entry --desktop-input 在函数内懒加载该模块，显式声明避免漏打包。
        "--hidden-import",
        "flux.desktop_input",
        "--copy-metadata",
        "deepseek-harness-sdk",
        "--copy-metadata",
        "deepseek-harness-runtime-bin",
    ]
    if sys.platform == "win32":
        command.extend(["--collect-all", "winpty"])
    command.append(str(root / "backend" / "desktop_entry.py"))
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root / "backend") + os.pathsep + env.get("PYTHONPATH", "")
    subprocess.run(command, cwd=root, env=env, check=True)
    executable = "flux-backend.exe" if sys.platform == "win32" else "flux-backend"
    frozen = root / "apps" / "desktop" / "runtime" / "flux-backend" / executable
    subprocess.run([str(frozen), "--check-desktop-runtime"], cwd=root, check=True, timeout=120)


if __name__ == "__main__":
    main()

"""BE-01 迁移往返：新增投影字段与消息幂等键可升级 / 回滚。"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _run(db_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(BACKEND_ROOT / "alembic.ini"),
            "-x",
            f"db_url={db_url}",
            *args,
        ],
        cwd=BACKEND_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_be01_migration_upgrade_and_downgrade(tmp_path: Path) -> None:
    db_path = tmp_path / "be01.db"
    url = f"sqlite+aiosqlite:///{db_path}"

    upgraded = _run(url, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    with sqlite3.connect(db_path) as connection:
        task_columns = {row[1] for row in connection.execute('PRAGMA table_info("tasks")')}
        message_columns = {
            row[1] for row in connection.execute('PRAGMA table_info("task_messages")')
        }
        assert {"title", "state_version", "client_operation_id"} <= task_columns
        assert "client_message_id" in message_columns
        assert "updated_at" in task_columns

    # 回滚本包的迁移：四个新列都应移除，其余表结构保持可用。
    downgraded = _run(url, "downgrade", "b2d4f6a8c0e1")
    assert downgraded.returncode == 0, downgraded.stderr
    with sqlite3.connect(db_path) as connection:
        task_columns = {row[1] for row in connection.execute('PRAGMA table_info("tasks")')}
        message_columns = {
            row[1] for row in connection.execute('PRAGMA table_info("task_messages")')
        }
        assert "title" not in task_columns
        assert "state_version" not in task_columns
        assert "client_operation_id" not in task_columns
        assert "client_message_id" not in message_columns
        assert "updated_at" in task_columns

    # 再次升级应可重入
    again = _run(url, "upgrade", "head")
    assert again.returncode == 0, again.stderr

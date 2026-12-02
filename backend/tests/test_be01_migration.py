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
        assert {"client_message_id", "delivery_status"} <= message_columns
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
        assert "delivery_status" not in message_columns
        assert "updated_at" in task_columns

    # 再次升级应可重入
    again = _run(url, "upgrade", "head")
    assert again.returncode == 0, again.stderr


def test_delivery_status_migration_roundtrip_and_single_head(tmp_path: Path) -> None:
    """新迁移保持线性：down_revision 是 BE-01 的 c3f1a7b9d2e4，且只有一个 head。"""
    db_path = tmp_path / "delivery.db"
    url = f"sqlite+aiosqlite:///{db_path}"

    heads = _run(url, "heads")
    assert heads.returncode == 0, heads.stderr
    lines = [line for line in heads.stdout.splitlines() if line.strip()]
    assert len(lines) == 1, f"alembic heads 必须只有一个 head：{lines}"
    assert "d1a4c7e9b2f3" in lines[0]

    upgraded = _run(url, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    with sqlite3.connect(db_path) as connection:
        columns = {row[1] for row in connection.execute('PRAGMA table_info("task_messages")')}
    assert "delivery_status" in columns

    # 只回滚本迁移（down_revision 必须是 BE-01 迁移，回到它仍保留上一批字段）。
    downgraded = _run(url, "downgrade", "c3f1a7b9d2e4")
    assert downgraded.returncode == 0, downgraded.stderr
    with sqlite3.connect(db_path) as connection:
        columns = {row[1] for row in connection.execute('PRAGMA table_info("task_messages")')}
    assert "delivery_status" not in columns
    assert "client_message_id" in columns

    again = _run(url, "upgrade", "head")
    assert again.returncode == 0, again.stderr
    with sqlite3.connect(db_path) as connection:
        columns = {row[1] for row in connection.execute('PRAGMA table_info("task_messages")')}
    assert "delivery_status" in columns

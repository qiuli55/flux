"""停止失败时记录未确认停掉的 Run

2026-11-30 安全审查 P2-B：
- tasks 增加 unstopped_run_id。取消/删除父对话时，子任务若因清理失败被标 failed，
  其 Run 可能仍在改工作区。单靠 status=failed 无法区分「已安全终结」与「没停干净」，
  必须显式记住待补停的 run_id；后续取消/删除要继续补停，不能裸删。

Revision ID: b7d1e2f3a4c5
Revises: a1c2e3f4b5c6
Create Date: 2026-11-30 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d1e2f3a4c5"
down_revision: str | Sequence[str] | None = "a1c2e3f4b5c6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("unstopped_run_id", sa.String(length=64), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.drop_column("unstopped_run_id")

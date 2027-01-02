"""add execution_snapshot column to agent_runs table

每轮 Run 启动时固化本次执行的路由快照（execution_backend / runtime / source_kind /
key_id / account_identity / model / protocol / endpoint / permission_mode / thinking_level），
用于跨账号切换追溯、计费归属核对以及在途 CLI 与新 SDK Run 隔离。

Revision ID: a7c4e9b2d1f6
Revises: f3a8c1d2e5b7
Create Date: 2026-12-08 10:35:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c4e9b2d1f6"
down_revision: str | Sequence[str] | None = "f3a8c1d2e5b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("agent_runs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("execution_snapshot", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("agent_runs", schema=None) as batch_op:
        batch_op.drop_column("execution_snapshot")

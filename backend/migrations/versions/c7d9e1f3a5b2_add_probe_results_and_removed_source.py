"""密钥探测结果持久化 + 任务「来源已移除」标记（BE-03）

- ``api_keys.last_probe``：最近一次连通性探测结果（JSON，NULL = 从未检查/已作废）；
- ``api_keys.probe_generation``：探测配置版本（影响连通性的字段变更时 +1），
  用于丢弃「探测过程中配置被改」的过期结论；
- ``tasks.source_removed`` / ``tasks.removed_source_id``：删除密钥后保留原模型 id，
  只标记来源已移除，避免界面误以为回到默认模型。

Revision ID: c7d9e1f3a5b2
Revises: b2d4f6a8c0e1
Create Date: 2026-12-02 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c7d9e1f3a5b2"
down_revision: str | Sequence[str] | None = "b2d4f6a8c0e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("api_keys", schema=None) as batch_op:
        batch_op.add_column(sa.Column("last_probe", sa.JSON(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "probe_generation",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )

    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "source_removed",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(sa.Column("removed_source_id", sa.String(length=128), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.drop_column("removed_source_id")
        batch_op.drop_column("source_removed")

    with op.batch_alter_table("api_keys", schema=None) as batch_op:
        batch_op.drop_column("probe_generation")
        batch_op.drop_column("last_probe")

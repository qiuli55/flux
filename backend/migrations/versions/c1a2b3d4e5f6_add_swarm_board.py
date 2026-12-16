"""Swarm：共享消息板 + 协同验证开关

- `team_messages`：协调者 / 用户发给 worker 的广播或定向消息。
- `team_jobs.verify`：子任务完成后是否自动追加 verifier 校验。

Revision ID: c1a2b3d4e5f6
Revises: b9e5f7a1c2d4
Create Date: 2026-12-16 13:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "c1a2b3d4e5f6"
down_revision = "b9e5f7a1c2d4"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "team_jobs",
        sa.Column("verify", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "team_messages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("job_id", sa.Uuid(), nullable=False, index=True),
        sa.Column("author", sa.String(16), nullable=False),
        sa.Column("target", sa.String(64), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("team_messages")
    op.drop_column("team_jobs", "verify")

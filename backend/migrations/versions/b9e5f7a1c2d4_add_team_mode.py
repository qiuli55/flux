"""团队模式：对话级开关 + 子 Agent 池

- `tasks.team_mode`：该对话是否允许主 Agent 调用 `team.spawn` 派子任务。
- `team_settings`：单行配置，子 Agent 池（agent + model + key）与并发上限。
- `team_jobs`：一次协同的记录（父对话 + 子任务快照 + 状态）。

Revision ID: b9e5f7a1c2d4
Revises: b8d2f4e6a9c1
Create Date: 2026-12-15 20:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "b9e5f7a1c2d4"
down_revision = "b8d2f4e6a9c1"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column("team_mode", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "team_settings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("singleton", sa.Integer(), nullable=False, server_default="1", unique=True),
        sa.Column("members", sa.JSON(), nullable=False),
        sa.Column("max_parallel", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "team_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("parent_task_id", sa.Uuid(), nullable=False, index=True),
        sa.Column("status", sa.String(16), nullable=False, index=True),
        sa.Column("members", sa.JSON(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("team_jobs")
    op.drop_table("team_settings")
    op.drop_column("tasks", "team_mode")

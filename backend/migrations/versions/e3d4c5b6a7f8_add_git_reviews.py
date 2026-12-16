"""Git 审阅记录与提交回执（G2 不可变审阅 + G5 幂等回执）。

Revision ID: e3d4c5b6a7f8
Revises: d2c3b4a5f6e7
Create Date: 2026-12-16 23:20:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "e3d4c5b6a7f8"
down_revision = "d2c3b4a5f6e7"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "git_reviews",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("project_id", sa.Uuid(), nullable=False, index=True),
        sa.Column("task_id", sa.Uuid(), nullable=False, index=True),
        sa.Column("branch", sa.String(256), nullable=False),
        sa.Column("base_head", sa.String(64), nullable=False),
        sa.Column("files", sa.JSON(), nullable=False),
        sa.Column("change_ids", sa.JSON(), nullable=False),
        sa.Column("test_batch_id", sa.String(64), nullable=True),
        sa.Column("test_exit_code", sa.Integer(), nullable=True),
        sa.Column("workspace_root", sa.String(1024), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "git_commit_receipts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("review_id", sa.Uuid(), nullable=False, index=True),
        sa.Column("request_id", sa.String(64), nullable=False, index=True, unique=True),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("commit_sha", sa.String(64), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("git_commit_receipts")
    op.drop_table("git_reviews")

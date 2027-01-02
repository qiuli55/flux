"""add tasks.client_request_id for idempotent task creation

Revision ID: b8d2f4e6a9c1
Revises: a7c4e9b2d1f6
Create Date: 2026-12-08 11:32:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b8d2f4e6a9c1"
down_revision = "a7c4e9b2d1f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("client_request_id", sa.String(length=64), nullable=True))
    op.create_index(
        op.f("ix_tasks_client_request_id"),
        "tasks",
        ["client_request_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_tasks_client_request_id"), table_name="tasks")
    op.drop_column("tasks", "client_request_id")

"""Persist observed context-window and compaction data per external session."""

import sqlalchemy as sa
from alembic import op

revision = "e6b1fa9204cd"
down_revision = "f9c3b6a1e4d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("task_runtime_sessions", sa.Column("context_window", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("task_runtime_sessions", "context_window")

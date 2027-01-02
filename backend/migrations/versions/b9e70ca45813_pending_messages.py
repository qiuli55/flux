"""Persistent conversation queue."""

import sqlalchemy as sa
from alembic import op

revision = "b9e70ca45813"
down_revision = "c7d1e4a9b2f3"


def upgrade():
    op.create_table(
        "task_pending_messages",
        sa.Column("seq", sa.Integer, primary_key=True),
        sa.Column(
            "task_id",
            sa.Uuid,
            sa.ForeignKey("tasks.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("client_message_id", sa.String(64), nullable=False),
        sa.Column("launch_key", sa.String(32), nullable=False, unique=True),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("attachments", sa.JSON, nullable=False),
        sa.Column("priority", sa.Integer, nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("preparation", sa.JSON, nullable=False),
        sa.Column("deadline", sa.Float, nullable=False),
        sa.Column("predecessor", sa.String(64)),
        sa.Column("run_id", sa.String(64), unique=True),
        sa.UniqueConstraint("task_id", "client_message_id", name="uq_pending_client"),
    )


def downgrade():
    op.drop_table("task_pending_messages")

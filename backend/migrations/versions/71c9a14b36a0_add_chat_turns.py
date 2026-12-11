"""Persist conversation send intents and account preferences."""

import sqlalchemy as sa
from alembic import op

revision = "71c9a14b36a0"
down_revision = "e6b1fa9204cd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_preferences",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account", sa.String(128), nullable=False, unique=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("send_while_running", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
    )
    op.create_table(
        "task_turns",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "task_id", sa.Uuid(), sa.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("account", sa.String(128), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("request_fingerprint", sa.String(64), nullable=False),
        sa.Column("attachment_ids", sa.JSON(), nullable=False),
        sa.Column("attachment_delivery", sa.String(16), nullable=False),
        sa.Column("effective_mode", sa.String(16), nullable=False),
        sa.Column("preferences_revision", sa.Integer(), nullable=False),
        sa.Column("observed_run_id", sa.String(64)),
        sa.Column("target_run_id", sa.String(64)),
        sa.Column("run_id", sa.String(64), unique=True),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(64)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("task_id", "request_id", name="uq_task_turn_request"),
        sa.UniqueConstraint("task_id", "position", name="uq_task_turn_position"),
    )
    op.create_index("ix_task_turns_task_id", "task_turns", ["task_id"])
    op.create_index("ix_task_turns_state", "task_turns", ["state"])


def downgrade() -> None:
    op.drop_table("task_turns")
    op.drop_table("chat_preferences")

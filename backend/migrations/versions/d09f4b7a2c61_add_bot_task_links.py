"""Add Flux-to-Bot single-task links.

Revision ID: d09f4b7a2c61
Revises: c07d65a3f821
Create Date: 2026-12-22 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d09f4b7a2c61"
down_revision: str | Sequence[str] | None = "c7d9e1f3a5b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "flux_bot_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("link_ref", sa.String(length=64), nullable=False),
        sa.Column("open_ref", sa.String(length=64), nullable=False),
        sa.Column("target_node_id", sa.String(length=128), nullable=False),
        sa.Column("target_chat_id", sa.String(length=128), nullable=False),
        sa.Column("target_user_id", sa.String(length=128), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("source_revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("snapshot", sa.JSON(), nullable=True),
        sa.Column("invite_token_hash", sa.String(length=64), nullable=True),
        sa.Column("invite_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claim_request_id", sa.String(length=128), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_reason", sa.String(length=128), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("link_ref", name="uq_flux_bot_links_ref"),
        sa.UniqueConstraint("open_ref"),
        sa.UniqueConstraint(
            "owner_id", "task_id", "target_node_id", name="uq_flux_bot_links_task_target"
        ),
    )
    op.create_index("ix_flux_bot_links_owner_id", "flux_bot_links", ["owner_id"])
    op.create_index("ix_flux_bot_links_state", "flux_bot_links", ["state"])
    op.create_index("ix_flux_bot_links_updated_at", "flux_bot_links", ["updated_at"])


def downgrade() -> None:
    op.drop_index("ix_flux_bot_links_updated_at", table_name="flux_bot_links")
    op.drop_index("ix_flux_bot_links_state", table_name="flux_bot_links")
    op.drop_index("ix_flux_bot_links_owner_id", table_name="flux_bot_links")
    op.drop_table("flux_bot_links")

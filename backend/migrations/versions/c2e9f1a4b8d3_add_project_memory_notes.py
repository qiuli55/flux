"""add project_memory_notes table for structured agent memory notes and Wiki

项目级结构化记忆笔记表：承载 Memory Notes（working_pattern / pitfall / decision /
architecture / convention）、证据锚点（evidence_refs / anchors）、冲突替代链
（supersedes_id）与晋升/命中统计，供主题化 Wiki 索引与离线 Grounded Dreaming 消费。

Revision ID: c2e9f1a4b8d3
Revises: c8a2e67f341d
Create Date: 2026-12-07 13:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c2e9f1a4b8d3"
down_revision: str | Sequence[str] | None = "c8a2e67f341d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "project_memory_notes",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("topic", sa.String(length=64), nullable=False, server_default="general"),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="candidate"),
        sa.Column("promoted", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("source", sa.String(length=64), nullable=False, server_default="agent"),
        sa.Column("evidence_refs", sa.JSON(), nullable=False),
        sa.Column("anchors", sa.JSON(), nullable=False),
        sa.Column("supersedes_id", sa.Uuid(), nullable=True),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fetch_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("injected_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("project_memory_notes", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_project_memory_notes_project_id"), ["project_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_project_memory_notes_topic"), ["topic"], unique=False)
        batch_op.create_index(batch_op.f("ix_project_memory_notes_kind"), ["kind"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_project_memory_notes_status"), ["status"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_project_memory_notes_promoted"), ["promoted"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_project_memory_notes_supersedes_id"), ["supersedes_id"], unique=False
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("project_memory_notes", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_project_memory_notes_supersedes_id"))
        batch_op.drop_index(batch_op.f("ix_project_memory_notes_promoted"))
        batch_op.drop_index(batch_op.f("ix_project_memory_notes_status"))
        batch_op.drop_index(batch_op.f("ix_project_memory_notes_kind"))
        batch_op.drop_index(batch_op.f("ix_project_memory_notes_topic"))
        batch_op.drop_index(batch_op.f("ix_project_memory_notes_project_id"))
    op.drop_table("project_memory_notes")

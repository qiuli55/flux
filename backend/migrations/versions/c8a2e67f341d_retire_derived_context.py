"""Version contextual references and retire generated search entries without deleting rows.

Revision ID: c8a2e67f341d
Revises: a4f7c2096e31
"""

from uuid import UUID

import sqlalchemy as sa
from alembic import op

revision = "c8a2e67f341d"
down_revision = "a4f7c2096e31"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _create_context_reference_tables()
    messages = sa.table(
        "task_messages",
        sa.column("kind", sa.String()),
        sa.column("role", sa.String()),
        sa.column("payload", sa.JSON()),
        sa.column("task_id", sa.Uuid()),
    )
    tasks = sa.table("tasks", sa.column("id", sa.Uuid()), sa.column("context_source_id", sa.Uuid()))
    version = sa.cast(messages.c.payload["schema_version"].as_string(), sa.String())
    inherited = sa.select(messages.c.task_id).where(
        messages.c.role == "assistant",
        messages.c.kind == "summary",
        sa.func.coalesce(version, "0").in_(("0", "1")),
    )
    op.execute(
        tasks.update()
        .where(tasks.c.id.in_(inherited), tasks.c.context_source_id.is_(None))
        .values(context_source_id=UUID(int=0))
    )
    # Preserve original index rows. V2 rebuilds from filtered messages and project notes.
    for name in ("knowledge_documents", "knowledge_chunks"):
        entries = sa.table(name, sa.column("source_type", sa.String()))
        for source in ("conversation", "brain"):
            op.execute(
                entries.update()
                .where(entries.c.source_type == source)
                .values(source_type=f"legacy_{source}")
            )


def _create_context_reference_tables() -> None:
    op.add_column("tasks", sa.Column("context_source_id", sa.Uuid(), nullable=True))
    op.create_table(
        "context_handoff_refs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "task_id", sa.Uuid(), sa.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("source_revision", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_context_handoff_refs_task_id", "context_handoff_refs", ["task_id"])
    op.create_table(
        "context_run_inputs",
        sa.Column("run_id", sa.String(64), primary_key=True),
        sa.Column(
            "task_id", sa.Uuid(), sa.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("package", sa.JSON(), nullable=False),
    )
    op.create_index("ix_context_run_inputs_task_id", "context_run_inputs", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_context_run_inputs_task_id", table_name="context_run_inputs")
    op.drop_table("context_run_inputs")
    op.drop_index("ix_context_handoff_refs_task_id", table_name="context_handoff_refs")
    op.drop_table("context_handoff_refs")
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.drop_column("context_source_id")

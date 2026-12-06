"""Retire generated context and old active provider-session bindings.

Revision ID: c8a2e67f341d
Revises: a4f7c2096e31
"""

import logging
from uuid import UUID

import sqlalchemy as sa
from alembic import op

revision = "c8a2e67f341d"
down_revision = "a4f7c2096e31"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.runtime.migration")


def upgrade() -> None:
    _create_context_reference_tables()
    _retire_legacy_rows()


def _retire_legacy_rows() -> None:
    messages = sa.table(
        "task_messages",
        sa.column("kind", sa.String()),
        sa.column("role", sa.String()),
        sa.column("payload", sa.JSON()),
        sa.column("task_id", sa.Uuid()),
        sa.column("seq", sa.Integer()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    project_notes = sa.table(
        "project_memory",
        sa.column("type", sa.String()),
        sa.column("metadata", sa.JSON()),
    )

    # The old writers stamped these metadata fields on every Run note. Other
    # project notes lack a trustworthy origin and are retained for manual review.
    metadata = project_notes.c.metadata
    is_legacy_run_note = (
        (project_notes.c.type == "agent_notes")
        & (metadata["source"].as_string() == "task_settle")
        & (metadata["run_id"].as_string().is_not(None))
        & (metadata["task_id"].as_string().is_not(None))
    )
    message_version = sa.cast(messages.c.payload["schema_version"].as_string(), sa.String())
    is_legacy_message = sa.and_(
        messages.c.role == "assistant",
        messages.c.kind.in_(("summary", "handoff")),
        sa.func.coalesce(message_version, "0").in_(("0", "1")),
    )
    tasks = sa.table("tasks", sa.column("id", sa.Uuid()), sa.column("context_source_id", sa.Uuid()))
    inherited = sa.select(messages.c.task_id).where(is_legacy_message, messages.c.kind == "summary")
    if not op.get_context().as_sql:
        result = op.get_bind().execute(
            tasks.update()
            .where(tasks.c.id.in_(inherited), tasks.c.context_source_id.is_(None))
            .values(context_source_id=UUID(int=0))
        )
        logger.info("context-v2: tasks marked with retired handoff source=%s", result.rowcount)
    _retire_message_step_copies(messages, is_legacy_message)
    documents = sa.table(
        "knowledge_documents", sa.column("id", sa.Uuid()), sa.column("source_type", sa.String())
    )
    chunks = sa.table("knowledge_chunks", sa.column("document_id", sa.Uuid()))
    obsolete = documents.c.source_type.in_(("conversation", "brain"))
    known_notes = sa.or_(
        is_legacy_run_note,
        sa.and_(
            project_notes.c.type == "agent_notes",
            metadata["source"].as_string() == "apply",
            metadata["batch_id"].as_string().is_not(None),
        ),
        sa.and_(project_notes.c.type == "progress", metadata["source"].as_string() == "supervisor"),
    )
    statements = (
        (
            messages.delete().where(is_legacy_message),
            "task_messages.legacy_assistant_summary_handoff",
        ),
        (sa.table("task_memory_cards").delete(), "task_memory_cards"),
        (sa.table("chat_group_member_states").delete(), "chat_group_member_states"),
        (sa.table("chat_group_memories").delete(), "chat_group_memories"),
        (project_notes.delete().where(known_notes), "project_memory.generated_context"),
        (
            chunks.delete().where(
                chunks.c.document_id.in_(sa.select(documents.c.id).where(obsolete))
            ),
            "knowledge_chunks.derived_context",
        ),
        (documents.delete().where(obsolete), "knowledge_documents.derived_context"),
        (sa.table("task_runtime_sessions").delete(), "task_runtime_sessions"),
    )
    for statement, name in statements:
        _delete_and_log(statement, name)

    # Never read bodies for the migration report. Unclassified material remains
    # physically in the database and is not promoted to v2 context.
    query = sa.select(sa.func.count()).select_from(project_notes)
    result = op.get_bind().execute(query)
    if result is not None:
        logger.info("context-v2: project_memory retained=%d", result.scalar_one())


def _retire_message_step_copies(messages, is_legacy_message) -> None:
    steps = sa.table(
        "context_steps",
        sa.column("id", sa.BigInteger()),
        sa.column("run_id", sa.String()),
        sa.column("kind", sa.String()),
        sa.column("tool", sa.String()),
        sa.column("target_ref", sa.String()),
        sa.column("result_sha256", sa.String()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    runs = sa.table("agent_runs", sa.column("id", sa.String()), sa.column("task_id", sa.Uuid()))
    run_matches = sa.exists(
        sa.select(1)
        .select_from(runs)
        .where(runs.c.id == steps.c.run_id, runs.c.task_id == messages.c.task_id)
    ).correlate(steps, messages)
    owner_matches = sa.or_(
        run_matches,
        sa.func.replace(steps.c.run_id, "-", "")
        == (
            sa.literal("task:") + sa.func.replace(sa.cast(messages.c.task_id, sa.String()), "-", "")
        ),
    )
    matching_source = sa.exists(
        sa.select(1)
        .select_from(messages)
        .where(
            is_legacy_message,
            owner_matches,
            steps.c.target_ref == (sa.literal("message:") + sa.cast(messages.c.seq, sa.String())),
            steps.c.created_at >= messages.c.created_at,
        )
    ).correlate(steps)
    retired = op.create_table(
        "_flux_context_v2_retired_steps",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        prefixes=["TEMPORARY"],
    )
    op.execute(
        retired.insert().from_select(
            ["id", "sha256"],
            sa.select(steps.c.id, steps.c.result_sha256).where(
                steps.c.kind == "model_call", steps.c.tool == "assistant_message", matching_source
            ),
        )
    )
    step_ids = sa.select(retired.c.id)
    for name in ("context_step_tokens", "context_verifications"):
        table = sa.table(name, sa.column("step_id", sa.BigInteger()))
        _delete_and_log(table.delete().where(table.c.step_id.in_(step_ids)), name)
    _delete_and_log(
        steps.delete().where(steps.c.id.in_(step_ids)), "context_steps.legacy_message_copy"
    )

    blobs = sa.table("context_blobs", sa.column("sha256", sa.String()))
    still_used = sa.exists(
        sa.select(1).select_from(steps).where(steps.c.result_sha256 == blobs.c.sha256)
    ).correlate(blobs)
    _delete_and_log(
        blobs.delete().where(blobs.c.sha256.in_(sa.select(retired.c.sha256)), ~still_used),
        "context_blobs.unreferenced_legacy_message_copy",
    )
    op.drop_table(retired.name)


def _delete_and_log(statement, name: str) -> None:
    result = op.get_bind().execute(statement)
    count = getattr(result, "rowcount", None)
    if count is not None:
        logger.info("context-v2: %s removed=%d", name, count)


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
    # The old writers can rebuild observations, but deleted summaries and
    # session bindings can only be restored from a pre-upgrade database copy.
    op.drop_index("ix_context_run_inputs_task_id", table_name="context_run_inputs")
    op.drop_table("context_run_inputs")
    op.drop_index("ix_context_handoff_refs_task_id", table_name="context_handoff_refs")
    op.drop_table("context_handoff_refs")
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.drop_column("context_source_id")

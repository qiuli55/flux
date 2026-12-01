"""自动化 / 只读文件库 / 执行 Agent 附加能力（R5-R7）

- ``agent_capabilities``：按执行 Agent 独立存储的五个开关；
- ``automations`` / ``automation_runs``：定时或手动运行的独立任务与运行历史；
- ``file_library``：用户上传 / Agent 投递的文档与媒体只读索引；
- ``tasks`` 增列：能力快照、自动化工作目录与来源。

Revision ID: b2d4f6a8c0e1
Revises: a1c3e5f70b92
Create Date: 2026-12-01 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b2d4f6a8c0e1"
down_revision: str | Sequence[str] | None = "a1c3e5f70b92"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

def _timestamps() -> tuple[sa.Column, sa.Column]:
    return (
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
    )


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "agent_capabilities",
        sa.Column("agent", sa.String(length=64), nullable=False),
        sa.Column("report_progress", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("pop_choices", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("builtin_browser", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("desktop_control", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("create_automations", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("agent_capabilities", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_agent_capabilities_agent"), ["agent"], unique=True
        )

    op.create_table(
        "automations",
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("agent", sa.String(length=64), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("working_directory", sa.String(length=1024), nullable=False, server_default=""),
        sa.Column("trigger", sa.String(length=16), nullable=False, server_default="manual"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("schedule", sa.JSON(), nullable=True),
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="UTC"),
        sa.Column(
            "permission_mode", sa.String(length=16), nullable=False, server_default="normal"
        ),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="user"),
        sa.Column("created_by_agent", sa.String(length=64), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("automations", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_automations_agent"), ["agent"], unique=False)
        batch_op.create_index(batch_op.f("ix_automations_trigger"), ["trigger"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_automations_next_run_at"), ["next_run_at"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_automations_deleted_at"), ["deleted_at"], unique=False
        )

    op.create_table(
        "automation_runs",
        sa.Column("automation_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("trigger", sa.String(length=16), nullable=False, server_default="manual"),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(["automation_id"], ["automations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("automation_runs", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_automation_runs_automation_id"), ["automation_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_automation_runs_status"), ["status"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_automation_runs_task_id"), ["task_id"], unique=False
        )

    op.create_table(
        "file_library",
        sa.Column("file_name", sa.String(length=512), nullable=False),
        sa.Column("path", sa.String(length=2048), nullable=False),
        sa.Column("mime", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("agent", sa.String(length=64), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("file_library", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_file_library_kind"), ["kind"], unique=False)
        batch_op.create_index(batch_op.f("ix_file_library_source"), ["source"], unique=False)
        batch_op.create_index(batch_op.f("ix_file_library_task_id"), ["task_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_file_library_agent"), ["agent"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_file_library_last_seen_at"), ["last_seen_at"], unique=False
        )

    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("agent_capabilities", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("workspace_root", sa.String(length=1024), nullable=True))
        batch_op.add_column(sa.Column("automation_id", sa.Uuid(), nullable=True))
        batch_op.create_index(
            batch_op.f("ix_tasks_automation_id"), ["automation_id"], unique=False
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_tasks_automation_id"))
        batch_op.drop_column("automation_id")
        batch_op.drop_column("workspace_root")
        batch_op.drop_column("agent_capabilities")

    with op.batch_alter_table("file_library", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_file_library_last_seen_at"))
        batch_op.drop_index(batch_op.f("ix_file_library_agent"))
        batch_op.drop_index(batch_op.f("ix_file_library_task_id"))
        batch_op.drop_index(batch_op.f("ix_file_library_source"))
        batch_op.drop_index(batch_op.f("ix_file_library_kind"))
    op.drop_table("file_library")

    with op.batch_alter_table("automation_runs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_automation_runs_task_id"))
        batch_op.drop_index(batch_op.f("ix_automation_runs_status"))
        batch_op.drop_index(batch_op.f("ix_automation_runs_automation_id"))
    op.drop_table("automation_runs")

    with op.batch_alter_table("automations", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_automations_deleted_at"))
        batch_op.drop_index(batch_op.f("ix_automations_next_run_at"))
        batch_op.drop_index(batch_op.f("ix_automations_trigger"))
        batch_op.drop_index(batch_op.f("ix_automations_agent"))
    op.drop_table("automations")

    with op.batch_alter_table("agent_capabilities", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_agent_capabilities_agent"))
    op.drop_table("agent_capabilities")

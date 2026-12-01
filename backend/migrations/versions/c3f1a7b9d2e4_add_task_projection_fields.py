"""任务投影与消息幂等字段（BE-01）

- ``tasks.title``：用户可改的对话名称；
- ``tasks.state_version``：状态 / 轮次版本号，创建时为 1；
- ``tasks.client_operation_id``：创建接口幂等键（可空，唯一）；
- ``task_messages.client_message_id``：发送接口幂等键（可空，任务内唯一）。

不新增 ``tasks.updated_at``：TimestampMixin 已有该列，本包只在消息写入与状态变化时
刷新它，并把它输出到投影。

Revision ID: c3f1a7b9d2e4
Revises: b2d4f6a8c0e1
Create Date: 2026-12-02 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3f1a7b9d2e4"
down_revision: str | Sequence[str] | None = "b2d4f6a8c0e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("title", sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column(
                "state_version",
                sa.Integer(),
                nullable=False,
                server_default="1",
            )
        )
        batch_op.add_column(sa.Column("client_operation_id", sa.String(length=64), nullable=True))
        batch_op.create_index(
            batch_op.f("ix_tasks_client_operation_id"),
            ["client_operation_id"],
            unique=True,
        )

    with op.batch_alter_table("task_messages", schema=None) as batch_op:
        batch_op.add_column(sa.Column("client_message_id", sa.String(length=64), nullable=True))
        batch_op.create_index(
            "uq_task_messages_task_client_message",
            ["task_id", "client_message_id"],
            unique=True,
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("task_messages", schema=None) as batch_op:
        batch_op.drop_index("uq_task_messages_task_client_message")
        batch_op.drop_column("client_message_id")

    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_tasks_client_operation_id"))
        batch_op.drop_column("client_operation_id")
        batch_op.drop_column("state_version")
        batch_op.drop_column("title")

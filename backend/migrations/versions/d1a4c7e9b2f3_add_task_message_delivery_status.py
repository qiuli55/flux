"""task_messages.delivery_status：排队 Agent 消息的持久化交付状态（BE-01 裁定 4）

- ``NULL``：普通消息（不参与自动交付）；
- ``queued``：运行中排队，本轮结束后自动交给执行 Agent；
- ``pending_send``：进程重启后待用户点击「继续发送」；
- ``delivered``：已交给执行 Agent。

重新交付所需的正文在 ``content``，附件 id / execution / skill / connectors 在
``payload``；不写服务器路径。

Revision ID: d1a4c7e9b2f3
Revises: c3f1a7b9d2e4
Create Date: 2026-12-02 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d1a4c7e9b2f3"
down_revision: str | Sequence[str] | None = "c3f1a7b9d2e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CHECK_SQL = "delivery_status IS NULL OR delivery_status IN ('queued', 'pending_send', 'delivered')"


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("task_messages", schema=None) as batch_op:
        batch_op.add_column(sa.Column("delivery_status", sa.String(length=16), nullable=True))
        batch_op.create_index(
            batch_op.f("ix_task_messages_delivery_status"),
            ["delivery_status"],
            unique=False,
        )
        batch_op.create_check_constraint("ck_task_messages_delivery_status", _CHECK_SQL)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("task_messages", schema=None) as batch_op:
        batch_op.drop_constraint("ck_task_messages_delivery_status", type_="check")
        batch_op.drop_index(batch_op.f("ix_task_messages_delivery_status"))
        batch_op.drop_column("delivery_status")

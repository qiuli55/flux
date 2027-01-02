"""tasks 补模型来源 / 选择版本，新增轮次快照与推理关联

内置模型实施单 §5.3：

1. `tasks` 增加 `model_source、offer_id、price_version、selection_revision、selection_state`，
   保留 `model / api_key_id` 兼容原有自备与原生逻辑；
2. 新增 `task_turns`（轮次快照与待执行记录），`(account_scope, device_id, client_message_id)` 唯一；
3. 新增 `turn_inference_refs`（逻辑请求号、步骤、是否已出站、最近账务状态）。

升级只新增可空列，不重写历史语义：历史任务在 `api_key_id` 非空时按 `byok`、为空时按
`native` 解释，**绝不回填 `flux`**；引用已失效 / 已删除 Key 的历史任务标为需重选。
降级只删新增列与表，不触碰原有 `model / api_key_id`。

Revision ID: c7d1e4a9b2f3
Revises: e3d4c5b6a7f8
Create Date: 2026-12-17 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7d1e4a9b2f3"
down_revision: str | Sequence[str] | None = "e3d4c5b6a7f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # SQLite 不支持 ALTER COLUMN，显式 batch 保证本地与 PostgreSQL 都能跑。
    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("model_source", sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column("offer_id", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("price_version", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("selection_revision", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("selection_state", sa.String(length=32), nullable=True))

    # 历史记录按原契约回填来源：有 api_key_id → byok，没有 → native。
    # 这里**绝不**写 flux：历史任务自动变成付费是最不能接受的回归。
    op.execute(
        "UPDATE tasks SET model_source = 'byok' WHERE api_key_id IS NOT NULL "
        "AND model_source IS NULL"
    )
    op.execute("UPDATE tasks SET model_source = 'native' WHERE model_source IS NULL")
    op.execute("UPDATE tasks SET selection_revision = 1 WHERE selection_revision IS NULL")
    # 引用已失效 / 已删除 Key 的历史任务标为需重选：不自动回落成原生或内置。
    op.execute(
        "UPDATE tasks SET selection_state = 'needs_reselection' "
        "WHERE api_key_id IS NOT NULL "
        "AND api_key_id NOT IN (SELECT id FROM api_keys)"
    )
    op.execute("UPDATE tasks SET selection_state = 'ready' WHERE selection_state IS NULL")

    op.create_table(
        "task_turns",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account_scope", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("device_id", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("client_message_id", sa.String(length=64), nullable=False),
        sa.Column("payload_digest", sa.String(length=64), nullable=False),
        sa.Column("selection_snapshot", sa.JSON(), nullable=True),
        sa.Column("grant_ref", sa.LargeBinary(), nullable=True),
        sa.Column("run_id", sa.String(length=64), nullable=True),
        sa.Column("state", sa.String(length=32), nullable=False, server_default="accepted"),
        sa.Column("retry_state", sa.String(length=32), nullable=False, server_default="none"),
        sa.Column("extra", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "account_scope",
            "device_id",
            "client_message_id",
            name="uq_task_turns_scope_device_message",
        ),
    )
    with op.batch_alter_table("task_turns", schema=None) as batch_op:
        batch_op.create_index("ix_task_turns_task_id", ["task_id"])
        batch_op.create_index("ix_task_turns_run_id", ["run_id"])
        batch_op.create_index("ix_task_turns_state", ["state"])

    op.create_table(
        "turn_inference_refs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=True),
        sa.Column("logical_request_id", sa.String(length=64), nullable=False),
        sa.Column("step_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("dispatched", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("billing_state", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["turn_id"], ["task_turns.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("turn_id", "logical_request_id", name="uq_turn_inference_logical"),
    )
    with op.batch_alter_table("turn_inference_refs", schema=None) as batch_op:
        batch_op.create_index("ix_turn_inference_refs_turn_id", ["turn_id"])
        batch_op.create_index("ix_turn_inference_refs_run_id", ["run_id"])


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("turn_inference_refs", schema=None) as batch_op:
        batch_op.drop_index("ix_turn_inference_refs_run_id")
        batch_op.drop_index("ix_turn_inference_refs_turn_id")
    op.drop_table("turn_inference_refs")

    with op.batch_alter_table("task_turns", schema=None) as batch_op:
        batch_op.drop_index("ix_task_turns_state")
        batch_op.drop_index("ix_task_turns_run_id")
        batch_op.drop_index("ix_task_turns_task_id")
    op.drop_table("task_turns")

    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.drop_column("selection_state")
        batch_op.drop_column("selection_revision")
        batch_op.drop_column("price_version")
        batch_op.drop_column("offer_id")
        batch_op.drop_column("model_source")

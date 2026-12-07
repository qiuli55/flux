"""add anthropic_base_url column to api_keys table

支持密钥库同一条记录同时配置 OpenAI 格式端点（base_url）与 AC（Anthropic Compatible）格式端点
（anthropic_base_url），两者不必全填、至少填一个即可；Claude Code 等仅支持 AC 格式的 Agent 自动选用
anthropic_base_url，常规 Agent 选用 base_url。

Revision ID: f3a8c1d2e5b7
Revises: c2e9f1a4b8d3
Create Date: 2026-12-07 17:35:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3a8c1d2e5b7"
down_revision: str | Sequence[str] | None = "c2e9f1a4b8d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("api_keys", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "anthropic_base_url",
                sa.String(length=256),
                nullable=False,
                server_default="",
            )
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("api_keys", schema=None) as batch_op:
        batch_op.drop_column("anthropic_base_url")

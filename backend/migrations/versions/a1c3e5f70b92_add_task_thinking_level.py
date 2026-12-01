"""任务思考档位（R2）

`tasks.thinking_level` 保存「关闭 / 低 / 中 / 高」四档；只影响下一轮 Run 的原生
思考参数。默认 none（关闭），旧数据由 server_default 补齐。

Revision ID: a1c3e5f70b92
Revises: b8e4c1a9d2f7
Create Date: 2026-12-01 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1c3e5f70b92"
down_revision: str | Sequence[str] | None = "b8e4c1a9d2f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "tasks",
        sa.Column(
            "thinking_level",
            sa.String(length=16),
            nullable=False,
            server_default="none",
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("tasks", "thinking_level")

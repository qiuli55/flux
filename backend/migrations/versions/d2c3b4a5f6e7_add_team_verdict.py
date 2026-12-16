"""团队复核结论落库：job 单独记录 verifier 意见，否定结论会影响最终状态。

Revision ID: d2c3b4a5f6e7
Revises: c1a2b3d4e5f6
Create Date: 2026-12-16 15:10:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "d2c3b4a5f6e7"
down_revision = "c1a2b3d4e5f6"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("team_jobs", sa.Column("verdict", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("team_jobs", "verdict")

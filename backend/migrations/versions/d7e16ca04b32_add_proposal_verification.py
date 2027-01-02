"""Persist test and rollback evidence alongside the proposal it verified."""

import sqlalchemy as sa
from alembic import op

revision = "d7e16ca04b32"
down_revision = "b8e4c1a9d2f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("virtual_changes", sa.Column("verification", sa.JSON(), nullable=True))
    op.add_column("virtual_changes", sa.Column("rejection_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("virtual_changes", "rejection_reason")
    op.drop_column("virtual_changes", "verification")

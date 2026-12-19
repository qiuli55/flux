"""Persist conversation wake subscriptions and their last observed state."""

import sqlalchemy as sa
from alembic import op

revision = "c07d65a3f821"
down_revision = "a8cf704d9132"


def upgrade():
    op.add_column("tasks", sa.Column("wake_policy", sa.JSON))


def downgrade():
    op.drop_column("tasks", "wake_policy")

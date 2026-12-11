"""Store optional per-model profiles alongside legacy model IDs."""

import sqlalchemy as sa
from alembic import op

revision = "f9c3b6a1e4d2"
down_revision = "b8d2f4e6a9c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("api_keys", sa.Column("model_profiles", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("api_keys", "model_profiles")

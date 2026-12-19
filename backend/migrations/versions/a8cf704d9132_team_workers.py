"""Durable worker membership and reservations, including pre-upgrade jobs."""

import uuid

import sqlalchemy as sa
from alembic import op

revision = "a8cf704d9132"
down_revision = "b9e70ca45813"


def upgrade():
    op.add_column("tasks", sa.Column("context_compact_seq", sa.Integer))
    op.add_column("api_keys", sa.Column("model_configurations", sa.JSON))
    op.add_column("api_keys", sa.Column("model_catalog", sa.JSON))
    op.add_column("tasks", sa.Column("team_job_id", sa.Uuid))
    op.add_column("tasks", sa.Column("team_slot", sa.String(32)))
    op.create_index("ix_tasks_team_job_id", "tasks", ["team_job_id"])
    jobs = sa.table("team_jobs", sa.column("id", sa.Uuid), sa.column("members", sa.JSON))
    tasks = sa.table("tasks", sa.column("id", sa.Uuid), sa.column("team_job_id", sa.Uuid))
    db = op.get_bind()
    for job in db.execute(sa.select(jobs)):
        for member in job.members or []:
            db.execute(
                tasks.update()
                .where(tasks.c.id == uuid.UUID(member["task_id"]))
                .values(team_job_id=job.id)
            )


def downgrade():
    op.drop_column("tasks", "context_compact_seq")
    op.drop_column("api_keys", "model_catalog")
    op.drop_column("api_keys", "model_configurations")
    op.drop_index("ix_tasks_team_job_id", table_name="tasks")
    op.drop_column("tasks", "team_slot")
    op.drop_column("tasks", "team_job_id")

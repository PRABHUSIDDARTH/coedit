"""council runs a separate worker process should pick up

worker_job is null for a run the API process runs itself (today's behaviour, and still the only way for a
run that carries a key typed into the request: custom seats). A run with worker_job set waits in `queued`
until a worker (`python -m app.worker`) claims it with a lease.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("council_runs", sa.Column("worker_job", postgresql.JSONB(), nullable=True))
    op.create_index(
        "ix_council_runs_worker_queue",
        "council_runs",
        ["created_at"],
        postgresql_where=sa.text("worker_job is not null and status = 'queued'"),
    )


def downgrade() -> None:
    op.drop_index("ix_council_runs_worker_queue", table_name="council_runs")
    op.drop_column("council_runs", "worker_job")

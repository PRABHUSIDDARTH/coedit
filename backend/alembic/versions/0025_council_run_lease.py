"""lease columns for council runs, so API replicas can tell a live run from a dead one

A run is an in-process task. owner_id names the process running it and lease_expires_at is pushed
forward by that process while it lives. A run whose lease has lapsed (or that never had one) lost its
process. Both columns are null for finished runs. Downgrade drops them.

Revision ID: 0025
Revises: 0023
Create Date: 2026-12-19
"""

import sqlalchemy as sa

from alembic import op

revision = "0025"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("council_runs", sa.Column("owner_id", sa.Text(), nullable=True))
    op.add_column(
        "council_runs", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("council_runs", "lease_expires_at")
    op.drop_column("council_runs", "owner_id")

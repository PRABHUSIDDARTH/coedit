"""council steps: each call's time limit and retries

Only adds nullable columns, so it can be downgraded.

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-28
"""

import sqlalchemy as sa

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("council_steps", sa.Column("timeout_seconds", sa.Integer()))
    op.add_column("council_steps", sa.Column("sdk_retries", sa.Integer()))
    op.add_column("council_steps", sa.Column("retry_of", sa.Text()))


def downgrade() -> None:
    for column in ("retry_of", "sdk_retries", "timeout_seconds"):
        op.drop_column("council_steps", column)

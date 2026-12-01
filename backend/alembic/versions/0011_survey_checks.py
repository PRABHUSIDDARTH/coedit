"""survey checks: architecture stage and its problems; mark runs whose seats are one model

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-28
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE council_stage ADD VALUE IF NOT EXISTS 'architecture'")
    op.add_column(
        "council_runs",
        sa.Column("single_model", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column("survey_runs", sa.Column("architecture_problems", postgresql.JSONB()))


def downgrade() -> None:
    # PostgreSQL cannot remove enum values: the added stage stays.
    op.drop_column("survey_runs", "architecture_problems")
    op.drop_column("council_runs", "single_model")

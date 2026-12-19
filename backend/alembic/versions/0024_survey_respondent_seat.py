"""founder survey: respondents answered by one of the user's own seats

Adds nullable respondent_seat/batch_size/respondent_cost_cap_usd and the survey's own spend
counters to survey_runs. Existing rows are local-server surveys (respondent_seat NULL).

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-19
"""

import sqlalchemy as sa

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("survey_runs", sa.Column("respondent_seat", sa.Text(), nullable=True))
    op.add_column("survey_runs", sa.Column("batch_size", sa.Integer(), nullable=True))
    op.add_column(
        "survey_runs", sa.Column("respondent_cost_cap_usd", sa.Numeric(12, 6), nullable=True)
    )
    op.add_column(
        "survey_runs",
        sa.Column("respondent_cost_usd", sa.Numeric(12, 6), server_default="0", nullable=False),
    )
    op.add_column(
        "survey_runs",
        sa.Column("respondent_tokens", sa.BigInteger(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    for column in (
        "respondent_tokens",
        "respondent_cost_usd",
        "respondent_cost_cap_usd",
        "batch_size",
        "respondent_seat",
    ):
        op.drop_column("survey_runs", column)

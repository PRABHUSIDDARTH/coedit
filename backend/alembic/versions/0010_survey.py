"""founder survey: tables for the survey, its answers and artifacts; new run statuses and stages

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-28
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def _uuid() -> sa.types.TypeEngine:
    return postgresql.UUID(as_uuid=True)


def _created() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    # not used in this migration, so adding them inside the transaction is allowed
    for value in ("surveying", "revising", "contracting", "cancelled"):
        op.execute(f"ALTER TYPE council_run_status ADD VALUE IF NOT EXISTS '{value}'")
    for value in ("revision", "contracts"):
        op.execute(f"ALTER TYPE council_stage ADD VALUE IF NOT EXISTS '{value}'")
    op.create_table(
        "survey_runs",
        sa.Column(
            "run_id",
            _uuid(),
            sa.ForeignKey("council_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("seed", sa.BigInteger(), nullable=False),
        sa.Column("concurrency", sa.Integer(), nullable=False),
        sa.Column("weights", postgresql.JSONB(), nullable=False),
        sa.Column("stats", postgresql.JSONB(), nullable=True),
        sa.Column("findings", postgresql.JSONB(), nullable=True),
        sa.Column("revised_plan", sa.Text(), nullable=True),
        sa.Column("changes", postgresql.JSONB(), nullable=True),
        sa.Column("rejected_changes", postgresql.JSONB(), nullable=True),
        sa.Column("contract_problems", postgresql.JSONB(), nullable=True),
        _created(),
    )
    for table, extra, unique in (
        (
            "survey_answers",
            [
                sa.Column("persona_index", sa.Integer(), nullable=False),
                sa.Column("persona", postgresql.JSONB(), nullable=False),
                sa.Column("status", sa.Text(), nullable=False),
                sa.Column("answers", postgresql.JSONB(), nullable=True),
                sa.Column("attempts", sa.Integer(), nullable=False),
                sa.Column("reason", sa.Text(), nullable=True),
            ],
            ("persona_index", "uq_survey_answers_persona"),
        ),
        (
            "survey_artifacts",
            [
                sa.Column("name", sa.Text(), nullable=False),
                sa.Column("content", sa.Text(), nullable=False),
            ],
            ("name", "uq_survey_artifacts_name"),
        ),
    ):
        op.create_table(
            table,
            sa.Column("id", _uuid(), primary_key=True),
            sa.Column(
                "run_id",
                _uuid(),
                sa.ForeignKey("survey_runs.run_id", ondelete="CASCADE"),
                nullable=False,
            ),
            *extra,
            _created(),
            sa.UniqueConstraint("run_id", unique[0], name=unique[1]),
        )
        op.create_index(f"ix_{table}_run_id", table, ["run_id"])


def downgrade() -> None:
    # PostgreSQL cannot remove enum values: the added statuses and stages stay.
    op.drop_table("survey_artifacts")
    op.drop_table("survey_answers")
    op.drop_table("survey_runs")

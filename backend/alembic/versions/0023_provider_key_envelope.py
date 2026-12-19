"""envelope encryption, usage and an event log for provider API keys

Existing rows stay readable: enc_version 1 is the old direct seal under the master key, and the
vault rewraps them to version 2 on use or with `python -m app.keyvault_cli rewrap`.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "provider_keys",
        sa.Column("enc_version", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column("provider_keys", sa.Column("wrapped_dek", sa.LargeBinary(), nullable=True))
    op.add_column("provider_keys", sa.Column("kek_id", sa.Text(), nullable=True))
    op.add_column(
        "provider_keys", sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "provider_keys", sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "provider_keys",
        sa.Column("use_count", sa.BigInteger(), server_default="0", nullable=False),
    )
    op.create_table(
        "provider_key_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "provider",
            postgresql.ENUM(
                "anthropic", "openai", "google", name="llm_provider", create_type=False
            ),
            nullable=False,
        ),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_provider_key_events_user", "provider_key_events", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_provider_key_events_user", table_name="provider_key_events")
    op.drop_table("provider_key_events")
    for col in ("use_count", "last_used_at", "rotated_at", "kek_id", "wrapped_dek", "enc_version"):
        op.drop_column("provider_keys", col)

"""per-user storage connections (Google Drive)

Adds the storage_connections table and file_versions.storage_connection_id. Nothing uses them
yet. A downgrade drops both, and with them the stored (encrypted) tokens.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-19
"""

import sqlalchemy as sa

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "storage_connections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("account_email", sa.Text(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("scopes", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="ok", nullable=False),
        sa.Column("folder_id", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("user_id", "kind", name="uq_storage_connections_user_kind"),
    )
    op.add_column(
        "file_versions",
        sa.Column(
            "storage_connection_id",
            sa.Uuid(),
            sa.ForeignKey("storage_connections.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("file_versions", "storage_connection_id")
    op.drop_table("storage_connections")

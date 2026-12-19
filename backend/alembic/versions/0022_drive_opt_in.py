"""per-user opt-in for storing new files in Google Drive

Adds storage_connections.use_for_new_files, false for every existing connection. A downgrade drops
the column, which turns the choice off.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-19
"""

import sqlalchemy as sa

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "storage_connections",
        sa.Column("use_for_new_files", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("storage_connections", "use_for_new_files")

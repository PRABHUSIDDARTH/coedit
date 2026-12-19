"""users.session_version: lets a user sign out every browser session at once

Browser session tokens carry the version they were issued under; bumping the column makes all
of them invalid. Tokens issued before this migration carry no version and count as 0, which is
the column's default, so nobody is signed out by deploying it. A downgrade drops the column and
makes old tokens valid again.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-19
"""

import sqlalchemy as sa

from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("session_version", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("users", "session_version")

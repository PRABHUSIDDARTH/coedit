"""slides files: a `slides` file kind (the deck itself is the Yjs state in doc_states)

Revision ID: 0026
Revises: 0022
Create Date: 2026-12-19
"""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE file_kind ADD VALUE IF NOT EXISTS 'slides'")


def downgrade() -> None:
    """DESTRUCTIVE for decks: Postgres cannot drop an enum value, so slides files are deleted
    and the type is rebuilt without it."""
    op.execute("DELETE FROM files WHERE kind = 'slides'")
    op.execute("ALTER TYPE file_kind RENAME TO file_kind_old")
    op.execute("CREATE TYPE file_kind AS ENUM ('doc', 'sheet', 'blob', 'canvas')")
    op.execute("ALTER TABLE files ALTER COLUMN kind TYPE file_kind USING kind::text::file_kind")
    op.execute("DROP TYPE file_kind_old")

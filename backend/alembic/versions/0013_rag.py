"""Workspace RAG: chunks with embeddings, and what each file was indexed from.

Fully reversible (two tables and one trigger; no enum values). The index can be rebuilt.

Revision ID: 0013
Revises: 0012
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rag_files",
        sa.Column("file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("stamp", sa.Text(), nullable=False),
        sa.Column("indexed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "rag_chunks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("locator", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedder", sa.Text(), nullable=False),
        sa.Column("embedding", postgresql.ARRAY(sa.REAL()), nullable=False),
        sa.Column(
            "tsv", postgresql.TSVECTOR(), sa.Computed("to_tsvector('english', content)", persisted=True)
        ),
    )
    op.create_index("ix_rag_chunks_file_id", "rag_chunks", ["file_id"])
    op.create_index("ix_rag_chunks_workspace_id", "rag_chunks", ["workspace_id"])
    # No GIN index on tsv: retrieval ranks every readable chunk of one workspace anyway.
    # A deleted file loses its chunks whichever code path deletes it.
    op.execute(
        """
        CREATE FUNCTION rag_forget_deleted_file() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM rag_chunks WHERE file_id = NEW.id;
            DELETE FROM rag_files WHERE file_id = NEW.id;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER rag_forget_deleted_file AFTER UPDATE OF deleted_at ON files
        FOR EACH ROW WHEN (NEW.deleted_at IS NOT NULL)
        EXECUTE FUNCTION rag_forget_deleted_file()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER rag_forget_deleted_file ON files")
    op.execute("DROP FUNCTION rag_forget_deleted_file()")
    op.drop_table("rag_chunks")
    op.drop_table("rag_files")

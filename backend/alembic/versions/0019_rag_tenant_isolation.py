"""RAG tenant isolation: a chunk's workspace must be its file's workspace, and row-level security.

Two guards on `rag_chunks`, both reversible, no data is rewritten:

1. A composite foreign key (file_id, workspace_id) -> files (id, workspace_id). Whatever role
   the application uses (a superuser included), the database refuses a chunk whose workspace
   differs from its file's. Needs a unique constraint on files (id, workspace_id).
2. Row-level security, policy `rag_chunks_tenant`: a row is visible and writable only when
   `workspace_id` equals the transaction's `app.workspace_id` setting; unset means no rows.
   RLS is enabled but NOT forced, so it applies to roles that do not own the table and
   not to the owner or a superuser (the role the current deployment uses). It protects only
   once the application connects as a separate, non-owner role (see docs/RAG_PLAN.md, section
   "Tenant isolation"). The code already sets `app.workspace_id` on every path.

`rag_forget_deleted_file` becomes SECURITY DEFINER, so soft-deleting a file still removes its
chunks when the deleting session has no `app.workspace_id` set or is subject to RLS.

Revision ID: 0019
Revises: 0018
"""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Derived data: a chunk that disagrees with its file about the workspace is dropped, and its
    # file is indexed again on the next ask. (Normally there are none.)
    op.execute(
        """
        DELETE FROM rag_files WHERE file_id IN (
            SELECT c.file_id FROM rag_chunks c JOIN files f ON f.id = c.file_id
            WHERE f.workspace_id <> c.workspace_id)
        """
    )
    op.execute(
        """
        DELETE FROM rag_chunks c USING files f
        WHERE f.id = c.file_id AND f.workspace_id <> c.workspace_id
        """
    )
    op.create_unique_constraint("uq_files_id_workspace_id", "files", ["id", "workspace_id"])
    # same name the single-column FK has; ondelete cascade as before
    op.create_foreign_key(
        "fk_rag_chunks_file_workspace",
        "rag_chunks",
        "files",
        ["file_id", "workspace_id"],
        ["id", "workspace_id"],
        ondelete="CASCADE",
    )
    op.execute("ALTER TABLE rag_chunks ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY rag_chunks_tenant ON rag_chunks
        USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid)
        WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid)
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION rag_forget_deleted_file() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
        BEGIN
            DELETE FROM rag_chunks WHERE file_id = NEW.id;
            DELETE FROM rag_files WHERE file_id = NEW.id;
            RETURN NEW;
        END $$
        """
    )


def downgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION rag_forget_deleted_file() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM rag_chunks WHERE file_id = NEW.id;
            DELETE FROM rag_files WHERE file_id = NEW.id;
            RETURN NEW;
        END $$
        """
    )
    op.execute("DROP POLICY rag_chunks_tenant ON rag_chunks")
    op.execute("ALTER TABLE rag_chunks DISABLE ROW LEVEL SECURITY")
    op.drop_constraint("fk_rag_chunks_file_workspace", "rag_chunks", type_="foreignkey")
    op.drop_constraint("uq_files_id_workspace_id", "files", type_="unique")

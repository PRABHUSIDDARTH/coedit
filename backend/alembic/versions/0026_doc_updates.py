"""append-only update log for docs and sheets

The sync service used to rewrite a document's whole Yjs state on every flush. It now appends the
changes since the last flush to doc_updates and rewrites doc_states (the snapshot) only when the log
has grown (docs/SCALE_AUDIT.md, G1). The current state of a file is its snapshot plus its updates in id
order. Existing documents keep their doc_states row and have no updates. A downgrade drops the log: edits
not yet folded into a snapshot are lost, so run it only with the sync service stopped after it has flushed.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-19
"""

import sqlalchemy as sa

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "doc_updates",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "file_id",
            sa.Uuid(),
            sa.ForeignKey("files.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("update", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_doc_updates_file_id_id", "doc_updates", ["file_id", "id"])


def downgrade() -> None:
    op.drop_index("ix_doc_updates_file_id_id", table_name="doc_updates")
    op.drop_table("doc_updates")

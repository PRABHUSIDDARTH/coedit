"""The tenant of a RAG request is its workspace. Every path that reads or writes `rag_chunks`
calls `scope_to_workspace` first, so that row-level security (migration 0019) can limit the
statements to that workspace once the application connects as a role that is subject to it.

The setting lasts for the current transaction only, so call this again after a commit.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def scope_to_workspace(db: AsyncSession, workspace_id: uuid.UUID) -> None:
    await db.execute(
        text("SELECT set_config('app.workspace_id', :workspace_id, true)"),
        {"workspace_id": str(workspace_id)},
    )

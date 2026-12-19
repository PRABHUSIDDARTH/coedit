"""Current Yjs state of a doc or sheet: its snapshot (`doc_states`) plus the updates the sync service
appended since (`doc_updates`). Read-only: the API never writes either table."""

import uuid
from datetime import datetime

import pycrdt
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DocState, DocUpdate


def merge(snapshot: bytes | None, updates: list[bytes]) -> bytes | None:
    """One state from a snapshot and the updates after it; None if there is neither."""
    parts = ([snapshot] if snapshot is not None else []) + updates
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else pycrdt.merge_updates(*parts)


async def load_state(db: AsyncSession, file_id: uuid.UUID) -> bytes | None:
    snapshot = await db.scalar(select(DocState.state).where(DocState.file_id == file_id))
    updates = (
        await db.scalars(
            select(DocUpdate.update).where(DocUpdate.file_id == file_id).order_by(DocUpdate.id)
        )
    ).all()
    return merge(snapshot, list(updates))


def last_written(file_id_column):
    """SQL: when this file's document last changed (newest of snapshot and update); NULL if never."""
    newest_update = (
        select(func.max(DocUpdate.created_at))
        .where(DocUpdate.file_id == file_id_column)
        .scalar_subquery()
    )
    newest_snapshot = (
        select(DocState.updated_at).where(DocState.file_id == file_id_column).scalar_subquery()
    )
    return func.greatest(newest_snapshot, newest_update)


async def last_written_at(db: AsyncSession, file_id: uuid.UUID) -> datetime | None:
    return await db.scalar(select(last_written(file_id)))

"""Storage caps, per user and for the whole server (0 = no cap).

What counts: every uploaded version kept on this server (deleted files too: nothing is purged, so
they still take disk; versions in a user's own Google Drive do not), canvas scenes, and the stored state of docs and sheets. Identical uploads count once each,
although the local backend stores them once, so the figure is never below what is on disk.

What is enforced: the API refuses uploads and growing canvas saves that would pass a cap, and new
council runs when no room is left. NOT enforced: edits to docs and sheets, which the sync server
writes to the database itself. They count, so they can use up the room for everything else, but
they are not refused.
"""

import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import CanvasScene, DocState, DocUpdate, File, FileVersion

_LOCK = "coedit.storage-quota"


async def usage(db: AsyncSession, user_id: uuid.UUID | str | None = None) -> int:
    """Bytes in use by one user, or by everyone. Uploads belong to whoever uploaded them;
    canvases, docs and sheets to whoever created the file."""
    # Versions kept in a user's own Google Drive take no room on this server.
    versions = select(func.coalesce(func.sum(FileVersion.size_bytes), 0)).where(
        FileVersion.storage_connection_id.is_(None)
    )
    canvases = select(func.coalesce(func.sum(CanvasScene.size_bytes), 0)).join(
        File, File.id == CanvasScene.file_id
    )
    states = select(func.coalesce(func.sum(func.octet_length(DocState.state)), 0)).join(
        File, File.id == DocState.file_id
    )
    # appended updates not yet folded into a snapshot (a little more than the state they become)
    logged = select(func.coalesce(func.sum(func.octet_length(DocUpdate.update)), 0)).join(
        File, File.id == DocUpdate.file_id
    )
    if user_id is not None:
        versions = versions.where(FileVersion.created_by == user_id)
        canvases = canvases.where(File.created_by == user_id)
        states = states.where(File.created_by == user_id)
        logged = logged.where(File.created_by == user_id)
    return sum([int(await db.scalar(query)) for query in (versions, canvases, states, logged)])


def _full(message: str) -> HTTPException:
    return HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, message)


async def _check(db: AsyncSession, user_id: uuid.UUID, extra: int) -> None:
    """Raise if `extra` more bytes (0 = any more at all) would pass a cap."""
    settings = get_settings()
    for cap, owner, message in (
        (settings.storage_user_quota_bytes, user_id, "Your storage is full"),
        (settings.storage_total_quota_bytes, None, "This server's storage is full"),
    ):
        if not cap:
            continue
        used = await usage(db, owner)
        if (used + extra > cap) if extra else (used >= cap):
            raise _full(f"{message} (limit {cap // (1024 * 1024)} MB).")


async def reserve(db: AsyncSession, user_id: uuid.UUID, extra: int) -> None:
    """Call before storing `extra` new bytes, in the transaction that records them: a lock held
    until it commits stops two requests from both fitting into the same room."""
    settings = get_settings()
    if extra <= 0 or not (settings.storage_user_quota_bytes or settings.storage_total_quota_bytes):
        return
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(_LOCK))))
    await _check(db, user_id, extra)


async def require_room(db: AsyncSession, user_id: uuid.UUID) -> None:
    """For work whose size is not known yet (a council run writes files at its end)."""
    await _check(db, user_id, 0)

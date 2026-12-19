"""Keeping `rag_chunks` in step with the files.

There is no event from the sync server, so a file is re-indexed when its stamp (the state's
write time, its name, the chunker and the embedder) differs from the one it was indexed with.
This runs for a workspace before each question, so an answer never comes from an older version
than the one stored when it was asked. Deletion does not wait for this: a database trigger
removes the chunks (the first workspace-search migration)."""

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import File, FileKind, RagChunk, RagFile
from app.rag import chunk
from app.rag.embed import Embedder
from app.rag.extract import BadState, doc_segments, sheet_segments, slides_segments
from app.rag.tenant import scope_to_workspace
from app.services import docstate

log = logging.getLogger(__name__)

_EXTRACTORS = {
    FileKind.doc: doc_segments,
    FileKind.sheet: sheet_segments,
    FileKind.slides: slides_segments,
}
_BATCH = 32


@dataclass
class RefreshStats:
    indexed: int = 0
    unreadable: int = 0


def _stamp(name: str, written: datetime | None, embedder: Embedder) -> str:
    return f"{chunk.VERSION}|{embedder.id}|{written.isoformat() if written else '-'}|{name}"


def _vectors(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    out: list[list[float]] = []
    for at in range(0, len(texts), _BATCH):
        out += embedder.embed(texts[at : at + _BATCH])
    return out


def _live_files(workspace_id: uuid.UUID):
    return (
        select(
            File.id,
            File.name,
            File.kind,
            docstate.last_written(File.id).label("updated_at"),
            RagFile.stamp,
        )
        .outerjoin(RagFile, RagFile.file_id == File.id)
        .where(
            File.workspace_id == workspace_id,
            File.deleted_at.is_(None),
            File.kind.in_(list(_EXTRACTORS)),
        )
    )


async def refresh_workspace(
    db: AsyncSession, workspace_id: uuid.UUID, embedder: Embedder
) -> RefreshStats:
    """Re-index what changed. Commits, one file at a time."""
    rows = (await db.execute(_live_files(workspace_id))).all()
    stats = RefreshStats()
    for row in rows:
        if row.stamp != _stamp(row.name, row.updated_at, embedder):
            await _reindex(db, workspace_id, row.id, embedder, stats)
    await db.commit()
    return stats


async def _reindex(
    db: AsyncSession,
    workspace_id: uuid.UUID,
    file_id: uuid.UUID,
    embedder: Embedder,
    stats: RefreshStats,
) -> None:
    # name, state and write time from one statement, so the stamp matches the text
    row = (
        await db.execute(
            select(File.name, File.kind, docstate.last_written(File.id).label("updated_at")).where(
                File.id == file_id, File.deleted_at.is_(None)
            )
        )
    ).first()
    if row is None:
        return
    # read after the stamp's time: a change that lands in between only makes the next ask re-index
    state = await docstate.load_state(db, file_id)
    chunks: list[chunk.Chunk] = []
    truncated = False
    if state is not None:
        try:
            segments = await asyncio.to_thread(_EXTRACTORS[row.kind], state)
            chunks, truncated = chunk.limit(chunk.chunk_segments(segments))
        except BadState as exc:
            log.warning("rag: file %s not indexed: %s", file_id, exc)
            stats.unreadable += 1
    # the file name is part of what is embedded, not of what is stored or quoted
    vectors = await asyncio.to_thread(_vectors, embedder, [f"{row.name}\n{c.text}" for c in chunks])
    # Lock the file: no delete or second indexer can slip in between the check and the write.
    # (The sync server's insert takes a weaker lock and is not blocked.)
    live = await db.scalar(
        select(File.id)
        .where(File.id == file_id, File.deleted_at.is_(None))
        .with_for_update(key_share=True)
    )
    if live is None:
        # nothing was written; a rollback would expire the caller's loaded objects (the user)
        await db.commit()
        return
    await scope_to_workspace(db, workspace_id)
    await db.execute(delete(RagChunk).where(RagChunk.file_id == file_id))
    db.add_all(
        RagChunk(
            id=uuid.uuid4(),
            file_id=file_id,
            workspace_id=workspace_id,
            ordinal=ordinal,
            kind=c.kind,
            locator=c.locator,
            content=c.text,
            embedder=embedder.id,
            embedding=vector,
        )
        for ordinal, (c, vector) in enumerate(zip(chunks, vectors, strict=True))
    )
    stamp = _stamp(row.name, row.updated_at, embedder)
    values = {"stamp": stamp, "truncated": truncated}
    upsert = insert(RagFile).values(file_id=file_id, **values)
    await db.execute(upsert.on_conflict_do_update(index_elements=["file_id"], set_=values))
    await db.commit()
    stats.indexed += 1

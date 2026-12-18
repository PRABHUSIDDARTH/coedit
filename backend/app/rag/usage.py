"""The daily cap on questions that reach a model, and the record of each one's use (table
rag_usage). A question refused before any model call has no row."""

import uuid

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RagUsage

#: midnight today in UTC, by the database's clock
_DAY_START = text("(date_trunc('day', now() at time zone 'utc') at time zone 'utc')")


async def reserve(
    db: AsyncSession,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    provider: str,
    model: str,
    limit: int,
) -> uuid.UUID | None:
    """Call this immediately before the model call. Counts the question against today's cap and
    returns its row, or None if the cap is reached. Commits. The lock makes one user's concurrent questions take turns here, so they
    cannot all pass the same count."""
    await db.execute(
        text("select pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"rag_usage:{user_id}"},
    )
    used = await db.scalar(
        select(func.count())
        .select_from(RagUsage)
        .where(RagUsage.user_id == user_id, RagUsage.created_at >= _DAY_START)
    )
    if used >= limit:
        await db.commit()
        return None
    row = RagUsage(
        id=uuid.uuid4(),
        user_id=user_id,
        workspace_id=workspace_id,
        provider=provider,
        model=model,
    )
    db.add(row)
    await db.commit()
    return row.id


async def finish(db: AsyncSession, usage_id: uuid.UUID, **values: object) -> None:
    """What the model call used, or why it failed (`pipeline.safe_error` only). Commits."""
    await db.execute(update(RagUsage).where(RagUsage.id == usage_id).values(**values))
    await db.commit()

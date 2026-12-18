"""Hybrid retrieval. Every statement here starts from `_READABLE`, so the database itself
limits what is ranked to files the asking user can read; nothing is filtered afterwards.

Read access in Coedit is workspace membership (any role) on a file that is not deleted; there
is no per-file sharing. If that is added, `_READABLE` is the one place retrieval must learn it.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.rag.embed import Embedder
from app.rag.tenant import scope_to_workspace

#: reciprocal rank fusion constant
RRF_K = 60

_READABLE = """
readable AS (
    SELECT f.id, f.name, f.workspace_id
    FROM files f
    JOIN memberships m ON m.workspace_id = f.workspace_id AND m.user_id = :user_id
    WHERE f.workspace_id = :workspace_id AND f.deleted_at IS NULL
)"""

# The chunk must agree with its file about the workspace: the chunk's own copy grants nothing.
# Full text: any of the question's words may match (OR), ranked by cover density.
# Vectors are normalised, so the dot product is the cosine similarity. Exact, no vector index.
_SEARCH = f"""
WITH q AS (
    SELECT NULLIF(replace(plainto_tsquery('english', :question)::text, '&', '|'), '')::tsquery
           AS tsq,
           tsvector_to_array(to_tsvector('english', :question)) AS lexemes
), {_READABLE},
scored AS (
    SELECT c.id, c.file_id, r.name AS file_name, c.ordinal, c.kind, c.locator, c.content,
           (SELECT sum(CAST(a AS float8) * CAST(b AS float8))
              FROM unnest(c.embedding, CAST(:vector AS real[])) AS t(a, b))
               AS similarity,
           -- normalisation 32 is rank / (rank + 1): same order, and below 1
           coalesce(ts_rank_cd(c.tsv, q.tsq, 32), 0) AS lexical,
           coalesce(
               (SELECT count(*)::float8 FROM unnest(q.lexemes) AS l(lexeme)
                 WHERE l.lexeme = ANY (tsvector_to_array(c.tsv)))
               / NULLIF(cardinality(q.lexemes), 0), 0) AS coverage
    FROM rag_chunks c
    JOIN readable r ON r.id = c.file_id AND r.workspace_id = c.workspace_id
    CROSS JOIN q
    WHERE c.embedder = :embedder
),
ranked AS (
    SELECT *,
           row_number() OVER (ORDER BY similarity DESC, id) AS dense_rank,
           row_number() OVER (ORDER BY lexical DESC, similarity DESC, id) AS lexical_rank
    FROM scored
)
SELECT *,
       1.0 / ({RRF_K} + dense_rank)
       + CASE WHEN lexical > 0 THEN 1.0 / ({RRF_K} + lexical_rank) ELSE 0 END AS score
FROM ranked
ORDER BY score DESC, similarity DESC, id
LIMIT :k
"""  # noqa: S608  (constants only; every value is a bound parameter)

_STILL_READABLE = f"""
WITH {_READABLE}
SELECT count(*) FROM rag_chunks c
JOIN readable r ON r.id = c.file_id AND r.workspace_id = c.workspace_id
WHERE c.id = ANY(:ids)
"""  # noqa: S608


_TRUNCATED = f"""
WITH {_READABLE}
SELECT r.id, r.name FROM readable r
JOIN rag_files i ON i.file_id = r.id AND i.truncated
ORDER BY r.name, r.id
LIMIT :k
"""  # noqa: S608


@dataclass(frozen=True)
class Hit:
    chunk_id: uuid.UUID
    file_id: uuid.UUID
    file_name: str
    ordinal: int
    kind: str
    locator: str
    content: str
    similarity: float
    lexical: float  # ts_rank_cd of the question's words, 0 to below 1
    coverage: float  # share of the question's distinct lexemes found in the chunk
    score: float


async def retrieve(
    db: AsyncSession,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    question: str,
    vector: list[float],
    embedder: Embedder,
    k: int,
) -> list[Hit]:
    await scope_to_workspace(db, workspace_id)
    rows = await db.execute(
        text(_SEARCH),
        {
            "user_id": user_id,
            "workspace_id": workspace_id,
            "question": question.replace("\x00", " "),
            "vector": vector,
            "embedder": embedder.id,
            "k": k,
        },
    )
    return [
        Hit(
            row.id,
            row.file_id,
            row.file_name,
            row.ordinal,
            row.kind,
            row.locator,
            row.content,
            float(row.similarity),
            float(row.lexical),
            float(row.coverage),
            float(row.score),
        )
        for row in rows
    ]


async def all_readable(
    db: AsyncSession, user_id: uuid.UUID, workspace_id: uuid.UUID, chunk_ids: list[uuid.UUID]
) -> bool:
    """Are all these chunks still there and still readable by this user?"""
    await scope_to_workspace(db, workspace_id)
    found = await db.scalar(
        text(_STILL_READABLE),
        {"user_id": user_id, "workspace_id": workspace_id, "ids": chunk_ids},
    )
    return found == len(set(chunk_ids))


async def truncated_files(
    db: AsyncSession, user_id: uuid.UUID, workspace_id: uuid.UUID, k: int = 20
) -> list[tuple[uuid.UUID, str]]:
    """(id, name) of readable files that are only partly indexed."""
    await scope_to_workspace(db, workspace_id)
    rows = await db.execute(
        text(_TRUNCATED), {"user_id": user_id, "workspace_id": workspace_id, "k": k}
    )
    return [(row.id, row.name) for row in rows]

"""Tenant isolation of the RAG index: a chunk can only belong to its file's workspace (a foreign
key, true for every database role), and row-level security limits a non-owner role to the
workspace it names. Every secret is a unique canary word."""

import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.db import SessionLocal
from app.models import File, RagChunk
from app.rag.index import refresh_workspace
from app.rag.retrieve import retrieve
from app.rag.tenant import scope_to_workspace
from tests.conftest import World, make_world
from tests.rag_helpers import FakeEmbedder, doc_state, new_file

EMBEDDER = FakeEmbedder()
ROLE = "rag_tenant_test_role"


def canary() -> str:
    return f"canary{uuid.uuid4().hex}"


async def two_workspaces() -> tuple[World, World, str, str, str, str]:
    """Two unrelated workspaces, each with one indexed file holding its own canary."""
    a, b = await make_world(), await make_world()
    word_a, word_b = canary(), canary()
    file_a = await new_file(a.owner, a.workspace_id, "a", doc_state(f"alpha {word_a}"))
    file_b = await new_file(b.owner, b.workspace_id, "b", doc_state(f"beta {word_b}"))
    async with SessionLocal() as db:
        for world in (a, b):
            await refresh_workspace(db, uuid.UUID(world.workspace_id), EMBEDDER)
    return a, b, file_a, file_b, word_a, word_b


@pytest.fixture
async def limited_role():
    """A role that owns nothing, so RLS applies to it. The test database is owned by a superuser."""
    async with SessionLocal() as db:
        await db.execute(text(f"DROP ROLE IF EXISTS {ROLE}"))
        await db.execute(text(f"CREATE ROLE {ROLE}"))
        await db.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON rag_chunks TO {ROLE}"))
        await db.commit()
    yield ROLE
    async with SessionLocal() as db:
        await db.execute(text(f"DROP OWNED BY {ROLE}"))
        await db.execute(text(f"DROP ROLE {ROLE}"))
        await db.commit()


async def test_a_chunk_cannot_name_another_workspace_than_its_file() -> None:
    _a, b, file_a, _, _, _ = await two_workspaces()
    async with SessionLocal() as db:
        db.add(
            RagChunk(
                id=uuid.uuid4(),
                file_id=uuid.UUID(file_a),
                workspace_id=uuid.UUID(b.workspace_id),  # a's file, b's workspace
                ordinal=99,
                kind="doc",
                locator="x",
                content="forged",
                embedder=EMBEDDER.id,
                embedding=[0.0],
            )
        )
        with pytest.raises(IntegrityError):
            await db.commit()


async def test_scope_is_per_transaction_and_unset_means_no_rows(limited_role) -> None:
    a, _b, _, _, _, _ = await two_workspaces()
    async with SessionLocal() as db:
        await db.execute(text(f"SET LOCAL ROLE {limited_role}"))
        assert await db.scalar(select(func.count()).select_from(RagChunk)) == 0  # nothing set
        await scope_to_workspace(db, uuid.UUID(a.workspace_id))
        rows = (await db.execute(select(RagChunk.workspace_id).distinct())).scalars().all()
        assert rows == [uuid.UUID(a.workspace_id)]
        await db.commit()  # the setting, and SET LOCAL ROLE, end with the transaction
        await db.execute(text(f"SET LOCAL ROLE {limited_role}"))
        assert await db.scalar(select(func.count()).select_from(RagChunk)) == 0


async def test_a_restricted_role_cannot_read_or_write_across_workspaces(limited_role) -> None:
    a, b, _file_a, file_b, word_a, word_b = await two_workspaces()
    async with SessionLocal() as db:
        await db.execute(text(f"SET LOCAL ROLE {limited_role}"))
        await scope_to_workspace(db, uuid.UUID(a.workspace_id))
        leaked = await db.scalar(
            select(func.count()).select_from(RagChunk).where(RagChunk.content.contains(word_b))
        )
        assert leaked == 0
        assert (
            await db.scalar(
                select(func.count()).select_from(RagChunk).where(RagChunk.content.contains(word_a))
            )
            > 0
        )
        # b's chunk rows cannot be deleted or changed from a's scope
        gone = await db.execute(text("DELETE FROM rag_chunks WHERE file_id = :f"), {"f": file_b})
        assert gone.rowcount == 0
        # and a row for b cannot be written from a's scope
        with pytest.raises(Exception, match="row-level security"):
            await db.execute(
                text(
                    "INSERT INTO rag_chunks (id, file_id, workspace_id, ordinal, kind, locator,"
                    " content, embedder, embedding) VALUES (:id, :f, :w, 0, 'doc', 'x', 'y', 'e',"
                    " '{0}')"
                ),
                {"id": uuid.uuid4(), "f": file_b, "w": b.workspace_id},
            )


async def test_retrieval_as_a_restricted_role_finds_only_its_workspace(limited_role) -> None:
    a, b, _, _, word_a, word_b = await two_workspaces()
    # the members' tables are not granted to the role: read them as the owner, search as the role
    for world, mine, theirs in ((a, word_a, word_b), (b, word_b, word_a)):
        async with SessionLocal() as db:
            await db.execute(text(f"GRANT SELECT ON files, memberships TO {limited_role}"))
            await db.commit()
            await db.execute(text(f"SET LOCAL ROLE {limited_role}"))
            question = f"alpha beta {mine} {theirs}"
            hits = await retrieve(
                db,
                uuid.UUID(world.users["owner"]["id"]),
                uuid.UUID(world.workspace_id),
                question,
                EMBEDDER.embed([question])[0],
                EMBEDDER,
                50,
            )
        text_found = " ".join(h.content for h in hits)
        assert mine in text_found and theirs not in text_found


async def test_soft_delete_still_removes_chunks_when_the_session_is_scoped_elsewhere() -> None:
    _a, b, file_a, _, _, _ = await two_workspaces()
    async with SessionLocal() as db:
        await scope_to_workspace(db, uuid.UUID(b.workspace_id))  # not the file's workspace
        await db.execute(text("UPDATE files SET deleted_at = now() WHERE id = :f"), {"f": file_a})
        await db.commit()
    async with SessionLocal() as db:
        left = await db.scalar(
            select(func.count()).select_from(RagChunk).where(RagChunk.file_id == uuid.UUID(file_a))
        )
        assert left == 0
        assert await db.get(File, uuid.UUID(file_a)) is not None


async def test_a_file_cannot_change_workspace_while_it_has_chunks() -> None:
    from sqlalchemy import update

    a, _b, _file_a, file_b, _word_a, _word_b = await two_workspaces()
    with pytest.raises(IntegrityError):
        async with SessionLocal() as db:
            await db.execute(
                update(File)
                .where(File.id == uuid.UUID(file_b))
                .values(workspace_id=uuid.UUID(a.workspace_id))
            )
            await db.commit()


async def test_a_forged_workspace_id_in_the_request_body_reaches_nothing() -> None:
    """The workspace comes from the URL and the membership check, never from the body."""
    a, b, _file_a, _file_b, _word_a, word_b = await two_workspaces()
    resp = await a.owner.post(
        f"/api/workspaces/{b.workspace_id}/ask",
        json={"question": word_b, "workspace_id": b.workspace_id},
    )
    assert resp.status_code == 404
    assert word_b not in resp.text

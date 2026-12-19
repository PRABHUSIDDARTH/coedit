"""The sync service appends changes to `doc_updates`; the API must read snapshot + log, not the snapshot alone."""

import uuid

from pycrdt import Doc, XmlElement, XmlFragment, XmlText
from sqlalchemy import select

from app.db import SessionLocal
from app.models import RagChunk
from app.rag.extract import doc_segments
from app.rag.index import refresh_workspace
from app.services import docstate, quota
from tests.conftest import make_world
from tests.rag_helpers import FakeEmbedder, append_update, doc_state, new_file

EMBEDDER = FakeEmbedder()


def _text(state: bytes) -> str:
    return " ".join(s.text for s in doc_segments(state))


def _edit(base: bytes, paragraph: str) -> bytes:
    """The update a client's change to `base` would produce."""
    doc = Doc()
    doc.apply_update(base)
    before = doc.get_state()
    doc.get("default", type=XmlFragment).children.append(
        XmlElement("paragraph", contents=[XmlText(paragraph)])
    )
    return doc.get_update(before)


def test_merge_of_nothing_is_none_and_of_one_part_is_itself() -> None:
    assert docstate.merge(None, []) is None
    state = doc_state("alone")
    assert docstate.merge(state, []) == state
    assert docstate.merge(None, [state]) == state


async def test_state_is_snapshot_plus_log_in_order() -> None:
    world = await make_world()
    base = doc_state("first")
    file_id = await new_file(world.owner, world.workspace_id, "doc", base)
    await append_update(file_id, _edit(base, "second"))
    async with SessionLocal() as db:
        state = await docstate.load_state(db, uuid.UUID(file_id))
    assert state is not None
    assert "first" in _text(state) and "second" in _text(state)


async def test_ask_indexes_text_that_is_only_in_the_log() -> None:
    world = await make_world()
    base = doc_state("old words")
    file_id = await new_file(world.owner, world.workspace_id, "doc", base)
    async with SessionLocal() as db:
        await refresh_workspace(db, uuid.UUID(world.workspace_id), EMBEDDER)
    word = f"canary{uuid.uuid4().hex}"
    await append_update(file_id, _edit(base, f"typed just now {word}"))
    async with SessionLocal() as db:
        await refresh_workspace(db, uuid.UUID(world.workspace_id), EMBEDDER)
        chunks = (
            await db.scalars(select(RagChunk.content).where(RagChunk.file_id == uuid.UUID(file_id)))
        ).all()
    assert any(word in c for c in chunks)


async def test_unflushed_log_counts_toward_a_users_usage() -> None:
    world = await make_world()
    base = doc_state("x")
    file_id = await new_file(world.owner, world.workspace_id, "doc", base)
    owner_id = uuid.UUID(world.users["owner"]["id"])
    async with SessionLocal() as db:
        before = await quota.usage(db, owner_id)
    update = _edit(base, "y" * 1000)
    await append_update(file_id, update)
    async with SessionLocal() as db:
        after = await quota.usage(db, owner_id)
    assert after - before >= len(update)

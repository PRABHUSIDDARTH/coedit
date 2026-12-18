"""A file over the chunk limit is recorded as truncated, and every answer says so."""

# pytest fixtures imported from the answer tests are "redefined" as parameters:
# ruff: noqa: F811

import uuid

import pytest
from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import RagChunk, RagFile
from app.rag import chunk
from tests.conftest import World, make_world
from tests.rag_helpers import doc_state, new_file, set_state
from tests.test_rag_answers import (  # noqa: F401
    Scripted,
    allow_hosted,
    ask,
    model,
    team,
    with_key,
)


def long_doc(paragraphs: int, tail: str = "") -> bytes:
    """Each paragraph is about 700 characters, so each becomes its own chunk."""
    texts = [
        f"Falcon launch date section {n}. " + "filler words here " * 36 for n in range(paragraphs)
    ]
    if tail:
        texts.append(tail + " " + "closing words " * 40)
    return doc_state(*texts)


@pytest.fixture
def small_limit(monkeypatch):
    monkeypatch.setattr(chunk, "MAX_CHUNKS_PER_FILE", 3)


async def stored(file_id: str) -> tuple[bool, int]:
    async with SessionLocal() as db:
        row = await db.get(RagFile, uuid.UUID(file_id))
        count = await db.scalar(
            select(func.count()).select_from(RagChunk).where(RagChunk.file_id == uuid.UUID(file_id))
        )
        return row.truncated, count


async def test_the_limit_keeps_the_first_chunks_and_says_so(small_limit) -> None:
    chunks = [chunk.Chunk("doc", f"block {n}", str(n)) for n in range(5)]
    kept, truncated = chunk.limit(chunks)
    assert ([c.text for c in kept], truncated) == (["0", "1", "2"], True)
    assert chunk.limit(chunks[:3]) == (chunks[:3], False)


async def test_a_truncated_file_is_recorded_and_noted_on_an_answer(
    team: World, model: Scripted, small_limit
) -> None:
    file_id = await new_file(team.owner, team.workspace_id, "Huge", long_doc(5))
    body = (await ask(team.owner, team.workspace_id, "Falcon launch date section")).json()
    assert body["found"] is True
    assert body["notes"] == [
        {"file_id": file_id, "file_name": "Huge", "note": "document truncated"}
    ]
    assert await stored(file_id) == (True, 3)


async def test_a_refusal_carries_the_note_too(team: World, small_limit) -> None:
    # what was asked for is in the part that was dropped
    await new_file(
        team.owner, team.workspace_id, "Huge", long_doc(4, "Zebra migration across Tanzania.")
    )
    body = (await ask(team.owner, team.workspace_id, "Zebra migration across Tanzania?")).json()
    assert body["found"] is False
    assert [n["file_name"] for n in body["notes"]] == ["Huge"]


async def test_the_note_goes_away_when_the_file_fits_again(team: World, small_limit) -> None:
    file_id = await new_file(team.owner, team.workspace_id, "Huge", long_doc(5))
    await ask(team.owner, team.workspace_id, "Falcon launch date")
    await set_state(file_id, long_doc(3))  # exactly at the limit is not truncated
    body = (await ask(team.owner, team.workspace_id, "Falcon launch date")).json()
    assert body["notes"] == [] and await stored(file_id) == (False, 3)


async def test_only_readable_live_files_are_noted(
    team: World, model: Scripted, small_limit
) -> None:
    other = await make_world()
    await with_key(other.owner)
    await allow_hosted(other.owner, other.workspace_id)
    await new_file(other.owner, other.workspace_id, "Their huge file", long_doc(5))
    await ask(other.owner, other.workspace_id, "Falcon launch date")
    gone = await new_file(team.owner, team.workspace_id, "Gone", long_doc(5))
    await ask(team.owner, team.workspace_id, "Falcon launch date")
    await team.owner.delete(f"/api/files/{gone}")
    resp = await ask(team.owner, team.workspace_id, "Falcon launch date")
    assert resp.json()["notes"] == []
    assert "Their huge file" not in resp.text and "Gone" not in resp.text
    for c in (other.owner, other.editor, other.viewer, other.outsider):
        await c.aclose()

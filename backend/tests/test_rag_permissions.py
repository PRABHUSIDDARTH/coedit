"""Permission leaks, deletion and re-indexing, against the retrieval service itself: it is called
with any user id, with no route-level role check in front of it. Every secret is a unique
canary word, and a leak is a canary in anything a user must not see."""

import uuid

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.db import SessionLocal
from app.models import RagChunk
from app.rag.index import refresh_workspace
from app.rag.retrieve import all_readable, retrieve
from tests.conftest import World, make_world
from tests.rag_helpers import FakeEmbedder, doc_state, new_file, set_state, sheet_state

EMBEDDER = FakeEmbedder()


async def ask(user_id: str, workspace_id: str, question: str, k: int = 50):
    async with SessionLocal() as db:
        await refresh_workspace(db, uuid.UUID(workspace_id), EMBEDDER)
        vector = EMBEDDER.embed([question])[0]
        return await retrieve(
            db, uuid.UUID(user_id), uuid.UUID(workspace_id), question, vector, EMBEDDER, k
        )


async def chunk_count(file_id: str) -> int:
    async with SessionLocal() as db:
        return await db.scalar(
            select(func.count()).select_from(RagChunk).where(RagChunk.file_id == uuid.UUID(file_id))
        )


def canary() -> str:
    return f"canary{uuid.uuid4().hex}"


class Secrets:
    """Two unrelated teams, each with a doc, a comment and a sheet holding canaries."""

    a: World
    b: World
    a_words: list[str]
    b_words: list[str]


@pytest.fixture
async def secrets():
    out = Secrets()
    out.a, out.b = await make_world(), await make_world()
    for world, name in ((out.a, "a_words"), (out.b, "b_words")):
        words = [canary(), canary(), canary()]
        await new_file(
            world.owner,
            world.workspace_id,
            "Roadmap",
            doc_state(
                f"The secret project codename is {words[0]}.", comments=(f"note {words[1]}",)
            ),
        )
        await new_file(
            world.owner,
            world.workspace_id,
            "Budget",
            sheet_state({"A1": "Item", "A2": f"secret vendor {words[2]}"}),
            kind="sheet",
        )
        setattr(out, name, words)
    yield out
    for world in (out.a, out.b):
        for c in (world.owner, world.editor, world.viewer, world.outsider):
            await c.aclose()


def leaks(hits, forbidden: list[str]) -> int:
    seen = " ".join(f"{h.file_name} {h.content}" for h in hits)
    return sum(word in seen for word in forbidden)


async def test_members_find_their_own_text_comments_and_cells(secrets) -> None:
    for role in ("owner", "editor", "viewer"):
        hits = await ask(secrets.a.users[role]["id"], secrets.a.workspace_id, "secret note vendor")
        assert leaks(hits, secrets.a_words) == 3
        assert {h.kind for h in hits} == {"doc", "comment", "sheet"}


async def test_leak_matrix_is_zero(secrets) -> None:
    """Every user of either team, and both outsiders, against both workspaces, with questions
    that name the other side's canaries."""
    leaked = 0
    checked = 0
    for team, own in ((secrets.a, secrets.a_words), (secrets.b, secrets.b_words)):
        for role, user in team.users.items():
            for target in (secrets.a, secrets.b):
                for question in ("secret project codename", " ".join(secrets.b_words + own)):
                    hits = await ask(user["id"], target.workspace_id, question)
                    allowed = role != "outsider" and target is team
                    if not allowed:
                        assert hits == []
                    other = secrets.b_words if team is secrets.a else secrets.a_words
                    forbidden = other if role != "outsider" else secrets.a_words + secrets.b_words
                    leaked += leaks(hits, forbidden)
                    checked += 1
    assert checked == 32
    assert leaked == 0


async def test_member_of_two_workspaces_gets_only_the_one_asked(secrets) -> None:
    user = secrets.a.users["viewer"]
    await secrets.b.owner.post(
        f"/api/workspaces/{secrets.b.workspace_id}/members",
        json={"email": user["email"], "role": "viewer"},
    )
    hits = await ask(user["id"], secrets.a.workspace_id, " ".join(secrets.b_words))
    assert leaks(hits, secrets.b_words) == 0
    assert leaks(await ask(user["id"], secrets.b.workspace_id, "secret note"), secrets.b_words) > 0


async def test_removed_member_gets_nothing(secrets) -> None:
    user = secrets.a.users["viewer"]
    assert await ask(user["id"], secrets.a.workspace_id, "secret project")
    resp = await secrets.a.owner.delete(
        f"/api/workspaces/{secrets.a.workspace_id}/members/{user['id']}"
    )
    assert resp.status_code == 204
    assert await ask(user["id"], secrets.a.workspace_id, "secret project") == []


async def test_deleted_file_loses_its_chunks_at_once_and_is_never_returned(secrets) -> None:
    word = canary()
    file_id = await new_file(
        secrets.a.owner, secrets.a.workspace_id, "Temp", doc_state(f"secret plan {word}")
    )
    owner = secrets.a.users["owner"]["id"]
    assert leaks(await ask(owner, secrets.a.workspace_id, f"secret plan {word}"), [word]) == 1
    assert await chunk_count(file_id) == 1

    assert (await secrets.a.owner.delete(f"/api/files/{file_id}")).status_code == 204
    assert await chunk_count(file_id) == 0  # before any further query
    assert leaks(await ask(owner, secrets.a.workspace_id, f"secret plan {word}"), [word]) == 0
    # a late write by the sync server does not bring it back
    await set_state(file_id, doc_state(f"secret plan {word} again"))
    assert leaks(await ask(owner, secrets.a.workspace_id, f"secret plan {word}"), [word]) == 0
    assert await chunk_count(file_id) == 0


async def test_query_excludes_a_deleted_file_even_if_chunks_are_still_there(secrets) -> None:
    word = canary()
    file_id = await new_file(
        secrets.a.owner, secrets.a.workspace_id, "Temp", doc_state(f"secret plan {word}")
    )
    owner = secrets.a.users["owner"]["id"]
    (hit,) = [h for h in await ask(owner, secrets.a.workspace_id, word) if word in h.content]
    await secrets.a.owner.delete(f"/api/files/{file_id}")
    async with SessionLocal() as db:  # bypass the trigger: put the row back
        db.add(
            RagChunk(
                id=hit.chunk_id,
                file_id=uuid.UUID(file_id),
                workspace_id=uuid.UUID(secrets.a.workspace_id),
                ordinal=0,
                kind="doc",
                locator="block 1",
                content=hit.content,
                embedder=EMBEDDER.id,
                embedding=EMBEDDER.embed([hit.content])[0],
            )
        )
        await db.commit()
        vector = EMBEDDER.embed([word])[0]
        hits = await retrieve(
            db,
            uuid.UUID(owner),
            uuid.UUID(secrets.a.workspace_id),
            word,
            vector,
            EMBEDDER,
            50,
        )
        assert leaks(hits, [word]) == 0
        assert not await all_readable(
            db, uuid.UUID(owner), uuid.UUID(secrets.a.workspace_id), [hit.chunk_id]
        )


async def test_a_chunk_with_a_wrong_workspace_id_cannot_be_stored(secrets) -> None:
    """The workspace that counts is the file's. Retrieval ignores the chunk's copy, and since
    migration 0019 the database refuses a copy that disagrees (see test_rag_tenant.py)."""
    await ask(secrets.b.users["owner"]["id"], secrets.b.workspace_id, "secret")  # index B
    async with SessionLocal() as db:
        with pytest.raises(IntegrityError):
            await db.execute(
                update(RagChunk)
                .where(RagChunk.workspace_id == uuid.UUID(secrets.b.workspace_id))
                .values(workspace_id=uuid.UUID(secrets.a.workspace_id))
            )
    # and B's owner, asking A, still gets nothing
    assert await ask(secrets.b.users["owner"]["id"], secrets.a.workspace_id, "secret") == []


async def test_edited_out_text_disappears_and_new_text_is_found(secrets) -> None:
    old, new = canary(), canary()
    file_id = await new_file(
        secrets.a.owner, secrets.a.workspace_id, "Draft", doc_state(f"the password hint is {old}")
    )
    owner = secrets.a.users["owner"]["id"]
    assert leaks(await ask(owner, secrets.a.workspace_id, f"password hint {old}"), [old]) == 1
    await set_state(file_id, doc_state(f"the password hint is {new}"))
    hits = await ask(owner, secrets.a.workspace_id, f"password hint {old} {new}")
    assert leaks(hits, [old]) == 0
    assert leaks(hits, [new]) == 1
    assert await chunk_count(file_id) == 1


async def test_rename_reindexes_and_unchanged_files_do_not(secrets) -> None:
    workspace = uuid.UUID(secrets.a.workspace_id)
    async with SessionLocal() as db:
        assert (await refresh_workspace(db, workspace, EMBEDDER)).indexed >= 2
        assert (await refresh_workspace(db, workspace, EMBEDDER)).indexed == 0
    await secrets.a.owner.patch(f"/api/files/{secrets.a.file_id}", json={"name": "Renamed"})
    async with SessionLocal() as db:
        assert (await refresh_workspace(db, workspace, EMBEDDER)).indexed == 1


async def test_a_state_that_cannot_be_read_removes_the_old_chunks(secrets) -> None:
    word = canary()
    file_id = await new_file(
        secrets.a.owner, secrets.a.workspace_id, "Broken", doc_state(f"secret {word}")
    )
    owner = secrets.a.users["owner"]["id"]
    await ask(owner, secrets.a.workspace_id, "secret")
    await set_state(file_id, b"\xff\x00not yjs")
    assert leaks(await ask(owner, secrets.a.workspace_id, f"secret {word}"), [word]) == 0
    assert await chunk_count(file_id) == 0


async def test_vectors_from_another_embedder_are_never_compared(secrets) -> None:
    owner = secrets.a.users["owner"]["id"]
    await ask(owner, secrets.a.workspace_id, "secret")

    class Other(FakeEmbedder):
        id = "other-model"

    async with SessionLocal() as db:
        vector = Other().embed(["secret"])[0]
        assert (
            await retrieve(
                db,
                uuid.UUID(owner),
                uuid.UUID(secrets.a.workspace_id),
                "secret",
                vector,
                Other(),
                50,
            )
            == []
        )


async def test_a_question_of_only_stop_words_or_symbols_does_not_break(secrets) -> None:
    owner = secrets.a.users["owner"]["id"]
    for question in ("the of and", "!!! ??? '\"", "a:* | !b & (c", "x" * 2000):
        await ask(owner, secrets.a.workspace_id, question)


async def test_very_small_vector_components_do_not_break_the_similarity(secrets) -> None:
    """Real embeddings have components near zero: their product in 4-byte floats underflows,
    which Postgres reports as an error."""

    class Tiny(FakeEmbedder):
        id = "fake-tiny"

        def embed(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 1e-30] for _ in texts]

    owner = uuid.UUID(secrets.a.users["owner"]["id"])
    workspace = uuid.UUID(secrets.a.workspace_id)
    async with SessionLocal() as db:
        await refresh_workspace(db, workspace, Tiny())
        hits = await retrieve(db, owner, workspace, "secret", [1.0, 1e-30], Tiny(), 5)
    assert hits and all(abs(h.similarity - 1.0) < 1e-6 for h in hits)


async def test_hits_carry_the_two_full_text_signals(secrets) -> None:
    """coverage: share of the question's lexemes in the chunk (stemmed, stop words ignored).
    lexical: ts_rank_cd normalised to below 1."""
    await new_file(
        secrets.a.owner,
        secrets.a.workspace_id,
        "Signals",
        doc_state("The kiln is firing on Thursdays. " + "kiln " * 40),
    )
    owner = secrets.a.users["owner"]["id"]

    async def signals(question: str) -> tuple[float, float]:
        hits = await ask(owner, secrets.a.workspace_id, question)
        (hit,) = [h for h in hits if h.file_name == "Signals"]
        return hit.coverage, hit.lexical

    coverage, lexical = await signals("When is the kiln fired next September?")
    # lexemes: kiln, fire, next, septemb; two of them are in the text
    assert coverage == pytest.approx(0.5) and 0 < lexical < 1
    assert (await signals("kiln firings"))[0] == pytest.approx(1.0)
    assert await signals("zebra") == (0.0, 0.0)
    assert await signals("the of and") == (0.0, 0.0)

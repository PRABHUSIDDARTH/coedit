"""Answers from a hosted model are off until a workspace's owner switches them on. While off,
nothing from the workspace is sent to any provider or custom seat."""

# pytest fixtures imported from the answer tests are "redefined" as parameters:
# ruff: noqa: F811

import asyncio
import os
import uuid

import asyncpg
import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.models import RagUsage
from app.routers.rag import get_embedder
from tests.conftest import World
from tests.rag_helpers import FakeEmbedder, doc_state, new_file
from tests.test_rag_answers import Scripted, allow_hosted, ask, model, with_key  # noqa: F401

QUESTION = "Falcon launch date"


@pytest.fixture
async def off(world: World, model: Scripted) -> World:
    """A workspace with text and keys, left as it was created."""
    await with_key(world.owner)
    await with_key(world.viewer)
    await new_file(
        world.owner, world.workspace_id, "Notes", doc_state("The Falcon launch date is 12 March.")
    )
    return world


async def questions_counted(world: World) -> int:
    async with SessionLocal() as db:
        return await db.scalar(
            select(func.count())
            .select_from(RagUsage)
            .where(RagUsage.workspace_id == uuid.UUID(world.workspace_id))
        )


async def switch_off_by_sql(workspace_id: str) -> None:
    conn = await asyncpg.connect(os.environ["DATABASE_URL"].replace("+asyncpg", ""))
    try:
        await conn.execute(
            "update workspaces set rag_hosted_answers = false where id = $1",
            uuid.UUID(workspace_id),
        )
    finally:
        await conn.close()


async def test_it_is_off_for_a_new_workspace(world: World) -> None:
    one = (await world.viewer.get(f"/api/workspaces/{world.workspace_id}")).json()
    listed = (await world.viewer.get("/api/workspaces")).json()
    assert one["rag_hosted_answers"] is False
    assert [w["rag_hosted_answers"] for w in listed] == [False]


async def test_while_off_nothing_is_sent_or_counted(off: World, model: Scripted) -> None:
    for client in (off.owner, off.viewer):
        resp = await ask(client, off.workspace_id, QUESTION)
        assert resp.status_code == 409
        assert "owner" in resp.json()["detail"]
    assert model.calls == [] and await questions_counted(off) == 0


async def test_while_off_a_custom_seat_is_refused_too(off: World, monkeypatch) -> None:
    sent = []
    from app.routers.council import get_seat_factory

    app.dependency_overrides[get_seat_factory] = lambda: lambda seat: sent.append(seat)
    try:
        seat = {
            "id": "mine",
            "preset": "groq",
            "model": "m",
            "price_in": 0,
            "price_out": 0,
            "token_cap": 1000,
            "api_key": "k",
        }
        resp = await ask(off.owner, off.workspace_id, QUESTION, seat=seat)
        assert resp.status_code == 409 and "owner" in resp.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_seat_factory)


async def test_demo_answers_send_nothing_out_and_need_no_switch(
    off: World, model: Scripted, monkeypatch
) -> None:
    monkeypatch.setattr(get_settings(), "council_fake", True)
    from app.council.adapters import build_adapters, get_adapter_factory

    app.dependency_overrides[get_adapter_factory] = lambda: build_adapters
    resp = await ask(off.editor, off.workspace_id, QUESTION)
    assert resp.status_code == 200 and resp.json()["demo"] is True


async def test_the_owner_switches_it_on_and_off(off: World, model: Scripted) -> None:
    url = f"/api/workspaces/{off.workspace_id}/rag-settings"
    on = await off.owner.patch(url, json={"hosted_answers": True})
    assert on.status_code == 200 and on.json()["rag_hosted_answers"] is True
    assert (await ask(off.viewer, off.workspace_id, QUESTION)).status_code == 200
    assert (await off.owner.patch(url, json={"hosted_answers": False})).status_code == 200
    assert (await ask(off.viewer, off.workspace_id, QUESTION)).status_code == 409
    assert len(model.calls) == 1


@pytest.mark.parametrize("role", ["editor", "viewer", "outsider"])
async def test_nobody_else_can_switch_it_on(off: World, role: str) -> None:
    url = f"/api/workspaces/{off.workspace_id}/rag-settings"
    resp = await getattr(off, role).patch(url, json={"hosted_answers": True})
    assert resp.status_code == (404 if role == "outsider" else 403)
    now = (await off.owner.get(f"/api/workspaces/{off.workspace_id}")).json()
    assert now["rag_hosted_answers"] is False


@pytest.mark.parametrize("body", [{}, {"hosted_answers": "yes"}, {"hosted_answers": 1}])
async def test_only_a_real_boolean_is_accepted(off: World, body: dict) -> None:
    url = f"/api/workspaces/{off.workspace_id}/rag-settings"
    assert (await off.owner.patch(url, json=body)).status_code == 422


async def test_switching_one_workspace_on_leaves_others_off(off: World, model: Scripted) -> None:
    await allow_hosted(off.owner, off.workspace_id)
    second = (await off.owner.post("/api/workspaces", json={"name": "Second"})).json()
    assert (await ask(off.owner, second["id"], QUESTION)).status_code == 409


async def test_switched_off_during_indexing_nothing_is_sent(off: World, model: Scripted) -> None:
    await allow_hosted(off.owner, off.workspace_id)

    class SwitchesOff(FakeEmbedder):
        def embed(self, texts: list[str]) -> list[list[float]]:
            if any(t.startswith("Notes\n") for t in texts):
                asyncio.run(switch_off_by_sql(off.workspace_id))  # in the worker thread
            return super().embed(texts)

    app.dependency_overrides[get_embedder] = SwitchesOff
    resp = await ask(off.viewer, off.workspace_id, QUESTION)
    assert resp.status_code == 409 and model.calls == []


async def test_switched_off_while_the_model_answers_the_reply_is_dropped(
    off: World, model: Scripted
) -> None:
    await allow_hosted(off.owner, off.workspace_id)
    model.before_reply = lambda: switch_off_by_sql(off.workspace_id)
    resp = await ask(off.viewer, off.workspace_id, QUESTION)
    assert resp.status_code == 409 and "March" not in resp.text

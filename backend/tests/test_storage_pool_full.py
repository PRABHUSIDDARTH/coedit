"""When the storage pool has no room, the user is told so, not shown a generic storage error."""

import pytest

from app.services import storage
from app.services.storage_contract import StorageQuotaExceeded, StorageUnavailable
from tests.conftest import World
from tests.test_council import fakes, output_files, run_to_end  # noqa: F401  (fixture)
from tests.test_files import V1, add_version, upload

POOL_FULL = "The storage pool is full."


def failing_with(monkeypatch: pytest.MonkeyPatch, error: storage.StorageError) -> None:
    async def save_stream(source, max_bytes: int):
        raise error

    monkeypatch.setattr(storage, "save_stream", save_stream)


async def test_an_upload_into_a_full_pool_says_so(world: World, monkeypatch) -> None:
    failing_with(monkeypatch, StorageQuotaExceeded(400))
    reply = await upload(world.editor, world, V1)
    assert (reply.status_code, reply.json()) == (507, {"detail": POOL_FULL})


async def test_a_new_version_into_a_full_pool_says_so(world: World, monkeypatch) -> None:
    created = await upload(world.editor, world, V1)
    assert created.status_code == 201, created.text
    failing_with(monkeypatch, StorageQuotaExceeded(400))
    reply = await add_version(world.editor, created.json()["id"])
    assert (reply.status_code, reply.json()) == (507, {"detail": POOL_FULL})


async def test_another_storage_failure_keeps_the_general_message(world: World, monkeypatch) -> None:
    failing_with(monkeypatch, StorageUnavailable(503))
    reply = await upload(world.editor, world, V1)
    assert (reply.status_code, reply.json()) == (502, {"detail": "Storage is unavailable"})


async def test_a_council_run_that_cannot_store_its_files_says_so(
    world: World,
    fakes,  # noqa: F811
    monkeypatch,
) -> None:
    failing_with(monkeypatch, StorageQuotaExceeded(400))
    run = await run_to_end(world)
    assert (run["status"], run["error"]) == ("failed", POOL_FULL)
    assert await output_files(world) == {}

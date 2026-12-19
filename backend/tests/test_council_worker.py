"""COUNCIL_EXECUTION=worker: runs wait for `python -m app.worker`, which claims them with a lease."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from app import worker
from app.config import get_settings
from app.council import pipeline
from app.db import SessionLocal
from app.models import CouncilRun, RunStatus
from tests.conftest import World
from tests.test_council import fakes, finished, start  # noqa: F401  (fixture re-export)


async def _drop_waiting_jobs() -> None:
    """The queue is shared by every test in the database: leave nothing waiting in it."""
    async with SessionLocal() as db:
        await db.execute(
            update(CouncilRun)
            .where(CouncilRun.worker_job.is_not(None), CouncilRun.status == RunStatus.queued)
            .values(status=RunStatus.cancelled)
        )
        await db.commit()


@pytest.fixture
async def worker_mode(monkeypatch: pytest.MonkeyPatch, fakes):  # noqa: F811
    await _drop_waiting_jobs()
    monkeypatch.setattr(get_settings(), "council_execution", "worker")
    monkeypatch.setattr(worker, "get_adapter_factory", lambda: lambda keys: dict(fakes))
    yield
    await _drop_waiting_jobs()


async def _row(run_id: str) -> CouncilRun:
    async with SessionLocal() as db:
        return await db.get_one(CouncilRun, uuid.UUID(run_id))


async def test_a_run_waits_for_a_worker_and_the_worker_finishes_it(
    world: World, worker_mode
) -> None:
    run = await start(world)
    await asyncio.sleep(0.3)  # nothing in the API process takes it
    waiting = await _row(run["id"])
    assert waiting.status == RunStatus.queued and waiting.worker_job == {"v": 1}
    assert not pipeline.is_running(waiting.id)

    claimed = await worker.claim_one()
    assert claimed is not None and str(claimed[0]) == run["id"]
    assert await worker.claim_one() is None  # a second worker finds nothing
    await worker.start(*claimed)
    done = await finished(world, run["id"])
    assert done["status"] == "done"
    after = await _row(run["id"])
    assert after.owner_id is None and after.lease_expires_at is None  # lease released


def test_only_runs_that_need_nothing_from_the_request_go_to_a_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A key typed into a seat is never stored, so only the process that got it can use it."""
    monkeypatch.setattr(get_settings(), "council_execution", "worker")
    assert pipeline.worker_eligible(False, None, None)
    assert not pipeline.worker_eligible(True, None, None)  # custom seat
    assert not pipeline.worker_eligible(False, object(), None)  # stage seat
    assert not pipeline.worker_eligible(False, None, object())  # test transport
    assert not pipeline.worker_eligible(False, None, None, resumed=True)
    monkeypatch.setattr(get_settings(), "council_execution", "inline")
    assert not pipeline.worker_eligible(False, None, None)


async def test_inline_mode_is_unchanged(world: World, fakes) -> None:  # noqa: F811
    run = await start(world)
    assert (await _row(run["id"])).worker_job is None
    assert (await finished(world, run["id"]))["status"] == "done"


async def test_an_api_restart_leaves_runs_waiting_for_a_worker(world: World, worker_mode) -> None:
    run = await start(world)
    await pipeline.fail_interrupted_runs()
    await pipeline.fail_interrupted_runs(grace_for_unleased=True)
    assert (await _row(run["id"])).status == RunStatus.queued


async def test_a_run_nobody_claims_is_failed_with_a_clear_message(
    world: World, worker_mode
) -> None:
    run = await start(world)
    assert await pipeline.fail_unclaimed(600) == 0  # too young
    async with SessionLocal() as db:
        await db.execute(
            update(CouncilRun)
            .where(CouncilRun.id == uuid.UUID(run["id"]))
            .values(created_at=datetime.now(UTC) - timedelta(hours=1))
        )
        await db.commit()
    assert await pipeline.fail_unclaimed(600) == 1
    failed = await _row(run["id"])
    assert failed.status == RunStatus.failed and "worker" in (failed.error or "")


async def test_a_worker_that_cannot_build_the_seats_fails_the_run(
    world: World, worker_mode, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = await start(world)
    monkeypatch.setattr(worker, "get_adapter_factory", lambda: lambda keys: {})  # keys gone
    claimed = await worker.claim_one()
    assert claimed is not None
    await worker.start(*claimed)
    failed = await _row(run["id"])
    assert failed.status == RunStatus.failed and failed.owner_id is None

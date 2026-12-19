"""Council worker: `python -m app.worker`.

Runs the council runs the API leaves in `queued` with `worker_job` set (COUNCIL_EXECUTION=worker). It
claims one with a lease (FOR UPDATE SKIP LOCKED, so any number of workers can share the queue), rebuilds
the seats from the creator's key vault, and runs it through the same code the API process uses. A run
holds its lease while it works; a worker that dies lets it lapse and the sweep marks the run failed.
Keys are decrypted here, in memory, for the run only, exactly as in the API process.
"""

import asyncio
import logging
import signal
import uuid
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func, select, update

from app import logging_redact, observability
from app.config import get_settings
from app.council import pipeline
from app.council.adapters import get_adapter_factory
from app.db import SessionLocal
from app.models import CouncilRun, RunStatus, User
from app.routers.council import council_adapters, get_seat_factory

logger = logging.getLogger("coedit.worker")


async def claim_one() -> tuple[uuid.UUID, uuid.UUID, str] | None:
    """Take the oldest unclaimed worker run: (run id, creator id, synthesis seat), or None."""
    waiting = (
        select(CouncilRun.id)
        .where(
            CouncilRun.worker_job.is_not(None),
            CouncilRun.status == RunStatus.queued,
            CouncilRun.lease_expires_at.is_(None),
        )
        .order_by(CouncilRun.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    async with SessionLocal() as db:
        row = (
            await db.execute(
                update(CouncilRun)
                .where(CouncilRun.id == waiting)
                .values(
                    owner_id=pipeline.PROCESS_ID,
                    lease_expires_at=func.now() + timedelta(seconds=pipeline.LEASE_SECONDS),
                )
                .returning(CouncilRun.id, CouncilRun.created_by, CouncilRun.synth_provider)
            )
        ).first()
        await db.commit()
    return (row.id, row.created_by, row.synth_provider) if row else None


async def start(run_id: uuid.UUID, user_id: uuid.UUID, synth_provider: str) -> None:
    """Build the seats from the vault and start the run; fail the run if they cannot be built."""
    try:
        async with SessionLocal() as db:
            user = await db.get_one(User, user_id)
            adapters = await council_adapters(
                db, user, [], synth_provider, get_adapter_factory(), get_seat_factory()
            )
    except HTTPException as exc:
        reason = str(exc.detail)
    except Exception as exc:  # noqa: BLE001
        logger.error("run %s: could not build its seats: %s", run_id, type(exc).__name__)
        reason = "The worker could not prepare this run."
    else:
        pipeline.launch(run_id, adapters)
        return
    await pipeline._set_status(run_id, RunStatus.failed, reason)
    async with SessionLocal() as db:
        await db.execute(
            update(CouncilRun)
            .where(CouncilRun.id == run_id)
            .values(owner_id=None, lease_expires_at=None)
        )
        await db.commit()


def _running() -> int:
    return sum(1 for t in pipeline._tasks.values() if not t.done())


async def main() -> None:
    logging_redact.install()
    logging.basicConfig(level=logging.INFO)
    observability.setup_logging()
    observability.setup_tracing("coedit-worker")
    s = get_settings()
    if s.worker_metrics_port:
        from prometheus_client import start_http_server

        start_http_server(s.worker_metrics_port, registry=observability.REGISTRY)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    logger.info(
        "worker %s up, up to %d runs at once", pipeline.PROCESS_ID[:8], s.worker_concurrency
    )
    while not stop.is_set():
        claimed = None
        if _running() < s.worker_concurrency:
            try:
                claimed = await claim_one()
            except Exception as exc:  # noqa: BLE001
                logger.error("claim failed: %s", type(exc).__name__)
        if claimed:
            observability.WORKER_CLAIMS.inc()
            await start(*claimed)
            continue
        try:
            await asyncio.wait_for(stop.wait(), timeout=s.worker_poll_seconds)
        except TimeoutError:
            pass
    logger.info("worker stopping: %d runs still going", _running())
    tasks = [t for t in pipeline._tasks.values() if not t.done()]
    if tasks:
        await asyncio.wait(tasks, timeout=60)  # then the lease lapses and the sweep fails them


if __name__ == "__main__":
    asyncio.run(main())

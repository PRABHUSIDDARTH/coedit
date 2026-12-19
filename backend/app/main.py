import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text

from app import logging_redact, observability
from app.config import get_settings
from app.council import pipeline
from app.db import engine
from app.deps import csrf_guard
from app.middleware import BodySizeLimitMiddleware
from app.routers import (
    auth,
    blobs,
    canvas,
    council,
    files,
    fix,
    folders,
    mobile_auth,
    rag,
    settings,
    storage_connections,
    survey,
    tickets,
    workspaces,
)
from app.services import storage
from app.startup_checks import log_warnings

logging_redact.install()
observability.setup_logging()


async def _sweep_dead_runs() -> None:
    """Fail runs whose process died while this one lives (another replica was killed)."""
    while True:
        await asyncio.sleep(pipeline.LEASE_SECONDS)
        try:
            await pipeline.fail_interrupted_runs(grace_for_unleased=True)
            await pipeline.fail_unclaimed(get_settings().worker_unclaimed_seconds)
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).error("run sweep failed: %s", type(exc).__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    log_warnings(get_settings())
    await pipeline.fail_interrupted_runs()
    sweeper = asyncio.create_task(_sweep_dead_runs(), name="council-sweeper")
    if get_settings().storage_backend == "nexuscloud":
        # Refuses to start on an unsafe NEXUSCLOUD_BASE_URL (SSRF policy in services/nexuscloud.py).
        backend = storage.get_backend()
        await backend.check_config()  # type: ignore[attr-defined]
        # Refuses to start on a NexusCloud without its free-tier guard, or without a limits file.
        await backend.check_guard(get_settings().nexuscloud_limits_file)  # type: ignore[attr-defined]
    try:
        yield
    finally:
        sweeper.cancel()


app = FastAPI(title="coedit API", dependencies=[Depends(csrf_guard)], lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's default 422 body echoes the rejected input, which may be a password or an
    API key. Report where and why, never what."""
    detail = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().web_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for _router in (
    auth.router,
    mobile_auth.router,
    workspaces.router,
    folders.router,
    blobs.router,
    canvas.router,
    files.router,
    fix.router,
    tickets.router,
    settings.router,
    council.router,
    survey.router,
    rag.router,
    storage_connections.router,
):
    app.include_router(_router)
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(observability.MetricsMiddleware)
observability.setup_tracing("coedit-api")


@app.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    return observability.metrics_response(request, get_settings().metrics_token.get_secret_value())


@app.get("/api/health/live")
async def live() -> dict[str, str]:
    """Liveness: the process answers. No database call, so a slow database does not make an
    orchestrator restart healthy API replicas (restarts would only add load)."""
    return {"status": "ok"}


@app.get("/api/health")
async def health() -> dict[str, str]:
    async with engine.connect() as conn:
        await conn.execute(text("select 1"))
    return {"status": "ok"}

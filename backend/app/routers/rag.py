"""Questions about a workspace. Any member may ask; retrieval itself limits what is searched
to files the asking user can read (rag/retrieve.py)."""

import asyncio
import logging
import uuid
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, StrictBool, StringConstraints
from sqlalchemy import select

from app.config import get_settings
from app.council import pipeline
from app.council.adapters import AdapterFactory, get_adapter_factory, provider_modes
from app.council.adapters.base import LLMAdapter
from app.council.prices import UnknownModelPrice
from app.deps import CurrentUser, DbSession, require_role
from app.models import Provider, Role, Workspace
from app.rag import answer as rag
from app.rag import usage
from app.rag.embed import Embedder
from app.rag.index import refresh_workspace
from app.rag.retrieve import all_readable, retrieve, truncated_files
from app.ratelimit import limiter
from app.routers.council import (
    SeatFactory,
    SeatIn,
    _decrypted_keys,
    _validated_seats,
    get_seat_factory,
)
from app.routers.workspaces import WorkspaceOut, workspace_out

router = APIRouter(prefix="/api", tags=["rag"])
log = logging.getLogger(__name__)

RATE_LIMIT = 10  # questions per user ...
RATE_WINDOW_SECONDS = 60.0  # ... in this long; in memory, per API process


@lru_cache(maxsize=1)
def _load_embedder(directory: str) -> Embedder:
    # imported here so the API starts without loading ONNX Runtime when search is off
    from app.rag.onnx_embedder import OnnxEmbedder

    return OnnxEmbedder(directory)


def get_embedder() -> Embedder | None:
    """FastAPI dependency (tests override it). None = search is not configured or the model
    files are wrong. (A failure is not cached: fixing the directory needs no restart.)"""
    directory = get_settings().rag_embed_dir.strip()
    if not directory:
        return None
    try:
        return _load_embedder(directory)
    except Exception as exc:  # noqa: BLE001  (missing files, wrong hash, unreadable model)
        log.error("rag: the embedding model could not be loaded: %s", type(exc).__name__)
        return None


class AskIn(BaseModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]
    provider: Provider | None = None  # None = the first one the caller has a key for
    seat: SeatIn | None = None  # an OpenAI-compatible seat instead; owners only


class CitationOut(BaseModel):
    file_id: uuid.UUID
    file_name: str
    chunk_id: uuid.UUID
    chunk: int  # position of the chunk in its file, from 0
    kind: str
    locator: str
    quote: str


class NoteOut(BaseModel):
    """Something that limits the answer, about a file the caller can read."""

    file_id: uuid.UUID
    file_name: str
    note: str  # "document truncated": only the first part of the file is searched


class AskOut(BaseModel):
    found: bool
    answer: str
    #: why there is no answer: weak_evidence | model_said_not_found | uncited | access_changed
    reason: str | None = None
    citations: list[CitationOut] = []
    notes: list[NoteOut] = []
    provider: str | None = None  # None = no model was called
    model: str | None = None
    demo: bool = False


def _refusal(reason: str) -> AskOut:
    return AskOut(found=False, answer=rag.NOT_FOUND, reason=reason)


async def _with_notes(
    db: DbSession, user_id: uuid.UUID, workspace_id: uuid.UUID, out: AskOut
) -> AskOut:
    """Refusals carry them too: what was asked for may be in a part that was not searched."""
    out.notes = [
        NoteOut(file_id=file_id, file_name=name, note="document truncated")
        for file_id, name in await truncated_files(db, user_id, workspace_id)
    ]
    return out


async def _adapter(
    db: DbSession,
    user: CurrentUser,
    workspace_id: uuid.UUID,
    body: AskIn,
    factory: AdapterFactory,
    seat_factory: SeatFactory,
) -> tuple[str, LLMAdapter, bool]:
    """(provider, adapter, is demo). The caller's own key only; a canned "demo" seat answers
    only when COUNCIL_FAKE is on."""
    if body.seat is not None:
        # as with the council: pointing the server at a URL is for owners
        await require_role(db, user, workspace_id, Role.owner)
        (config,) = await _validated_seats([body.seat])
        return config.seat_id, seat_factory(config), False
    keys = await _decrypted_keys(db, user)
    modes = provider_modes(set(keys))
    wanted = [body.provider] if body.provider else list(Provider)
    for provider in wanted:
        mode = modes[provider]
        # without COUNCIL_FAKE, "demo" means "no key of yours": never an answer
        if mode == "live" or (mode == "demo" and get_settings().council_fake):
            return provider.value, factory(keys)[provider], mode == "demo"
    raise HTTPException(
        status.HTTP_409_CONFLICT,
        "Add your own API key for this provider under Settings to ask questions.",
    )


class RagSettingsIn(BaseModel):
    hosted_answers: StrictBool


@router.patch("/workspaces/{workspace_id}/rag-settings", response_model=WorkspaceOut)
async def set_rag_settings(
    workspace_id: uuid.UUID, body: RagSettingsIn, user: CurrentUser, db: DbSession
) -> WorkspaceOut:
    role = await require_role(db, user, workspace_id, Role.owner)
    workspace = await db.get_one(Workspace, workspace_id)
    workspace.rag_hosted_answers = body.hosted_answers
    await db.commit()
    return workspace_out(workspace, role)


async def _require_hosted_allowed(db: DbSession, workspace_id: uuid.UUID) -> None:
    """Read from the database each time: the owner may change it while a question runs."""
    allowed = await db.scalar(
        select(Workspace.rag_hosted_answers).where(Workspace.id == workspace_id)
    )
    if not allowed:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Answers from a hosted model are off for this workspace. A workspace owner can "
            "turn them on in Settings.",
        )


@router.post("/workspaces/{workspace_id}/ask", response_model=AskOut)
async def ask(
    workspace_id: uuid.UUID,
    body: AskIn,
    user: CurrentUser,
    db: DbSession,
    embedder: Annotated[Embedder | None, Depends(get_embedder)],
    factory: Annotated[AdapterFactory, Depends(get_adapter_factory)],
    seat_factory: Annotated[SeatFactory, Depends(get_seat_factory)],
) -> AskOut:
    await require_role(db, user, workspace_id, Role.viewer)
    user_id = user.id
    wait = limiter.hit(f"rag:{user_id}", RATE_LIMIT, RATE_WINDOW_SECONDS)
    if wait:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many questions. Try again shortly.",
            headers={"Retry-After": str(wait)},
        )
    if embedder is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Workspace search is not configured."
        )
    provider, adapter, demo = await _adapter(db, user, workspace_id, body, factory, seat_factory)
    if not demo:  # a demo answer is made here and sends nothing out
        await _require_hosted_allowed(db, workspace_id)
    try:
        price = pipeline.seat_price(adapter)  # as in the council: no price, no call
    except UnknownModelPrice:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This model has no listed price, so its spend cannot be recorded. Add it to "
            "COUNCIL_PRICES or choose another provider.",
        ) from None
    await refresh_workspace(db, workspace_id, embedder)
    vector = await asyncio.to_thread(embedder.embed_query, body.question)
    hits = await retrieve(db, user_id, workspace_id, body.question, vector, embedder, rag.TOP_K)
    if rag.weak_evidence(hits, embedder.min_similarity):
        return await _with_notes(db, user_id, workspace_id, _refusal("weak_evidence"))
    if not demo:  # again, just before anything is sent: indexing can take a while
        await _require_hosted_allowed(db, workspace_id)
    # Counted here, with nothing left that can refuse before the call: a refusal before any
    # model call costs the user nothing. It commits, so no transaction is held meanwhile.
    limit = get_settings().rag_daily_questions
    usage_id = await usage.reserve(db, user_id, workspace_id, provider, adapter.model, limit)
    if usage_id is None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"You have reached today's limit of {limit} questions. It resets at 00:00 UTC.",
        )

    try:
        completion = await asyncio.wait_for(
            adapter.complete(
                rag.prompts.RAG_SYSTEM,
                rag.user_prompt(body.question, hits),
                get_settings().rag_max_output_tokens,
            ),
            pipeline.seat_timeout(adapter) + pipeline.TIMEOUT_MARGIN_SECONDS,
        )
    except Exception as exc:  # noqa: BLE001  (a provider message can quote the key)
        reason = pipeline.safe_error(exc)
        log.warning("rag: model call failed: %s", reason)
        await usage.finish(db, usage_id, error=reason)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"The model call failed: {reason}"
        ) from None
    # recorded before anything can refuse the reply: the call was made and is paid for
    await usage.finish(
        db,
        usage_id,
        input_tokens=completion.input_tokens,
        output_tokens=completion.output_tokens,
        cost_usd=price.cost(completion.input_tokens, completion.output_tokens),
    )

    # Access may have changed while the model worked. The answer may draw on any source it
    # was sent, so all of them must still be readable, not only the cited ones.
    await require_role(db, user, workspace_id, Role.viewer)
    if not demo:
        await _require_hosted_allowed(db, workspace_id)
    if not await all_readable(db, user_id, workspace_id, [h.chunk_id for h in hits]):
        return await _with_notes(db, user_id, workspace_id, _refusal("access_changed"))
    parsed = rag.parse_reply(completion.text, hits)
    if isinstance(parsed, str):
        out = _refusal(parsed)
    else:
        out = AskOut(
            found=True,
            answer=parsed.answer,
            citations=[
                CitationOut(
                    file_id=c.hit.file_id,
                    file_name=c.hit.file_name,
                    chunk_id=c.hit.chunk_id,
                    chunk=c.hit.ordinal,
                    kind=c.hit.kind,
                    locator=c.hit.locator,
                    quote=c.quote,
                )
                for c in parsed.citations
            ],
        )
    out.provider, out.model, out.demo = provider, completion.model, demo
    return await _with_notes(db, user_id, workspace_id, out)

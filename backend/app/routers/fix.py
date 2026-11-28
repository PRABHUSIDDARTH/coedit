"""Fix mistakes: suggestions for a document from docLM. Nothing is applied here.

The text comes from the editor: the API only holds the sync server's binary Yjs state, which it
does not read and which lags behind the screen. It is only ever sent as the document to check.
"""

import math
import uuid
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.config import get_settings
from app.council import doclm, fix, pipeline
from app.council.adapters import AdapterFactory, get_adapter_factory, provider_modes
from app.council.adapters.base import Completion
from app.deps import CurrentUser, DbSession
from app.models import FileKind, Provider, Role
from app.ratelimit import limiter
from app.routers.council import _decrypted_keys
from app.routers.files import load_file

router = APIRouter(prefix="/api", tags=["fix"])

UNAVAILABLE = "docLM unavailable. Nothing was sent to any other provider."


class FixIn(BaseModel):
    text: str = Field(max_length=fix.MAX_BODY_CHARS)


class Position(BaseModel):
    start: int  # UTF-16 units into the text that was posted
    end: int


class ChangeOut(BaseModel):
    id: str
    original: str
    replacement: str
    reason: str
    position: Position | None
    status: Literal["ok", "ambiguous"]


class FixOut(BaseModel):
    changes: list[ChangeOut]
    model: str | None  # None only when there was no text to check
    truncated: bool


def get_doclm_transport() -> httpx.AsyncBaseTransport | None:
    """FastAPI dependency; tests replace the network."""
    return None


def _unavailable(message: str = UNAVAILABLE) -> HTTPException:
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, message)


class _NoFallback:
    """DOCLM_FALLBACK=none: asked when docLM failed, it calls nothing and says so."""

    async def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        raise _unavailable()


class _ProviderFallback:
    """The operator's chosen provider, with the caller's own saved key and no other."""

    def __init__(self, name: str, db, user, factory: AdapterFactory) -> None:
        self._name, self._db, self._user, self._factory = name, db, user, factory

    async def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        provider = Provider(self._name)
        key = (await _decrypted_keys(self._db, self._user)).get(provider)
        # "live" only: a demo seat would answer with canned text
        if key is None or provider_modes({provider})[provider] != "live":
            raise _unavailable(
                f"docLM unavailable, and there is no saved key for the fallback ({self._name})."
            )
        adapter = self._factory({provider: key})[provider]
        try:
            return await adapter.complete(system, user, max_tokens)
        except Exception as exc:  # noqa: BLE001 - never repeat the provider's own message
            raise _unavailable(
                f"docLM unavailable, and the fallback failed: {pipeline.safe_error(exc)}."
            ) from None


@router.post("/files/{file_id}/fix", response_model=FixOut)
async def fix_mistakes(
    file_id: uuid.UUID,
    body: FixIn,
    user: CurrentUser,
    db: DbSession,
    factory: Annotated[AdapterFactory, Depends(get_adapter_factory)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_doclm_transport)],
) -> FixOut:
    """Suggested corrections for a document the caller may edit. Applies nothing."""
    file = await load_file(db, user, file_id, Role.editor)  # as for editing the file
    if file.kind is not FileKind.doc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only documents can be checked.")
    settings = get_settings()
    if not settings.doclm_url.strip():
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Fix mistakes is not available: DOCLM_URL is not set."
        )
    wait = limiter.hit(f"fix:user:{user.id}", fix.RATE_LIMIT, fix.RATE_WINDOW_SECONDS)
    if wait:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Too many requests. Try again in {math.ceil(wait)} seconds.",
            headers={"Retry-After": str(wait)},
        )
    if not body.text.strip():
        return FixOut(changes=[], model=None, truncated=False)
    sent, truncated = fix.truncate(body.text)
    fallback = (
        _NoFallback()
        if settings.doclm_fallback == "none"
        else _ProviderFallback(settings.doclm_fallback, db, user, factory)
    )
    await db.commit()  # do not hold a transaction open while the model works
    answer = await doclm.suggest_edits(sent, fallback, transport=transport)
    try:
        changes = fix.parse_reply(answer.text)
    except fix.BadReply:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "The model's reply could not be used: it was malformed or too large.",
        ) from None
    return FixOut(
        changes=fix.place(body.text, sent, changes), model=answer.model, truncated=truncated
    )

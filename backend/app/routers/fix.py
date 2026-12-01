"""Fix mistakes: suggestions for a document from docLM. Nothing is applied here.

The text comes from the editor: the API only holds the sync server's binary Yjs state, which it
does not read and which lags behind the screen. It is only ever sent as the document to check.

It goes to DOCLM_URL, which the operator runs. It goes to a third-party provider only when
DOCLM_FALLBACK names one AND the request carries allow_fallback: true.
"""

import hashlib
import hmac
import logging
import math
import time
import uuid
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.council import doclm, fix, pipeline
from app.council.adapters import AdapterFactory, get_adapter_factory, provider_modes
from app.council.adapters.base import Completion
from app.deps import CurrentUser, DbSession
from app.models import FileKind, Provider, Role, User
from app.ratelimit import limiter
from app.routers.council import _decrypted_keys
from app.routers.files import load_file

router = APIRouter(prefix="/api", tags=["fix"])

UNAVAILABLE = "docLM unavailable. Nothing was sent to any other provider."
DOCLM = "docLM"  # the "backend" of an answer from DOCLM_URL; otherwise a provider's name

# One line per request. The app sets no log level of its own, so this logger brings its handler.
logger = logging.getLogger("coedit.fix")
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)


def _user_hash(user_id: uuid.UUID) -> str:
    """The same for the same user, and not reversible without APP_SECRET."""
    key = get_settings().app_secret.encode()
    return hmac.new(key, user_id.bytes, hashlib.sha256).hexdigest()[:16]


class FixIn(BaseModel):
    text: str = Field(max_length=fix.MAX_BODY_CHARS)
    #: consent, for this request only, to send the text to the DOCLM_FALLBACK provider if
    #: docLM fails. A real boolean: "true" or 1 are refused.
    allow_fallback: StrictBool = False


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
    backend: str | None  # who answered: "docLM" or the provider; None when nothing was asked
    #: the text was handed to the fallback provider. DOCLM_URL counts as part of this system
    data_left_system: bool


class FixError(HTTPException):
    """An error from the model step. Besides the usual `detail` string (the editor shows it),
    the body says what happened in a form a program can read."""

    def __init__(
        self,
        status_code: int,
        detail: str,
        code: str,
        *,
        sent_to: str | None = None,
        backend: str | None = None,
    ) -> None:
        super().__init__(status_code, detail)
        self.body = {
            "detail": detail,
            "code": code,
            "data_left_system": sent_to is not None,
            "backend": backend or sent_to,  # who answered, if anyone did
        }


class _Noted:
    """Notes that the fallback step was reached, whatever it then does."""

    def __init__(self, inner: "_NoFallback | _ProviderFallback", seen: dict) -> None:
        self._inner, self._seen = inner, seen

    async def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        self._seen["fallback"] = "yes"
        return await self._inner.complete(system, user, max_tokens)


def get_doclm_transport() -> httpx.AsyncBaseTransport | None:
    """FastAPI dependency; tests replace the network."""
    return None


def _unavailable(
    message: str = UNAVAILABLE, code: str = "doclm_unavailable", sent_to: str | None = None
) -> FixError:
    return FixError(status.HTTP_503_SERVICE_UNAVAILABLE, message, code, sent_to=sent_to)


class _NoFallback:
    """No fallback is set up, or this request gave no consent: asked when docLM failed, it
    calls nothing, reads no key and says so."""

    def __init__(self, needs_consent_for: str | None = None) -> None:
        self._provider = needs_consent_for

    async def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        if self._provider is None:
            raise _unavailable()
        raise _unavailable(
            f"{UNAVAILABLE} Using the fallback ({self._provider}) needs your consent "
            f"for each request.",
            "fallback_consent_required",
        )


class _ProviderFallback:
    """The operator's chosen provider, with the caller's own saved key and no other."""

    def __init__(self, name: str, db, user, factory: AdapterFactory, seen: dict) -> None:
        self._name, self._db, self._user, self._factory = name, db, user, factory
        self._seen = seen

    async def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        provider = Provider(self._name)
        key = (await _decrypted_keys(self._db, self._user)).get(provider)
        # "live" only: a demo seat would answer with canned text
        if key is None or provider_modes({provider})[provider] != "live":
            raise _unavailable(
                f"docLM unavailable, and there is no saved key for the fallback ({self._name}).",
                "fallback_no_key",
            )
        adapter = self._factory({provider: key})[provider]
        # from here the text counts as gone, even if the call then fails
        self._seen["sent_to"] = self._name
        try:
            return await adapter.complete(system, user, max_tokens)
        except Exception as exc:  # noqa: BLE001 - never repeat the provider's own message
            raise _unavailable(
                f"docLM unavailable, and the fallback ({self._name}) failed: "
                f"{pipeline.safe_error(exc)}.",
                "fallback_failed",
                self._name,
            ) from None


@router.post("/files/{file_id}/fix", response_model=FixOut)
async def fix_mistakes(
    file_id: uuid.UUID,
    body: FixIn,
    user: CurrentUser,
    db: DbSession,
    factory: Annotated[AdapterFactory, Depends(get_adapter_factory)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_doclm_transport)],
) -> FixOut | JSONResponse:
    """Suggested corrections for a document the caller may edit. Applies nothing."""
    # counts and ids only: never the document, a suggestion or a key
    seen = {
        "model": "-",
        "fallback": "no",
        "suggestions": 0,
        "ambiguous": 0,
        "noop": 0,
        "sent_to": None,
    }
    started, code = time.monotonic(), 500
    user_id = user.id  # read now: the object expires when the transaction is closed
    try:
        out = await _fix(file_id, body, user, db, factory, transport, seen)
        code = 200
        return out
    except FixError as exc:
        code = exc.status_code
        return JSONResponse(exc.body, status_code=exc.status_code)
    except HTTPException as exc:
        code = exc.status_code
        raise
    finally:
        logger.info(
            "fix_request user=%s doc=%s status=%d chars=%d model=%s fallback=%s ms=%d "
            "suggestions=%d ambiguous=%d noop_dropped=%d consent=%s left_system=%s",
            _user_hash(user_id),
            file_id,
            code,
            len(body.text),
            seen["model"],
            seen["fallback"],
            round((time.monotonic() - started) * 1000),
            seen["suggestions"],
            seen["ambiguous"],
            seen["noop"],
            "yes" if body.allow_fallback else "no",
            "yes" if seen["sent_to"] else "no",
        )


async def _fix(
    file_id: uuid.UUID,
    body: FixIn,
    user: User,
    db: AsyncSession,
    factory: AdapterFactory,
    transport: httpx.AsyncBaseTransport | None,
    seen: dict,
) -> FixOut:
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
        return FixOut(changes=[], model=None, truncated=False, backend=None, data_left_system=False)
    sent, truncated = fix.truncate(body.text)
    inner: _NoFallback | _ProviderFallback
    if settings.doclm_fallback == "none":
        inner = _NoFallback()
    elif not body.allow_fallback:  # the setting alone never sends the text anywhere
        inner = _NoFallback(needs_consent_for=settings.doclm_fallback)
    else:
        inner = _ProviderFallback(settings.doclm_fallback, db, user, factory, seen)
    fallback = _Noted(inner, seen)
    await db.commit()  # do not hold a transaction open while the model works
    answer = await doclm.suggest_edits(sent, fallback, transport=transport)
    seen["model"] = "".join(str(answer.model).split())[:60] or "-"
    try:
        changes = fix.parse_reply(answer.text)
    except fix.BadReply:
        raise FixError(
            status.HTTP_502_BAD_GATEWAY,
            "The model's reply could not be used: it was malformed or too large.",
            "bad_reply",
            sent_to=seen["sent_to"],
            backend=seen["sent_to"] or DOCLM,
        ) from None
    placed = fix.place(body.text, sent, changes)
    seen["suggestions"] = len(placed)
    seen["ambiguous"] = sum(c["status"] == "ambiguous" for c in placed)
    seen["noop"] = len(changes) - len(placed)
    return FixOut(
        changes=placed,
        model=answer.model,
        truncated=truncated,
        backend=seen["sent_to"] or DOCLM,
        data_left_system=seen["sent_to"] is not None,
    )

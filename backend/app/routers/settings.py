"""The caller's own provider API keys. Stored by the key vault (services/keyvault.py), which
encrypts them. A saved key is never returned: only the last four characters and usage."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select

from app.deps import CurrentUser, DbSession
from app.models import Provider, ProviderKey, ProviderKeyEvent
from app.ratelimit import limiter
from app.services import keycheck, keyvault

router = APIRouter(prefix="/api/settings", tags=["settings"])

WRITE_LIMIT = 20  # saves and removals per user per window
WRITE_WINDOW_SECONDS = 3600


class KeyIn(BaseModel):
    api_key: SecretStr = Field(min_length=8, max_length=400)


class KeyOut(BaseModel):
    provider: Provider
    last4: str
    masked: str  # what the UI shows: "••••••••abcd"
    created_at: datetime
    rotated_at: datetime | None
    last_used_at: datetime | None
    use_count: int
    # set on save only: "valid" (the provider accepted it) or "unverified" (could not tell)
    check: Literal["valid", "unverified"] | None = None


class KeyEventOut(BaseModel):
    provider: Provider
    event: str
    created_at: datetime


def _out(row: ProviderKey) -> KeyOut:
    return KeyOut(
        provider=row.provider,
        last4=row.last4,
        masked="••••••••" + row.last4,
        created_at=row.created_at,
        rotated_at=row.rotated_at,
        last_used_at=row.last_used_at,
        use_count=row.use_count,
    )


def _throttle(user_id: object) -> None:
    wait = limiter.hit(f"keys:{user_id}", WRITE_LIMIT, WRITE_WINDOW_SECONDS)
    if wait:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many key changes. Try again later.",
            headers={"Retry-After": str(wait)},
        )


@router.get("/keys", response_model=list[KeyOut])
async def list_keys(user: CurrentUser, db: DbSession) -> list[KeyOut]:
    rows = await db.scalars(
        select(ProviderKey).where(ProviderKey.user_id == user.id).order_by(ProviderKey.provider)
    )
    return [_out(row) for row in rows]


@router.get("/keys/events", response_model=list[KeyEventOut])
async def key_events(user: CurrentUser, db: DbSession) -> list[KeyEventOut]:
    """The caller's last 50 key changes (never the keys), newest first."""
    rows = await db.scalars(
        select(ProviderKeyEvent)
        .where(ProviderKeyEvent.user_id == user.id)
        .order_by(ProviderKeyEvent.created_at.desc())
        .limit(50)
    )
    return [KeyEventOut(provider=r.provider, event=r.event, created_at=r.created_at) for r in rows]


@router.put("/keys/{provider}", response_model=KeyOut)
async def put_key(provider: Provider, body: KeyIn, user: CurrentUser, db: DbSession) -> KeyOut:
    """Save the key, or replace it (a rotation: usage starts again)."""
    _throttle(user.id)
    secret = body.api_key.get_secret_value().strip()
    if len(secret) < 8 or not secret.isprintable() or any(c.isspace() for c in secret):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That is not a valid API key")
    result = await keycheck.check_key(provider, secret)
    if result == "invalid":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "The provider did not accept that key"
        )
    out = _out(await keyvault.store_key(db, user.id, provider, secret))
    out.check = result
    return out


@router.delete("/keys/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_key(provider: Provider, user: CurrentUser, db: DbSession) -> None:
    """Revoke: the stored copy is deleted. Revoking the key at the provider is up to the user."""
    _throttle(user.id)
    if not await keyvault.revoke_key(db, user.id, provider):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No key stored for that provider")

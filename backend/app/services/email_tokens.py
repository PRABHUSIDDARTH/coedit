"""One-time links sent by mail (verify an address, reset a password, confirm a new address).

The token is 32 random bytes; only its SHA-256 is stored, so a database read cannot be turned into a
working link. A token works once (the claim is one UPDATE ... RETURNING, so two racing requests
cannot both win), expires, and is cancelled by a newer token of the same kind for the same user.
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EmailToken

TTL = {
    "verify": timedelta(hours=24),
    "reset": timedelta(hours=1),
    "change": timedelta(hours=24),
}


def _hash(raw: str) -> bytes:
    return hashlib.sha256(raw.encode()).digest()


async def issue(
    db: AsyncSession, user_id: uuid.UUID, kind: str, *, new_email: str | None = None
) -> str:
    """Create a token of `kind` for the user, cancel the user's open ones of that kind, commit,
    and return the raw token (the only time it exists outside the mail)."""
    now = datetime.now(UTC)
    await db.execute(
        update(EmailToken)
        .where(EmailToken.user_id == user_id, EmailToken.kind == kind, EmailToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw = secrets.token_urlsafe(32)
    db.add(
        EmailToken(
            user_id=user_id,
            kind=kind,
            token_hash=_hash(raw),
            new_email=new_email,
            expires_at=now + TTL[kind],
        )
    )
    await db.commit()
    return raw


async def consume(db: AsyncSession, raw: str, kind: str) -> EmailToken | None:
    """Claim the token: the row if it is unused, unexpired and of this kind, else None."""
    row = await db.scalar(
        update(EmailToken)
        .where(
            EmailToken.token_hash == _hash(raw),
            EmailToken.kind == kind,
            EmailToken.used_at.is_(None),
            EmailToken.expires_at > datetime.now(UTC),
        )
        .values(used_at=datetime.now(UTC))
        .returning(EmailToken)
    )
    await db.commit()
    return row


async def cancel_all(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Cancel every open token of the user, of any kind (the caller commits). A password reset,
    a password change or a new address must not leave an older link alive: a pending
    address-change link would otherwise let whoever asked for it take the account back."""
    await db.execute(
        update(EmailToken)
        .where(EmailToken.user_id == user_id, EmailToken.used_at.is_(None))
        .values(used_at=datetime.now(UTC))
    )


async def recent_open(db: AsyncSession, user_id: uuid.UUID, kind: str, within: timedelta) -> bool:
    """Whether the user has an open token of `kind` issued within `within`."""
    return (
        await db.scalar(
            select(EmailToken.id).where(
                EmailToken.user_id == user_id,
                EmailToken.kind == kind,
                EmailToken.used_at.is_(None),
                EmailToken.expires_at > datetime.now(UTC),
                EmailToken.created_at > datetime.now(UTC) - within,
            )
        )
    ) is not None


async def open_token(db: AsyncSession, user_id: uuid.UUID, kind: str) -> EmailToken | None:
    """The user's open (unused, unexpired) token of `kind`, if any; used to show a pending change."""
    return await db.scalar(
        select(EmailToken).where(
            EmailToken.user_id == user_id,
            EmailToken.kind == kind,
            EmailToken.used_at.is_(None),
            EmailToken.expires_at > datetime.now(UTC),
        )
    )

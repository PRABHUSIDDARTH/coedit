"""Consent to Fix mistakes sending document text to a provider.

The notice lives here, next to its version: what the user is shown and what their record refers
to cannot drift apart. CHANGE THE TEXT = RAISE THE VERSION (a test pins them together), and
everyone is asked again. Old records are kept: they say what was agreed to, and when.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.council import fix
from app.models import FixConsent

NOTICE_VERSION = 1
LABELS = {"anthropic": "Anthropic", "openai": "OpenAI", "google": "Google"}


def notice_text(provider: str) -> str:
    label = LABELS[provider]
    return (
        f"Fix mistakes sends this document's text to {label}, using your API key. "
        f"Up to the first {fix.MAX_CHARS:,} characters are sent, including text other people "
        f"wrote in the document. {label} handles it under its own terms, not this server's."
    )


async def has_consent(db: AsyncSession, user_id: uuid.UUID, provider: str) -> bool:
    """A record for this user, this provider and the CURRENT notice version."""
    found = await db.scalar(
        select(FixConsent.id).where(
            FixConsent.user_id == user_id,
            FixConsent.provider == provider,
            FixConsent.notice_version == NOTICE_VERSION,
        )
    )
    return found is not None


async def record(db: AsyncSession, user_id: uuid.UUID, provider: str) -> FixConsent:
    """Store consent to the current notice. Agreeing again keeps the first time. The caller
    commits."""
    await db.execute(
        insert(FixConsent)
        .values(id=uuid.uuid4(), user_id=user_id, provider=provider, notice_version=NOTICE_VERSION)
        .on_conflict_do_nothing(constraint="uq_fix_consents_user_provider_version")
    )
    return await db.scalar(
        select(FixConsent).where(
            FixConsent.user_id == user_id,
            FixConsent.provider == provider,
            FixConsent.notice_version == NOTICE_VERSION,
        )
    )

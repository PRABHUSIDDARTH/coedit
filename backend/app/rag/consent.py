"""Consent to "Ask workspace" sending text to a provider.

Same mechanism as Fix mistakes (council/consent.py): the notice lives here, next to its version,
so what the user is shown and what their record refers to cannot drift apart. CHANGE THE TEXT =
RAISE THE VERSION (a test pins them together), and everyone is asked again. Old records are
kept: they say what was agreed to, and when. Required only in production (Settings.consent_required).

Unlike Fix, what leaves is not the user's own document: it is passages retrieved from files in
the workspace, including other members' text, so the notice says that.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.council.consent import LABELS
from app.models import RagConsent
from app.rag import answer

NOTICE_VERSION = 1
#: A custom seat (an OpenAI-compatible server an owner types in) is one more destination.
CUSTOM = "custom"
DESTINATIONS = (*LABELS, CUSTOM)


def notice_text(provider: str) -> str:
    if provider == CUSTOM:
        where = "the model server you entered"
        key = ""
    else:
        where = LABELS[provider]
        key = ", using your API key"
    return (
        f"Ask workspace sends your question and up to {answer.TOP_K} passages from this "
        f"workspace's documents to {where}{key}. The passages can include text other members "
        f"of the workspace wrote in their documents, from files you can read. "
        f"{where[0].upper() + where[1:]} handles it under its own terms, not this server's."
    )


async def has_consent(db: AsyncSession, user_id: uuid.UUID, provider: str) -> bool:
    """A record for this user, this provider and the CURRENT notice version."""
    found = await db.scalar(
        select(RagConsent.id).where(
            RagConsent.user_id == user_id,
            RagConsent.provider == provider,
            RagConsent.notice_version == NOTICE_VERSION,
        )
    )
    return found is not None


async def record(db: AsyncSession, user_id: uuid.UUID, provider: str) -> RagConsent:
    """Store consent to the current notice. Agreeing again keeps the first time. The caller
    commits."""
    await db.execute(
        insert(RagConsent)
        .values(id=uuid.uuid4(), user_id=user_id, provider=provider, notice_version=NOTICE_VERSION)
        .on_conflict_do_nothing(constraint="uq_rag_consents_user_provider_version")
    )
    return await db.scalar(
        select(RagConsent).where(
            RagConsent.user_id == user_id,
            RagConsent.provider == provider,
            RagConsent.notice_version == NOTICE_VERSION,
        )
    )

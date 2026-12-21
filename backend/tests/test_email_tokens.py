import asyncio
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, update

from app.db import SessionLocal
from app.models import EmailToken, User
from app.services import email_tokens
from tests.conftest import new_client, register


async def _user() -> uuid.UUID:
    async with new_client() as c:
        return uuid.UUID((await register(c))["id"])


async def test_consume_returns_the_row_once() -> None:
    uid = await _user()
    async with SessionLocal() as db:
        raw = await email_tokens.issue(db, uid, "verify")
    async with SessionLocal() as db:
        row = await email_tokens.consume(db, raw, "verify")
        assert row is not None and row.user_id == uid
    async with SessionLocal() as db:
        assert await email_tokens.consume(db, raw, "verify") is None


async def test_wrong_kind_expired_and_unknown_are_none() -> None:
    uid = await _user()
    async with SessionLocal() as db:
        raw = await email_tokens.issue(db, uid, "verify")
        assert await email_tokens.consume(db, raw, "reset") is None  # a verify link is not a reset
        assert await email_tokens.consume(db, "not-a-token", "verify") is None
        await db.execute(
            update(EmailToken)
            .where(EmailToken.user_id == uid)
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await db.commit()
    async with SessionLocal() as db:
        assert await email_tokens.consume(db, raw, "verify") is None


async def test_a_new_token_cancels_older_ones_of_the_same_kind_only() -> None:
    uid = await _user()
    async with SessionLocal() as db:
        old_verify = await email_tokens.issue(db, uid, "verify")
        reset = await email_tokens.issue(db, uid, "reset")
        new_verify = await email_tokens.issue(db, uid, "verify")
    async with SessionLocal() as db:
        assert await email_tokens.consume(db, old_verify, "verify") is None
        assert await email_tokens.consume(db, new_verify, "verify") is not None
        assert await email_tokens.consume(db, reset, "reset") is not None


async def test_only_the_hash_is_stored() -> None:
    uid = await _user()
    async with SessionLocal() as db:
        raw = await email_tokens.issue(db, uid, "change", new_email="new@example.com")
        row = await db.scalar(
            select(EmailToken).where(EmailToken.user_id == uid, EmailToken.kind == "change")
        )
    assert row is not None and row.new_email == "new@example.com"
    assert raw.encode() not in bytes(row.token_hash)
    assert len(row.token_hash) == 32
    assert len(raw) >= 43  # 32 random bytes, urlsafe


async def test_lifetimes() -> None:
    uid = await _user()
    async with SessionLocal() as db:
        for kind, hours in (("verify", 24), ("reset", 1), ("change", 24)):
            await email_tokens.issue(db, uid, kind)
            row = await db.scalar(
                select(EmailToken).where(EmailToken.user_id == uid, EmailToken.kind == kind)
            )
            assert row is not None
            left = (row.expires_at - datetime.now(UTC)).total_seconds() / 3600
            assert hours - 0.1 < left <= hours


async def test_two_concurrent_consumes_have_one_winner() -> None:
    uid = await _user()
    async with SessionLocal() as db:
        raw = await email_tokens.issue(db, uid, "reset")

    async def attempt():
        async with SessionLocal() as db:
            return await email_tokens.consume(db, raw, "reset")

    results = await asyncio.gather(*(attempt() for _ in range(8)))
    assert sum(r is not None for r in results) == 1


async def test_new_users_start_unverified_in_the_model() -> None:
    uid = await _user()
    async with SessionLocal() as db:
        user = await db.get(User, uid)
    assert user is not None and user.email_verified_at is None


def test_the_migration_backfills_existing_users_as_verified() -> None:
    text = (
        Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0032_email_tokens.py"
    ).read_text()
    assert re.search(r"UPDATE users SET email_verified_at = now\(\)", text)

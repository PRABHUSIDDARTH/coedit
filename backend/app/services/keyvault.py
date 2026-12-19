"""The vault for users' own model-provider API keys. Every feature that spends a user's key
(RAG Ask, the AI council and founder survey, Fix mistakes) reads it from here and nowhere else.

Storage is envelope encryption. A random 256-bit data key (DEK) seals each key with AES-256-GCM;
a master key (KEK) wraps the DEK. Both seals bind the owner, provider and master-key id as
associated data, so a row copied to another user or provider will not open. The master key never
touches the database. It sits behind `KeyWrapper`, so a hosted KMS (AWS KMS, GCP KMS, Vault
transit) can replace `LocalKeyWrapper` without a schema change: only `wrap`/`unwrap` change.

Rotating the master key: put the new key in KEY_ENCRYPTION_KEY and the old one in
KEY_ENCRYPTION_KEY_PREVIOUS, restart, run `python -m app.keyvault_cli rewrap`, then drop the old
key. A downgrade of migration 0023 cannot read rows already moved to the envelope format.

A key is only ever returned by `get_key` / `get_keys` to server code. No route returns it, and
`last4` is the most any response shows. Nothing here logs a key (the redacting log filter is a
second line of defence, not the first).
"""

import base64
import hashlib
import os
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Provider, ProviderKey, ProviderKeyEvent
from app.services import crypto

ENVELOPE_VERSION = 2


class VaultError(Exception):
    """A stored key could not be opened (master key missing or row tampered with)."""


class KeyWrapper(Protocol):
    """Wraps and unwraps data keys under a master key. `current_id` names the key used to wrap."""

    current_id: str

    def wrap(self, dek: bytes, aad: bytes) -> bytes: ...
    def unwrap(self, wrapped: bytes, kek_id: str, aad: bytes) -> bytes: ...


def _kek_id(key: bytes) -> str:
    return "local-" + hashlib.sha256(b"coedit-kek-id" + key).hexdigest()[:12]


def _decode(raw: str) -> bytes:
    try:
        key = base64.b64decode(raw.strip(), validate=True)
    except ValueError:
        key = b""
    if len(key) != 32:
        raise ValueError("a master key must be base64 of exactly 32 bytes")
    return key


class LocalKeyWrapper:
    """Master keys from the environment. `previous` can unwrap but never wraps."""

    def __init__(self, current: str, previous: str = "") -> None:
        key = _decode(current)
        self.current_id = _kek_id(key)
        self._keys = {self.current_id: key}
        for raw in filter(None, (p.strip() for p in previous.split(","))):
            old = _decode(raw)
            self._keys.setdefault(_kek_id(old), old)

    def wrap(self, dek: bytes, aad: bytes) -> bytes:
        nonce = os.urandom(12)
        return nonce + AESGCM(self._keys[self.current_id]).encrypt(nonce, dek, aad)

    def unwrap(self, wrapped: bytes, kek_id: str, aad: bytes) -> bytes:
        key = self._keys.get(kek_id)
        if key is None:
            raise VaultError("the master key that wrapped this key is not configured")
        try:
            return AESGCM(key).decrypt(wrapped[:12], wrapped[12:], aad)
        except InvalidTag:
            raise VaultError("stored key failed authentication") from None


def get_wrapper() -> KeyWrapper:
    settings = get_settings()
    return LocalKeyWrapper(settings.key_encryption_key, settings.key_encryption_key_previous)


def _aad(user_id: uuid.UUID, provider: Provider, kek_id: str) -> bytes:
    return f"v2:{user_id}:{provider.value}:{kek_id}".encode()


def seal(
    secret: str, user_id: uuid.UUID, provider: Provider, wrapper: KeyWrapper | None = None
) -> dict[str, object]:
    """The envelope columns for `secret`."""
    wrapper = wrapper or get_wrapper()
    kek_id = wrapper.current_id
    aad = _aad(user_id, provider, kek_id)
    dek = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    return {
        "ciphertext": AESGCM(dek).encrypt(nonce, secret.encode(), aad),
        "nonce": nonce,
        "wrapped_dek": wrapper.wrap(dek, aad),
        "kek_id": kek_id,
        "enc_version": ENVELOPE_VERSION,
    }


def _open(row: ProviderKey, wrapper: KeyWrapper) -> str:
    try:
        if row.enc_version == 1:
            return crypto.decrypt(row.ciphertext, row.nonce, row.user_id, row.provider)
        assert row.wrapped_dek is not None and row.kek_id is not None  # noqa: S101
        aad = _aad(row.user_id, row.provider, row.kek_id)
        dek = wrapper.unwrap(row.wrapped_dek, row.kek_id, aad)
        return AESGCM(dek).decrypt(row.nonce, row.ciphertext, aad).decode()
    except (crypto.DecryptionError, InvalidTag):
        raise VaultError("stored key failed authentication") from None


def _needs_rewrap(row: ProviderKey, wrapper: KeyWrapper) -> bool:
    return row.enc_version != ENVELOPE_VERSION or row.kek_id != wrapper.current_id


def _reseal(row: ProviderKey, secret: str, wrapper: KeyWrapper) -> None:
    for column, value in seal(secret, row.user_id, row.provider, wrapper).items():
        setattr(row, column, value)


def _event(db: AsyncSession, user_id: uuid.UUID, provider: Provider, event: str) -> None:
    db.add(ProviderKeyEvent(user_id=user_id, provider=provider, event=event))


async def store_key(
    db: AsyncSession, user_id: uuid.UUID, provider: Provider, secret: str
) -> ProviderKey:
    """Save or replace a user's key for a provider. Commits. Replacing is a rotation."""
    secret = secret.strip()
    row = await db.scalar(
        select(ProviderKey)
        .where(ProviderKey.user_id == user_id, ProviderKey.provider == provider)
        .with_for_update()
    )
    now = datetime.now(UTC)
    if row is None:
        row = ProviderKey(
            user_id=user_id, provider=provider, last4=secret[-4:], **seal(secret, user_id, provider)
        )
        db.add(row)
        _event(db, user_id, provider, "saved")
    else:
        for column, value in seal(secret, user_id, provider).items():
            setattr(row, column, value)
        row.last4 = secret[-4:]
        row.rotated_at, row.last_used_at, row.use_count = now, None, 0
        _event(db, user_id, provider, "rotated")
    await db.commit()
    await db.refresh(row)
    return row


async def revoke_key(db: AsyncSession, user_id: uuid.UUID, provider: Provider) -> bool:
    """Delete the stored key (ciphertext and wrapped data key go with the row). Commits.
    False if there was none. This removes our copy; revoking it at the provider is the user's."""
    result = await db.execute(
        delete(ProviderKey).where(ProviderKey.user_id == user_id, ProviderKey.provider == provider)
    )
    if result.rowcount == 0:
        await db.rollback()
        return False
    _event(db, user_id, provider, "revoked")
    await db.commit()
    return True


async def get_keys(db: AsyncSession, user_id: uuid.UUID) -> dict[Provider, str]:
    """All of a user's usable keys in plaintext, for server-side use only. A key that cannot be
    opened (stored under a master key that is gone) is skipped, as if not saved. Rows still under
    the legacy or an older master key are rewrapped here; the caller's commit saves that."""
    wrapper = get_wrapper()
    rows = await db.scalars(select(ProviderKey).where(ProviderKey.user_id == user_id))
    keys: dict[Provider, str] = {}
    for row in rows:
        try:
            secret = _open(row, wrapper)
        except VaultError:
            continue
        if _needs_rewrap(row, wrapper):
            _reseal(row, secret, wrapper)
        keys[row.provider] = secret
    return keys


async def get_key(db: AsyncSession, user_id: uuid.UUID, provider: Provider) -> str | None:
    return (await get_keys(db, user_id)).get(provider)


async def mark_used(db: AsyncSession, user_id: uuid.UUID, providers: Iterable[Provider]) -> None:
    """Count one use of each key, for the owner's usage display. Call where a model is actually
    called with the key, not where one is merely looked up. Does not commit."""
    providers = list(providers)
    if providers:
        await db.execute(
            update(ProviderKey)
            .where(ProviderKey.user_id == user_id, ProviderKey.provider.in_(providers))
            .values(use_count=ProviderKey.use_count + 1, last_used_at=func.now())
        )


async def rewrap_all(db: AsyncSession) -> tuple[int, int]:
    """Move every row to the envelope format under the current master key. Returns
    (rewrapped, unreadable). Commits."""
    wrapper = get_wrapper()
    done = bad = 0
    for row in await db.scalars(select(ProviderKey).with_for_update()):
        if not _needs_rewrap(row, wrapper):
            continue
        try:
            _reseal(row, _open(row, wrapper), wrapper)
            done += 1
        except VaultError:
            bad += 1
    await db.commit()
    return done, bad

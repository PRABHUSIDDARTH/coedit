"""AES-256-GCM for provider API keys.

One random 96-bit nonce per row. The row's owner and provider are bound in as associated
data, so a ciphertext copied onto another user's or provider's row will not decrypt.
"""

import base64
import os
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings
from app.models import Provider


class DecryptionError(Exception):
    """The stored key could not be decrypted (wrong master key or tampered row)."""


def _cipher() -> AESGCM:
    try:
        key = base64.b64decode(get_settings().key_encryption_key, validate=True)
    except ValueError:
        key = b""
    if len(key) != 32:
        raise ValueError("KEY_ENCRYPTION_KEY must be base64 of exactly 32 bytes")
    return AESGCM(key)


def _aad(user_id: uuid.UUID, provider: Provider) -> bytes:
    return f"{user_id}:{provider.value}".encode()


def _seal(plaintext: str, aad: bytes) -> tuple[bytes, bytes]:
    nonce = os.urandom(12)
    return _cipher().encrypt(nonce, plaintext.encode(), aad), nonce


def _open(ciphertext: bytes, nonce: bytes, aad: bytes) -> str:
    try:
        return _cipher().decrypt(nonce, ciphertext, aad).decode()
    except InvalidTag:
        raise DecryptionError from None


def encrypt(plaintext: str, user_id: uuid.UUID, provider: Provider) -> tuple[bytes, bytes]:
    """Return (ciphertext, nonce)."""
    return _seal(plaintext, _aad(user_id, provider))


def decrypt(ciphertext: bytes, nonce: bytes, user_id: uuid.UUID, provider: Provider) -> str:
    return _open(ciphertext, nonce, _aad(user_id, provider))


def _storage_aad(user_id: uuid.UUID, kind: str) -> bytes:
    # "storage:" keeps these apart from the LLM provider rows, whose aad is "<user>:<provider>".
    return f"{user_id}:storage:{kind}".encode()


def encrypt_storage_token(plaintext: str, user_id: uuid.UUID, kind: str) -> tuple[bytes, bytes]:
    """Encrypt a user's storage credential (e.g. a Google Drive refresh token) for `kind`."""
    return _seal(plaintext, _storage_aad(user_id, kind))


def decrypt_storage_token(ciphertext: bytes, nonce: bytes, user_id: uuid.UUID, kind: str) -> str:
    return _open(ciphertext, nonce, _storage_aad(user_id, kind))

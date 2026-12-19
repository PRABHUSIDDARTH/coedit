"""Password hashing (argon2id) and session JWTs."""

import asyncio
import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError

from app.config import get_settings

SESSION_COOKIE = "coedit_session"
_ALGORITHM = "HS256"

_hasher = PasswordHasher()
# Verified against when the email is unknown, so both login failures cost the same time.
_DUMMY_HASH = _hasher.hash(uuid.uuid4().hex)


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


def _verify(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (Argon2Error, InvalidHashError):
        return False


async def verify_password(password_hash: str | None, password: str) -> bool:
    """Check `password`; a None hash (unknown user) still burns a verification and fails."""
    ok = await asyncio.to_thread(_verify, password_hash or _DUMMY_HASH, password)
    return ok and password_hash is not None


def session_ttl() -> timedelta:
    """Session lifetime from SESSION_TTL_HOURS (default 24). Signing out everywhere (POST /api/auth/logout-all) revokes every token; a plain logout only clears this browser's cookie."""
    return timedelta(hours=get_settings().session_ttl_hours)


def create_session_token(user_id: uuid.UUID, version: int = 0) -> str:
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "v": version, "iat": now, "exp": now + session_ttl()}
    return jwt.encode(payload, get_settings().app_secret, algorithm=_ALGORITHM)


def read_session_token(token: str) -> tuple[uuid.UUID, int] | None:
    """Return (user id, session version) for a valid, unexpired cookie token, else None. The
    caller must compare the version with the user's current one. A token issued before versions
    existed has none and counts as 0. A mobile access token is refused here: it carries a `typ`
    claim and is read by `read_access_token` instead."""
    try:
        payload = jwt.decode(
            token,
            get_settings().app_secret,
            algorithms=[_ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
        if "typ" in payload:
            return None
        version = payload.get("v", 0)
        if not isinstance(version, int) or isinstance(version, bool):
            return None
        return uuid.UUID(payload["sub"]), version
    except (jwt.PyJWTError, ValueError):
        return None


# ---- mobile app: short access JWT + rotating opaque refresh token, one device session each ----

ACCESS_TTL = timedelta(minutes=15)
REFRESH_TTL = timedelta(days=60)
_ACCESS_TYP = "mobile_access"


def create_access_token(user_id: uuid.UUID, device_session_id: uuid.UUID) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "sid": str(device_session_id),
        "typ": _ACCESS_TYP,
        "iat": now,
        "exp": now + ACCESS_TTL,
    }
    return jwt.encode(payload, get_settings().app_secret, algorithm=_ALGORITHM)


def read_access_token(token: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    """Return (user id, device session id) for a valid, unexpired access token, else None."""
    try:
        payload = jwt.decode(
            token,
            get_settings().app_secret,
            algorithms=[_ALGORITHM],
            options={"require": ["sub", "sid", "exp", "typ"]},
        )
        if payload["typ"] != _ACCESS_TYP:
            return None
        return uuid.UUID(payload["sub"]), uuid.UUID(payload["sid"])
    except (jwt.PyJWTError, ValueError):
        return None


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    """Refresh tokens are random 384-bit values, so a plain SHA-256 is enough to store them."""
    return hashlib.sha256(token.encode()).hexdigest()

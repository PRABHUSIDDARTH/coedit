"""Sign-in for the mobile app: the same Coedit account, but bearer tokens instead of a cookie.

A short access JWT (15 min) plus an opaque refresh token (60 days, rotated on every use). Each
sign-in is a device session that the user can list and revoke. Replaying an already-rotated
refresh token revokes that session, since it means the token leaked or was copied.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.deps import CurrentUser, DbSession
from app.models import DeviceSession, User
from app.ratelimit import enforce
from app.routers.auth import LoginIn, UserOut, _set_session_cookie
from app.security import (
    REFRESH_TTL,
    create_access_token,
    hash_refresh_token,
    new_refresh_token,
    read_access_token,
    verify_password,
)

router = APIRouter(prefix="/api/auth/mobile", tags=["auth"])

_MAX_DEVICES = 20  # per user; signing in on a 21st revokes the least recently used


class MobileLoginIn(LoginIn):
    device_name: str = Field(default="Phone", min_length=1, max_length=80)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)


class TokensOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int
    user: UserOut


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_name: str
    created_at: datetime
    last_used_at: datetime
    current: bool = False


def _tokens(user: User, device: DeviceSession, refresh: str) -> TokensOut:
    from app.security import ACCESS_TTL

    return TokensOut(
        access_token=create_access_token(user.id, device.id),
        refresh_token=refresh,
        expires_in=int(ACCESS_TTL.total_seconds()),
        user=UserOut.model_validate(user),
    )


def _unauthenticated() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")


@router.post("/login", response_model=TokensOut)
async def mobile_login(body: MobileLoginIn, request: Request, db: DbSession) -> TokensOut:
    await enforce(request, "login", body.email)
    user = await db.scalar(select(User).where(User.email == body.email))
    if not await verify_password(user.password_hash if user else None, body.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    assert user is not None  # noqa: S101  (verify_password fails for unknown users)

    now = datetime.now(UTC)
    live = (
        await db.scalars(
            select(DeviceSession)
            .where(
                DeviceSession.user_id == user.id,
                DeviceSession.revoked_at.is_(None),
                DeviceSession.expires_at > now,
            )
            .order_by(DeviceSession.last_used_at)
        )
    ).all()
    for old in live[: max(0, len(live) - _MAX_DEVICES + 1)]:
        old.revoked_at = now

    refresh = new_refresh_token()
    device = DeviceSession(
        user_id=user.id,
        refresh_hash=hash_refresh_token(refresh),
        device_name=body.device_name.strip() or "Phone",
        expires_at=now + REFRESH_TTL,
    )
    db.add(device)
    await db.commit()
    return _tokens(user, device, refresh)


@router.post("/refresh", response_model=TokensOut)
async def mobile_refresh(body: RefreshIn, request: Request, db: DbSession) -> TokensOut:
    await enforce(request, "refresh", "-")
    digest = hash_refresh_token(body.refresh_token)
    now = datetime.now(UTC)

    device = await db.scalar(
        select(DeviceSession).where(DeviceSession.refresh_hash == digest).with_for_update()
    )
    if device is None:
        replayed = await db.scalar(
            select(DeviceSession).where(DeviceSession.previous_hash == digest).with_for_update()
        )
        if replayed is not None and replayed.revoked_at is None:
            replayed.revoked_at = now
            await db.commit()
        raise _unauthenticated()
    if device.revoked_at is not None or device.expires_at <= now:
        raise _unauthenticated()
    user = await db.get(User, device.user_id)
    if user is None:
        raise _unauthenticated()

    refresh = new_refresh_token()
    device.previous_hash = digest
    device.refresh_hash = hash_refresh_token(refresh)
    device.last_used_at = now
    device.expires_at = now + REFRESH_TTL
    await db.commit()
    return _tokens(user, device, refresh)


def _current_device_id(authorization: str | None) -> uuid.UUID | None:
    if authorization and authorization[:7].lower() == "bearer ":
        ids = read_access_token(authorization[7:].strip())
        return ids[1] if ids else None
    return None


@router.post("/web-session", response_model=UserOut)
async def web_session(
    user: CurrentUser,
    response: Response,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    """Trade a live access token for the normal web cookie, so the app's web view is signed in for
    as long as the device session lives (60 days) rather than the cookie's own lifetime. Only a
    bearer token qualifies: a cookie alone cannot ask for a fresh cookie here."""
    if _current_device_id(authorization) is None:
        raise _unauthenticated()
    _set_session_cookie(response, user)
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def mobile_logout(
    user: CurrentUser,
    db: DbSession,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    device_id = _current_device_id(authorization)
    device = await db.get(DeviceSession, device_id) if device_id else None
    if device is not None and device.user_id == user.id and device.revoked_at is None:
        device.revoked_at = datetime.now(UTC)
        await db.commit()


@router.get("/devices", response_model=list[DeviceOut])
async def list_devices(
    user: CurrentUser,
    db: DbSession,
    authorization: Annotated[str | None, Header()] = None,
) -> list[DeviceOut]:
    current = _current_device_id(authorization)
    rows = await db.scalars(
        select(DeviceSession)
        .where(
            DeviceSession.user_id == user.id,
            DeviceSession.revoked_at.is_(None),
            DeviceSession.expires_at > datetime.now(UTC),
        )
        .order_by(DeviceSession.last_used_at.desc())
    )
    return [
        DeviceOut.model_validate(r).model_copy(update={"current": r.id == current}) for r in rows
    ]


@router.delete("/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_device(device_id: uuid.UUID, user: CurrentUser, db: DbSession) -> None:
    device = await db.get(DeviceSession, device_id)
    if device is None or device.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if device.revoked_at is None:
        device.revoked_at = datetime.now(UTC)
        await db.commit()

"""Shared request dependencies: CSRF guard and current_user, require_role."""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.models import DeviceSession, Membership, Role, User
from app.security import SESSION_COOKIE, read_access_token, read_session_token

_MUTATING = {"POST", "PUT", "PATCH", "DELETE"}

DbSession = Annotated[AsyncSession, Depends(get_db)]


async def csrf_guard(request: Request) -> None:
    """Mutating requests must carry X-Requested-With (browsers can't add it cross-site
    without a CORS preflight, which only the web origin passes)."""
    if request.method in _MUTATING and "x-requested-with" not in request.headers:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing X-Requested-With header")


async def current_user(
    db: DbSession,
    token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    if authorization and authorization[:7].lower() == "bearer ":
        # mobile app: the access token names a device session, which must still be live
        ids = read_access_token(authorization[7:].strip())
        device = await db.get(DeviceSession, ids[1]) if ids else None
        if (
            ids is None
            or device is None
            or device.user_id != ids[0]
            or device.revoked_at is not None
            or device.expires_at <= datetime.now(UTC)
        ):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
        user = await db.get(User, ids[0])
        if user is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
        return user
    claims = read_session_token(token) if token else None
    user = await db.get(User, claims[0]) if claims else None
    if user is None or claims is None or claims[1] != user.session_version:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def verified_user(user: CurrentUser) -> User:
    """`current_user`, refused with 403 while the address is unproven and the rule is on
    (REQUIRE_VERIFIED_EMAIL, default on in production). Guards the routes that create or share;
    reading, signing out and the verification routes use `CurrentUser`."""
    if get_settings().verification_required and user.email_verified_at is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Verify your email first")
    return user


VerifiedUser = Annotated[User, Depends(verified_user)]

_RANK = {Role.viewer: 0, Role.editor: 1, Role.owner: 2}


async def require_role(
    db: AsyncSession, user: User, workspace_id: uuid.UUID, min_role: Role
) -> Role:
    """Return the caller's role in the workspace.

    Non-members get 404 (the workspace's existence is not revealed); members whose role
    is below `min_role` get 403. Every resource endpoint must call this.
    """
    role = await db.scalar(
        select(Membership.role).where(
            Membership.workspace_id == workspace_id, Membership.user_id == user.id
        )
    )
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if _RANK[role] < _RANK[min_role]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Requires the {min_role.value} role")
    return role

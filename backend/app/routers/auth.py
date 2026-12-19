import hmac
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.deps import CurrentUser, DbSession
from app.models import DeviceSession, User
from app.ratelimit import enforce
from app.security import (
    SESSION_COOKIE,
    create_session_token,
    hash_password,
    session_ttl,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=256)
    display_name: str = Field(min_length=1, max_length=80)
    invite_code: SecretStr | None = Field(default=None, max_length=200)


class AuthConfigOut(BaseModel):
    #: "open" = anyone; "invite" = an invite code field is useful; "closed" = no codes are set
    #: (listed addresses can still register)
    registration: Literal["open", "invite", "closed"]


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    display_name: str
    created_at: datetime


def _set_session_cookie(response: Response, user: User) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        create_session_token(user.id, user.session_version),
        max_age=int(session_ttl().total_seconds()),
        httponly=True,
        samesite="lax",
        secure=get_settings().web_origin.startswith("https://"),
        path="/",
    )


def _may_register(email: str, code: SecretStr | None) -> bool:
    settings = get_settings()
    if settings.registration == "open" or email.lower() in settings.allowed_addresses:
        return True
    given = (code.get_secret_value().strip() if code else "").encode()
    # every code is compared, in constant time
    matches = [hmac.compare_digest(given, known.encode()) for known in settings.invite_codes]
    return any(matches)


@router.get("/config", response_model=AuthConfigOut)
async def auth_config() -> AuthConfigOut:
    """What the sign-up page needs to know; public."""
    settings = get_settings()
    if settings.registration == "open":
        return AuthConfigOut(registration="open")
    return AuthConfigOut(registration="invite" if settings.invite_codes else "closed")


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterIn, request: Request, response: Response, db: DbSession) -> User:
    await enforce(request, "register", body.email)
    # before anything is looked up, so a refusal says nothing about which addresses exist
    if not _may_register(body.email, body.invite_code):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Registration is closed. You need a valid invite code or an invited address.",
        )
    user = User(
        email=body.email.lower(),
        password_hash=await hash_password(body.password),
        display_name=body.display_name.strip() or body.email,
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered") from None
    _set_session_cookie(response, user)
    return user


@router.post("/login", response_model=UserOut)
async def login(body: LoginIn, request: Request, response: Response, db: DbSession) -> User:
    await enforce(request, "login", body.email)
    user = await db.scalar(select(User).where(User.email == body.email))
    if not await verify_password(user.password_hash if user else None, body.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    assert user is not None  # noqa: S101  (verify_password fails for unknown users)
    _set_session_cookie(response, user)
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(_: CurrentUser, response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(user: CurrentUser, response: Response, db: DbSession) -> None:
    """Sign this account out everywhere: every browser session token stops working at once
    (including this one), and every phone's device session is revoked."""
    await db.execute(
        update(User).where(User.id == user.id).values(session_version=User.session_version + 1)
    )
    await db.execute(
        update(DeviceSession)
        .where(DeviceSession.user_id == user.id, DeviceSession.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )
    await db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> User:
    return user

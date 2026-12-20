import hmac
import logging
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.deps import CurrentUser, DbSession
from app.models import DeviceSession, User
from app.ratelimit import enforce, enforce_ip
from app.security import (
    SESSION_COOKIE,
    create_session_token,
    hash_password,
    session_ttl,
    verify_password,
)
from app.services import email_tokens
from app.services.mail import Mail, MailError, get_mailer

router = APIRouter(prefix="/api/auth", tags=["auth"])
log = logging.getLogger(__name__)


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
    email_verified: bool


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


def _link(path: str, token: str) -> str:
    return f"{get_settings().web_origin.rstrip('/')}{path}?token={token}"


async def _send_quietly(mail: Mail) -> None:
    """Mail is best effort: a failure is logged (class only, in the mailer) and never fails the
    request that asked for it. The user can ask again."""
    try:
        await get_mailer().send(mail)
    except MailError:
        log.warning("mail to a user was not sent")


async def _queue_verification_mail(db: DbSession, user: User, background: BackgroundTasks) -> None:
    token = await email_tokens.issue(db, user.id, "verify")
    background.add_task(
        _send_quietly,
        Mail(
            to=user.email,
            subject="Verify your email address",
            text=(
                "Confirm that this address is yours by opening this link within 24 hours:\n\n"
                f"{_link('/verify', token)}\n\n"
                "If you did not create an account, you can ignore this message."
            ),
        ),
    )


@router.get("/config", response_model=AuthConfigOut)
async def auth_config() -> AuthConfigOut:
    """What the sign-up page needs to know; public."""
    settings = get_settings()
    if settings.registration == "open":
        return AuthConfigOut(registration="open")
    return AuthConfigOut(registration="invite" if settings.invite_codes else "closed")


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterIn,
    request: Request,
    response: Response,
    db: DbSession,
    background: BackgroundTasks,
) -> User:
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
    await _queue_verification_mail(db, user, background)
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


class TokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)


@router.post("/verify/resend", status_code=status.HTTP_204_NO_CONTENT)
async def resend_verification(
    request: Request, user: CurrentUser, db: DbSession, background: BackgroundTasks
) -> None:
    await enforce(request, "verify_resend", user.email)
    if user.email_verified_at is None:
        await _queue_verification_mail(db, user, background)


@router.post("/verify", status_code=status.HTTP_204_NO_CONTENT)
async def verify_email(body: TokenIn, request: Request, db: DbSession) -> None:
    """Public: the mailed token is the credential, so it also works from another browser."""
    await enforce_ip(request, "verify")
    row = await email_tokens.consume(db, body.token, "verify")
    if row is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This link is invalid or has expired")
    await db.execute(
        update(User)
        .where(User.id == row.user_id, User.email_verified_at.is_(None))
        .values(email_verified_at=func.now())
    )
    await db.commit()

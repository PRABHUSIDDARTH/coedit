"""Connect, inspect and disconnect the caller's own Google Drive."""

import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import delete, func, select

from app.config import get_settings
from app.deps import CurrentUser, DbSession
from app.models import FileVersion, OAuthState, StorageConnection
from app.services import crypto, gdrive_oauth

router = APIRouter(prefix="/api/storage/gdrive", tags=["storage"])
KIND = "gdrive"
STATE_TTL = timedelta(minutes=10)


class GdriveStatus(BaseModel):
    available: bool  # the server has Google OAuth settings
    connected: bool
    account_email: str | None = None
    status: str | None = None  # "ok" | "needs_reconnect"


class ConnectOut(BaseModel):
    url: str


def _done(result: str) -> RedirectResponse:
    query = urlencode({"gdrive": result})
    return RedirectResponse(
        f"{get_settings().web_origin}/settings?{query}", status.HTTP_303_SEE_OTHER
    )


async def _connection(db: DbSession, user_id: uuid.UUID) -> StorageConnection | None:
    return await db.scalar(
        select(StorageConnection).where(
            StorageConnection.user_id == user_id, StorageConnection.kind == KIND
        )
    )


@router.get("", response_model=GdriveStatus)
async def get_status(user: CurrentUser, db: DbSession) -> GdriveStatus:
    row = await _connection(db, user.id)
    return GdriveStatus(
        available=gdrive_oauth.configured(),
        connected=row is not None,
        account_email=row.account_email if row else None,
        status=row.status if row else None,
    )


@router.post("/connect", response_model=ConnectOut)
async def connect(user: CurrentUser, db: DbSession) -> ConnectOut:
    if not gdrive_oauth.configured():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Google Drive is not set up on this server")
    state, verifier, challenge = gdrive_oauth.new_pkce()
    await db.execute(delete(OAuthState).where(OAuthState.expires_at < datetime.now(UTC)))
    db.add(
        OAuthState(
            state_hash=gdrive_oauth.hash_state(state),
            user_id=user.id,
            kind=KIND,
            code_verifier=verifier,
            expires_at=datetime.now(UTC) + STATE_TTL,
        )
    )
    await db.commit()
    return ConnectOut(url=gdrive_oauth.authorization_url(state, challenge))


@router.get("/callback")
async def callback(
    user: CurrentUser,
    db: DbSession,
    state: str = Query(default="", max_length=200),
    code: str = Query(default="", max_length=2000),
    error: str = Query(default="", max_length=200),
) -> RedirectResponse:
    # Single use: the row is deleted whatever happens next, so a replayed state finds nothing.
    row = await db.scalar(
        select(OAuthState)
        .where(OAuthState.state_hash == gdrive_oauth.hash_state(state))
        .with_for_update()
    )
    if row is not None:
        await db.delete(row)
        await db.commit()
    if (
        row is None
        or row.user_id != user.id
        or row.kind != KIND
        or row.expires_at < datetime.now(UTC)
    ):
        return _done("bad_state")
    if error or not code:
        return _done("denied")
    try:
        grant = await gdrive_oauth.exchange_code(code, row.code_verifier)
    except gdrive_oauth.OAuthError as exc:
        return _done(exc.reason)
    ciphertext, nonce = crypto.encrypt_storage_token(grant.refresh_token, user.id, KIND)
    existing = await _connection(db, user.id)
    if existing is None:
        db.add(
            StorageConnection(
                user_id=user.id,
                kind=KIND,
                account_email=grant.email,
                ciphertext=ciphertext,
                nonce=nonce,
                scopes=grant.scopes,
                status="ok",
            )
        )
    else:
        if existing.account_email != grant.email:
            versions = await db.scalar(
                select(func.count())
                .select_from(FileVersion)
                .where(FileVersion.storage_connection_id == existing.id)
            )
            if versions:  # files live in the old account's Drive; they would be unreadable
                return _done("other_account_has_files")
            existing.folder_id = None
        existing.account_email = grant.email
        existing.ciphertext, existing.nonce = ciphertext, nonce
        existing.scopes, existing.status = grant.scopes, "ok"
    await db.commit()
    return _done("connected")


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect(user: CurrentUser, db: DbSession) -> None:
    row = await _connection(db, user.id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Google Drive is not connected")
    versions = await db.scalar(
        select(func.count())
        .select_from(FileVersion)
        .where(FileVersion.storage_connection_id == row.id)
    )
    if versions:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{versions} file version(s) are stored in this Drive; move them back first",
        )
    try:
        token = crypto.decrypt_storage_token(row.ciphertext, row.nonce, user.id, KIND)
    except crypto.DecryptionError:
        token = ""
    if token:
        await gdrive_oauth.revoke(token)
    await db.delete(row)
    await db.commit()

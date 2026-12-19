"""Builds a GoogleDriveBackend for a stored connection (models.StorageConnection).

One backend per connection is kept for the life of the process, so the short-lived access token is
reused instead of refreshed on every request. A new refresh token (the user reconnected) makes a
new backend. A connection that needs reconnecting, or that cannot be decrypted, is refused.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import StorageConnection
from app.services import crypto, gdrive_oauth
from app.services.gdrive import GoogleDriveBackend
from app.services.storage import StorageError
from app.services.storage_contract import StoragePermissionDenied

KIND = "gdrive"
_backends: dict[uuid.UUID, tuple[bytes, GoogleDriveBackend]] = {}


async def backend_for_connection(db: AsyncSession, connection_id: uuid.UUID) -> GoogleDriveBackend:
    """Raises StorageError for an unknown connection, StoragePermissionDenied if it needs
    reconnecting, and StorageError if Drive is not configured on this server."""
    row = await db.get(StorageConnection, connection_id)
    settings = get_settings()
    if row is None or row.kind != KIND or not gdrive_oauth.configured():
        raise StorageError
    if row.status != "ok":
        raise StoragePermissionDenied
    cached = _backends.get(row.id)
    if cached and cached[0] == row.ciphertext:
        return cached[1]
    try:
        token = crypto.decrypt_storage_token(row.ciphertext, row.nonce, row.user_id, KIND)
    except crypto.DecryptionError:
        raise StorageError from None
    backend = GoogleDriveBackend(
        token,
        client_id=settings.google_oauth_client_id,
        client_secret=settings.google_oauth_client_secret.get_secret_value(),
        folder_id=row.folder_id,
        http=gdrive_oauth.new_client,
    )
    _backends[row.id] = (row.ciphertext, backend)
    return backend


async def note_denied(
    db: AsyncSession, connection_id: uuid.UUID, backend: GoogleDriveBackend
) -> None:
    """Record that Google refused the refresh token, so the settings page can say so."""
    if not backend.needs_reconnect:
        return
    row = await db.get(StorageConnection, connection_id)
    if row is not None and row.status == "ok":
        row.status = "needs_reconnect"
        await db.commit()
    _backends.pop(connection_id, None)


@dataclass(frozen=True)
class DriveTarget:
    backend: GoogleDriveBackend
    connection_id: uuid.UUID


async def target_for_owner(db: AsyncSession, owner_id: uuid.UUID) -> DriveTarget | None:
    """Where this file owner's new bytes go: their Drive if they chose it, else None (the server's
    own backend). A chosen Drive that cannot be used is refused, never quietly replaced by the
    server's storage, which the owner did not pick."""
    row = await db.scalar(
        select(StorageConnection).where(
            StorageConnection.user_id == owner_id,
            StorageConnection.kind == KIND,
            StorageConnection.use_for_new_files.is_(True),
        )
    )
    if row is None:
        return None
    return DriveTarget(await backend_for_connection(db, row.id), row.id)


async def remember_folder(db: AsyncSession, target: DriveTarget) -> None:
    """Keep the Coedit folder's id, so the next process does not look it up again."""
    row = await db.get(StorageConnection, target.connection_id)
    folder = target.backend.folder_id
    if row is not None and folder and row.folder_id != folder:
        row.folder_id = folder
        await db.commit()

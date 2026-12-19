"""Builds a GoogleDriveBackend for a stored connection (models.StorageConnection).

One backend per connection is kept for the life of the process, so the short-lived access token is
reused instead of refreshed on every request. A new refresh token (the user reconnected) makes a
new backend. A connection that needs reconnecting, or that cannot be decrypted, is refused.
"""

import uuid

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

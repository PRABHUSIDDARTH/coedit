"""Helpers for the Google Drive tests (their fixtures `drive` and `configured` are in conftest)."""

from app.services import gdrive
from tests.storage_contract.fake_drive import CLIENT_ID, CLIENT_SECRET, FakeDrive


class Bytes:
    def __init__(self, data: bytes) -> None:
        self.data = data

    async def read(self, size: int = -1) -> bytes:
        chunk, self.data = self.data[:size], self.data[size:]
        return chunk


def backend(drive: FakeDrive, refresh: str, **kw) -> gdrive.GoogleDriveBackend:
    return gdrive.GoogleDriveBackend(
        refresh, client_id=CLIENT_ID, client_secret=CLIENT_SECRET, http=drive.client, **kw
    )

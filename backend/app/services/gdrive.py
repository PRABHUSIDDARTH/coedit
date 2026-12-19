"""Google Drive storage backend: one user's Drive, through their own OAuth refresh token.

Scope is `drive.file`, so only files Coedit created itself are visible. Objects live in a folder
named "Coedit" (made on first use) under an opaque name; the Drive file id is the storage key.
Implements app/services/storage_contract.py as far as Drive allows. `share_link` is unsupported:
a Drive "anyone with the link" permission cannot carry an expiry, so Coedit serves shared bytes
only through its own authenticated download route.

Rules (see tests/test_gdrive_backend.py and tests/storage_contract/):
- The refresh token, access token and client secret appear only in requests to Google's token
  endpoint / the Drive API, never in a log line, error text or URL.
- Errors are reduced to a status code (StorageError.status).
- A refresh Google refuses (`invalid_grant`: revoked, expired, password reset) is
  StoragePermissionDenied and sets `needs_reconnect`; the caller records that.
- Uploads are resumable and streamed in 4 MiB chunks; nothing is held whole in memory. The sha256
  is computed here, because Drive offers only md5.
"""

import asyncio
import hashlib
import logging
import re
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta

import httpx

from app.services.storage import (
    CHUNK,
    StorageError,
    StorageMissing,
    Stored,
    TooLarge,
    _Readable,
)
from app.services.storage_contract import (
    ObjectInfo,
    ShareLink,
    StoragePermissionDenied,
    StorageQuota,
    StorageQuotaExceeded,
    StorageUnavailable,
    StorageUnsupported,
)

logging.getLogger("httpx").setLevel(logging.WARNING)  # request URLs can carry file ids

API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105  (an address, not a secret)
FOLDER_NAME = "Coedit"
OBJECT_NAME = "coedit-blob"  # never the user's file name or type
UPLOAD_CHUNK = 16 * 256 * 1024  # 4 MiB; Drive wants multiples of 256 KiB
_KEY = re.compile(r"^[A-Za-z0-9_-]{10,128}$")
_RETRIES = 3
_BACKOFF = 0.5


class _OneShot:
    """A request body that lets go of its bytes once sent. httpx's request and response refer to
    each other, so they outlive the call until the garbage collector runs; holding the chunk
    inside them would make a large upload keep much of itself in memory."""

    def __init__(self, data: bytes) -> None:
        self.data: bytes | None = data

    async def __aiter__(self) -> AsyncIterator[bytes]:
        data, self.data = self.data, None
        if data:
            yield data


class GoogleDriveBackend:
    name = "gdrive"
    shared_keys = False

    def __init__(
        self,
        refresh_token: str,
        *,
        client_id: str,
        client_secret: str,
        folder_id: str | None = None,
        http: Callable[[], httpx.AsyncClient],
        on_folder: Callable[[str], None] | None = None,
    ) -> None:
        self._refresh = refresh_token
        self._client_id = client_id
        self._client_secret = client_secret
        self.folder_id = folder_id
        self._http = http
        self._on_folder = on_folder
        self._access: str | None = None
        self._access_until = datetime.min.replace(tzinfo=UTC)
        self._lock = asyncio.Lock()
        self.needs_reconnect = False

    # --- plumbing ------------------------------------------------------------------------------

    async def _token(self, *, force: bool = False) -> str:
        async with self._lock:
            if not force and self._access and datetime.now(UTC) < self._access_until:
                return self._access
            try:
                async with self._http() as http:
                    resp = await http.post(
                        TOKEN_URL,
                        data={
                            "client_id": self._client_id,
                            "client_secret": self._client_secret,
                            "refresh_token": self._refresh,
                            "grant_type": "refresh_token",
                        },
                    )
            except httpx.HTTPError:
                raise StorageUnavailable from None
            if resp.status_code in (400, 401):  # invalid_grant, invalid_client
                self.needs_reconnect = True
                raise StoragePermissionDenied(resp.status_code)
            if resp.status_code != 200:
                raise StorageUnavailable(resp.status_code)
            try:
                body = resp.json()
                self._access = str(body["access_token"])
                lifetime = int(body.get("expires_in", 3600))
            except (ValueError, KeyError, TypeError):
                raise StorageUnavailable(resp.status_code) from None
            self._access_until = datetime.now(UTC) + timedelta(seconds=max(lifetime - 60, 0))
            return self._access

    @staticmethod
    def _reason(resp: httpx.Response) -> str:
        try:
            errors = resp.json()["error"]["errors"]
            return str(errors[0]["reason"])
        except (ValueError, KeyError, IndexError, TypeError):
            return ""

    def _raise_for(self, resp: httpx.Response) -> None:
        """Map a failed Drive reply to a named error carrying only the status."""
        code = resp.status_code
        reason = self._reason(resp)
        if code == 404:
            raise StorageMissing
        if code == 403 and reason in ("storageQuotaExceeded",):
            raise StorageQuotaExceeded(code)
        if code in (401, 403) and reason not in ("rateLimitExceeded", "userRateLimitExceeded"):
            raise StoragePermissionDenied(code)
        if code in (403, 429) or code >= 500:
            raise StorageUnavailable(code)
        raise StorageError(code)

    async def _request(
        self, method: str, url: str, *, stream: bool = False, body: bytes | None = None, **kwargs
    ) -> tuple[httpx.AsyncClient, httpx.Response]:
        """One authorised call, retrying rate limits and 5xx with backoff, and refreshing the
        access token once on 401. The caller closes the client."""
        refreshed = False
        extra = kwargs.pop("headers", {})
        for attempt in range(_RETRIES + 1):
            token = await self._token()
            http = self._http()
            try:
                headers = {**extra, "Authorization": f"Bearer {token}"}
                if body is not None:
                    headers["Content-Length"] = str(len(body))
                    kwargs["content"] = _OneShot(body)
                request = http.build_request(method, url, headers=headers, **kwargs)
                resp = await http.send(request, stream=stream)
            except httpx.HTTPError:
                await http.aclose()
                if attempt == _RETRIES:
                    raise StorageUnavailable from None
                await asyncio.sleep(_BACKOFF * 2**attempt)
                continue
            if resp.status_code == 401 and not refreshed:
                refreshed = True
                await resp.aclose()
                await http.aclose()
                await self._token(force=True)
                continue
            transient = resp.status_code == 429 or resp.status_code >= 500
            if resp.status_code == 403:
                await resp.aread()
                transient = self._reason(resp) in ("rateLimitExceeded", "userRateLimitExceeded")
            if transient and attempt < _RETRIES:
                await resp.aclose()
                await http.aclose()
                await asyncio.sleep(_BACKOFF * 2**attempt)
                continue
            return http, resp
        raise StorageUnavailable  # pragma: no cover

    async def _call(self, method: str, url: str, **kwargs) -> httpx.Response:
        http, resp = await self._request(method, url, **kwargs)
        try:
            await resp.aread()
        finally:
            await http.aclose()
        return resp

    async def _folder(self) -> str:
        if self.folder_id:
            return self.folder_id
        query = (
            f"name = '{FOLDER_NAME}' and mimeType = 'application/vnd.google-apps.folder'"
            " and trashed = false and 'root' in parents"
        )
        resp = await self._call(
            "GET", f"{API}/files", params={"q": query, "fields": "files(id)", "pageSize": 1}
        )
        if resp.status_code != 200:
            self._raise_for(resp)
        found = resp.json().get("files", [])
        if found:
            folder = str(found[0]["id"])
        else:
            resp = await self._call(
                "POST",
                f"{API}/files",
                params={"fields": "id"},
                json={"name": FOLDER_NAME, "mimeType": "application/vnd.google-apps.folder"},
            )
            if resp.status_code != 200:
                self._raise_for(resp)
            folder = str(resp.json()["id"])
        self.folder_id = folder
        if self._on_folder:
            self._on_folder(folder)
        return folder

    @staticmethod
    def _check_key(key: str) -> None:
        if not _KEY.fullmatch(key):
            raise StorageMissing

    # --- StorageBackend ------------------------------------------------------------------------

    async def put(self, source: _Readable, max_bytes: int) -> Stored:
        folder = await self._folder()
        metadata = {"name": OBJECT_NAME, "parents": [folder]}
        digest = hashlib.sha256()
        size = 0
        first = await _read_exactly(source, UPLOAD_CHUNK)
        if not first:  # Drive makes an empty file from metadata alone
            resp = await self._call("POST", f"{API}/files", params={"fields": "id"}, json=metadata)
            if resp.status_code != 200:
                self._raise_for(resp)
            return Stored(str(resp.json()["id"]), 0, digest.hexdigest(), self.name)
        resp = await self._call(
            "POST",
            UPLOAD,
            params={"uploadType": "resumable", "fields": "id,size"},
            json=metadata,
            headers={"X-Upload-Content-Type": "application/octet-stream"},
        )
        if resp.status_code != 200 or "location" not in resp.headers:
            self._raise_for(resp)
        session = resp.headers["location"]
        chunk, offset = first, 0
        try:
            while True:
                nxt = await _read_exactly(source, UPLOAD_CHUNK)
                size += len(chunk)
                if size > max_bytes:
                    raise TooLarge
                digest.update(chunk)
                last = not nxt
                end = offset + len(chunk) - 1
                total = str(size) if last else "*"
                resp = await self._call(
                    "PUT",
                    session,
                    body=chunk,
                    headers={"Content-Range": f"bytes {offset}-{end}/{total}"},
                )
                if last:
                    if resp.status_code not in (200, 201):
                        self._raise_for(resp)
                    return Stored(str(resp.json()["id"]), size, digest.hexdigest(), self.name)
                if resp.status_code != 308:
                    self._raise_for(resp)
                offset += len(chunk)
                chunk = nxt
        except BaseException:
            await self._cancel(session)
            raise

    async def _cancel(self, session: str) -> None:
        """Best effort: an unfinished resumable session never becomes a file."""
        try:
            await self._call("DELETE", session)
        except Exception:  # noqa: BLE001,S110  (must not mask the original failure)
            pass

    async def get(self, key: str) -> AsyncIterator[bytes]:
        self._check_key(key)
        meta = await self._call(
            "GET", f"{API}/files/{key}", params={"fields": "id,trashed,parents"}
        )
        if meta.status_code != 200:
            self._raise_for(meta)
        info = meta.json()
        if info.get("trashed") or (
            self.folder_id and self.folder_id not in info.get("parents", [])
        ):
            raise StorageMissing
        http, resp = await self._request(
            "GET", f"{API}/files/{key}", params={"alt": "media"}, stream=True
        )
        if resp.status_code != 200:
            await resp.aread()
            await http.aclose()
            self._raise_for(resp)

        async def chunks() -> AsyncIterator[bytes]:
            try:
                async for part in resp.aiter_bytes(CHUNK):
                    yield part
            except httpx.HTTPError:
                raise StorageUnavailable from None
            finally:
                await resp.aclose()
                await http.aclose()

        return chunks()

    async def delete(self, key: str) -> None:
        try:
            self._check_key(key)
        except StorageMissing:
            return
        resp = await self._call("DELETE", f"{API}/files/{key}")
        if resp.status_code not in (200, 204, 404):
            self._raise_for(resp)

    # --- the rest of the contract --------------------------------------------------------------

    async def list(self) -> list[ObjectInfo]:
        folder = await self._folder()
        found: list[ObjectInfo] = []
        page: str | None = None
        while True:
            params = {
                "q": f"'{folder}' in parents and trashed = false",
                "fields": "nextPageToken,files(id,size)",
                "pageSize": 1000,
            }
            if page:
                params["pageToken"] = page
            resp = await self._call("GET", f"{API}/files", params=params)
            if resp.status_code != 200:
                self._raise_for(resp)
            body = resp.json()
            found += [ObjectInfo(f["id"], int(f.get("size", 0))) for f in body.get("files", [])]
            page = body.get("nextPageToken")
            if not page:
                return found

    async def quota(self) -> StorageQuota:
        resp = await self._call("GET", f"{API}/about", params={"fields": "storageQuota"})
        if resp.status_code != 200:
            self._raise_for(resp)
        try:
            raw = resp.json()["storageQuota"]
            used = int(raw["usage"])
            limit = int(raw["limit"]) if raw.get("limit") else None
        except (KeyError, ValueError, TypeError):
            raise StorageUnavailable(resp.status_code) from None
        return StorageQuota(used, None if limit is None else max(limit - used, 0), limit, True)

    async def share_link(self, key: str, ttl_seconds: int) -> ShareLink:
        raise StorageUnsupported  # Drive links cannot expire; use Coedit's own download route


async def _read_exactly(source: _Readable, size: int) -> bytes:
    """Up to `size` bytes; fewer only at the end of the stream."""
    parts: list[bytes] = []
    have = 0
    while have < size:
        part = await source.read(min(CHUNK, size - have))
        if not part:
            break
        parts.append(part)
        have += len(part)
    return b"".join(parts)

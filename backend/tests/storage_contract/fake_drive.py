"""A fake Google Drive (and Google's token endpoint) behind httpx.MockTransport, plus the contract
driver for GoogleDriveBackend.

It models only what the backend uses: refresh-token exchange, folders, resumable uploads, media
download, list, delete, about. Bytes live on disk so the large-object case measures the client,
not the fake. It proves nothing about real Google: no request in this suite ever leaves the
process.
"""

import itertools
import json
import re
import secrets
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

from app.services.gdrive import GoogleDriveBackend

MIB = 1024 * 1024
CLIENT_ID, CLIENT_SECRET = "fake-client-id", "fake-client-secret-DO-NOT-LOG"


@dataclass
class DriveFile:
    id: str
    name: str
    parents: list[str]
    path: Path | None  # None for folders
    size: int = 0
    trashed: bool = False


@dataclass
class Account:
    refresh: str
    files: dict[str, DriveFile] = field(default_factory=dict)
    capacity: int = 15 * 1024 * MIB
    revoked: bool = False

    def used(self) -> int:
        return sum(f.size for f in self.files.values() if f.path is not None)


class FakeDrive:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.accounts: dict[str, Account] = {}
        self.access: dict[str, str] = {}  # access token -> refresh token
        self.sessions: dict[str, dict] = {}
        self.down = False
        self.expire_access_tokens = False
        self.calls: list[tuple[str, str]] = []
        self._ids = itertools.count(1)

    def new_account(self) -> str:
        refresh = "1//fake-refresh-" + secrets.token_hex(12)
        self.accounts[refresh] = Account(refresh)
        return refresh

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=_Transport(self))

    def objects(self, refresh: str) -> list[DriveFile]:
        acct = self.accounts[refresh]
        return [f for f in acct.files.values() if f.path is not None and not f.trashed]

    # --- request handling ----------------------------------------------------------------------

    def _json(self, status: int, body: dict) -> httpx.Response:
        return httpx.Response(status, json=body)

    def _error(self, status: int, reason: str) -> httpx.Response:
        return self._json(status, {"error": {"code": status, "errors": [{"reason": reason}]}})

    async def handle(self, request: httpx.Request, body: bytes) -> httpx.Response:
        url = urlsplit(str(request.url))
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.calls.append((request.method, url.path))
        if url.hostname == "oauth2.googleapis.com" and url.path == "/token":
            return self._token(body)
        if url.hostname != "www.googleapis.com":
            return httpx.Response(404)
        auth = request.headers.get("authorization", "")
        refresh = self.access.get(auth.removeprefix("Bearer "))
        if refresh is None:
            return self._error(401, "authError")
        if self.down:
            return self._error(503, "backendError")
        acct = self.accounts[refresh]
        if acct.revoked:
            return self._error(401, "authError")
        return await self._drive(request, body, url.path, query, acct)

    def _token(self, body: bytes) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
        acct = self.accounts.get(form.get("refresh_token", ""))
        if (
            form.get("client_id") != CLIENT_ID
            or form.get("client_secret") != CLIENT_SECRET
            or form.get("grant_type") != "refresh_token"
            or acct is None
            or acct.revoked
        ):
            return self._json(400, {"error": "invalid_grant"})
        token = "ya29.fake-" + secrets.token_hex(12)
        self.access[token] = acct.refresh
        return self._json(200, {"access_token": token, "expires_in": 3600})

    async def _drive(
        self, request, body: bytes, path: str, query: dict, acct: Account
    ) -> httpx.Response:
        method = request.method
        if path == "/drive/v3/about":
            return self._json(
                200,
                {"storageQuota": {"limit": str(acct.capacity), "usage": str(acct.used())}},
            )
        if path == "/upload/drive/v3/files" and method == "POST":
            meta = json.loads(body)
            sid = uuid.uuid4().hex
            tmp = self.root / f"{sid}.part"
            tmp.write_bytes(b"")
            self.sessions[sid] = {"meta": meta, "path": tmp, "size": 0, "acct": acct.refresh}
            return httpx.Response(
                200, headers={"Location": f"https://www.googleapis.com/upload/session/{sid}"}
            )
        if path.startswith("/upload/session/"):
            return self._session(request, body, path.rsplit("/", 1)[1], acct)
        if path == "/drive/v3/files" and method == "GET":
            return self._list(query, acct)
        if path == "/drive/v3/files" and method == "POST":
            meta = json.loads(body)
            folder = meta.get("mimeType") == "application/vnd.google-apps.folder"
            return self._create(acct, meta, None if folder else self._empty())
        match = re.fullmatch(r"/drive/v3/files/([^/]+)", path)
        if match:
            item = acct.files.get(match.group(1))
            if method == "DELETE":
                if item is None:
                    return self._error(404, "notFound")
                if item.path is not None:
                    item.path.unlink(missing_ok=True)
                del acct.files[item.id]
                return httpx.Response(204)
            if item is None:
                return self._error(404, "notFound")
            if query.get("alt") == "media":
                return httpx.Response(200, stream=_FileStream(item.path))
            return self._json(
                200, {"id": item.id, "trashed": item.trashed, "parents": item.parents}
            )
        return httpx.Response(404)

    def _empty(self) -> Path:
        path = self.root / f"{uuid.uuid4().hex}.blob"
        path.write_bytes(b"")
        return path

    def _create(self, acct: Account, meta: dict, path: Path | None) -> httpx.Response:
        item = DriveFile(
            id=f"fakeid{next(self._ids):012d}",
            name=meta["name"],
            parents=meta.get("parents", ["root"]),
            path=path,
            size=path.stat().st_size if path else 0,
        )
        acct.files[item.id] = item
        return self._json(200, {"id": item.id, "size": str(item.size)})

    def _list(self, query: dict, acct: Account) -> httpx.Response:
        q = query.get("q", "")
        parent = re.search(r"'([^']+)' in parents", q)
        if "mimeType = 'application/vnd.google-apps.folder'" in q:
            found = [f for f in acct.files.values() if f.path is None and not f.trashed]
        elif parent:
            found = [
                f
                for f in acct.files.values()
                if f.path is not None and parent.group(1) in f.parents and not f.trashed
            ]
        else:
            found = []
        found = sorted(found, key=lambda f: f.id)
        size = int(query.get("pageSize", 1000))
        start = int(query.get("pageToken", 0))
        page = found[start : start + size]
        body: dict = {"files": [{"id": f.id, "size": str(f.size)} for f in page]}
        if start + size < len(found):
            body["nextPageToken"] = str(start + size)
        return self._json(200, body)

    def _session(self, request, body: bytes, sid: str, acct: Account) -> httpx.Response:
        session = self.sessions.get(sid)
        if session is None or session["acct"] != acct.refresh:
            return self._error(404, "notFound")
        if request.method == "DELETE":
            session["path"].unlink(missing_ok=True)
            del self.sessions[sid]
            return httpx.Response(499)
        start, end, total = re.fullmatch(
            r"bytes (\d+)-(\d+)/(\d+|\*)", request.headers["content-range"]
        ).groups()
        assert int(start) == session["size"], "chunks must arrive in order"
        data = body
        assert len(data) == int(end) - int(start) + 1
        if total == "*":
            assert len(data) % (256 * 1024) == 0, "intermediate chunks are 256 KiB multiples"
        if acct.used() + session["size"] + len(data) > acct.capacity:
            return self._error(403, "storageQuotaExceeded")
        with session["path"].open("ab") as out:
            out.write(data)
        session["size"] += len(data)
        if total == "*":
            return httpx.Response(308, headers={"Range": f"bytes=0-{session['size'] - 1}"})
        final = self.root / f"{uuid.uuid4().hex}.blob"
        session["path"].rename(final)
        del self.sessions[sid]
        return self._create(acct, session["meta"], final)


class _Transport(httpx.AsyncBaseTransport):
    """Like httpx.MockTransport, but it reads the request body itself. MockTransport keeps the
    whole body on the request object, which would count against the client in the memory case."""

    def __init__(self, drive: FakeDrive) -> None:
        self.drive = drive

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = b"".join([part async for part in request.stream])  # type: ignore[union-attr]
        return await self.drive.handle(request, body)


class _FileStream(httpx.AsyncByteStream):
    def __init__(self, path: Path) -> None:
        self.path = path

    async def __aiter__(self) -> AsyncIterator[bytes]:
        with self.path.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                yield chunk


class GdriveDriver:
    """The contract driver. Share links are unsupported by Drive, so those cases check the
    refusal instead; there is no routing between providers."""

    large_bytes = 128 * MIB
    min_share_ttl = 1
    supports_share_links = False
    routes_between_providers = False

    def __init__(self, root: Path) -> None:
        self.drive = FakeDrive(root)
        self.refresh = self.drive.new_account()

    async def start(self) -> None: ...

    async def close(self) -> None: ...

    def note(self, text: str) -> None:
        print(f"NOTE gdrive-fake: {text}")

    def _backend(self, refresh: str) -> GoogleDriveBackend:
        return GoogleDriveBackend(
            refresh,
            client_id=CLIENT_ID,
            client_secret=CLIENT_SECRET,
            http=self.drive.client,
        )

    def adapter(self) -> GoogleDriveBackend:
        if not hasattr(self, "_main"):
            self._main = self._backend(self.refresh)
        return self._main

    async def intruder(self) -> GoogleDriveBackend:
        return self._backend(self.drive.new_account())

    def bad_credential(self) -> GoogleDriveBackend:
        return self._backend("1//never-issued")

    def secrets(self) -> list[str]:
        return [self.refresh, CLIENT_SECRET, *self.drive.access]

    async def fill_quota(self) -> None:
        self.drive.accounts[self.refresh].capacity = 1 * MIB

    async def provider_down(self) -> None:
        self.drive.down = True

    async def provider_up(self) -> None:
        self.drive.down = False

    async def provider_object_count(self) -> int:
        return len(self.drive.objects(self.refresh))

    # unused by Drive, present so the shared cases can call them
    def now(self):
        from datetime import UTC, datetime

        return datetime.now(UTC)

    async def wait(self, seconds: float) -> None: ...

    async def fetch(self, url: str):
        raise AssertionError("Drive has no share links")

    def extend_expiry(self, url: str) -> str:
        return url

    async def break_preferred_provider(self, size: int) -> None: ...

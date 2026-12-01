"""The NexusCloud client: empty files kept as metadata only, one retry after a rejected upload,
rate limits, and quota labelled as an estimate. Canned replies; real stack: tests/storage_contract/.
"""

import hashlib
import json
import re

import httpx
import pytest

from app.config import get_settings
from app.services import storage
from app.services.nexuscloud import NexusCloudBackend
from app.services.storage_contract import (
    StoragePermissionDenied,
    StorageUnavailable,
    StorageUnsupported,
)
from tests.conftest import World
from tests.test_files import upload

API = "http://127.0.0.1:1"
KEY = "11111111-2222-3333-4444-555555555555"
SECOND = "99999999-2222-3333-4444-555555555555"
ASK = "POST /api/v1/files/upload-request"


class Reader:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def read(self, size: int = -1) -> bytes:
        chunk, self._data = self._data, b""
        return chunk


class Server:
    """routes: "METHOD /path" -> a list of (status, json) used in order; the last one repeats."""

    def __init__(self, routes: dict[str, list]) -> None:
        self.routes = {name: list(replies) for name, replies in routes.items()}
        self.seen: list[tuple[str, bytes]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        name = f"{request.method} {request.url.path}"
        self.seen.append((name, request.read()))
        replies = self.routes[name]
        status, payload = replies.pop(0) if len(replies) > 1 else replies[0]
        content = b"" if payload is None else json.dumps(payload).encode()
        return httpx.Response(status, content=content)

    def names(self) -> list[str]:
        return [name for name, _ in self.seen]


def client(server: Server) -> NexusCloudBackend:
    return NexusCloudBackend(API, "token", allow_private=True, inner=httpx.MockTransport(server))


def ticket(file_id: str, path: str) -> tuple[int, dict]:
    return 200, {"file_id": file_id, "upload_url": f"{API}{path}?sig=s", "required_headers": {}}


def cancel(file_id: str) -> str:
    return f"POST /api/v1/files/cancel-upload/{file_id}"


# --- empty files -----------------------------------------------------------------------------


async def test_an_empty_file_is_kept_as_a_marker_and_sends_nothing(monkeypatch) -> None:
    server = Server({})
    backend = client(server)
    monkeypatch.setitem(storage._instances, "nexuscloud", backend)
    first = await backend.put(Reader(b""), 100)
    second = await backend.put(Reader(b""), 100)
    assert re.fullmatch(r"empty-[0-9a-f]{32}", first.key) and first.key != second.key
    assert (first.size, first.sha256, first.backend) == (
        0,
        hashlib.sha256(b"").hexdigest(),
        "nexuscloud",
    )
    assert [chunk async for chunk in await backend.get(first.key)] == []
    await backend.delete(first.key)
    await backend.delete(first.key)
    await storage.discard(second)
    with pytest.raises(StorageUnsupported):
        await backend.share_link(first.key, 3600)
    assert server.seen == []


@pytest.mark.parametrize(
    "key", ["empty-", "empty-xyz", "empty-" + "0" * 31, "../empty-" + "0" * 32]
)
async def test_only_the_exact_marker_shape_counts(key) -> None:
    with pytest.raises(storage.StorageError):
        await client(Server({})).get(key)


async def test_an_empty_file_uploads_and_downloads_through_coedit(
    world: World, monkeypatch
) -> None:
    server = Server({})
    monkeypatch.setitem(storage._instances, "nexuscloud", client(server))
    monkeypatch.setattr(get_settings(), "storage_backend", "nexuscloud")
    created = await upload(world.editor, world, b"", "empty.txt")
    assert created.status_code == 201, created.text
    response = await world.viewer.get(f"/api/files/{created.json()['id']}/versions/1/download")
    assert (response.status_code, response.content) == (200, b"")
    assert server.seen == []


# --- a rejected upload -----------------------------------------------------------------------


async def test_a_rejected_put_is_reported_and_tried_once_more_with_all_the_bytes() -> None:
    server = Server(
        {
            ASK: [ticket(KEY, "/one"), ticket(SECOND, "/two")],
            "PUT /one": [(404, None)],
            "PUT /two": [(200, None)],
            cancel(KEY): [(204, None)],
            f"POST /api/v1/files/confirm-upload/{SECOND}": [(200, {})],
        }
    )
    stored = await client(server).put(Reader(b"all the bytes"), 100)
    assert (stored.key, stored.size) == (SECOND, 13)
    assert server.names() == [
        ASK,
        "PUT /one",
        cancel(KEY),
        ASK,
        "PUT /two",
        f"POST /api/v1/files/confirm-upload/{SECOND}",
    ]
    sent = dict(server.seen)
    assert json.loads(sent[cancel(KEY)]) == {"reason": "provider_rejected_upload"}
    assert sent["PUT /two"] == b"all the bytes"


async def test_there_is_only_one_retry() -> None:
    server = Server(
        {
            ASK: [ticket(KEY, "/one"), ticket(SECOND, "/two")],
            "PUT /one": [(500, None)],
            "PUT /two": [(503, None)],
            cancel(KEY): [(204, None)],
            cancel(SECOND): [(204, None)],
        }
    )
    with pytest.raises(StorageUnavailable) as caught:
        await client(server).put(Reader(b"data"), 100)
    assert caught.value.status == 503
    assert server.names().count(ASK) == 2 and server.names()[-1] == cancel(SECOND)


async def test_if_no_second_upload_is_offered_the_first_failure_is_reported() -> None:
    server = Server(
        {
            ASK: [ticket(KEY, "/one"), (503, {})],
            "PUT /one": [(403, None)],
            cancel(KEY): [(204, None)],
        }
    )
    with pytest.raises(StoragePermissionDenied) as caught:
        await client(server).put(Reader(b"data"), 100)
    assert caught.value.status == 403


async def test_a_bad_ticket_is_not_blamed_on_the_provider_or_retried() -> None:
    server = Server(
        {
            ASK: [(200, {"file_id": KEY, "upload_url": "ftp://x/y", "required_headers": {}})],
            cancel(KEY): [(204, None)],
        }
    )
    with pytest.raises(storage.StorageError):
        await client(server).put(Reader(b"data"), 100)
    assert server.names() == [ASK, cancel(KEY)]
    assert server.seen[-1][1] == b""


async def test_a_failed_confirmation_is_cancelled_without_a_reason_and_not_retried() -> None:
    confirm = f"POST /api/v1/files/confirm-upload/{KEY}"
    server = Server(
        {
            ASK: [ticket(KEY, "/one")],
            "PUT /one": [(200, None)],
            confirm: [(502, None)],
            cancel(KEY): [(204, None)],
        }
    )
    with pytest.raises(StorageUnavailable):
        await client(server).put(Reader(b"data"), 100)
    assert server.names() == [ASK, "PUT /one", confirm, cancel(KEY)]
    assert server.seen[-1][1] == b""


# --- rate limit and quota --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operation", "route"),
    [
        ("delete", f"DELETE /api/v1/files/{KEY}"),
        ("get", f"GET /api/v1/files/download/{KEY}"),
        ("list", "GET /api/v1/files"),
        ("quota", "GET /api/v1/quota/summary"),
    ],
)
async def test_a_rate_limited_key_reads_as_unavailable(operation, route) -> None:
    backend = client(Server({route: [(429, None)]}))
    call = {
        "delete": lambda: backend.delete(KEY),
        "get": lambda: backend.get(KEY),
        "list": backend.list,
        "quota": backend.quota,
    }[operation]
    with pytest.raises(StorageUnavailable) as caught:
        await call()
    assert caught.value.status == 429


async def test_quota_is_an_estimate_whatever_else_the_reply_says() -> None:
    payload = {
        "estimated": False,
        "total_used_bytes": 1,
        "total_free_bytes": 2,
        "total_limit_bytes": 3,
    }
    quota = await client(Server({"GET /api/v1/quota/summary": [(200, payload)]})).quota()
    assert (quota.measured, quota.estimated) == (False, True)

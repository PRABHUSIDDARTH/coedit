"""The contract additions to the NexusCloud client (list, quota, share_link, named errors),
against canned HTTP replies. Behaviour against a real NexusCloud: tests/storage_contract/."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.services import storage
from app.services.nexuscloud import NexusCloudBackend
from app.services.storage_contract import (
    ObjectInfo,
    StoragePermissionDenied,
    StorageQuota,
    StorageQuotaExceeded,
    StorageUnavailable,
    StorageUnsupported,
)

API = "http://127.0.0.1:1"
KEY = "11111111-2222-3333-4444-555555555555"
OTHER = "99999999-2222-3333-4444-555555555555"
LINK = "http://127.0.0.1:1/obj?sig=SECRETSIG"


class Reader:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def read(self, size: int = -1) -> bytes:
        chunk, self._data = self._data, b""
        return chunk


def client(routes: dict[str, object], seen: list[str] | None = None) -> NexusCloudBackend:
    """routes: "METHOD /path" -> (status, json) or an exception to raise."""

    def handle(request: httpx.Request) -> httpx.Response:
        name = f"{request.method} {request.url.path}"
        if seen is not None:
            seen.append(name)
        reply = routes[name]
        if isinstance(reply, Exception):
            raise reply
        status, payload = reply
        content = b"" if payload is None else json.dumps(payload).encode()
        return httpx.Response(status, content=content)

    return NexusCloudBackend(API, "token", allow_private=True, inner=httpx.MockTransport(handle))


async def run(adapter: NexusCloudBackend, operation: str) -> object:
    if operation == "put":
        return await adapter.put(Reader(b"data"), 100)
    if operation == "get":
        return await adapter.get(KEY)
    if operation == "delete":
        return await adapter.delete(KEY)
    if operation == "share_link":
        return await adapter.share_link(KEY, 3600)
    return await getattr(adapter, operation)()


ROUTE = {
    "put": "POST /api/v1/files/upload-request",
    "get": f"GET /api/v1/files/download/{KEY}",
    "delete": f"DELETE /api/v1/files/{KEY}",
    "list": "GET /api/v1/files",
    "quota": "GET /api/v1/quota/summary",
    "share_link": f"GET /api/v1/files/download/{KEY}",
}


@pytest.mark.parametrize("operation", sorted(ROUTE))
@pytest.mark.parametrize(
    ("reply", "expected", "status"),
    [
        ((401, None), StoragePermissionDenied, 401),
        ((403, None), StoragePermissionDenied, 403),
        ((502, None), StorageUnavailable, 502),
        ((503, None), StorageUnavailable, 503),
        (httpx.ConnectError("boom http://secret"), StorageUnavailable, None),
    ],
)
async def test_failures_are_named(operation, reply, expected, status) -> None:
    with pytest.raises(expected) as caught:
        await run(client({ROUTE[operation]: reply}), operation)
    assert caught.value.status == status
    assert "secret" not in str(caught.value)


@pytest.mark.parametrize(
    ("upload_status", "expected"),
    [
        (403, StoragePermissionDenied),
        (404, StorageUnavailable),
        (500, StorageUnavailable),
    ],
)
async def test_a_failed_provider_upload_is_named_and_cancelled(upload_status, expected) -> None:
    seen: list[str] = []
    adapter = client(
        {
            ROUTE["put"]: (200, {"file_id": KEY, "upload_url": LINK, "required_headers": {}}),
            "PUT /obj": (upload_status, None),
            f"POST /api/v1/files/cancel-upload/{KEY}": (204, None),
        },
        seen,
    )
    with pytest.raises(expected):
        await run(adapter, "put")
    assert seen[-1] == f"POST /api/v1/files/cancel-upload/{KEY}"


@pytest.mark.parametrize("reason", ["plan_limit", "no_single_cloud", "insufficient_quota"])
async def test_no_room_is_quota_exceeded(reason) -> None:
    adapter = client(
        {
            ROUTE["put"]: (400, {"error": {"message": "text that is not read"}}),
            "POST /api/v1/files/route-preview": (200, {"blocked_reason": reason}),
        }
    )
    with pytest.raises(StorageQuotaExceeded):
        await run(adapter, "put")


async def test_another_refusal_stays_a_plain_storage_error() -> None:
    adapter = client(
        {
            ROUTE["put"]: (400, {}),
            "POST /api/v1/files/route-preview": (200, {"blocked_reason": "no_connections"}),
        }
    )
    with pytest.raises(storage.StorageError) as caught:
        await run(adapter, "put")
    assert type(caught.value) is storage.StorageError and caught.value.status == 400


async def test_an_empty_upload_is_unsupported_and_sends_nothing() -> None:
    seen: list[str] = []
    with pytest.raises(StorageUnsupported):
        await client({}, seen).put(Reader(b""), 100)
    assert seen == []


async def test_list_returns_only_the_objects_this_client_stores() -> None:
    rows = [
        {"id": KEY, "original_name": "coedit-blob", "size_bytes": 7},
        {"id": OTHER, "original_name": "holiday.jpg", "size_bytes": 9},
    ]
    assert await client({ROUTE["list"]: (200, rows)}).list() == [ObjectInfo(KEY, 7)]


@pytest.mark.parametrize(
    "payload", [{}, [1], [{"original_name": "coedit-blob", "id": "../x", "size_bytes": 1}]]
)
async def test_an_unreadable_listing_is_an_error(payload) -> None:
    with pytest.raises(storage.StorageError):
        await client({ROUTE["list"]: (200, payload)}).list()


async def test_quota_is_reported_as_an_estimate() -> None:
    payload = {"total_used_bytes": 10, "total_free_bytes": 90, "total_limit_bytes": 100}
    quota = await client({ROUTE["quota"]: (200, payload)}).quota()
    assert quota == StorageQuota(10, 90, 100, measured=False)


async def test_a_quota_reply_without_numbers_is_an_error() -> None:
    with pytest.raises(storage.StorageError):
        await client({ROUTE["quota"]: (200, {"total_used_bytes": "ten"})}).quota()


async def test_share_link_states_the_expiry_nexuscloud_gives() -> None:
    reply = (200, {"download_url": LINK, "expires_in_seconds": 3600})
    before = datetime.now(UTC)
    link = await client({ROUTE["share_link"]: reply}).share_link(KEY, 7200)
    assert link.url == LINK
    assert (
        before + timedelta(seconds=3599)
        <= link.expires_at
        <= datetime.now(UTC) + timedelta(seconds=3600)
    )


async def test_a_shorter_ttl_than_nexuscloud_offers_is_unsupported() -> None:
    reply = (200, {"download_url": LINK, "expires_in_seconds": 3600})
    with pytest.raises(StorageUnsupported):
        await client({ROUTE["share_link"]: reply}).share_link(KEY, 60)


@pytest.mark.parametrize("lifetime", [None, "3600", 0, -1, True])
async def test_a_link_without_a_usable_lifetime_is_refused(lifetime) -> None:
    reply = (200, {"download_url": LINK, "expires_in_seconds": lifetime})
    with pytest.raises(storage.StorageError):
        await client({ROUTE["share_link"]: reply}).share_link(KEY, 3600)


async def test_share_link_for_a_missing_object_is_missing() -> None:
    with pytest.raises(storage.StorageMissing):
        await client({ROUTE["share_link"]: (404, None)}).share_link(KEY, 3600)


async def test_share_link_refuses_an_unsafe_url() -> None:
    reply = (200, {"download_url": "ftp://127.0.0.1/x", "expires_in_seconds": 3600})
    with pytest.raises(storage.StorageError):
        await client({ROUTE["share_link"]: reply}).share_link(KEY, 3600)


@pytest.mark.parametrize("ttl", [0, -5])
async def test_share_link_needs_a_positive_ttl(ttl) -> None:
    with pytest.raises(ValueError):
        await client({}).share_link(KEY, ttl)

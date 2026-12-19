"""The storage adapter contract (app/services/storage_contract.py), one test per clause.

Every case runs against each driver. `fake` always runs. `nexuscloud` runs only against the local
scratch stack in deploy/nexus-integration (set STORAGE_CONTRACT_STACK to its stack.env file and
NEXUSCLOUD_SRC to the NexusCloud checkout), and is skipped otherwise. Failures against it are
real differences between NexusCloud and the contract: they are not marked as expected.
"""

import asyncio
import hashlib
import os
import tracemalloc
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.services import storage
from app.services.storage_contract import (
    StoragePermissionDenied,
    StorageQuotaExceeded,
    StorageUnavailable,
    StorageUnsupported,
)
from tests.storage_contract.fake import FakeDriver
from tests.storage_contract.fake_drive import GdriveDriver
from tests.storage_contract.nexuscloud_driver import NexusCloudDriver, stack_configured

MIB = 1024 * 1024
LIMIT = 1024 * MIB


@pytest.fixture(params=["fake", "nexuscloud", "gdrive"])
async def world(request, tmp_path):
    if request.param == "nexuscloud":
        if not stack_configured():
            pytest.skip("local NexusCloud stack not configured (STORAGE_CONTRACT_STACK)")
        driver = NexusCloudDriver()
    elif request.param == "gdrive":
        driver = GdriveDriver(tmp_path)
    else:
        driver = FakeDriver(tmp_path)
    await driver.start()
    try:
        yield driver
    finally:
        await driver.close()


def needs_share_links(world) -> None:
    """Share links are optional: Drive cannot make one that expires (StorageUnsupported)."""
    if not getattr(world, "supports_share_links", True):
        pytest.skip("this backend has no expiring share links (see the unsupported case)")


class Bytes:
    def __init__(self, data: bytes) -> None:
        self._data, self._at = data, 0

    async def read(self, size: int = -1) -> bytes:
        end = len(self._data) if size < 0 else self._at + size
        chunk = self._data[self._at : end]
        self._at += len(chunk)
        return chunk


class Generated:
    """`size` pseudo-random bytes made on demand, hashed as they are read."""

    def __init__(self, size: int) -> None:
        self.left = size
        self.digest = hashlib.sha256()
        self._counter = 0

    async def read(self, size: int = -1) -> bytes:
        want = self.left if size < 0 else min(size, self.left)
        if not want:
            return b""
        self._counter += 1
        chunk = hashlib.shake_128(self._counter.to_bytes(8, "big")).digest(want)
        self.left -= want
        self.digest.update(chunk)
        return chunk


async def store(adapter, data: bytes):
    return await adapter.put(Bytes(data), LIMIT)


async def fetch_all(adapter, key: str) -> bytes:
    return b"".join([chunk async for chunk in await adapter.get(key)])


async def listed(adapter) -> dict[str, int]:
    return {item.key: item.size for item in await adapter.list()}


# --- bytes -------------------------------------------------------------------------------------


async def test_small_object_round_trips_byte_exact(world) -> None:
    data = bytes(range(256)) * 40 + os.urandom(4097)
    stored = await store(world.adapter(), data)
    assert (stored.size, stored.sha256) == (len(data), hashlib.sha256(data).hexdigest())
    assert await fetch_all(world.adapter(), stored.key) == data


async def test_empty_object_round_trips(world) -> None:
    stored = await store(world.adapter(), b"")
    assert stored.size == 0
    assert await fetch_all(world.adapter(), stored.key) == b""


async def test_large_stream_round_trips_without_holding_it_in_memory(world) -> None:
    source = Generated(world.large_bytes)
    tracemalloc.start()
    try:
        stored = await world.adapter().put(source, LIMIT)
        digest, size = hashlib.sha256(), 0
        async for chunk in await world.adapter().get(stored.key):
            digest.update(chunk)
            size += len(chunk)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert size == stored.size == world.large_bytes
    assert digest.hexdigest() == stored.sha256 == source.digest.hexdigest()
    world.note(f"large object {size // MIB} MiB, client Python peak {peak / MIB:.1f} MiB")
    assert peak < world.large_bytes / 2, f"peak {peak / MIB:.1f} MiB"
    assert peak < 48 * MIB, f"peak {peak / MIB:.1f} MiB"


async def test_put_over_the_limit_leaves_nothing(world) -> None:
    with pytest.raises(storage.TooLarge):
        await world.adapter().put(Bytes(b"x" * 2048), 1024)
    assert await listed(world.adapter()) == {}
    assert await world.provider_object_count() == 0


# --- list and quota ----------------------------------------------------------------------------


async def test_list_names_exactly_the_stored_objects(world) -> None:
    assert await listed(world.adapter()) == {}
    one = await store(world.adapter(), b"a" * 10)
    two = await store(world.adapter(), b"b" * 20)
    assert await listed(world.adapter()) == {one.key: 10, two.key: 20}


async def test_quota_follows_puts_and_deletes(world) -> None:
    before = await world.adapter().quota()
    stored = await store(world.adapter(), b"q" * 5000)
    during = await world.adapter().quota()
    await world.adapter().delete(stored.key)
    after = await world.adapter().quota()
    assert during.used_bytes - before.used_bytes == 5000
    assert after.used_bytes == before.used_bytes
    assert before.free_bytes - during.free_bytes == 5000
    assert before.limit_bytes == during.limit_bytes
    world.note(f"quota measured by the provider: {during.measured}")


async def test_put_without_room_is_quota_exceeded(world) -> None:
    await world.fill_quota()
    with pytest.raises(StorageQuotaExceeded):
        await store(world.adapter(), os.urandom(2 * MIB))
    assert await listed(world.adapter()) == {}


# --- delete ------------------------------------------------------------------------------------


async def test_delete_removes_and_is_idempotent(world) -> None:
    stored = await store(world.adapter(), b"short-lived")
    await world.adapter().delete(stored.key)
    with pytest.raises(storage.StorageMissing):
        await fetch_all(world.adapter(), stored.key)
    assert await listed(world.adapter()) == {}
    assert await world.provider_object_count() == 0
    await world.adapter().delete(stored.key)
    await world.adapter().delete(str(uuid.uuid4()))


# --- permission --------------------------------------------------------------------------------


async def test_bad_credential_is_denied_on_every_operation(world) -> None:
    key = (await store(world.adapter(), b"private")).key
    bad = world.bad_credential()
    operations = {
        "put": lambda: store(bad, b"x"),
        "get": lambda: fetch_all(bad, key),
        "delete": lambda: bad.delete(key),
        "list": bad.list,
        "quota": bad.quota,
    }
    if getattr(world, "supports_share_links", True):
        operations["share_link"] = lambda: bad.share_link(key, 3600)
    for name, operation in operations.items():
        with pytest.raises(StoragePermissionDenied):
            await operation()
            pytest.fail(f"{name} was allowed")
    assert await fetch_all(world.adapter(), key) == b"private"


async def test_another_tenant_cannot_read_share_list_or_delete(world) -> None:
    key = (await store(world.adapter(), b"mine")).key
    intruder = await world.intruder()
    refused = (storage.StorageMissing, StoragePermissionDenied)
    with pytest.raises(refused):
        await fetch_all(intruder, key)
    if getattr(world, "supports_share_links", True):
        with pytest.raises(refused):
            await intruder.share_link(key, 3600)
    assert await listed(intruder) == {}
    try:
        await intruder.delete(key)
    except refused:
        pass
    assert await fetch_all(world.adapter(), key) == b"mine"
    assert await listed(world.adapter()) == {key: 4}


# --- share links -------------------------------------------------------------------------------


async def test_share_link_works_without_credentials_and_states_its_expiry(world) -> None:
    needs_share_links(world)
    key = (await store(world.adapter(), b"shared bytes")).key
    asked_at = datetime.now(UTC)
    link = await world.adapter().share_link(key, 3600)
    assert link.expires_at.tzinfo is not None
    assert world.now() < link.expires_at <= asked_at + timedelta(seconds=3600 + 5)
    assert await world.fetch(link.url) == (200, b"shared bytes")


async def test_share_link_stops_working_after_a_short_expiry(world) -> None:
    needs_share_links(world)
    key = (await store(world.adapter(), b"briefly")).key
    if world.min_share_ttl > 3:
        # Known limit, not a bug: NexusCloud fixes link lifetime at 3600 s, so the client refuses
        # a shorter ttl rather than hand out a longer link (docs/NEXUSCLOUD_CONTRACT.md).
        with pytest.raises(StorageUnsupported):
            await world.adapter().share_link(key, 3)
        return
    link = await world.adapter().share_link(key, 3)
    assert (await world.fetch(link.url))[0] == 200
    await world.wait(5)
    status, body = await world.fetch(link.url)
    assert status in (401, 403, 404, 410)
    assert b"briefly" not in body


async def test_share_link_cannot_be_extended_by_editing_it(world) -> None:
    needs_share_links(world)
    key = (await store(world.adapter(), b"fixed term")).key
    link = await world.adapter().share_link(key, 3600)
    edited = world.extend_expiry(link.url)
    assert edited != link.url
    status, body = await world.fetch(edited)
    assert status in (400, 401, 403)
    assert b"fixed term" not in body


async def test_share_link_stops_working_after_delete(world) -> None:
    needs_share_links(world)
    key = (await store(world.adapter(), b"withdrawn")).key
    link = await world.adapter().share_link(key, 3600)
    await world.adapter().delete(key)
    status, body = await world.fetch(link.url)
    assert status in (401, 403, 404, 410)
    assert b"withdrawn" not in body


async def test_share_link_for_a_missing_object_is_missing(world) -> None:
    needs_share_links(world)
    with pytest.raises(storage.StorageMissing):
        await world.adapter().share_link(str(uuid.uuid4()), 3600)


async def test_a_backend_without_expiring_links_says_so(world) -> None:
    if getattr(world, "supports_share_links", True):
        pytest.skip("this backend has share links")
    key = (await store(world.adapter(), b"not linkable")).key
    with pytest.raises(StorageUnsupported):
        await world.adapter().share_link(key, 3600)
    assert await fetch_all(world.adapter(), key) == b"not linkable"  # and nothing was exposed


# --- provider failure --------------------------------------------------------------------------


async def test_provider_down_put_is_unavailable_and_leaves_nothing(world) -> None:
    await world.provider_down()
    with pytest.raises(StorageUnavailable):
        await store(world.adapter(), b"nowhere to go")
    await world.provider_up()  # a backend that is itself the provider cannot list while down
    assert await listed(world.adapter()) == {}
    assert await world.provider_object_count() == 0


async def test_provider_down_get_is_unavailable_not_missing(world) -> None:
    key = (await store(world.adapter(), b"still there")).key
    await world.provider_down()
    with pytest.raises(StorageUnavailable):
        await fetch_all(world.adapter(), key)
    await world.provider_up()
    assert await fetch_all(world.adapter(), key) == b"still there"


async def test_provider_down_delete_fails_and_a_later_success_means_gone(world) -> None:
    key = (await store(world.adapter(), b"stubborn")).key
    await world.provider_down()
    with pytest.raises(StorageUnavailable):
        await world.adapter().delete(key)
    await world.provider_up()
    await world.adapter().delete(key)  # the caller retries, and is told it worked
    assert await world.provider_object_count() == 0, "delete reported success; object remains"


async def test_one_broken_provider_put_goes_to_the_next(world) -> None:
    if not getattr(world, "routes_between_providers", True):
        pytest.skip("this backend is one provider: nothing to route between")
    await world.break_preferred_provider(len(b"reroute me"))
    stored = await store(world.adapter(), b"reroute me")
    assert await fetch_all(world.adapter(), stored.key) == b"reroute me"


# --- concurrency and error hygiene -------------------------------------------------------------


async def test_concurrent_uploads_all_round_trip(world) -> None:
    blobs = [os.urandom(MIB + i) for i in range(12)]
    before = (await world.adapter().quota()).used_bytes
    stored = await asyncio.gather(*(store(world.adapter(), blob) for blob in blobs))
    assert len({item.key for item in stored}) == len(blobs)
    got = await asyncio.gather(*(fetch_all(world.adapter(), item.key) for item in stored))
    assert [hashlib.sha256(b).hexdigest() for b in got] == [item.sha256 for item in stored]
    assert await listed(world.adapter()) == {
        s.key: len(b) for s, b in zip(stored, blobs, strict=True)
    }
    assert (await world.adapter().quota()).used_bytes - before == sum(map(len, blobs))
    assert await world.provider_object_count() == len(blobs)


async def test_errors_carry_only_a_status(world, caplog) -> None:
    key = (await store(world.adapter(), b"secretive")).key
    link_text = ""
    if getattr(world, "supports_share_links", True):
        link = await world.adapter().share_link(key, 3600)
        link_text = link.url
    await world.provider_down()
    messages = []
    for operation in (
        lambda: store(world.adapter(), b"y"),
        lambda: fetch_all(world.adapter(), key),
    ):
        with pytest.raises(storage.StorageError) as caught:
            await operation()
        messages.append(f"{caught.value} {caught.value!r} {caught.value.__cause__!r}")
    await world.provider_up()
    text = " ".join(messages) + caplog.text
    for secret in [*world.secrets(), link_text, link_text.split("?")[-1]]:
        if not secret:
            continue
        assert secret not in text

"""What the client sees with NexusCloud API keys, against the real local stack only.

Not part of the 21 contract cases. Skipped unless the stack is configured.
"""

import pytest

from app.services.storage_contract import StoragePermissionDenied, StorageUnavailable
from tests.storage_contract.nexuscloud_driver import NexusCloudDriver, stack_configured
from tests.storage_contract.test_contract import fetch_all, listed, store

pytestmark = pytest.mark.skipif(
    not stack_configured(), reason="local NexusCloud stack not configured (STORAGE_CONTRACT_STACK)"
)


@pytest.fixture
async def world():
    driver = NexusCloudDriver()
    await driver.start()
    try:
        yield driver
    finally:
        await driver.close()


async def test_each_scope_allows_only_its_own_operations(world) -> None:
    key = (await store(world.adapter(), b"scoped")).key
    _, read_only = await world.new_key(world.login_token, scopes=["storage:read"])
    reader = world.adapter_with(read_only)
    assert await fetch_all(reader, key) == b"scoped"
    assert await listed(reader) == {key: 6}
    for operation in (lambda: store(reader, b"no"), lambda: reader.delete(key)):
        with pytest.raises(StoragePermissionDenied):
            await operation()
    _, write_only = await world.new_key(world.login_token, scopes=["storage:write"])
    writer = world.adapter_with(write_only)
    await store(writer, b"written")
    for operation in (writer.list, lambda: fetch_all(writer, key), lambda: writer.delete(key)):
        with pytest.raises(StoragePermissionDenied):
            await operation()
    assert await fetch_all(world.adapter(), key) == b"scoped"


async def test_a_revoked_key_stops_working_at_once(world) -> None:
    key_id, value = await world.new_key(world.login_token)
    adapter = world.adapter_with(value)
    stored = await store(adapter, b"before")
    await world.revoke_key(key_id)
    for operation in (
        adapter.list,
        adapter.quota,
        lambda: fetch_all(adapter, stored.key),
        lambda: adapter.delete(stored.key),
        lambda: store(adapter, b"after"),
    ):
        with pytest.raises(StoragePermissionDenied):
            await operation()


async def test_a_key_over_its_rate_limit_reads_as_unavailable(world) -> None:
    _, value = await world.new_key(world.login_token, rate_limit_per_minute=2)
    adapter = world.adapter_with(value)
    await adapter.list()
    await adapter.list()
    with pytest.raises(StorageUnavailable) as caught:
        await adapter.list()
    assert caught.value.status == 429


async def test_no_key_or_token_reaches_the_server_log(world) -> None:
    stored = await store(world.adapter(), b"quiet")
    assert await fetch_all(world.adapter(), stored.key) == b"quiet"
    with pytest.raises(StoragePermissionDenied):
        await world.bad_credential().list()
    await world.adapter().delete(stored.key)
    log = world.api_logs()
    assert "request completed" in log
    leaked = sum(secret.removeprefix("nct_") in log for secret in world.secrets())
    assert leaked == 0, f"{leaked} secrets appear in the server log"

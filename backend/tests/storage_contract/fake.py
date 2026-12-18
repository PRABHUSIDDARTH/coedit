"""A local fake storage service that keeps the contract, and its test driver.

It is the reference the contract suite is checked against: two providers on disk, tenants with
tokens, a routing policy (most free space first, then the next one if that provider fails) and
signed share links with a settable clock. It proves nothing about any real service.
"""

import hashlib
import hmac
import secrets
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from app.services.storage import CHUNK, StorageMissing, Stored, TooLarge
from app.services.storage_contract import (
    ObjectInfo,
    ShareLink,
    StoragePermissionDenied,
    StorageQuota,
    StorageQuotaExceeded,
    StorageUnavailable,
)


@dataclass
class Provider:
    root: Path
    up: bool = True


@dataclass
class Item:
    tenant: str
    size: int
    provider: Provider


@dataclass
class Cloud:
    providers: list[Provider]
    capacity: int = 4096 * 1024 * 1024
    tenants: dict[str, str] = field(default_factory=dict)  # token -> tenant
    items: dict[str, Item] = field(default_factory=dict)
    signing_key: bytes = field(default_factory=lambda: secrets.token_bytes(32))
    offset: timedelta = timedelta()

    def now(self) -> datetime:
        return datetime.now(UTC) + self.offset

    def new_token(self) -> str:
        token = "fake_" + secrets.token_hex(16)
        self.tenants[token] = uuid.uuid4().hex
        return token

    def used(self, tenant: str) -> int:
        return sum(i.size for i in self.items.values() if i.tenant == tenant)

    def sign(self, key: str, expires: int) -> str:
        return hmac.new(self.signing_key, f"{key}:{expires}".encode(), hashlib.sha256).hexdigest()

    def fetch(self, url: str) -> tuple[int, bytes]:
        """What an anonymous holder of a share link gets."""
        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        key, expires = query.get("key", ""), int(query.get("expires", "0"))
        if not hmac.compare_digest(query.get("sig", ""), self.sign(key, expires)):
            return 403, b""
        if self.now().timestamp() >= expires:
            return 403, b""
        item = self.items.get(key)
        if item is None:
            return 404, b""
        if not item.provider.up:
            return 503, b""
        return 200, (item.provider.root / key).read_bytes()


class FakeAdapter:
    name = "fake"
    shared_keys = False

    def __init__(self, cloud: Cloud, token: str) -> None:
        self._cloud, self._token = cloud, token

    def _tenant(self) -> str:
        tenant = self._cloud.tenants.get(self._token)
        if tenant is None:
            raise StoragePermissionDenied(401)
        return tenant

    def _mine(self, key: str) -> Item:
        tenant = self._tenant()
        item = self._cloud.items.get(key)
        if item is None or item.tenant != tenant:
            raise StorageMissing
        return item

    async def put(self, source, max_bytes: int) -> Stored:
        tenant = self._tenant()
        key = str(uuid.uuid4())
        spool = self._cloud.providers[0].root / f"{key}.part"
        digest, size = hashlib.sha256(), 0
        try:
            with spool.open("wb") as out:
                while chunk := await source.read(CHUNK):
                    size += len(chunk)
                    if size > max_bytes:
                        raise TooLarge
                    digest.update(chunk)
                    out.write(chunk)
            if self._cloud.used(tenant) + size > self._cloud.capacity:
                raise StorageQuotaExceeded(400)
            for provider in self._cloud.providers:  # routing: the next one if one is down
                if provider.up:
                    spool.replace(provider.root / key)
                    self._cloud.items[key] = Item(tenant, size, provider)
                    return Stored(key, size, digest.hexdigest(), self.name)
            raise StorageUnavailable(503)
        finally:
            spool.unlink(missing_ok=True)

    async def get(self, key: str) -> AsyncIterator[bytes]:
        item = self._mine(key)
        if not item.provider.up:
            raise StorageUnavailable(503)

        async def chunks() -> AsyncIterator[bytes]:
            with (item.provider.root / key).open("rb") as handle:
                while chunk := handle.read(CHUNK):
                    yield chunk

        return chunks()

    async def delete(self, key: str) -> None:
        try:
            item = self._mine(key)
        except StorageMissing:
            return
        if not item.provider.up:
            raise StorageUnavailable(503)
        (item.provider.root / key).unlink()
        del self._cloud.items[key]

    async def list(self) -> list[ObjectInfo]:
        tenant = self._tenant()
        return [ObjectInfo(k, i.size) for k, i in self._cloud.items.items() if i.tenant == tenant]

    async def quota(self) -> StorageQuota:
        used = self._cloud.used(self._tenant())
        return StorageQuota(used, self._cloud.capacity - used, self._cloud.capacity, measured=True)

    async def share_link(self, key: str, ttl_seconds: int) -> ShareLink:
        self._mine(key)
        expires = int(self._cloud.now().timestamp()) + ttl_seconds
        query = urlencode({"key": key, "expires": expires, "sig": self._cloud.sign(key, expires)})
        return ShareLink(f"fake://share/object?{query}", datetime.fromtimestamp(expires, UTC))


class FakeDriver:
    large_bytes = 128 * 1024 * 1024
    min_share_ttl = 1  # seconds; the fake honours any positive ttl

    def __init__(self, root: Path) -> None:
        providers = [Provider(root / name) for name in ("provider-a", "provider-b")]
        for provider in providers:
            provider.root.mkdir()
        self.cloud = Cloud(providers)
        self.token = self.cloud.new_token()

    async def start(self) -> None: ...

    async def close(self) -> None: ...

    def note(self, text: str) -> None:
        print(f"NOTE fake: {text}")

    def adapter(self) -> FakeAdapter:
        return FakeAdapter(self.cloud, self.token)

    async def intruder(self) -> FakeAdapter:
        return FakeAdapter(self.cloud, self.cloud.new_token())

    def bad_credential(self) -> FakeAdapter:
        return FakeAdapter(self.cloud, "fake_wrong")

    def secrets(self) -> list[str]:
        return [self.token]

    def now(self) -> datetime:
        return self.cloud.now()

    async def wait(self, seconds: float) -> None:
        self.cloud.offset += timedelta(seconds=seconds)

    async def fetch(self, url: str) -> tuple[int, bytes]:
        return self.cloud.fetch(url)

    def extend_expiry(self, url: str) -> str:
        expires = parse_qs(urlsplit(url).query)["expires"][0]
        return url.replace(f"expires={expires}", f"expires={int(expires) + 86400}")

    async def fill_quota(self) -> None:
        self.cloud.capacity = 1024 * 1024

    async def provider_down(self) -> None:
        for provider in self.cloud.providers:
            provider.up = False

    async def provider_up(self) -> None:
        for provider in self.cloud.providers:
            provider.up = True

    async def break_preferred_provider(self, size: int) -> None:
        self.cloud.providers[0].up = False

    async def provider_object_count(self) -> int:
        return sum(1 for p in self.cloud.providers for f in p.root.iterdir() if f.suffix != ".part")

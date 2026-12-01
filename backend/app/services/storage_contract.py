"""The storage adapter contract: what a remote storage service must offer beyond `StorageBackend`.

`StorageBackend` (services/storage.py: put, get, delete) is all that Coedit's routes use, and it
is unchanged; the local backend implements only that. `StorageAdapter` adds list, quota and an
expiring share link, and names the failures. Nothing in the app calls the added operations yet.
The contract is checked by tests/storage_contract/, against an in-memory fake and, when a local
stack is running, against NexusCloud.

Semantics:

put(source, max_bytes)  Byte-exact, streamed, empty objects included. TooLarge past `max_bytes`;
                        StorageQuotaExceeded when there is no room. After any failure nothing
                        new is listed.
get(key)                StorageMissing for a key this caller has no object for. A backend that is
                        down is StorageUnavailable, never StorageMissing.
delete(key)             Deleting something already gone is not an error. A normal return means
                        the object is gone; if it may still exist, raise.
list()                  Exactly this caller's stored objects.
Empty objects           A backend whose service cannot hold one may keep it as a marker key. It
                        round-trips as zero bytes, but is not listed, has no share link, and get()
                        cannot report it missing after delete: the caller's records must.
quota()                 `measured` says whether the figures come from the storage provider or are
                        the service's own estimate.
share_link(key, ttl)    A URL anyone can fetch without credentials until `expires_at`, which is
                        never later than now + ttl. A backend that cannot honour so short a ttl
                        raises StorageUnsupported; it never hands out a longer link instead.
                        Editing the URL cannot extend it. It stops working when the object is
                        deleted.
Another caller's object looks missing (StorageMissing) or is refused (StoragePermissionDenied).
Its bytes are never returned and it is never deleted.

Every error is a StorageError (or StorageMissing / TooLarge), so existing `except` clauses keep
working. Messages carry only a status code: never a body, URL or token.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.services.storage import StorageBackend, StorageError


class StoragePermissionDenied(StorageError):
    """The credential was refused."""


class StorageUnavailable(StorageError):
    """The service, or the provider behind it, could not be reached or failed."""


class StorageQuotaExceeded(StorageError):
    """There is no room for the object."""


#: what a user is told when StorageQuotaExceeded reaches them
POOL_FULL = "The storage pool is full."


class StorageUnsupported(StorageError):
    """This backend cannot honour the request as asked."""


@dataclass(frozen=True)
class ObjectInfo:
    key: str
    size: int


@dataclass(frozen=True)
class StorageQuota:
    used_bytes: int
    free_bytes: int | None  # None: unknown
    limit_bytes: int | None  # None: unknown
    measured: bool

    @property
    def estimated(self) -> bool:
        return not self.measured


@dataclass(frozen=True)
class ShareLink:
    url: str  # carries its own authority: treat it as a secret
    expires_at: datetime  # timezone-aware


class StorageAdapter(StorageBackend, Protocol):
    async def list(self) -> list[ObjectInfo]: ...

    async def quota(self) -> StorageQuota: ...

    async def share_link(self, key: str, ttl_seconds: int) -> ShareLink: ...

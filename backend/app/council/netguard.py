"""SSRF guard for user-supplied provider base URLs.

Policy: a base URL must be http(s), carry no credentials, and name either a *preset host* or
(only with COUNCIL_ALLOW_LOCAL_PROVIDERS=1) any host. Whatever the host, every address it
resolves to must be public unless that flag is on. The check is made twice:

1. `validate_base_url` when a seat is accepted (fast, clear error for the user);
2. `GuardedTransport` on every outgoing request *and every redirect hop*: it resolves the name
   itself, re-checks all addresses and then connects to the validated IP literal (Host header
   and TLS SNI/verification keep the original name). A name that resolves to a public address
   at validation time and to a private one at connect time (DNS rebinding) is therefore refused,
   and the connection cannot be redirected to a different address after the check.
"""

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

import httpx

Resolver = Callable[[str, int], Awaitable[list[str]]]
MAX_REDIRECTS = 3
MAX_ADDRESSES = 4

#: one internal service, as (name, port); see `parse_internal_host`
InternalHost = tuple[str, int]
# One label, starting with a letter: a service name on a private network. No dots (a dotted name
# can be a public one, or a cloud's metadata name) and no way to write an address as a number.
_SERVICE_PORT = re.compile(r"([a-z][a-z0-9-]{0,62}):([0-9]{1,5})")
_RESERVED_NAMES = frozenset({"localhost", "metadata"})
# The only addresses an internal host may have (RFC 1918). `ipaddress.is_private` is far wider:
# it includes loopback and link-local, and the cloud metadata addresses with them. All IPv6 is
# left out, because some clouds serve metadata inside the private IPv6 range.
_INTERNAL_NETWORKS = tuple(
    ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


class UnsafeURL(Exception):
    """The URL was refused. The message is safe to show to the user (it never contains secrets)."""


async def system_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise UnsafeURL("The provider host could not be resolved.") from None
    return list(dict.fromkeys(str(info[4][0]) for info in infos))  # resolver order, deduped


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped  # ::ffff:127.0.0.1 is loopback
    return ip.is_global and not ip.is_multicast


def parse_internal_host(value: str) -> InternalHost:
    """`name:port` of one service on a private network. Raises ValueError for anything else."""
    match = _SERVICE_PORT.fullmatch(value.strip().lower())
    if not match or match[1] in _RESERVED_NAMES or not 0 < int(match[2]) < 65536:
        raise ValueError(
            "give one service name and port, like nexus-api:7575 (no address, dot, scheme, "
            "path or list)"
        )
    return match[1], int(match[2])


def _is_internal(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    return any(ip in network for network in _INTERNAL_NETWORKS)


def _host_port(url: str) -> tuple[str, str, int]:
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        raise UnsafeURL("The provider URL is not valid.") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeURL("The provider URL must start with http:// or https://.")
    if parts.username is not None or parts.password is not None:
        raise UnsafeURL("The provider URL must not contain credentials.")
    return parts.scheme, parts.hostname.lower(), port or (443 if parts.scheme == "https" else 80)


async def check_host(
    host: str,
    port: int,
    *,
    allow_local: bool,
    preset_hosts: frozenset[str],
    resolver: Resolver,
    any_host: bool = False,
    internal: InternalHost | None = None,
) -> list[str]:
    """Return the addresses `host` may be reached at, or raise UnsafeURL."""
    if internal is not None and (host, port) == internal:
        addresses = await resolver(host, port)
        if not addresses:
            raise UnsafeURL("The provider host could not be resolved.")
        if not all(_is_internal(a) for a in addresses):
            raise UnsafeURL("The internal host must resolve to private network addresses only.")
        return addresses
    # any_host: the name is not restricted (e.g. cloud presigned URLs) but every address must
    # still be public unless allow_local.
    if not allow_local and not any_host and host not in preset_hosts:
        raise UnsafeURL(
            "That host is not an allowed provider. Use a preset, or ask the operator to allow "
            "local providers (COUNCIL_ALLOW_LOCAL_PROVIDERS=1)."
        )
    try:
        addresses = [str(ipaddress.ip_address(host.strip("[]")))]  # literal: no DNS involved
    except ValueError:
        addresses = await resolver(host, port)
    if not addresses:
        raise UnsafeURL("The provider host could not be resolved.")
    if not allow_local and not all(is_public(a) for a in addresses):
        raise UnsafeURL("The provider host resolves to a private or local address.")
    return addresses


async def validate_base_url(
    url: str,
    *,
    allow_local: bool,
    preset_hosts: frozenset[str] = frozenset(),
    resolver: Resolver | None = None,
    internal: InternalHost | None = None,
) -> str:
    """Validate and normalise (strip trailing slash). Raises UnsafeURL."""
    _, host, port = _host_port(url)
    await check_host(
        host,
        port,
        allow_local=allow_local,
        preset_hosts=preset_hosts,
        resolver=resolver or system_resolver,  # looked up at call time, so tests can replace it
        internal=internal,
    )
    return url.strip().rstrip("/")


class GuardedTransport(httpx.AsyncBaseTransport):
    """Resolve, re-check and pin every request (including redirect hops)."""

    def __init__(
        self,
        *,
        allow_local: bool,
        preset_hosts: frozenset[str] = frozenset(),
        resolver: Resolver = system_resolver,
        inner: httpx.AsyncBaseTransport | None = None,
        any_host: bool = False,
        internal: InternalHost | None = None,
    ) -> None:
        self._any_host = any_host
        self._internal = internal
        self._allow_local = allow_local
        self._preset_hosts = preset_hosts
        self._resolver = resolver
        self._inner = inner or httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        port = request.url.port or (443 if request.url.scheme == "https" else 80)
        try:
            addresses = await check_host(
                host,
                port,
                allow_local=self._allow_local,
                preset_hosts=self._preset_hosts,
                resolver=self._resolver,
                any_host=self._any_host,
                internal=self._internal,
            )
        except UnsafeURL as exc:
            raise httpx.ConnectError(str(exc), request=request) from None
        last: httpx.ConnectError | httpx.ConnectTimeout | None = None
        for address in addresses[:MAX_ADDRESSES]:  # every one of them was checked above
            pinned = httpx.Request(
                request.method,
                request.url.copy_with(host=address),
                headers=request.headers,
                stream=request.stream,
                extensions={**request.extensions, "sni_hostname": host},
            )
            pinned.headers["Host"] = request.headers.get("Host", host)
            try:
                return await self._inner.handle_async_request(pinned)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                last = exc  # e.g. an IPv6 address this network cannot route: try the next one
        raise last or httpx.ConnectError(
            "The provider host has no usable address.", request=request
        )

    async def aclose(self) -> None:
        await self._inner.aclose()


def guarded_client(
    *,
    allow_local: bool,
    preset_hosts: frozenset[str] = frozenset(),
    resolver: Resolver = system_resolver,
    inner: httpx.AsyncBaseTransport | None = None,
    timeout: float = 110.0,
) -> httpx.AsyncClient:
    """An httpx client that cannot reach a disallowed address; redirects are followed (at most
    MAX_REDIRECTS) and each hop goes through the guard again."""
    return httpx.AsyncClient(
        transport=GuardedTransport(
            allow_local=allow_local, preset_hosts=preset_hosts, resolver=resolver, inner=inner
        ),
        follow_redirects=True,
        max_redirects=MAX_REDIRECTS,
        timeout=timeout,
    )

"""NEXUSCLOUD_INTERNAL_HOST: one named host:port on a private network, for the NexusCloud API only.

Everything here that must be refused is tried with the setting ON. No network is used: names are
resolved by a fake resolver and requests end in a recording transport."""

import io

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.config import Settings, get_settings
from app.council.netguard import GuardedTransport, UnsafeURL
from app.services import storage
from app.services.nexuscloud import NexusCloudBackend

TOKEN = "nct_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"  # fake-secret-ok
INTERNAL = "nexus-api:7575"
BASE = f"http://{INTERNAL}"
PRIVATE = "172.20.0.5"
PUBLIC = "93.184.216.34"
FILE_ID = "6f1c2a4e-9d3b-4c8a-b1f0-2e5d7a9c4b11"


class Wire:
    """Where a request ends up once the guard has let it through."""

    def __init__(self, reply=None) -> None:
        self.seen: list[httpx.Request] = []
        self._reply = reply or (lambda request: httpx.Response(204))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        return self._reply(request)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def resolver_for(mapping: dict[str, list[str]]):
    async def resolve(host: str, port: int) -> list[str]:
        return mapping.get(host, [])

    return resolve


def backend(wire: Wire, mapping=None, base: str = BASE, internal: str = INTERNAL):
    return NexusCloudBackend(
        base,
        TOKEN,
        internal_host=internal,
        resolver=resolver_for({"nexus-api": [PRIVATE]} if mapping is None else mapping),
        inner=wire.transport(),
    )


class Reader:
    def __init__(self, data: bytes) -> None:
        self._io = io.BytesIO(data)

    async def read(self, size: int = -1) -> bytes:
        return self._io.read(size)


# --- what the setting allows -----------------------------------------------------------------


@pytest.mark.parametrize("address", ["10.1.2.3", "172.16.0.2", "172.31.255.254", "192.168.5.9"])
async def test_the_named_host_is_reached_at_a_private_address(address: str) -> None:
    wire = Wire()
    client = backend(wire, {"nexus-api": [address]})
    await client.check_config()
    await client.delete(FILE_ID)
    [request] = wire.seen
    # connected to the address that was checked, still naming the host
    assert (request.url.host, request.url.port) == (address, 7575)
    assert request.headers["host"] == INTERNAL
    assert request.headers["authorization"] == f"Bearer {TOKEN}"


# --- off by default ---------------------------------------------------------------------------


def test_the_setting_is_off_by_default() -> None:
    assert Settings.model_fields["nexuscloud_internal_host"].default == ""


async def test_without_the_setting_the_internal_address_is_refused() -> None:
    with pytest.raises(storage.StorageError):
        NexusCloudBackend(BASE, TOKEN)  # plain http
    wire = Wire()
    client = backend(wire, base=f"https://{INTERNAL}", internal="")
    with pytest.raises(UnsafeURL):
        await client.check_config()
    with pytest.raises(storage.StorageError):
        await client.delete(FILE_ID)
    assert wire.seen == []


# --- what the name may resolve to --------------------------------------------------------------


@pytest.mark.parametrize(
    "addresses",
    [
        ["127.0.0.1"],
        ["127.1.2.3"],
        ["::1"],
        ["0.0.0.0"],  # noqa: S104
        ["::ffff:127.0.0.1"],
        ["::ffff:172.20.0.5"],
        ["169.254.169.254"],  # cloud metadata
        ["fd00:ec2::254"],  # AWS metadata over IPv6, inside the private IPv6 range
        ["fd00:c1::a9fe:a9fe"],  # OCI metadata over IPv6
        ["fd12:3456::1"],
        ["fe80::1"],
        ["100.100.100.200"],  # Alibaba metadata, carrier-grade NAT range
        ["168.63.129.16"],  # Azure's platform address
        ["172.32.0.1"],  # just outside 172.16/12
        [PUBLIC],  # plain http with a bearer token must never leave the private network
        [PRIVATE, "127.0.0.1"],
        [PRIVATE, "169.254.169.254"],
        [PRIVATE, PUBLIC],
        [],
    ],
)
async def test_the_name_must_resolve_to_private_network_addresses_only(addresses) -> None:
    wire = Wire()
    client = backend(wire, {"nexus-api": addresses})
    with pytest.raises(UnsafeURL):
        await client.check_config()
    with pytest.raises(storage.StorageError):
        await client.delete(FILE_ID)
    assert wire.seen == []


async def test_rebinding_after_startup_is_refused() -> None:
    answers = iter([[PRIVATE], ["169.254.169.254"], [PRIVATE], [PUBLIC]])

    async def changing(host: str, port: int) -> list[str]:
        return next(answers)

    wire = Wire()
    client = NexusCloudBackend(
        BASE, TOKEN, internal_host=INTERNAL, resolver=changing, inner=wire.transport()
    )
    await client.check_config()  # fine at startup
    with pytest.raises(storage.StorageError):
        await client.delete(FILE_ID)
    assert wire.seen == []
    await client.delete(FILE_ID)  # checked again on every request
    with pytest.raises(storage.StorageError):
        await client.delete(FILE_ID)
    assert [r.url.host for r in wire.seen] == [PRIVATE]


# --- only that name and that port --------------------------------------------------------------

#: every name here resolves to a private address, as services on a compose network do
NEIGHBOURS = {
    name: [PRIVATE]
    for name in (
        "nexus-api",
        "nexus-api.",
        "nexus-api.evil.example",
        "evil-nexus-api",
        "db",
        "redis",
        "api",
        "metadata",
        "metadata.google.internal",
        "localhost",
    )
}


@pytest.mark.parametrize(
    "url",
    [
        "http://db:5432/",
        "http://redis:6379/",
        "http://api:8000/",
        "http://nexus-api:7576/",  # the right name, another port
        "http://nexus-api:80/",
        "http://nexus-api/",
        "https://nexus-api/",
        "http://nexus-api.:7575/",
        "http://nexus-api.evil.example:7575/",
        "http://evil-nexus-api:7575/",
        f"http://{PRIVATE}:7575/",  # its own address, written as a number
        "http://127.0.0.1:7575/",
        "http://[::1]:7575/",
        "http://[::ffff:172.20.0.5]:7575/",
        "http://localhost:7575/",
        "http://metadata:7575/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[fd00:ec2::254]/latest/meta-data/",
    ],
)
@pytest.mark.parametrize("any_host", [False, True])
async def test_no_other_internal_address_is_reachable(url: str, any_host: bool) -> None:
    wire = Wire()
    host = httpx.URL(url).host
    transport = GuardedTransport(
        allow_local=False,
        # even if some caller listed it as a preset host
        preset_hosts=frozenset({host}),
        any_host=any_host,
        internal=("nexus-api", 7575),
        resolver=resolver_for(NEIGHBOURS),
        inner=wire.transport(),
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(httpx.ConnectError):
            await client.get(url)
    assert wire.seen == []


async def test_a_base_url_naming_another_service_is_refused() -> None:
    wire = Wire()
    with pytest.raises(storage.StorageError):
        backend(wire, NEIGHBOURS, base="http://db:5432")
    other = backend(wire, NEIGHBOURS, base="https://db:5432")
    with pytest.raises(storage.StorageError):
        await other.delete(FILE_ID)
    assert wire.seen == []


# --- redirects ----------------------------------------------------------------------------------

TARGETS = [
    "http://169.254.169.254/latest/meta-data/",
    "http://metadata.google.internal/computeMetadata/v1/",
    "http://127.0.0.1:7575/",
    "http://db:5432/",
    "http://nexus-api:7576/",
]


@pytest.mark.parametrize("target", TARGETS)
async def test_the_client_follows_no_redirect(target: str) -> None:
    wire = Wire(lambda request: httpx.Response(302, headers={"location": target}))
    with pytest.raises(storage.StorageError) as caught:
        await backend(wire, NEIGHBOURS).delete(FILE_ID)
    assert caught.value.status == 302
    assert len(wire.seen) == 1


@pytest.mark.parametrize("target", TARGETS)
async def test_a_redirect_hop_would_be_refused_even_if_followed(target: str) -> None:
    wire = Wire(lambda request: httpx.Response(302, headers={"location": target}))
    transport = GuardedTransport(
        allow_local=False,
        preset_hosts=frozenset({"nexus-api"}),
        any_host=True,
        internal=("nexus-api", 7575),
        resolver=resolver_for(NEIGHBOURS),
        inner=wire.transport(),
    )
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
        with pytest.raises(httpx.ConnectError):
            await client.get(BASE + "/start")
    assert len(wire.seen) == 1


# --- presigned URLs get no exception -------------------------------------------------------------


@pytest.mark.parametrize(
    "target",
    [
        f"{BASE}/obj",  # the allowed host itself, as a presigned URL
        f"https://{INTERNAL}/obj",
        "http://bucket.example/obj",  # plain http stays refused for providers
        "https://db:5432/obj",
        f"https://{PRIVATE}/obj",
        "https://169.254.169.254/latest",
        "https://looks-public.example/obj",  # a public-looking name that resolves inside
        "https://2130706433/obj",  # 127.0.0.1 written as one number
    ],
)
async def test_presigned_urls_cannot_use_the_exception(target: str) -> None:
    def nexus(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "file_id": FILE_ID,
                "upload_url": target,
                "download_url": target,
                "required_headers": {},
            },
        )

    wire = Wire(nexus)
    client = backend(
        wire,
        {
            **NEIGHBOURS,
            "bucket.example": [PUBLIC],
            "looks-public.example": [PRIVATE],
            "2130706433": ["127.0.0.1"],
        },
    )
    with pytest.raises(storage.StorageError):
        await client.put(Reader(b"data"), max_bytes=100)
    with pytest.raises(storage.StorageError):
        await client.get(FILE_ID)
    # only the API was ever spoken to
    assert all(r.url.path.startswith("/api/v1/") for r in wire.seen), wire.seen


async def test_a_public_presigned_url_still_works_and_carries_no_token() -> None:
    def nexus(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "file_id": FILE_ID,
                "upload_url": "https://bucket.example/obj?sig=x",
                "required_headers": {},
            },
        )

    wire = Wire(nexus)
    await backend(wire, {**NEIGHBOURS, "bucket.example": [PUBLIC]}).put(Reader(b"data"), 100)
    [sent] = [r for r in wire.seen if r.headers["host"] == "bucket.example"]
    assert sent.method == "PUT" and "authorization" not in sent.headers


# --- the setting itself --------------------------------------------------------------------------


def settings_with(internal: str, base: str = "") -> Settings:
    return Settings(
        app_secret=get_settings().app_secret,
        ws_ticket_secret=get_settings().ws_ticket_secret,
        key_encryption_key=get_settings().key_encryption_key,
        nexuscloud_internal_host=internal,
        nexuscloud_base_url=base,
    )


@pytest.mark.parametrize(
    "value",
    [
        "nexus-api",  # no port
        ":7575",
        "nexus-api:",
        "nexus-api:0",
        "nexus-api:65536",
        "nexus-api:http",
        "http://nexus-api:7575",
        "nexus-api:7575/api",
        "user@nexus-api:7575",
        "nexus-api:7575,db:5432",
        "nexus-api:7575 db:5432",
        "*:7575",
        "nexus-*:7575",
        "nexus-api.:7575",
        "nexus.example.com:7575",  # a dotted name can be a public or a metadata name
        "metadata.google.internal:80",
        "metadata:80",
        "localhost:7575",
        "172.20.0.5:7575",
        "169.254.169.254:80",
        "[::1]:7575",
        "2130706433:80",
        "0x7f000001:80",
    ],
)
def test_only_one_service_name_and_port_can_be_configured(value: str) -> None:
    with pytest.raises(ValidationError, match="NEXUSCLOUD_INTERNAL_HOST"):
        settings_with(value)


@pytest.mark.parametrize(
    "base",
    [
        "http://nexus-api:7576",
        "http://nexus-api",
        "http://db:5432",
        "https://nexus-api:7575",
        "https://nexus.example",
        "http://nexus-api:7575/elsewhere",
        "http://user@nexus-api:7575",
    ],
)
def test_the_base_url_must_be_exactly_the_internal_host(base: str) -> None:
    with pytest.raises(ValidationError, match="NEXUSCLOUD_BASE_URL"):
        settings_with(INTERNAL, base)


@pytest.mark.parametrize("base", ["", BASE, BASE + "/"])
def test_an_accepted_setting(base: str) -> None:
    assert settings_with(INTERNAL, base).nexuscloud_internal_host == INTERNAL


def test_the_configured_backend_gets_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "nexuscloud_base_url", BASE)
    monkeypatch.setattr(settings, "nexuscloud_token", SecretStr(TOKEN))
    monkeypatch.setattr(settings, "nexuscloud_internal_host", INTERNAL)
    monkeypatch.setattr(storage, "_instances", {})
    assert storage.backend_named("nexuscloud").name == "nexuscloud"

import asyncio
import base64
import os
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient

# The suite must not depend on the developer's shell: a provider key or base URL exported there
# (ANTHROPIC_BASE_URL for a proxy, OPENAI_API_KEY, ...) changes what the adapters and the
# "base URL must be unset" guards see. Dropped before anything imports Settings.
for _name in [
    n
    for n in os.environ
    if n.startswith(("ANTHROPIC_", "OPENAI_", "GOOGLE_", "GEMINI_")) or n.endswith("_BASE_URL")
]:
    del os.environ[_name]

# Test-only secrets, set before app modules import Settings.
os.environ.setdefault("APP_SECRET", "test-app-secret-0123456789abcdefghij")
os.environ.setdefault("WS_TICKET_SECRET", "test-ws-secret-0123456789abcdefghijk")
os.environ.setdefault("KEY_CHECK_ENABLED", "false")  # no live provider calls from tests
os.environ.setdefault("KEY_ENCRYPTION_KEY", base64.b64encode(b"k" * 32).decode())

# Every test shares one client address, so the suite runs with the limits effectively off;
# tests/test_ratelimit.py lowers them explicitly.
os.environ.setdefault("RATE_LIMIT_IP_MAX", "100000")
os.environ.setdefault("RATE_LIMIT_EMAIL_MAX", "100000")

os.environ["BLOB_DIR"] = tempfile.mkdtemp(prefix="coedit-test-blobs-")


# Tests run against a separate database (<name>_test) so they never touch dev/demo data.
def _base_database_url() -> str:
    # DATABASE_URL, else the POSTGRES_* parts, from the environment or the repo's .env (`make env`).
    from dotenv import dotenv_values

    from app.config import build_database_url

    env = {**dotenv_values(Path(__file__).resolve().parents[2] / ".env"), **os.environ}
    return env.get("DATABASE_URL") or build_database_url(env)


def _ignore_dotenv() -> None:
    """Tests run on the code's default settings plus what they set themselves, never on the
    developer's .env: one that turns on COUNCIL_ALLOW_LOCAL_PROVIDERS would switch off the guard
    the SSRF tests check. Only the database address above is read from it."""
    from app.config import Settings

    Settings.model_config["env_file"] = None


_BASE_URL = _base_database_url()
_ignore_dotenv()
_PREFIX, _DB_NAME = _BASE_URL.rsplit("/", 1)
_TEST_DB = f"{_DB_NAME}_test"
os.environ["DATABASE_URL"] = f"{_PREFIX}/{_TEST_DB}"


async def _ensure_test_db() -> None:
    conn = await asyncpg.connect(_BASE_URL.replace("+asyncpg", ""))
    try:
        exists = await conn.fetchval("select 1 from pg_database where datname = $1", _TEST_DB)
        if not exists:
            await conn.execute(f'CREATE DATABASE "{_TEST_DB}"')
    finally:
        await conn.close()


def _migrate() -> None:
    from alembic.config import Config

    from alembic import command

    backend = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    command.upgrade(cfg, "head")


APP_ROLE = "coedit_app"
APP_ROLE_PASSWORD = "test-only-app-role"
_OWNER_URL = os.environ["DATABASE_URL"]


async def _make_app_role() -> None:
    """The API's own role, made by the same grants as production (sql/app_role_grants.sql)."""
    conn = await asyncpg.connect(_OWNER_URL.replace("+asyncpg", ""))
    try:
        if not await conn.fetchval("select 1 from pg_roles where rolname = $1", APP_ROLE):
            await conn.execute(f"CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{APP_ROLE_PASSWORD}'")
        await conn.execute(
            (Path(__file__).resolve().parent.parent / "sql/app_role_grants.sql").read_text()
        )
    finally:
        await conn.close()


# Runs at import time, before pytest-asyncio starts its loop (alembic env uses asyncio.run).
asyncio.run(_ensure_test_db())
if os.environ.get("TEST_AS_APP_ROLE") == "1":
    # The API connects as a role that owns no table, as in production, so row-level security
    # applies to every test. Migrations and the grants run as the owner first.
    os.environ["MIGRATION_DATABASE_URL"] = _OWNER_URL
    _migrate()
    asyncio.run(_make_app_role())
    _user_part, _host_part = _OWNER_URL.split("//", 1)[1].split("@", 1)
    os.environ["DATABASE_URL"] = f"postgresql+asyncpg://{APP_ROLE}:{APP_ROLE_PASSWORD}@{_host_part}"
else:
    _migrate()

CSRF = {"X-Requested-With": "coedit"}
PASSWORD = "correct horse battery"


def new_client() -> AsyncClient:
    from app.main import app

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=CSRF)


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    from app.ratelimit import limiter

    limiter.clear()


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with new_client() as c:
        yield c


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid4().hex[:12]}@example.com"


async def register(c: AsyncClient, email: str | None = None, name: str = "Test User") -> dict:
    """Register a fresh user on client `c` (which then holds the session cookie)."""
    resp = await c.post(
        "/api/auth/register",
        json={"email": email or unique_email(), "password": PASSWORD, "display_name": name},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


class World:
    """A workspace with one client per role plus an outsider; ids of one folder and one file."""

    owner: AsyncClient
    editor: AsyncClient
    viewer: AsyncClient
    outsider: AsyncClient
    users: dict[str, dict]
    workspace_id: str
    folder_id: str
    file_id: str

    def ids(self) -> dict[str, str]:
        return {
            "workspace_id": self.workspace_id,
            "folder_id": self.folder_id,
            "file_id": self.file_id,
            "user_id": self.users["viewer"]["id"],
            # no such run: the role check must answer before the run is looked up
            "run_id": "00000000-0000-4000-8000-000000000001",
        }


async def make_world() -> World:
    w = World()
    w.users = {}
    for role in ("owner", "editor", "viewer", "outsider"):
        c = new_client()
        w.users[role] = await register(c, unique_email(role), role.title())
        setattr(w, role, c)
    resp = await w.owner.post("/api/workspaces", json={"name": "Team"})
    assert resp.status_code == 201, resp.text
    w.workspace_id = resp.json()["id"]
    for role in ("editor", "viewer"):
        resp = await w.owner.post(
            f"/api/workspaces/{w.workspace_id}/members",
            json={"email": w.users[role]["email"], "role": role},
        )
        assert resp.status_code == 201, resp.text
    resp = await w.owner.post(f"/api/workspaces/{w.workspace_id}/folders", json={"name": "Specs"})
    assert resp.status_code == 201, resp.text
    w.folder_id = resp.json()["id"]
    resp = await w.owner.post(
        f"/api/workspaces/{w.workspace_id}/files",
        json={"name": "Notes", "kind": "doc", "folder_id": w.folder_id},
    )
    assert resp.status_code == 201, resp.text
    w.file_id = resp.json()["id"]
    return w


@pytest.fixture
async def world() -> AsyncIterator[World]:
    w = await make_world()
    yield w
    for c in (w.owner, w.editor, w.viewer, w.outsider):
        await c.aclose()


@pytest.fixture
def drive(tmp_path, monkeypatch):
    """A fake Google Drive; no request leaves the process (tests/storage_contract/fake_drive.py)."""
    from app.services import gdrive
    from tests.storage_contract.fake_drive import FakeDrive

    monkeypatch.setattr(gdrive, "_BACKOFF", 0)
    return FakeDrive(tmp_path)


@pytest.fixture
def configured(drive, monkeypatch):
    """Google OAuth settings pointed at the fake Drive, for tests through the real routes."""
    from pydantic import SecretStr

    from app.config import get_settings
    from app.services import gdrive_oauth, storage_drive
    from tests.storage_contract.fake_drive import CLIENT_ID, CLIENT_SECRET

    settings = get_settings()
    monkeypatch.setattr(settings, "google_oauth_client_id", CLIENT_ID)
    monkeypatch.setattr(settings, "google_oauth_client_secret", SecretStr(CLIENT_SECRET))
    monkeypatch.setattr(settings, "google_oauth_redirect_uri", "http://test/cb")
    monkeypatch.setattr(gdrive_oauth, "new_client", drive.client)
    storage_drive._backends.clear()
    return drive

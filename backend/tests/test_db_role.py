"""The API's database role (`coedit_app`, sql/app_role_grants.sql): it owns nothing, cannot change
the schema or switch row-level security off, and so row-level security on rag_chunks applies to
it. Until the API connected as such a role the policy of migration 0019 did nothing, because the
owner (a superuser in the deployment) ignores it. These tests connect as the role with asyncpg."""

import uuid

import asyncpg
import pytest

from tests.conftest import _OWNER_URL, APP_ROLE, APP_ROLE_PASSWORD, _make_app_role
from tests.test_rag_tenant import two_workspaces

OWNER_DSN = _OWNER_URL.replace("+asyncpg", "")


async def as_role() -> asyncpg.Connection:
    host = OWNER_DSN.split("@", 1)[1]
    return await asyncpg.connect(f"postgresql://{APP_ROLE}:{APP_ROLE_PASSWORD}@{host}")


@pytest.fixture
async def role() -> None:
    await _make_app_role()


async def test_the_role_is_not_a_superuser_and_owns_no_table(role: None) -> None:
    conn = await as_role()
    try:
        flags = await conn.fetchrow(
            "select rolsuper, rolbypassrls, rolcreatedb, rolcreaterole from pg_roles "
            "where rolname = current_user"
        )
        assert not any(flags.values())
        owned = await conn.fetch(
            "select tablename from pg_tables where schemaname = 'public' and tableowner = current_user"
        )
        assert owned == []
    finally:
        await conn.close()


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE role_must_not_create (a int)",
        "ALTER TABLE rag_chunks DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE rag_chunks NO FORCE ROW LEVEL SECURITY",
        "DROP POLICY rag_chunks_tenant ON rag_chunks",
        "DROP TABLE users",
        "TRUNCATE alembic_version",
        "SELECT * FROM alembic_version",
        "SET row_security = off; SELECT count(*) FROM rag_chunks",
    ],
)
async def test_the_role_cannot_change_the_schema_or_get_around_row_security(
    role: None, statement: str
) -> None:
    conn = await as_role()
    try:
        with pytest.raises(asyncpg.PostgresError):
            await conn.execute(statement)
    finally:
        await conn.close()


async def test_row_level_security_limits_the_role_to_the_workspace_it_names(role: None) -> None:
    a, b, *_ = await two_workspaces()
    wa, wb = uuid.UUID(a.workspace_id), uuid.UUID(b.workspace_id)
    conn = await as_role()
    try:
        async with conn.transaction():
            assert await conn.fetchval("select count(*) from rag_chunks") == 0
        for mine, other in ((wa, wb), (wb, wa)):
            async with conn.transaction():
                await conn.execute("select set_config('app.workspace_id', $1, true)", str(mine))
                assert (
                    await conn.fetchval(
                        "select count(*) from rag_chunks where workspace_id = $1", mine
                    )
                    > 0
                )
                assert (
                    await conn.fetchval(
                        "select count(*) from rag_chunks where workspace_id = $1", other
                    )
                    == 0
                )
                # a write for another workspace is refused by the policy's WITH CHECK
                with pytest.raises(asyncpg.PostgresError):
                    await conn.execute(
                        "update rag_chunks set workspace_id = $1 where workspace_id = $2",
                        other,
                        mine,
                    )
    finally:
        await conn.close()


async def test_a_table_added_by_a_later_migration_is_usable_by_the_role(role: None) -> None:
    owner = await asyncpg.connect(OWNER_DSN)
    try:
        name = f"role_probe_{uuid.uuid4().hex[:8]}"
        await owner.execute(f"CREATE TABLE {name} (id serial PRIMARY KEY, v text)")
        conn = await as_role()
        try:
            await conn.execute(f"INSERT INTO {name} (v) VALUES ('x')")  # noqa: S608 (name is generated hex)
            assert await conn.fetchval(f"SELECT count(*) FROM {name}") == 1  # noqa: S608
        finally:
            await conn.close()
            await owner.execute(f"DROP TABLE {name}")
    finally:
        await owner.close()


async def test_the_grants_can_be_applied_twice(role: None) -> None:
    await _make_app_role()

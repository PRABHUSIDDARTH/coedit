-- What the API role `coedit_app` may do. Run as the role that owns the tables (the one that runs
-- `alembic upgrade`), after that role exists (deploy/prod/scripts/create_app_role.sh creates it).
-- Idempotent. Plain statements only (no psql meta-commands), so a test can run it through asyncpg.
--
-- The role gets row reads and writes and nothing else: it owns no table, so row-level security
-- (migration 0019) applies to it; it cannot create, alter or drop anything, and it is not a
-- superuser, so it cannot switch RLS off. Tables that later migrations create are covered by
-- the default privileges below, because the owner creates them.

DO $$
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO coedit_app', current_database());
END $$;

GRANT USAGE ON SCHEMA public TO coedit_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO coedit_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO coedit_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO coedit_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO coedit_app;

-- the API never reads or writes the migration bookkeeping
DO $$
BEGIN
    IF to_regclass('public.alembic_version') IS NOT NULL THEN
        REVOKE ALL ON alembic_version FROM coedit_app;
    END IF;
END $$;

#!/usr/bin/env bash
# Creates (or updates) the database role the API runs as, `coedit_app`, and gives it row access
# and nothing else. Safe to run again; run it after any `docker compose up` that ran migrations
# only if you add a table by hand (new migrations are covered by default privileges).
#
#   COEDIT_APP_DB_PASSWORD=... deploy/prod/scripts/create_app_role.sh
#
# Why: the API used to connect as "coedit", the server's superuser, which ignores row-level
# security, so the policy on rag_chunks (migration 0019) did nothing. As `coedit_app` the API owns
# no table, cannot change the schema and cannot switch RLS off. Migrations still run as "coedit"
# (MIGRATION_DATABASE_URL). The password goes in on stdin, not in a process argument.
set -euo pipefail
: "${COEDIT_APP_DB_PASSWORD:?COEDIT_APP_DB_PASSWORD is not set}"
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
GRANTS="$HERE/../../../backend/sql/app_role_grants.sql"
# shellcheck source=pg.sh
. "$HERE/pg.sh"

# The role first. The password goes in on stdin as a psql variable (single quotes doubled), so it
# is in no process argument, and `psql` quotes it again with :'app_password'.
case $COEDIT_APP_DB_PASSWORD in *[![:print:]]*) echo "the password has a control character" >&2; exit 1 ;; esac
quoted=$(printf '%s' "$COEDIT_APP_DB_PASSWORD" | sed -e 's/\\/\\\\/g' -e "s/'/''/g")
{
  printf "\\set app_password '%s'\n" "$quoted"
  cat <<'SQL'
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'coedit_app') AS create_it \gset
\if :create_it
CREATE ROLE coedit_app LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
\else
ALTER ROLE coedit_app WITH LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
\endif
SQL
} | pg psql -v ON_ERROR_STOP=1 --no-psqlrc --username "$PGSUPER" --dbname coedit

# Then the grants, as the owner of the tables.
pg psql -v ON_ERROR_STOP=1 --no-psqlrc --username "$PGSUPER" --dbname coedit <"$GRANTS"
echo "coedit_app is ready"

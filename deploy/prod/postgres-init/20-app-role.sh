#!/bin/sh
# Runs once, on an empty database volume, after 10-nexuscloud.sh: the role the Coedit API connects
# as. It owns no table, so row-level security applies to it; migrations still run as POSTGRES_USER.
# 21-app-role-grants.sql (the same file the tests use) then gives it row access, and default
# privileges cover tables that later migrations create. An existing volume does not run this:
# use deploy/prod/scripts/create_app_role.sh (docs/DEPLOY.md, "Database roles").
# The password goes in on stdin, not in a process argument or a log line.
set -eu
: "${COEDIT_APP_DB_PASSWORD:?COEDIT_APP_DB_PASSWORD is not set}"
psql -v ON_ERROR_STOP=1 --no-psqlrc --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv app_password COEDIT_APP_DB_PASSWORD
CREATE ROLE coedit_app LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
SQL

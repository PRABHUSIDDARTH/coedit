#!/bin/sh
# Runs once, on an empty database volume (docker-entrypoint-initdb.d): NexusCloud gets its own
# role and database on the same server, and neither application role can open the other's data.
# The password goes in on stdin, not in a process argument or a log line.
set -eu
: "${NEXUS_DB_PASSWORD:?NEXUS_DB_PASSWORD is not set}"
psql -v ON_ERROR_STOP=1 --no-psqlrc --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv nexus_password NEXUS_DB_PASSWORD
CREATE ROLE nexuscloud LOGIN PASSWORD :'nexus_password';
CREATE DATABASE nexuscloud OWNER nexuscloud;
REVOKE CONNECT, TEMPORARY ON DATABASE nexuscloud FROM PUBLIC;
SQL

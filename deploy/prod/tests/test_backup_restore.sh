#!/usr/bin/env bash
# backup.sh and restore.sh against a throwaway Postgres 16 cluster made for this run: socket
# only (no TCP port), in a temporary directory, removed at the end. Needs no Docker.
#
#   PGBIN=/usr/lib/postgresql/16/bin deploy/prod/tests/test_backup_restore.sh
#
# It runs the scripts with PG_LOCAL=1, so the "docker compose exec" path is NOT covered.
# The coedit schema is the real one, from the backend's migrations (needs uv).
set -euo pipefail
PGBIN=${PGBIN:?set PGBIN to the directory holding initdb, pg_ctl, psql and pg_dump}
PROD=$(cd "$(dirname "$0")/.." && pwd)
REPO=$(cd "$PROD/../.." && pwd)
work=$(mktemp -d /tmp/coedit-brt.XXXXXX)  # short: a socket path has a length limit
started=0
cleanup() {
  [ "$started" = 0 ] || "$PGBIN/pg_ctl" -D "$work/data" -m immediate -w stop >/dev/null || true
  rm -rf "$work"
}
trap cleanup EXIT

export PATH="$PGBIN:$PATH" PGHOST="$work" PGPORT=5499 PG_LOCAL=1 PGSUPER=coedit
export BACKUP_DIR="$work/backups"
unset PGPASSWORD PGDATABASE PGUSER PGSERVICE

initdb -D "$work/data" -U coedit --auth=trust >/dev/null
pg_ctl -D "$work/data" -o "-c listen_addresses='' -k $work -p $PGPORT" -l "$work/log" -w start >/dev/null
started=1

q() { psql -X -v ON_ERROR_STOP=1 -U "${U:-coedit}" -d "$1" -Atc "$2"; }
fails=0
check() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: expected '$3', got '$2'"; fails=$((fails + 1)); fi; }
refused() { local name=$1; shift; if "$@" >"$work/out" 2>&1; then echo "FAIL $name: was accepted"; fails=$((fails + 1)); else echo "ok   $name"; fi; }

q postgres "create database coedit" >/dev/null
# the production init script makes the second role and database
POSTGRES_USER=coedit POSTGRES_DB=coedit NEXUS_DB_PASSWORD="it's a \$test pw" sh "$PROD/postgres-init/10-nexuscloud.sh" >/dev/null
check "nexuscloud database has its own owner" \
  "$(q postgres "select pg_get_userbyid(datdba) from pg_database where datname='nexuscloud'")" nexuscloud
check "other roles cannot connect to the nexuscloud database" \
  "$(q postgres "select has_database_privilege('public','nexuscloud','connect')")" f
check "the nexuscloud role cannot open the coedit database" \
  "$(q postgres "select has_database_privilege('nexuscloud','coedit','connect')")" f

(cd "$REPO/backend" && DATABASE_URL="postgresql+asyncpg://coedit@/coedit?host=$work&port=$PGPORT" \
  APP_SECRET=$(printf 'a%.0s' {1..40}) WS_TICKET_SECRET=$(printf 'b%.0s' {1..40}) \
  KEY_ENCRYPTION_KEY=$(head -c 32 /dev/zero | base64) uv run --quiet alembic upgrade head >"$work/alembic.log" 2>&1) ||
  { cat "$work/alembic.log"; exit 1; }
q coedit "insert into users (id, email, password_hash, display_name) values (gen_random_uuid(), 'restore-test@example.com', 'x', 'Zoë 試験')" >/dev/null
U=nexuscloud q nexuscloud "create table marker (id int primary key, body bytea); insert into marker values (1, '\x00ff10')" >/dev/null

fingerprint() {  # every table with its row count, plus the migration version
  q "$1" "select string_agg(t || '=' || n, ',' order by t) from (select table_name t,
    (xpath('/row/c/text()', query_to_xml(format('select count(*) c from public.%I', table_name), false, true, '')))[1]::text n
    from information_schema.tables where table_schema='public' and table_type='BASE TABLE') s"
  q "$1" "select version_num from alembic_version" 2>/dev/null || true
}
before=$(fingerprint coedit)

"$PROD/scripts/backup.sh" >/dev/null
coedit_dump=$(ls "$BACKUP_DIR"/coedit-*.dump)
nexus_dump=$(ls "$BACKUP_DIR"/nexuscloud-*.dump)
check "dumps are private" "$(stat -c %a "$coedit_dump" "$nexus_dump" | sort -u)" 600

"$PROD/scripts/restore.sh" "$coedit_dump" coedit_check >/dev/null
check "restored tables, counts and migration version" "$(fingerprint coedit_check)" "$before"
check "non-ASCII survives" "$(q coedit_check "select display_name from users")" 'Zoë 試験'
check "restored tables belong to coedit" "$(q coedit_check "select distinct tableowner from pg_tables where schemaname='public'")" coedit
"$PROD/scripts/restore.sh" "$nexus_dump" nexus_check >/dev/null
check "nexuscloud bytes survive" "$(U=nexuscloud q nexus_check "select encode(body,'hex') from marker")" 00ff10
check "nexuscloud tables belong to nexuscloud" "$(q nexus_check "select tableowner from pg_tables where tablename='marker'")" nexuscloud

refused "an existing database is not overwritten" "$PROD/scripts/restore.sh" "$coedit_dump" coedit_check
refused "the live name is not a target" "$PROD/scripts/restore.sh" "$coedit_dump" coedit
refused "a hostile name is refused" "$PROD/scripts/restore.sh" "$coedit_dump" 'x; drop database coedit'
refused "a nexuscloud dump is not swapped into coedit" "$PROD/scripts/restore.sh" "$nexus_dump" nexus_wrong --swap-into coedit
head -c 3000 "$coedit_dump" >"$work/coedit-truncated.dump"
refused "a truncated dump is refused" "$PROD/scripts/restore.sh" "$work/coedit-truncated.dump" coedit_trunc
check "and leaves no database behind" "$(q postgres "select count(*) from pg_database where datname='coedit_trunc'")" 0

# swap: change the live data, then put the dump back in its place
q coedit "delete from users" >/dev/null
PGAPPNAME=holder psql -X -U coedit -d coedit -c "select pg_sleep(20)" >/dev/null 2>&1 &
holder=$!
for _ in $(seq 50); do [ "$(q postgres "select count(*) from pg_stat_activity where application_name='holder'")" = 1 ] && break; sleep 0.1; done
refused "no swap while the live database is in use" "$PROD/scripts/restore.sh" "$coedit_dump" coedit_busy --swap-into coedit
check "the live database is untouched" "$(q coedit "select count(*) from users")" 0
q postgres "select pg_terminate_backend(pid) from pg_stat_activity where application_name='holder'" >/dev/null
wait "$holder" 2>/dev/null || true
"$PROD/scripts/restore.sh" "$coedit_dump" coedit_new --swap-into coedit >/dev/null
check "after the swap the live name holds the dump" "$(fingerprint coedit)" "$before"
aside=$(q postgres "select datname from pg_database where datname like 'coedit_before_%'")
check "a swapped-in database stays closed to the nexuscloud role" \
  "$(q postgres "select has_database_privilege('nexuscloud','coedit','connect')")" f
check "the replaced data is kept" "$(q "$aside" "select count(*) from users")" 0

# retention: only old dumps go, and none when a dump fails
old="$BACKUP_DIR/coedit-20000101T000000Z.dump"
cp "$coedit_dump" "$old"; touch -d '40 days ago' "$old"
refused "a failing backup reports failure" env DATABASES="coedit no_such_db" "$PROD/scripts/backup.sh"
check "and deletes nothing old" "$([ -e "$old" ] && echo kept)" kept
check "and leaves no partial file" "$(find "$BACKUP_DIR" -name '*.partial' | wc -l)" 0
sleep 1
KEEP_DAYS=14 "$PROD/scripts/backup.sh" >/dev/null
check "a good backup prunes old dumps" "$([ -e "$old" ] || echo gone)" gone
check "and keeps recent ones" "$([ -e "$coedit_dump" ] && echo kept)" kept

echo
[ "$fails" = 0 ] && echo "backup/restore: all checks passed" || { echo "backup/restore: $fails check(s) failed"; exit 1; }

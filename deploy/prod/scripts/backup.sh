#!/usr/bin/env bash
# Dump both databases (custom format). Run nightly: see ../coedit-backup.cron.
#
#   BACKUP_DIR=/var/backups/coedit KEEP_DAYS=14 deploy/prod/scripts/backup.sh
#
# NOT covered: uploaded files (the "blobs" volume) and deploy/prod/.env. The dumps stay on this
# VM, so they do not survive losing it. See docs/DEPLOY.md ("Backups").
set -euo pipefail
umask 077  # a dump holds password hashes and encrypted keys
. "$(dirname "$0")/pg.sh"

BACKUP_DIR=${BACKUP_DIR:-/var/backups/coedit}
KEEP_DAYS=${KEEP_DAYS:-14}
DATABASES=${DATABASES:-"coedit nexuscloud"}
[[ $KEEP_DAYS =~ ^[1-9][0-9]*$ ]] || { echo "backup: KEEP_DAYS must be a positive number" >&2; exit 2; }

mkdir -p "$BACKUP_DIR"
exec 9>"$BACKUP_DIR/.lock"
flock -n 9 || { echo "backup: another backup is running" >&2; exit 1; }

stamp=$(date -u +%Y%m%dT%H%M%SZ)
partial=
trap 'if [ -n "$partial" ]; then rm -f "$partial"; fi' EXIT

for db in $DATABASES; do
  final="$BACKUP_DIR/$db-$stamp.dump"
  partial="$final.partial"
  pg pg_dump -U "$PGSUPER" -d "$db" --format=custom </dev/null >"$partial"
  # a truncated or empty dump must never look like a backup
  pg pg_restore --list <"$partial" >/dev/null
  mv "$partial" "$final"
  partial=
  echo "backup: wrote $final ($(stat -c %s "$final") bytes)"
done

# old dumps go only after every database was dumped: a failing job never eats the history
for db in $DATABASES; do
  find "$BACKUP_DIR" -maxdepth 1 -type f -name "$db-*Z.dump" -mtime "+$KEEP_DAYS" -print -delete
done

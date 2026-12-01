#!/usr/bin/env bash
# Dump both databases (custom format) and, when set up, send an encrypted archive of the dumps
# and the uploaded files off this machine. Run nightly: see ../coedit-backup.cron.
#
#   BACKUP_DIR=/var/backups/coedit KEEP_DAYS=14 deploy/prod/scripts/backup.sh
#
# The off-VM copy needs the BACKUP_* settings in ../backup.env.example; BACKUP_OFFSITE=required
# makes their absence a failure. Without it only local dumps are made, which do not survive
# losing this machine, and the uploads are not backed up at all.
# NEVER covered: deploy/prod/.env. YOU must copy it somewhere off this machine. See DEPLOY.md.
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
archive=
keys=
cleanup() {
  local file
  for file in "$partial" "$archive" "$keys"; do
    if [ -n "$file" ]; then rm -f "$file"; fi
  done
}
trap cleanup EXIT
dumps=()

for db in $DATABASES; do
  final="$BACKUP_DIR/$db-$stamp.dump"
  partial="$final.partial"
  pg pg_dump -U "$PGSUPER" -d "$db" --format=custom </dev/null >"$partial"
  # a truncated or empty dump must never look like a backup
  pg pg_restore --list <"$partial" >/dev/null
  mv "$partial" "$final"
  partial=
  dumps+=("$final")
  echo "backup: wrote $final ($(stat -c %s "$final") bytes)"
done

# old dumps go only after every database was dumped: a failing job never eats the history
for db in $DATABASES; do
  find "$BACKUP_DIR" -maxdepth 1 -type f -name "$db-*Z.dump" -mtime "+$KEEP_DAYS" -print -delete
done

# --- the off-VM copy (after the local dumps, so a failure here never costs those) -------------
offsite() { python3 "$(dirname "$0")/offsite.py" "$@"; }

if [ "${BACKUP_OFFSITE:-}" != required ] &&
  [ -z "${BACKUP_S3_ENDPOINT:-}${BACKUP_S3_BUCKET:-}${BACKUP_S3_ACCESS_KEY_ID:-}${BACKUP_S3_SECRET_ACCESS_KEY:-}${BACKUP_ENCRYPTION_KEY:-}" ]; then
  echo "backup: NO OFF-VM COPY: the BACKUP_* settings are not set; uploaded files were not backed up"
  exit 0
fi
offsite check  # names whatever is missing
case " $DATABASES " in *" coedit "*) ;; *) echo "backup: the off-VM copy needs the coedit database" >&2; exit 1 ;; esac

# What the database says must be on disk, read after its dump and before the files: an upload is
# written before its row is committed, so every key listed here has to be in the archive.
keys="$BACKUP_DIR/.upload-keys-$stamp"
pg psql -X -v ON_ERROR_STOP=1 -U "$PGSUPER" -d coedit -Atc \
  "select distinct storage_key from file_versions where storage_backend = 'local'" </dev/null >"$keys"

archive="$BACKUP_DIR/offsite-$stamp.tar.gpg"
uploads_read | offsite pack --out "$archive" --stamp "$stamp" --require "$keys" "${dumps[@]}"
offsite ship "$archive" --stamp "$stamp"

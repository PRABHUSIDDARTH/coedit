#!/usr/bin/env bash
# Restore one dump into a NEW database; optionally put it in the place of a live one. Also gets
# an off-VM backup back, and puts uploaded files back.
#
#   restore.sh --list-offsite                   # the backups in the bucket
#   restore.sh --fetch NAME|latest NEW_DIR      # download, decrypt: NEW_DIR/db and /uploads
#   restore.sh --uploads NEW_DIR/uploads        # add those files; existing ones are kept
#   restore.sh DUMP NEW_DB                      # restore beside the live data (a rehearsal)
#   restore.sh DUMP NEW_DB --swap-into LIVE_DB  # then rename LIVE_DB aside and NEW_DB to LIVE_DB
#
# Nothing is ever dropped or overwritten: NEW_DB must not exist, and a swapped-out database is
# kept as LIVE_DB_before_<time>. Stop the services that use LIVE_DB before a swap.
set -euo pipefail
. "$(dirname "$0")/pg.sh"

die() { echo "restore: $*" >&2; exit 1; }
offsite() { python3 "$(dirname "$0")/offsite.py" "$@"; }

case ${1:-} in
  --list-offsite)
    [ $# -eq 1 ] || die "usage: restore.sh --list-offsite"
    offsite list
    exit 0
    ;;
  --fetch)
    [ $# -eq 3 ] || die "usage: restore.sh --fetch NAME|latest NEW_DIR"
    umask 077  # the unpacked dumps hold password hashes and encrypted keys
    holding=$(mktemp -d "$(dirname "$3")/.fetch.XXXXXX")
    trap 'rm -rf "$holding"' EXIT
    offsite fetch "$2" "$holding/archive.tar.gpg"
    offsite open "$holding/archive.tar.gpg" "$3"
    echo "restore: the dumps are in $3/db and the uploaded files in $3/uploads."
    echo "restore: they are NOT encrypted there: delete $3 when you are done."
    exit 0
    ;;
  --uploads)
    [ $# -eq 2 ] || die "usage: restore.sh --uploads RESTORED_DIR/uploads"
    [ -d "$2" ] || die "no such directory: $2"
    # only two-character folders of content-named files, as --fetch writes them
    odd=$(cd "$2" && find . -mindepth 1 ! -regex '\./[0-9a-f][0-9a-f]' \
      ! -regex '\./[0-9a-f][0-9a-f]/[0-9a-f]+' -print -quit)
    [ -z "$odd" ] || die "$2 is not a restored uploads directory"
    # files only: no directory entry that could change the permissions of an existing directory
  (cd "$2" && find . -type f -print0 | tar --null --no-recursion -T - -cf -) | uploads_write
    echo "restore: uploaded files added from $2"
    exit 0
    ;;
esac
usage="usage: restore.sh DUMP NEW_DB [--swap-into LIVE_DB]"
[ $# -eq 2 ] || { [ $# -eq 4 ] && [ "$3" = --swap-into ]; } || die "$usage"
dump=$1 target=$2 live=${4:-}

[ -s "$dump" ] || die "no such dump, or it is empty: $dump"
name_ok() { [[ $1 =~ ^[a-z_][a-z0-9_]{0,40}$ ]]; }
name_ok "$target" || die "NEW_DB must be a plain lower-case name"
[ -z "$live" ] || name_ok "$live" || die "LIVE_DB must be a plain lower-case name"
[ "$target" != "$live" ] || die "NEW_DB and LIVE_DB must differ"

# the role that owns the restored tables: backup.sh names a dump after its database and role
case $(basename "$dump") in
  nexuscloud-*) owner=nexuscloud ;;
  coedit-*) owner=coedit ;;
  *) owner=${DB_OWNER:?the dump is not named coedit-* or nexuscloud-*; set DB_OWNER} ;;
esac
[ -z "$live" ] || [ -n "${DB_OWNER:-}" ] || [ "$live" = "$owner" ] ||
  die "a $owner dump cannot be swapped into $live"

exists() { [ -n "$(pg_admin -Atc "select 1 from pg_database where datname = '$1'" </dev/null)" ]; }
! exists "$target" || die "database $target already exists; choose a new name"
pg pg_restore --list <"$dump" >/dev/null || die "not a readable dump: $dump"

pg_admin -qc "create database $target owner $owner" </dev/null
# only the owner (and the superuser) may connect
pg_admin -qc "revoke connect, temporary on database $target from public" </dev/null
if ! pg pg_restore -U "$PGSUPER" -d "$target" --no-owner --role="$owner" \
  --exit-on-error --single-transaction <"$dump"; then
  pg_admin -qc "drop database $target" </dev/null  # made by this run, so safe to remove
  die "restore failed; $target removed, nothing else changed"
fi
echo "restore: $dump restored into database $target"

[ -n "$live" ] || exit 0
exists "$live" || die "no database $live to swap into; $target is kept"
users=$(pg_admin -Atc "select count(*) from pg_stat_activity where datname in ('$live', '$target')" </dev/null)
[ "$users" = 0 ] || die "$users connection(s) still open to $live or $target: stop the services first; $target is kept"
aside="${live}_before_$(date -u +%Y%m%d%H%M%S)"
# one transaction: either both renames happen or neither
pg_admin -q --single-transaction -c "alter database $live rename to $aside" \
  -c "alter database $target rename to $live" </dev/null
echo "restore: $live now holds the dump; the previous data is kept as $aside"

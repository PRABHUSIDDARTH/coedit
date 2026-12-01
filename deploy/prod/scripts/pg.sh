# Sourced by backup.sh and restore.sh. `pg CMD ARGS...` runs a Postgres client tool inside the
# running "db" container (local socket there, so no password is passed around). With PG_LOCAL=1 it
# runs the tool on this machine instead, against PGHOST/PGPORT: the test uses that.
PROD_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
COMPOSE_FILE_PROD="$PROD_DIR/docker-compose.prod.yml"
ENV_FILE=${ENV_FILE:-$PROD_DIR/.env}
PGSUPER=${PGSUPER:-coedit}

compose() {
  docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE_PROD" "$@"
}

pg() {
  if [ "${PG_LOCAL:-0}" = 1 ]; then
    "$@"
  else
    compose exec -T db "$@"
  fi
}

# The uploaded files: the "blobs" volume, reached through the running "api" container. With
# UPLOADS_DIR set it is a directory on this machine instead (the test uses that).
uploads_read() {  # a tar stream of them on stdout, without the uploads still in progress
  local status=0
  if [ -n "${UPLOADS_DIR:-}" ]; then
    tar -C "$UPLOADS_DIR" --exclude=./tmp -cf - . || status=$?
  else
    compose exec -T api tar -C /data/blobs --exclude=./tmp -cf - . </dev/null || status=$?
  fi
  # 1 = "a file changed as we read it": expected while the app runs. The archive is still
  # checked against the database's list of uploads.
  [ "$status" -le 1 ]
}

uploads_write() {  # unpack a tar stream into them: a file that is already there is kept
  if [ -n "${UPLOADS_DIR:-}" ]; then
    tar -C "$UPLOADS_DIR" --skip-old-files -xf -
  else
    compose exec -T api tar -C /data/blobs --skip-old-files -xf -
  fi
}

# psql as the superuser, on the maintenance database, stopping at the first error
pg_admin() {
  pg psql -X -v ON_ERROR_STOP=1 -U "$PGSUPER" -d postgres "$@"
}

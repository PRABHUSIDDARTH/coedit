# Sourced by backup.sh and restore.sh. `pg CMD ARGS...` runs a Postgres client tool inside the
# running "db" container (local socket there, so no password is passed around). With PG_LOCAL=1 it
# runs the tool on this machine instead, against PGHOST/PGPORT: the test uses that.
PROD_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
COMPOSE_FILE_PROD="$PROD_DIR/docker-compose.prod.yml"
ENV_FILE=${ENV_FILE:-$PROD_DIR/.env}
PGSUPER=${PGSUPER:-coedit}

pg() {
  if [ "${PG_LOCAL:-0}" = 1 ]; then
    "$@"
  else
    docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE_PROD" exec -T db "$@"
  fi
}

# psql as the superuser, on the maintenance database, stopping at the first error
pg_admin() {
  pg psql -X -v ON_ERROR_STOP=1 -U "$PGSUPER" -d postgres "$@"
}

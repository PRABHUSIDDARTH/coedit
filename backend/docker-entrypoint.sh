#!/bin/sh
# Migrations run here unless RUN_MIGRATIONS=0. With more than one API replica, run them once as a
# separate job (`docker compose run --rm -e RUN_MIGRATIONS=1 api alembic upgrade head`) and start
# the replicas with RUN_MIGRATIONS=0, so replicas do not race on the schema.
set -e
if [ "${RUN_MIGRATIONS:-1}" != "0" ]; then
  alembic upgrade head
fi
exec uvicorn app.main:app --host 0.0.0.0 --port 8000

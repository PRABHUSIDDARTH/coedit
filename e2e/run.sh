#!/usr/bin/env bash
# Browser end-to-end run against a freshly built stack. Needs docker, node 22 and a Chromium.
#   e2e/run.sh            build, start, test, remove
#   E2E_KEEP=1 e2e/run.sh leave the stack up afterwards (remove: docker compose -p coedit_e2e down -v)
# The stack is the separate compose project `coedit_e2e`; `down -v` below names that project only.
set -euo pipefail
cd "$(dirname "$0")/.."
PROJECT=coedit_e2e
dc() { docker compose -p "$PROJECT" --env-file e2e/.env.e2e -f docker-compose.yml -f e2e/docker-compose.e2e.yml "$@"; }

for p in 55433 18000 11234 15173 12526; do
  if ss -ltn "sport = :$p" | grep -q LISTEN; then echo "port $p is in use; stop what uses it first" >&2; exit 2; fi
done
python3 e2e/make_env.py
cleanup() { if [ -z "${E2E_KEEP:-}" ]; then dc down -v --remove-orphans >/dev/null 2>&1 || true; fi; }
trap cleanup EXIT
dc up -d --build --wait --wait-timeout 300
(cd e2e && { [ -d node_modules ] || npm ci --no-audit --no-fund; } && npx playwright test "$@")

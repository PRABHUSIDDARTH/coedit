.PHONY: env up down dev db migrate rag-model test test-backend test-sync test-frontend lint licences audit e2e secrets-check seed

# Creates .env with random secrets (refuses if .env exists; prints no secret).
env:
	python3 scripts/make_env.py

up:
	docker compose up --build

down:
	docker compose down

db:
	docker compose up -d db

# Ask workspace: download the embedding model once (hash-checked, ~133 MB) into ./rag-model, which
# docker-compose.yml mounts into the API. Then set RAG_EMBED_DIR=/models/rag in .env (docs/RAG.md).
rag-model:
	python3 scripts/rag/fetch_embedding_model.py rag-model

migrate: db
	cd backend && uv run alembic upgrade head

# Local dev with reload: db in docker, the rest on the host (run each in its own terminal, or use `make -j3 dev`)
dev: db dev-api dev-sync dev-web
dev-api:
	cd backend && uv run alembic upgrade head && uv run uvicorn app.main:app --reload --port 8000
dev-sync:
	cd sync && npm run dev
dev-web:
	cd frontend && pnpm dev

test: test-backend test-sync test-frontend
test-backend: db
	cd backend && uv run pytest -q
test-sync:
	cd sync && npm test
test-frontend:
	cd frontend && pnpm test

lint:
	cd backend && uv run ruff check . && uv run ruff format --check .
	cd sync && npx tsc --noEmit
	cd frontend && pnpm lint && pnpm exec tsc --noEmit
	$(MAKE) --no-print-directory secrets-check

# Fails on key-shaped strings or private key headers in tracked files / git history, and on
# tracked .env or key files. Fake fixtures: `# fake-secret-ok` on the line or .secrets-allowlist.
secrets-check:
	python3 scripts/secrets_check.py

licences:
	cd frontend && node scripts/check-licences.mjs
	cd sync && node ../frontend/scripts/check-licences.mjs

# Known-vulnerability scan of production dependencies (needs network). Fails on high or critical
# in the JS trees and on any advisory in the Python tree. New advisories appear without a commit,
# so run it regularly; there is no scheduled CI job for it yet. pip-audit runs through `uv run --with`
# and is not a project dependency. Advisory fixes that need a transitive bump go in
# frontend/pnpm-workspace.yaml `overrides`.
audit:
	cd frontend && pnpm audit --prod --audit-level high
	cd sync && npm audit --omit=dev --audit-level=high
	cd backend && uv export --locked --no-dev --no-hashes --no-emit-project -o /dev/stdout 2>/dev/null | uvx pip-audit --disable-pip --no-deps -r /dev/stdin

# Browser end-to-end run (Playwright + Chromium) against a freshly built, throwaway `coedit_e2e`
# stack on ports 15173/18000/11234/55433; see e2e/run.sh. Removes its own stack afterwards.
e2e:
	e2e/run.sh

# Demo users, workspace, sample doc and sheet, on the running compose stack:  make seed SEED_PASSWORD=...
seed:
	docker compose exec -e SEED_PASSWORD -e API_ORIGIN=http://api:8000 -e SYNC_URL=ws://localhost:1234 sync node --import tsx scripts/seed.ts

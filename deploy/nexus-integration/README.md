# NexusCloud integration stack (scratch, local only)

Runs NexusCloud with MinIO as its only storage provider, to check Coedit's storage contract
against the real service. **No cloud account, cloud credential or cloud resource is involved.**

| Service | Address (loopback only) |
|---|---|
| NexusCloud API (host network) | `127.0.0.1:18575` |
| MinIO | `127.0.0.1:18900` |
| NexusCloud Postgres / Redis | `127.0.0.1:18432` / `127.0.0.1:18379` |
| Scratch Postgres for Coedit's tests | `127.0.0.1:18433` |

Needs Linux (the API uses host networking) and a NexusCloud checkout. The Compose project is
`nexusit`, separate from `coedit` and from NexusCloud's own Compose project.

```bash
python3 deploy/nexus-integration/make_env.py ~/.local/state/nexus-integration   # once
export NEXUSCLOUD_SRC=/path/to/NexusCloud
export STORAGE_CONTRACT_STACK=~/.local/state/nexus-integration/stack.env
STACK="docker compose -f deploy/nexus-integration/docker-compose.yml --env-file $STORAGE_CONTRACT_STACK"

$STACK up -d --build --wait
(cd backend && uv run pytest tests/storage_contract -rA -s)   # 21 cases on two drivers, plus 4 key checks
$STACK down -v                      # removes containers and data
rm -r ~/.local/state/nexus-integration
```

Every value the Compose file needs comes from `stack.env`, including NexusCloud's database URL
(`NC_DATABASE_URL`). A `stack.env` written before that variable existed no longer works: remove
the stack with its volumes (`$STACK down -v` needs the file to be complete, so run
`docker compose -p nexusit down -v`), delete the old directory and run `make_env.py` again.

The backend tests still need a database. To use the scratch one, set `DATABASE_URL` to port 18433
with the password from `stack.env`, and run `make -o db test`. Without `STORAGE_CONTRACT_STACK`
the NexusCloud cases are skipped.

Things the harness does that a real client would not:

- Makes an API key for each test user, with the user's own login token, and uses the key for
  storage. NexusCloud needs API keys for this: its `nexus-hardening` branch or later.
- Gives each test user its own made-up `X-Forwarded-For` address. NexusCloud limits sign-ups to
  10 a minute and, by default, trusts that header from `127.0.0.1`.
- Points NexusCloud's unchanged `aws` provider at MinIO with `AWS_ENDPOINT_URL_S3`, which boto3
  reads itself. NexusCloud still refuses a custom endpoint on a connection.
- Runs no Celery worker, so NexusCloud's background cleanup does not run during the tests.
- Injects failures by stopping the MinIO container, or by deleting one connection's bucket.

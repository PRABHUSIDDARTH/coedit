# Running the founder survey on your own app

> **Simulated respondents - hypotheses to test, not market evidence.**

**Back up the database before starting the API from this code: migrations `0010` and `0011` are one-way.**

Run every command from the repository root, on an up-to-date `main`. A local `main` from before the merge stops at migration `0009` and must be updated first:

```bash
git fetch origin && git switch main && git merge --ff-only origin/main
```

Follow the order: **the database backup comes before anything that starts the API.**

## 0. Why the order matters

The `api` container runs `alembic upgrade head` **every time it starts**. The code on `main` includes migrations `0010`, `0011` and `0012`. The first two add values to PostgreSQL enum types, and **PostgreSQL cannot remove enum values**, so they cannot be fully undone: the only way back is to restore a backup. (`0012` only adds three columns and can be downgraded on its own; that does not undo the other two.)

Until step 2 is finished, do **not** run `docker compose up`, `docker compose up -d api`, `make up`, `make dev`, `make migrate` or `make seed`. (`make db` is safe: it starts only the database. `make test` is safe too: it uses its own test databases.)

If you open a new terminal part way through, set `BACKUP` again (step 2).

## 1. Start only the database

```bash
docker compose stop api sync web      # no error if they are already stopped
make db
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select version_num from alembic_version"'
```

It should print `0009`. If it prints `0010` or later, the migrations have already been applied and a backup made now cannot take you back to `0009`.

If it is not ready yet, wait a few seconds and try again (`docker compose ps` should show `db` as healthy).

## 2. Back up, then prove the backup restores

The dump holds your accounts, password hashes and encrypted provider keys. Keep it outside the repository and private.

```bash
mkdir -p ~/coedit-backups && chmod 700 ~/coedit-backups
BACKUP=~/coedit-backups/coedit-before-0010-$(date +%Y%m%d-%H%M%S).dump
( umask 077; docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$BACKUP" )
ls -l "$BACKUP"                       # not empty, mode -rw-------
```

Restore it into a throwaway database and compare. Your app database is not touched:

```bash
docker compose exec -T db sh -c 'createdb -U "$POSTGRES_USER" coedit_restore_check'
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d coedit_restore_check --exit-on-error' < "$BACKUP"
for DB in coedit_restore_check coedit; do
  echo "== $DB"
  docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d '"$DB"' -tAc "select version_num from alembic_version" -c "select count(*) from users" -c "select count(*) from files"'
done
docker compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" coedit_restore_check'
```

Both blocks must show the same three lines. (`coedit` is the default database name; use your `POSTGRES_DB` if you changed it.) If anything differs or fails, stop here.

Also copy two things the dump does not contain:

```bash
cp .env ~/coedit-backups/env.backup && chmod 600 ~/coedit-backups/env.backup   # KEY_ENCRYPTION_KEY: without it, stored provider keys cannot be read
docker compose cp api:/data/blobs ~/coedit-backups/blobs                        # uploaded and generated files; works while api is stopped
```

The second command needs the `api` container to exist. If you removed it, back up the `coedit_blobs` volume another way before going on.

## 3. Restoring from the backup (only if you need to go back)

Read this now. Keep a copy of this page: the older code does not contain it.

1. Stop everything that holds a database connection, **and switch to code from before migration `0010`** before the API can start again. Otherwise it migrates the restored database straight back.

   ```bash
   docker compose stop api sync web
   git switch --detach f666afb          # newest commit that stops at 0009
   make db
   ```

2. Recreate the database empty, then restore. (`pg_restore --clean` is not enough: the new survey tables, which are not in the dump, depend on tables that are.)

   ```bash
   docker compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" --force "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
   docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --exit-on-error' < "$BACKUP"
   docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select version_num from alembic_version"'   # 0009
   ```

   This deletes everything written since the backup.

3. Rebuild the old code: `docker compose up --build -d`. Return to `main` only when you want to migrate again. A local `main` from before the merge stops at migration `0009` and must be updated first:

   ```bash
   git fetch origin && git switch main && git merge --ff-only origin/main
   ```

Never run `docker compose down -v` on this project: it deletes the volumes with your data.

## 4. Rebuild (applies 0010, 0011 and 0012)

```bash
docker compose up --build -d
docker compose ps                      # all four services healthy
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select version_num from alembic_version"'   # 0012
```

If `api` is not healthy: `docker compose logs api`.

## 5. Start the model server

A container cannot reach `127.0.0.1` on your machine. The server must also listen on the Docker bridge gateway, which is what `host.docker.internal` means inside the `api` container, and be told which network may connect.

```bash
docker network inspect coedit_default -f '{{(index .IPAM.Config 0).Subnet}}'   # was 172.19.0.0/16
docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}'          # was 172.17.0.1
```

Check both each time: Docker can give the project network **another subnet** after `docker compose down`. Use what the commands print. In its own terminal:

```bash
~/doclm-env/bin/python scripts/doclm/serve_doclm.py \
    --model-path ~/doclm-models/Phi-4-mini-instruct \
    --adapter ~/doclm-runs/v2-lora/adapter \
    --host 127.0.0.1 --host 172.17.0.1 --allow-client 172.19.0.0/16
```

It prints the two addresses and the allowed networks. It needs about 8 GB of GPU memory. Check it from your machine with `curl http://127.0.0.1:8009/health`.

**The server has no authentication.** `0.0.0.0` is refused. The allow-list is checked by the server, not by a firewall: other containers, and possibly other machines that route to the bridge network through your computer, can still open the port and get a 403. Stop the server when you are done, or add firewall rules (needs `sudo`).

## 6. Point the app at the server

Edit `.env`:

```
DOCLM_URL=http://host.docker.internal:8009
COUNCIL_ALLOW_LOCAL_PROVIDERS=1
COUNCIL_FAKE=0
```

`COUNCIL_ALLOW_LOCAL_PROVIDERS=1` is needed for council seats on your own machine. It **switches off the server-side request guard (SSRF) for every seat**, so keep it off on any shared or hosted install.

**While it is on, publish the web app on this PC only.** Create `docker-compose.override.yml` in the repository root. It is gitignored, so a fresh clone or another worktree does not have it, and Compose applies it by itself to plain commands, including `make up`. Without it the API logs a warning at startup (it cannot see Docker's ports, so it trusts `WEB_LOOPBACK_ONLY`: set that only in this file, never in `.env`). Contents:

```yaml
services:
  web:
    ports: !override ["127.0.0.1:5173:3000"]
  api:
    environment:
      WEB_LOOPBACK_ONLY: "1"
```

Check what will be published with `docker compose config` (every `host_ip` should be `127.0.0.1`).

**Compose skips this file when a command names files with `-f`**, even `-f docker-compose.yml` alone. With the project's usual files that publishes the web app on all interfaces again. So do not add `-f` to commands for this app, unless you mean to:

- `-f docker-compose.yml -f docker-compose.lan.yml` (two-device demo) publishes the web app **and** the sync server to your network. The warning then appears if local providers are on. Turn them off first. A plain `docker compose up -d` goes back to loopback.
- Every directory with this `docker-compose.yml` drives the same Compose project, `coedit`. Running `docker compose up` or `make up` in a clone or worktree **without** the override re-publishes your real app on all interfaces.

```bash
docker compose up -d --force-recreate api
docker compose exec -T api python -c "import urllib.request as u; print(u.urlopen('http://host.docker.internal:8009/health', timeout=10).read().decode())"
```

(The `api` image has no `curl`.) You should see `"status": "ok"`. A 403 means the allow-list does not match the project network; a timeout or refusal means the server is not listening on the gateway address.

## 7. Start a survey run

Open <http://localhost:5173>, sign in, and open **AI Council**. Only a workspace owner can start a run.

1. **Brief:** write the plan as **full sentences ending in `.`, `!` or `?`**, one per line. Plan changes work on whole sentences, so a heading or a bullet without a full stop can never be changed.
2. Tick **Founder survey** and choose N. (If the step is missing, `DOCLM_URL` did not reach the API: repeat step 6.)
3. **Add two seats** under "OpenAI-compatible seats". For each: Provider **Other (base URL)…**, Base URL `http://host.docker.internal:8009/v1`, model `phi4-mini-base`, no key, price in `0`, price out `0`, seat token cap `100000`.
   **Call timeout** may stay empty: a seat on your own machine gets **300 s** per attempt, any other seat **110 s** (10 to 900 can be typed; built-in providers are always 110 s).
4. **Writes the final:** one of those seats. Token cap: `100000`. Spend cap: `1.00`.
5. **Run the Council.**

With custom seats added and `COUNCIL_FAKE=0`, a built-in provider joins only if you saved a key for it. **Without** custom seats, one saved key makes the other built-in providers join as **demo seats that return canned text**.

### Using a paid seat for the survey stages

Add it as another seat with its key and its **real prices** (for a host that is not a preset, `COUNCIL_ALLOW_LOCAL_PROVIDERS=1` allows it). Then choose it under **Founder survey: separate seat**.

- It does **revision, contracts and architecture only**: no drafts, critiques, final files or respondents. You still need two other seats.
- The whole run is then capped at **$1.00**, and stays capped at $1.00 for any later resume or re-run. The spend bar and each step show the cost.
- The cap is counted **with the prices you type**. A price of 0 on a paid model means no real cap: set a limit with the provider as well.
- The key is used for that run only and never stored. Type it again to resume or re-run; a page reload clears it.
- Choosing a seat under "Writes the final" instead is not the same: that seat also drafts, critiques and writes the final files, under the spend cap you set.
- Respondents are always answered by your local server. There is no fallback to any other provider.

This path has been tested with stand-in seats only, never with a real paid provider.

## 8. What each stage should show

Times are from runs with local seats on the machine this was built on, when nothing goes wrong. A reply that loops adds up to 2 minutes. The app **gives up on a call 10 s after the seat's timeout** (310 s for a local seat), which can fail the stage. The client library also retries a failed request once inside that time. The run view shows each call's time limit and counts timeouts and repeated calls.

| Status shown | What happens | Rough time |
|---|---|---|
| Starting | the run is created | seconds |
| Asking the simulated respondents | progress bar counts answers; **Cancel run** is available | about 1.1 s per respondent (N=200: about 4 minutes) |
| Revising the plan from the findings | one seat proposes patches; code applies or rejects them | 3 to 15 s |
| Writing the contracts | the seat replies with JSON; code writes openapi.yaml and the schema files and checks them | about 20 s |
| Council drafts of the revised plan | each council seat drafts | about 15 s |
| Council critiques | each seat critiques the others | a few seconds |
| Writing the architecture and other files | AGENTS.md and PRD.md, then ARCHITECTURE.md from the contract | about 15 s |
| Finished | all tabs filled | |

In the results:

- **Survey results:** answer quality, score distributions, segments, the budget and pain tables (they differ because the personas were *given* different budgets and pain levels), concerns, must-haves and dealbreakers.
- **Plan changes:** your plan beside the revised one, the applied patches with the findings they cite, and how many were rejected and why. **"The survey did not change the plan"** is a normal result: the plan is then exactly yours.
- **Contracts** and **Architecture:** the files, or why a file was not saved.

If something goes wrong:

- **Partial: failed at …** means the plan was revised but something after it is missing (contracts, drafts, critiques, synthesis or architecture). Everything made so far is kept. The button under the survey then reads **Resume from …** and runs only what is missing; stored drafts and critiques are used again if their seats are still in the form. On any other finished run the same button reads **Re-run the stages after the survey** and repeats everything after the survey. Neither asks a respondent again. A partial run offers no full re-run.
- **Resume run** (failed or cancelled) is different: it keeps stored answers, asks only the missing respondents and then repeats every later stage.
- A run **stopped at the cap** keeps its caps, so resuming it will usually stop at the same place.
- A file that a resume or re-run did not replace is **kept and marked "from an earlier plan"**, in the results and in the workspace folder. Do not use it together with the new files.
- "The local model server (DOCLM_URL) is not available": start the server (step 5) and resume.

## 9. When you are done

Stop the model server with Ctrl-C. In `.env`, remove `DOCLM_URL` and set `COUNCIL_ALLOW_LOCAL_PROVIDERS=0`, then:

```bash
docker compose up -d --force-recreate api
```

## Known limits

**What the survey can tell you**

- The respondents are one small local model playing made-up people. Nothing here is evidence about real users.
- **Every persona attribute is assigned by the sampler** (role, experience, pain, budget, tech comfort, team size, current tool). Segment findings are therefore **not citable** by plan changes. The overall price and severity findings can still be cited, although they largely repeat the mix of budgets and pain levels that was assigned.
- Answers lean on the wording of your brief: a fee in the brief tends to produce price concerns.
- Concern, must-have and dealbreaker groups come from simple keyword matching.

**Seen in an earlier test run (local seats, one model, before seat timeouts, JSON contracts and the repeat checks)**

- **The synthesis call timed out**, so that run ended **Failed** with no AGENTS.md, PRD.md or ARCHITECTURE.md. The limit then was about 120 s for every seat, and why the model took that long is not known (its reply never arrived).
- The contracts stage looped once (about 2 minutes), and openapi.yaml was then **not saved** because it declared `/rent_list` twice.
- One applied patch **repeated a sentence of the plan** with a few words added, leaving two near-identical sentences. Another only added a comma while citing ease-of-use and privacy findings. Read the revised plan before using it.

**What the checks do not check**

- A plan patch is refused if it only changes case, spacing or punctuation, or if a new sentence is 0.8 or more alike another sentence (difflib ratio over words). A repeat with a longer addition, or reworded, **scores lower and gets through**; two short sentences that differ in one word out of five or more are refused although they may mean different things.
- Otherwise a plan patch is checked for form only: whole sentences, no obvious broken text, citable findings. Nothing checks that the finding supports it, that the new text makes sense, or that it does not contradict another sentence.
- The sentence splitter is simple: "Dr. Smith" is treated as two sentences, and abbreviations other than e.g., i.e., etc., vs. and cf. can be too.
- **Contracts often lack `required` fields**, and may miss operations the plan needs. The check is structural only.
- **The schemas may conflict with the architecture's choices**, for example a password field in a schema while the architecture assumes OAuth.
- In ARCHITECTURE.md only endpoints written as `METHOD /path` are checked against the contract. The "Assumption" label on technology your plan does not name is requested, not checked.
- AGENTS.md, PRD.md, ARCHITECTURE.md and the contracts are written from the same revised plan, but **nothing makes them agree with each other**: the stage that writes AGENTS.md and PRD.md does not see the contracts. Read them against each other.

- The contract is **saved whole or not at all**: more than `SURVEY_CONTRACT_MAX_COMPONENTS` schemas (default 30), any failed check or any `$ref` that leads nowhere refuses every contract file, and the run is partial at contracts. A schema that refers to a **part** of another one (`#/components/schemas/Name/properties/x`) is valid OpenAPI but cannot be written as a separate file, so it also refuses the whole contract. The model is still asked for at most five schemas.
- Repeated endpoints or schema names in the contract reply are **merged by keeping the first**; the later ones are dropped even if they differ, and the run report lists them. A request body given for GET or DELETE is left out. Two paths that differ only in a parameter's name are not recognised as the same.

**Operation**

- The local server answers **one request at a time**, so a seat's clock includes waiting for the others. A request the app gave up on keeps running on the server, and the library's own retry waits behind it.
- Retries made by the client library are counted for your own OpenAI-compatible seats only, not for built-in providers.

- Seats on the local server are all one model. The run says so: it is not a multi-model debate, and a seat's critique scores often cannot be read.
- A resume or re-run adds **new copies** of AGENTS.md, PRD.md and ARCHITECTURE.md to the folder; the older ones stay. The newest copy is the current one.
- If the API restarts in the middle of a re-run, files in the results are marked but the older copies in the folder are not.
- A resume or re-run counts against the same run's token and spend caps.

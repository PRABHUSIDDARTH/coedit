# Deploying to one VM

Coedit (web, API, sync), Postgres and NexusCloud on **one VM with 2 vCPU and 12 GB of RAM**:
Oracle Cloud's Always Free Ampere A1 (arm64), or a paid x86 VM as the fallback. Everything is in
[`deploy/prod/`](../deploy/prod).

> **Status: this has never been deployed.** No image was built and no container started while it
> was written. Read [What has not been verified](#what-has-not-been-verified) first.

## Before anyone else uses it

| Needed | Why |
|---|---|
| **A consent screen for Fix mistakes (not built)** | Production defaults to a provider. Today there is a visible notice and nothing else: no opt-in, no record, no way for a workspace owner to turn it off for their documents. The `noticed_provider` field only proves which notice a page was built to show; it is **not consent**. The screen needs: an explicit choice before the first send, stored per user and per provider, withdrawable, asked again when the provider changes, and checked by the API. The [planned policy](SECURITY_GOVERNANCE.md) for hosted answers in search is stricter than today's Fix default (a workspace owner's switch, off by default): decide whether Fix should follow it. |
| **A decision on registration** | **Anyone who can reach the site can create an account.** There is no invite list, e-mail check or off switch. Accounts can upload files (50 MB each, no total quota) and fill the disk. |
| A privacy notice | Documents are stored on this VM. With a provider, Fix mistakes sends text to it, and the AI Council sends briefs to the providers a user chooses. |
| An off-VM copy of backups | See [Backups](#backups). |

## What runs, and the memory budget

| Service | Memory limit | Networks | Published |
|---|---|---|---|
| `caddy` | 256 MB | edge, front | **80, 443** |
| `web` | 768 MB | front | none |
| `api` | 1024 MB | front, data, egress | none |
| `sync` | 768 MB | front, data | none |
| `db` (Postgres 16) | 1536 MB | data | none |
| `redis` | 256 MB | nexus | none |
| `nexus-api` | 768 MB | data, nexus, egress | none |
| `nexus-worker` | 1024 MB | data, nexus, egress | none |
| `nexus-beat` | 256 MB | nexus | none |
| `nexus-migrate` (runs once) | 512 MB | data | none |

The long-running limits add up to **6656 MB**, leaving about 5 GB for the operating system, Docker,
the file cache, backups and image builds. The limits are ceilings chosen for this budget, **not
measurements**: watch `docker stats` in the first days. A service that reaches its limit is killed
and restarted. Containers get no extra swap.

`front`, `data` and `nexus` are `internal` networks (no route out). `edge` is Caddy's alone.
`egress` lets `api`, `nexus-api` and `nexus-worker` call outside services and publishes nothing.

## What is exposed, and what is not

**Reachable from the internet:** TCP 80 (certificate checks and a redirect to HTTPS) and TCP 443.
Behind 443: the web app, `/api/*` (through the web app to the API) and `/sync` (the collaboration
WebSocket, which needs a 60-second ticket from the API and re-checks membership in the database).
Pages under `/admin` ask for **no sign-in**: anyone can open them. They are a preview on sample
data, with no backend.
TCP 22 answers only to the address in your firewall rule.

**Not reachable from outside:** Postgres (5432), Redis (6379), NexusCloud's API (7575), worker and
scheduler, the Coedit API (8000), sync's own port (1234), Next.js (3000), Caddy's admin API (2019)
and the FastAPI `/docs` pages. Two layers do this: only Caddy publishes ports, and the cloud
firewall allows only 22, 80 and 443. **A host firewall is not one of the layers:** ports published
by Docker bypass `ufw` and ordinary `INPUT` rules, so never add `ports:` to another service.

**Inside the VM:**

- The `coedit` database role is the Postgres **superuser**, as in development: whoever takes over
  the API or sync can read NexusCloud's database too. The `nexuscloud` role cannot connect to
  Coedit's database.
- `api`, `sync` and the NexusCloud services share the `data` network, and `api` also shares
  `egress` with NexusCloud. Network separation here protects against the internet, not against
  a compromised neighbour. Redis has no password; only NexusCloud's services can reach it.
- Containers with outbound access can reach the cloud's metadata address. Create the VM with
  **no instance principal or service account**, and on OCI require the v2 metadata endpoint.
- These are fixed in the compose file and must stay so on a public host:
  `COUNCIL_ALLOW_LOCAL_PROVIDERS=0`, `NEXUSCLOUD_ALLOW_PRIVATE=0`, `COUNCIL_FAKE=0`,
  `DOCLM_FALLBACK=none`.

## Staying inside the free tier

**Oracle's Always Free Ampere A1 allowance is 2 OCPUs and 12 GB of memory as of June 2026, and
exceeding it can get instances disabled and deleted.** Check the
[current page](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
before you create anything; the figures below were read from it on 2026-12-01. Community reports say
that over-limit instances were disabled or terminated when the lower limit was enforced in August
2026 ([one thread](https://community.oracle.com/customerconnect/discussion/975006/always-free-a1-flex-instance-disabled-after-august-2026-limit-enforcement-data-recovery));
[another](https://community.oracle.com/customerconnect/discussion/974476/always-free-a1-instance-disabled-despite-being-within-new-2-ocpu-12-gb-limit)
reports an instance disabled **although it was within the limit**. Those are users' accounts, not
Oracle's statement. Keep a copy of your data off the VM.

| Limit | What to do |
|---|---|
| A1: 2 OCPUs and 12 GB **in total** (1,500 OCPU-hours and 9,000 GB-hours a month) | One A1 VM of exactly 2/12, **or less**. No second A1 VM, not even briefly for a migration or a rebuild. Terminate the old one first. |
| Compute only in the **home region** | Choose the region carefully; it is the tenancy's. |
| 200 GB of block storage, boot volumes included | A 100 GB boot volume is a sensible choice. Count every volume, including ones left behind by deleted VMs. |
| 5 volume backups | Delete old ones before making new ones. |
| 10 TB of outbound data a month | Far above this app's needs; watch it if files are shared widely. |
| **Idle reclaim** | Oracle may reclaim an A1 VM when, over 7 days, 95th-percentile CPU **and** network **and** memory are all under 20%. A quiet deployment could qualify. Do not rely on the VM surviving; do not add busy-work to evade the rule. |

Create no other paid resource: no load balancer beyond the free shape, no reserved extras, no
database service. Set up the budget ([`deploy/prod/infra/`](../deploy/prod/infra/README.md)).
**A budget only sends alerts; it stops nothing.** Whether your account type offers budgets was not
checked.

### The x86 fallback is not free

The free x86 shapes have about **1 GB** of memory (Oracle `VM.Standard.E2.1.Micro`; Google
`e2-micro`), and this stack does not fit in them. A 2 vCPU / 12 GB x86 VM is **paid** on either
provider. Google's free tier covers one `e2-micro`, 30 GB of standard disk and 1 GB of outbound
data a month
([page](https://cloud.google.com/free/docs/free-cloud-features), read 2026-12-01). On Google Cloud
use a custom or standard type of that size, check its price (VM, disk, external IPv4 address and
outbound data) before creating it, and set `budget_units` to what you accept.

## First deployment

Nothing here is run by CI or by the repository. Every cloud step is yours.

### 1. Network and budget

Read [`deploy/prod/infra/README.md`](../deploy/prod/infra/README.md), copy
`terraform.tfvars.example` to `terraform.tfvars`, set **your own address** in `ssh_source_cidr`
(the placeholder keeps SSH closed), then `terraform init`, `validate` and `plan`. Read the whole
plan. These files have never been validated.

### 2. The VM

- 2 OCPUs / 12 GB `VM.Standard.A1.Flex` (or your x86 type), current **Ubuntu LTS**, 100 GB boot
  volume, in the subnet the previous step made, **with a public IP**.
- SSH key login only. OCI: no network security group on the VM (its rules would add to the
  subnet's), no dynamic-group or instance-principal policy, metadata v2 only. Google Cloud:
  network tag `coedit-vm`, `--no-service-account --no-scopes`, and do not use the `default` network
  (delete it if nothing else needs it).
- Install Docker Engine with the Buildx plugin (`docker-buildx-plugin`; some distribution packages
  leave it out) and the Compose plugin (`config` was checked with **2.29.2**; use that or
  newer) and Git, from Docker's instructions for your architecture. Turn on automatic security
  updates.
- **OCI Ubuntu images ship their own iptables rules.** Docker's published ports normally bypass
  them. If 80 and 443 do not answer although the security list is right, look at
  `sudo iptables -L -n -v` on the VM before changing any cloud rule.

### 3. DNS

Point an A record for your subdomain (placeholder: `coedit.example.com`) at the VM's public IP.
Wait until it resolves: Caddy asks for a certificate at first start, and repeated failures hit the
certificate authority's rate limits. No AAAA record: IPv6 is not set up.

### 4. Code and settings

```bash
sudo mkdir -p /opt/coedit /opt/nexuscloud && sudo chown "$USER" /opt/coedit /opt/nexuscloud
git clone https://github.com/PRABHUSIDDARTH/coedit.git /opt/coedit
git clone --branch nexus-hardening https://github.com/NexusCloud-Orchestra/NexusCloud-Orchestra.git /opt/nexuscloud
git -C /opt/nexuscloud checkout 941e7c51fae294abc4270eb20bd4f4a350e5a6aa
cd /opt/coedit
git checkout <the commit you are deploying>   # these files are on branch deploy-vm until merged
cp deploy/prod/.env.example deploy/prod/.env && chmod 600 deploy/prod/.env
nano deploy/prod/.env
```

NexusCloud's `dev` branch has no API keys, so the pin is on `nexus-hardening`, which is not merged.
Fill in every required value with the command written above it, **generating fresh values**. Set
`NEXUSCLOUD_SRC=/opt/nexuscloud` and `COEDIT_TAG=$(git rev-parse --short HEAD)` (write the result,
not the command). Then **store a copy of `.env` somewhere off the VM**, such as a password manager.

For every command below:

```bash
cd /opt/coedit
dc() { docker compose --env-file deploy/prod/.env -f deploy/prod/docker-compose.prod.yml "$@"; }
dc config -q    # silent = valid; it names the first missing value
```

Do not paste the output of `dc config` (without `-q`) anywhere: it prints the secrets.

### 5. Build, one image at a time

Two cores and 12 GB are tight for parallel builds; the web build is the heaviest.

```bash
dc build api
dc build sync
dc build web
dc build nexus-migrate     # the one NexusCloud image, used by all four of its services
dc pull caddy db redis
```

`web` has the host name built in (`wss://<SITE_DOMAIN>/sync`, and the same origin in its
Content-Security-Policy). Changing `SITE_DOMAIN` means `dc build web` again.

### 6. Start

```bash
dc up -d --no-build --wait
dc ps          # every service healthy; nexus-migrate exited 0
dc logs --tail 50 caddy api sync nexus-api
```

The API applies Coedit's migrations on every start. The database init script (NexusCloud's role and
database) runs **only on an empty volume**. If the first start failed during it, and the volume
holds nothing you want, remove that volume and start again. **Never run `dc down -v` on a deployment
with data:** it deletes the database, the uploads and the certificates.

### 7. Smoke test, from another machine

```bash
python3 deploy/prod/smoke_test.py https://coedit.example.com
```

Running it from outside makes the closed-port check go through the cloud firewall. Also confirm
from a third network (a phone hotspot) that SSH does **not** connect. The script does not sign in,
so then check by hand: register, create a document, edit it in two browsers, upload and download a
file, save a provider key in Settings, and use Fix mistakes (the notice must name the provider
**before** you press the button).

### 8. Nightly backups

```bash
sudo mkdir -p /var/backups/coedit && sudo chmod 700 /var/backups/coedit
sudo /opt/coedit/deploy/prod/scripts/backup.sh          # run it once by hand
sudo install -m 644 -o root -g root deploy/prod/coedit-backup.cron /etc/cron.d/coedit-backup
```

Check the next morning with `journalctl -t coedit-backup`. Nothing alerts you when a backup fails.

## Backups

| Data | Covered by the nightly job? |
|---|---|
| Both databases (accounts, documents, sheets, canvases, encrypted keys, NexusCloud's records) | **Yes**, 14 days, in `/var/backups/coedit` |
| **Uploaded files** (the `blobs` volume) | **No** |
| `deploy/prod/.env` | **No**, keep your own copy off the VM |
| Certificates (`caddy_data`) | No; Caddy can get new ones, within rate limits |

The dumps **stay on the same VM**, so losing the VM loses them. Copy them, and the uploads, off the
VM on your own schedule. A dump holds password hashes and encrypted keys: protect the copies.

```bash
# uploads: run with the API up; take it right after a database dump
dc exec -T api tar -C /data/blobs -cf - . > "blobs-$(date -u +%Y%m%dT%H%M%SZ).tar"
# restoring them (files are named by content, so adding them back overwrites nothing different)
dc exec -T api tar -C /data/blobs -xf - < blobs-TIMESTAMP.tar
# from your own computer
rsync -a --rsync-path="sudo rsync" you@VM:/var/backups/coedit/ ./coedit-backups/
```

### Restoring

`restore.sh` only ever writes into a **new** database. With `--swap-into` it then renames the live
database to `<name>_before_<time>` and puts the restored one in its place. Rehearse without
swapping, for example monthly:

```bash
sudo deploy/prod/scripts/restore.sh /var/backups/coedit/coedit-TIMESTAMP.dump coedit_rehearsal
dc exec db psql -U coedit -d coedit_rehearsal -c "select count(*) from users"
dc exec db dropdb -U coedit coedit_rehearsal
```

For real, stop everything that uses that database first (the script refuses otherwise):

```bash
# Coedit
dc stop caddy web sync api
sudo deploy/prod/scripts/restore.sh /var/backups/coedit/coedit-TIMESTAMP.dump coedit_restore --swap-into coedit
dc up -d --no-build --wait

# NexusCloud
dc stop nexus-beat nexus-worker nexus-api
sudo deploy/prod/scripts/restore.sh /var/backups/coedit/nexuscloud-TIMESTAMP.dump nexus_restore --swap-into nexuscloud
dc up -d --no-build --wait
```

Starting the API migrates a restored Coedit database to the running code's schema. Keep
`ORPHAN_SWEEP_DELETE` false (the compose file fixes it): after a restore, NexusCloud's records are
older than its stored objects, and a deleting sweep would remove the newer ones. When you are sure,
drop the `_before_` database yourself; it takes disk space until then.

## Updating, and rolling back

**Update**

```bash
sudo deploy/prod/scripts/backup.sh          # ALWAYS first; note the file names
git rev-parse --short HEAD                  # note it: this is what you roll back to
git fetch && git checkout <new commit>
# set COEDIT_TAG in deploy/prod/.env to the new short commit, so the old images are kept
dc config -q && dc build api && dc build sync && dc build web
dc up -d --no-build --wait
python3 deploy/prod/smoke_test.py https://coedit.example.com    # from another machine
```

A build competes with the running stack for 2 cores and for memory. If it is killed, stop the
stack first (`dc stop`) and accept the downtime. For a new NexusCloud commit, check it out in
`/opt/nexuscloud`, set `NEXUSCLOUD_TAG` to its short hash, and `dc build nexus-migrate`.

**Roll back the code** (no database migration in the update):

```bash
git checkout <old commit>
# set COEDIT_TAG (and NEXUSCLOUD_TAG) back to the old values
dc up -d --no-build --wait
```

**If the update ran a migration, going back needs the database too.** Coedit's `0010` and `0011`
add enum values that PostgreSQL cannot remove ([details](RUNNING_THE_SURVEY.md)), and no later
migration should be assumed reversible. Check with
`git diff --stat <old> <new> -- backend/alembic/versions`. Then:

1. `dc stop caddy web sync api`
2. `git checkout <old commit>` and set the old `COEDIT_TAG`. **Do this before the API can start**,
   or it migrates the restored database again.
3. Restore the dump taken just before the update, with `--swap-into coedit` (above).
4. `dc up -d --no-build --wait`, then the smoke test.

**Everything written after that dump is lost** from the live database (it remains in the `_before_`
copy). If the old images were pruned, `dc build` them again from the old commit. Prune with care:
`docker image prune -a` removes your rollback images.

**Taking it offline:** `dc stop`. To close only the public side: `dc stop caddy`.

## Fix mistakes

| `FIX_BACKEND` | What happens to the text |
|---|---|
| `anthropic` (production default), `openai`, `google` | The first 4,000 characters go to that provider, **with the requesting user's own saved API key**. A user without a key gets a message pointing to Settings, and nothing is sent. The user pays their provider. |
| `doclm` | Goes to `DOCLM_URL`, a model server you run. The code default, so development is unchanged. |
| `off` | No button. |

The editor shows "Fix mistakes sends this document's text to …" under the toolbar and in the panel.
The API sends nothing unless the request names the same provider, so a page left open from before a
change of setting gets "Reload the page" instead. After a change:
`dc up -d --no-build api`. There is no operator-wide provider key.

docLM stays available behind the same interface. **It does not run on this VM as set up here:** the
budget has no room set aside for it, its speed on 2 Ampere cores is unmeasured, the firewall opens
nothing for it, and **the API sends no token**, so it cannot use the
[token proxy](../deploy/inference/README.md). A server reached over the internet without those
would receive documents with no authentication. Use it only over a private, encrypted network, and
work that out before setting `DOCLM_URL`. `DOCLM_URL` also turns on the founder survey, whether or
not Fix uses docLM.

The founder survey and local council seats are otherwise off here.

## NexusCloud on this VM

NexusCloud **runs, but nothing uses it yet.** Coedit's files stay on the `blobs` volume
(`STORAGE_BACKEND=local`). To connect them, two things are missing:

1. **An address Coedit's client accepts.** It requires `https` and a public IP address. The
   internal `http://nexus-api:7575` is refused unless `NEXUSCLOUD_ALLOW_PRIVATE=1`, which also
   relaxes the checks on the upload and download links NexusCloud returns, and **must stay off on
   a hosted deployment**. The other way is a public host name for NexusCloud, which is a new
   exposed service that this setup does not provide.
2. **A storage provider connection**, which needs real cloud credentials. Local storage is off in
   NexusCloud's production mode.

Both are decisions to take deliberately; neither was tested. [Test results](NEXUSCLOUD_CONTRACT.md)
(against MinIO only) include a case that failed and the yearly expiry of API keys.

It has no web interface here and no public route. Production mode demands `https` addresses and mail
settings: the compose file gives it `.invalid` names, so **its password-reset mail does not work**
(set `NEXUS_SMTP_HOST` and `NEXUS_SMTP_FROM` only if you have a mail relay; NexusCloud may need
further mail settings the compose file does not pass). Administer it from the VM, for example
`dc exec nexus-api python`, calling `http://127.0.0.1:7575`. If you never connect it, you can leave
it stopped and free about 2 GB of the budget:
`dc stop nexus-beat nexus-worker nexus-api redis` (the next `dc up -d` starts it again).

## Architectures

Both `linux/arm64` and `linux/amd64` are intended. **No image has been built for either by this
work**: buildx and QEMU were not installed, and no container was started.

What was checked, without building:

- The base images (`python:3.12-slim`, `node:22-alpine`, `postgres:16-alpine`, `redis:7-alpine`,
  `caddy:2.11.9-alpine`, `ghcr.io/astral-sh/uv` 0.13 and 0.12.21) publish both platforms.
- No Coedit Dockerfile names an architecture.
- [`check_arch.py`](../deploy/prod/tests/check_arch.py): both `uv.lock` files (Coedit, and
  NexusCloud at the pinned commit) offer Python 3.12 wheels for both, and the web and sync
  lockfiles have an arm64 package for each x64 one.
  `python3 deploy/prod/tests/check_arch.py /opt/nexuscloud`
- pnpm 12.21.0, installed in the web image, lists a `linux-arm64-musl` binary.

The first `dc build` on the A1 VM is therefore the first real test. Building on the VM itself is
native: no emulation or registry is needed.

## What has not been verified

**Never run:** any image build (either architecture); any container of this stack, so no
healthcheck, memory limit, network separation, restart policy or start order has been seen working
(including whether `up --wait` accepts the one-shot `nexus-migrate`);
the Caddyfile (**not even `caddy validate`**), so certificates, redirects, `/sync` routing, the body
size cap and the client address behind the rate limit are untested; NexusCloud in production mode
with these settings; the backup and restore scripts through `docker compose exec`; the cron file.

**Needs real cloud access:** Terraform `validate`, `plan` and `apply` for both providers; the real
firewall behaviour; budgets and their mail; DNS and certificate issue; the OCI image's host
firewall; whether an A1 instance is available in your region; idle reclaim; real memory use and
speed on 2 vCPUs; Fix mistakes against any real provider (tests use fakes, so a current model may
wrap or cut its reply differently).

**What was checked:** `docker compose config`, with each required value removed in turn; backend and
web tests (the API against a throwaway Postgres); the database init, backup and restore scripts
against a throwaway Postgres 16 on this machine's own copy of the tools
([test](../deploy/prod/tests/test_backup_restore.sh)); the smoke test against a stub server
([test](../deploy/prod/tests/test_smoke_test.py)); a web production build with the deployment's
settings; the lockfile check above. The Fix notice has not been looked at in a browser.

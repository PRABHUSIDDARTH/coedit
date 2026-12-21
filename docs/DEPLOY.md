# Deploying to one VM

Coedit (web, API, sync), Postgres and NexusCloud on **one VM with 2 vCPU and 12 GB of RAM**:
Oracle Cloud's Always Free Ampere A1 (arm64), or a paid x86 VM as the fallback. Everything is in
[`deploy/prod/`](../deploy/prod).

> **Status: this has never been deployed.** No image was built and no container started while it
> was written. Read [What has not been verified](#what-has-not-been-verified) first.

## Before anyone else uses it

| Needed | State |
|---|---|
| **Decide who may register** | Registration is **closed**. With no invite code and no allowlist, **nobody can register, you included**: set one in `.env` ([Access and limits](#access-and-limits)). |
| **A copy of `.env` and of the backup key, off the machine** | **Your job.** Nothing copies them. |
| The off-VM backup set up and **rehearsed** | Scripts exist; tested against a mock bucket only. |
| Consent for Fix mistakes and for Ask workspace | Built for both: a dialog, a stored record per user and notice version, and the API refuses without it. **Not built: withdrawing consent.** Fix mistakes has no owner's switch to keep documents away from providers, so a document can send other people's text; Ask workspace has one (off by default) and says in its notice that other members' text is sent ([Ask workspace](#ask-workspace)). |
| A privacy notice | **Not written.** It should cover documents stored here, backups at your bucket provider, and what goes to AI providers (Fix mistakes, and the AI Council's briefs, which have no consent step). |

## What runs, and the memory budget

| Service | Memory limit | Networks | Published |
|---|---|---|---|
| `caddy` | 256 MB | edge, front | **80, 443** |
| `web` | 768 MB | front | none |
| `api` | 1024 MB (2048 MB with [Ask workspace](#ask-workspace)) | front, data, egress | none |
| `sync` | 768 MB | front, data | none |
| `db` (Postgres 16) | 1536 MB | data | none |
| `redis` | 256 MB | nexus | none |
| `nexus-api` | 768 MB | data, nexus, egress | none |
| `nexus-worker` | 1024 MB | data, nexus, egress | none |
| `nexus-beat` | 256 MB | nexus | none |
| `nexus-migrate` (runs once) | 512 MB | data | none |

The long-running limits add up to **6656 MB** (7680 MB with Ask workspace's higher `api` limit), leaving about 5 GB (4 GB) for the operating system, Docker,
the file cache, backups and image builds. The limits are ceilings chosen for this budget, **not
measurements**: watch `docker stats` in the first days. A service that reaches its limit is killed
and restarted. Containers get no extra swap.

`front`, `data` and `nexus` are `internal` networks (no route out). `edge` is Caddy's alone.
`egress` lets `api`, `nexus-api` and `nexus-worker` call outside services and publishes nothing.

## What is exposed, and what is not

**Reachable from the internet:** TCP 80 (certificate checks and a redirect to HTTPS) and TCP 443, over IPv4.
Behind 443: the web app, `/api/*` (through the web app to the API) and `/sync` (the collaboration
WebSocket, which needs a 60-second ticket from the API and re-checks membership in the database).
The admin console, a preview on sample data with **no sign-in**, is **off**: the web image is
built without it and Caddy also answers 404 for `/admin`.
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
  `APP_ENV=production`, `COUNCIL_ALLOW_LOCAL_PROVIDERS=0`, `NEXUSCLOUD_ALLOW_PRIVATE=0`, `COUNCIL_FAKE=0`,
  `DOCLM_FALLBACK=none`, and the address of NexusCloud: `NEXUSCLOUD_BASE_URL` and
  `NEXUSCLOUD_INTERNAL_HOST` (see [Connect the storage pool](#connect-the-storage-pool)).

## Access and limits

**Registration** (`REGISTRATION`, default `closed` here):

| In `.env` | Effect |
|---|---|
| `REGISTRATION_INVITE_CODES` | The sign-up form shows an "Invite code" field. `openssl rand -hex 16`; 16 characters or more, comma-separated. **A code works any number of times until you remove it**, so remove it once people have joined. |
| `REGISTRATION_ALLOWLIST` | Exact addresses that need no code. **Addresses are not verified unless mail is set up ([Email](#email))**: whoever knows a listed one can register it first. Domains and wildcards are refused for that reason. |
| neither | Nobody new can register. |

Apply a change with `dc up -d --no-build api`. Closing registration removes no account, and there
is **no screen or command to disable or delete one**.

**Attempts** (per 15 minutes, in memory, reset when the API restarts): 30 sign-ins and 10
sign-ups per client address, and 8 per e-mail address for each. Refused ones count, so invite
codes cannot be guessed quickly. Anyone can use up another person's 8 attempts and lock them out
for the window. The client address comes from Caddy; IPv6 is not set up.

**Request bodies**, limited by both Caddy and the API: uploads 51 MiB (a file may be 50 MB),
canvas saves about 5 MiB, everything else 2 MiB. One WebSocket message to `sync` may be 8 MiB.

**Storage caps**: `STORAGE_USER_QUOTA_BYTES` 500 MiB, `STORAGE_TOTAL_QUOTA_BYTES` 4 GiB (0 =
none). Counted: uploaded versions, canvases, and the stored state of docs and sheets.

- The API refuses uploads and growing canvas saves over a cap, before writing, and refuses new
  council runs when there is no room.
- **Edits to docs and sheets are not refused.** The sync server writes them straight to the
  database. They count against the caps, but **an invited user can still fill the disk through
  them**. The caps are not a hard bound on disk use.
- **Deleting a file frees nothing**: files are only marked deleted, and nothing purges them. A
  user at their cap stays there until you raise it.

**The 4 GiB default is an estimate for a 20 GB disk**, not a measurement: roughly 4–6 GB for the
system and Docker, 3–5 GB for images and build cache, 1–2 GB for databases, logs and local dumps,
4 GB of uploads, and room for one more copy of them while the backup archive is staged. That is
tight, and building the images on a 20 GB disk may not fit; check `df -h`, and `docker builder
prune` removes the build cache. With the 100 GB boot volume suggested below you may raise the cap,
but mind the single-upload and bucket limits under [Backups](#backups).

## Email

Coedit sends two kinds of mail: an **address verification** link (on sign-up) and **password
reset** and **new-address confirmation** links. It speaks plain SMTP with the standard library, so
any provider that offers SMTP works (an SMTP relay from your mail host, Amazon SES, Mailgun,
Postmark, Brevo and others). **Nothing here was tested against a real provider**; the mail flows
are tested against a local sink only.

| In `.env` | Meaning |
|---|---|
| `MAIL_BACKEND=smtp` | Turns mail on. Empty means no mail: nobody is verified and "Forgot password?" mails nothing. |
| `SMTP_HOST`, `SMTP_PORT` | Your provider's submission host and port (usually 587). |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | The provider's credentials. Treat the password like the other secrets in `.env`. |
| `MAIL_FROM` | `Coedit <no-reply@your-domain>`. Must be an address your provider is allowed to send as. |
| `SMTP_STARTTLS=1` | The default. `0` is refused with `APP_ENV=production`. |
| `REQUIRE_VERIFIED_EMAIL` | Empty: the rule is on when `MAIL_BACKEND=smtp`. `0` switches it off while keeping mail on. `1` without `MAIL_BACKEND=smtp` stops the API from starting. |

With mail on, an account must verify its address before it can create a workspace, file, folder or
upload, add a member, or start a council, Ask or Fix run. Reading, signing out and verifying are
always allowed. **Accounts that existed before this was turned on count as verified.**
`REGISTRATION=open` refuses to start without `MAIL_BACKEND=smtp`.

Apply it with `dc up -d --no-build api`. A message is sent after the answer goes out; a send that
fails is logged by class only (never the address, never the provider's text) and the person can ask
again with "Resend email" or "Forgot password?".

### Checklist before you rely on it

1. **SPF**: a TXT record on your sending domain that lists your provider.
2. **DKIM**: the provider's DKIM records published, and the provider showing the domain as verified.
3. **DMARC**: start with `v=DMARC1; p=none; rua=mailto:<an address you read>`, read the reports for a
   week, then tighten to `quarantine`.
4. `MAIL_FROM` uses that same domain, so the three line up.
5. **Test delivery**: register with an address at a large provider you own (Gmail, Outlook), check
   that the verification mail arrives in the inbox and not in spam, that the link opens, that
   "Forgot password?" mails a working link, and that an address with no account gets no mail.
   Send the same to a plain-text-only client if you can.
6. Check the provider's own sending limits against your expected sign-ups, and that a bounce does
   not repeat: Coedit does **not** handle bounces or complaints.

Links expire (verification and new-address 24 hours, reset 1 hour) and work once; asking again
cancels the earlier link. A password reset or a confirmed address change signs the account out
everywhere.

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
- The backup job runs on the host, not in a container: it needs **Python 3.11 or newer**, `gpg` and
  `gpgconf`, besides `bash`, GNU `tar` and `flock`.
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
git clone https://github.com/NexusCloud-Orchestra/NexusCloud-Orchestra.git /opt/nexuscloud
git -C /opt/nexuscloud checkout f580ac7eb4c9c8525ddbe2675a3c5719325543d0
cd /opt/coedit
git checkout <the commit you are deploying>
cp deploy/prod/.env.example deploy/prod/.env && chmod 600 deploy/prod/.env
nano deploy/prod/.env
```

That commit is on NexusCloud's `dev` branch and is the first build with the free-tier guard
([Connect the storage pool](#1-pin-nexuscloud-to-a-build-with-the-guard)).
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
# add --expect-open-registration only if you set REGISTRATION=open
```

Running it from outside makes the closed-port check go through the cloud firewall. Also confirm
from a third network (a phone hotspot) that SSH does **not** connect. The script does not sign in,
so then check by hand: register with your invite code (and see a sign-up without it refused),
create a document, edit it in two browsers, upload and download a
file, save a provider key in Settings, and use Fix mistakes (the notice must name the provider
**before** you press the button, and the first use must ask for consent).

### 8. Backups

**First, by hand, and before anyone uses the site: copy `deploy/prod/.env` off the machine.**
No backup contains it. **You have to do this yourself; nothing here does it for you.**

Then create a bucket (Cloudflare R2 or Backblaze B2) **kept private**, and an access key limited
to that bucket. These are cloud resources and credentials that you create; nothing in this
repository does. On the VM:

```bash
sudo install -m 600 -o root -g root deploy/prod/backup.env.example /etc/coedit-backup.env
openssl rand -base64 48 | tr -d '\n'      # the encryption key: put it in the file AND store a copy
sudo nano /etc/coedit-backup.env           # keep every value in single quotes
sudo mkdir -p /var/backups/coedit && sudo chmod 700 /var/backups/coedit
sudo bash -c 'set -a; . /etc/coedit-backup.env; set +a; /opt/coedit/deploy/prod/scripts/backup.sh'
sudo install -m 644 -o root -g root deploy/prod/coedit-backup.cron /etc/cron.d/coedit-backup
```

**Copy `/etc/coedit-backup.env` (above all `BACKUP_ENCRYPTION_KEY`) off the machine too.** Without
that key no backup can ever be opened. The first run must end with `offsite: uploaded …`.
**Then do the rehearsal below before you rely on it.** Check each morning at first, with
`journalctl -t coedit-backup`: **nothing alerts you when a backup fails.**

## Backups

| Data | Local dumps (14 days, on the VM) | Off-VM archive |
|---|---|---|
| Both databases (accounts, documents, sheets, canvases, consent records, encrypted keys, NexusCloud's records) | yes | **yes**, encrypted |
| **Uploaded files** (the `blobs` volume) | no | **yes**, encrypted |
| `deploy/prod/.env` | **no** | **no. Copy it off the machine yourself.** |
| `/etc/coedit-backup.env` (the backup key and bucket credentials) | no | no: copy it yourself |
| Certificates (`caddy_data`) | no | no; Caddy can get new ones, within rate limits |

How the nightly job works: it dumps both databases locally; then, with the `BACKUP_*` settings, it
reads the list of uploads the database refers to, streams the uploads into **one archive encrypted
with gpg (AES-256)** together with the dumps, checks that every listed upload is in it, uploads
it, checks the stored size, and only then removes old archives. No unencrypted second copy of the
uploads is written. A failure after the dumps leaves the dumps in place, removes nothing from the
bucket and exits with an error. The key reaches gpg through a pipe: it is never an argument,
never printed and not in gpg's environment. It is in the environment of the backup job itself, so
root on the VM can read it.

- **Retention** (`BACKUP_REMOTE_KEEP_DAYS` 7, `BACKUP_REMOTE_KEEP_MIN` 3): archives older than the
  days are removed, but the newest few always stay. Only files named
  `coedit-backup-<time>.tar.gpg` under your prefix are ever removed.
- **Size and the free allowance:** every archive is a **full** copy. R2 and B2 each include 10 GB
  free ([R2](https://developers.cloudflare.com/r2/pricing/),
  [B2](https://www.backblaze.com/cloud-storage/pricing), read 2026-12-01). With about seven kept,
  that is roughly **1.4 GB of data** before storage costs money. At the 4 GiB storage cap, seven
  copies are about 30 GB. Watch the bucket, or shorten the retention.
- **One upload only:** an archive over 4.9 GB is refused, with an error, because multipart upload
  is not implemented (R2 accepts [5 GiB in one part](https://developers.cloudflare.com/r2/platform/limits/)).
  Uploads are capped at 4 GiB in all, but doc and sheet history is not capped.
- **Disk:** while it runs, the job needs free space of about the size of your data for the
  encrypted archive, which it then deletes.
- **Whoever takes over the VM can delete the backups**, since its key can write to the bucket. If
  the bucket offers object lock or a retention rule that blocks deletion, consider it, longer than
  the job's retention (the job will then report errors when it tries to remove old ones). Not
  configured or tested here. Do not set a rule that deletes by age without keeping the newest few.

### Restoring

On a working VM with the key (`sudo -i`, then `set -a; . /etc/coedit-backup.env; set +a`; on a
**new** VM, first put back your copies of `.env` and `/etc/coedit-backup.env`):

```bash
cd /opt/coedit
deploy/prod/scripts/restore.sh --list-offsite
deploy/prod/scripts/restore.sh --fetch latest /var/backups/coedit/restored
```

That downloads, decrypts and unpacks into a new directory: `db/*.dump` and `uploads/`. Nothing
appears unless the whole archive was encrypted with your key and is unchanged. **The files there
are not encrypted: delete the directory afterwards.** (With only local dumps, skip the fetch.)

`restore.sh DUMP NEW_DB` writes only into a **new** database. With `--swap-into` it then renames
the live database to `<name>_before_<time>` and puts the restored one in its place.

**Rehearse** without swapping, at first setup and then for example monthly:

```bash
deploy/prod/scripts/restore.sh /var/backups/coedit/restored/db/coedit-TIMESTAMP.dump coedit_rehearsal
dc exec db psql -U coedit -d coedit_rehearsal -c "select count(*) from users"
dc exec db dropdb -U coedit coedit_rehearsal
rm -r /var/backups/coedit/restored
```

**For real**, stop everything that uses a database before swapping it (the script refuses
otherwise). On a new VM, run first deployment steps 1 to 6 before this.

```bash
D=/var/backups/coedit/restored
# Coedit
dc stop caddy web sync api
deploy/prod/scripts/restore.sh $D/db/coedit-TIMESTAMP.dump coedit_restore --swap-into coedit
# NexusCloud
dc stop nexus-beat nexus-worker nexus-api
deploy/prod/scripts/restore.sh $D/db/nexuscloud-TIMESTAMP.dump nexus_restore --swap-into nexuscloud

dc up -d --no-build --wait
# uploaded files, once the API is up: adds what is missing, overwrites nothing
deploy/prod/scripts/restore.sh --uploads $D/uploads
rm -r $D
```

Starting the API migrates a restored Coedit database to the running code's schema. Keep
`ORPHAN_SWEEP_DELETE` false (the compose file fixes it): after a restore, NexusCloud's records are
older than its stored objects, and a deleting sweep would remove the newer ones. When you are sure,
drop the `_before_` database yourself; it takes disk space until then. A consent given after the
restored backup was taken is gone with it: those users are asked again.

## Database roles

Two roles use the `coedit` database. **`coedit`** (the server's superuser) owns the tables and runs
migrations: only the `api` container's start-up migration uses it (`MIGRATION_DATABASE_URL`).
**`coedit_app`** is the role the API serves requests as (`DATABASE_URL`). It may read and write rows
and nothing else: it owns no table, cannot create, alter or drop anything, is not a superuser and
cannot bypass row-level security. That is what makes the policy on `rag_chunks` (migration `0019`)
do anything: the owner and superusers skip it. The `sync` service still connects as `coedit`.

- **New install:** nothing to do beyond setting `COEDIT_APP_DB_PASSWORD` in `.env`
  (`openssl rand -hex 24`, different from `POSTGRES_PASSWORD`). `postgres-init/20-app-role.sh` and
  `21-app-role-grants.sql` create the role when the empty volume is first started.
- **Existing install** (the volume already exists, so those scripts do not run again): set
  `COEDIT_APP_DB_PASSWORD` in `.env`, then, with the `db` container running and **before**
  `dc up -d` recreates `api`:

  ```bash
  set -a; . deploy/prod/.env; set +a
  deploy/prod/scripts/create_app_role.sh      # prints "coedit_app is ready"; safe to run again
  ```

  The API refuses to start with a role that does not exist, so a forgotten step shows up as a
  failing `api`, not as a silent downgrade. To go back, check out the old commit: it connects as
  `coedit` again.
- **Restoring a dump on a new, empty volume:** run `create_app_role.sh` after the volume's first
  start and before the restore, because roles are not part of a database dump (the restored grants
  name `coedit_app`). A restore into an existing volume keeps the role.
- **Checks you can run:** `dc exec db psql -U coedit coedit -c "select rolsuper, rolbypassrls from pg_roles where rolname = 'coedit_app'"` shows two `f`. In the test suite, `TEST_AS_APP_ROLE=1 uv run pytest` runs
  every backend test with the API connected as this role, and `tests/test_db_role.py` checks what the
  role cannot do.
- **Not done:** `sync` has not been moved to `coedit_app`, and no test has run against the production
  compose file's database containers. Rotating the password means running the script again with a new
  value and restarting `api`.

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

**If the update ran a migration, going back needs the database too.** (`0013` adds the Fix consent
table and `0014` to `0018` add Ask workspace's tables, even while it is off; old code cannot start on a
database at a revision it does not know.) Coedit's `0010` and `0011`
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

**Consent.** The notice shows under the toolbar and in the panel. The first time, a dialog asks;
agreeing stores a row in `fix_consents` (user, provider, notice version, time). Here
(`APP_ENV=production`) **the API sends nothing to a provider without a row for that user, that
provider and the current notice version**. The notice text and its version live together in
`backend/app/council/consent.py`: **change the text and you must raise the version** (a test fails
otherwise), and everyone is asked again. Changing `FIX_BACKEND` to another provider also asks
again. Old rows are kept as history. There is **no way to withdraw** in the app; deleting a user's
rows in the database makes the dialog return. The request also has to name the provider whose
notice was on screen, so an old page gets "Reload the page". There is no operator-wide provider
key. After a change of setting: `dc up -d --no-build api`.

docLM stays available behind the same interface. **It does not run on this VM as set up here:** the
budget has no room set aside for it, its speed on 2 Ampere cores is unmeasured, the firewall opens
nothing for it, and **the API sends no token**, so it cannot use the
[token proxy](../deploy/inference/README.md). A server reached over the internet without those
would receive documents with no authentication. Use it only over a private, encrypted network, and
work that out before setting `DOCLM_URL`. `DOCLM_URL` also turns on the founder survey, whether or
not Fix uses docLM.

The founder survey and local council seats are otherwise off here.

## Ask workspace

Optional, **off by default**: with `RAG_EMBED_DIR` empty there is no button and `/ask` answers
"not configured". What it is and how it was measured: [RAG.md](RAG.md). Turned on, it indexes the
text of every document, sheet and comment into Postgres and answers a person's question from the
passages they may read, citing file and passage. **To produce the answer, the question and up to
six passages are sent to a provider** with the asking user's own saved key, so three things must
all be true before anything leaves the VM:

1. The model is installed and `RAG_EMBED_DIR` is set (below).
2. **A workspace owner** switched on hosted answers for that workspace (Settings; off for every
   workspace, including new ones).
3. **The person asking** has agreed to the current notice (`APP_ENV=production` is fixed here, so
   this is always required). The notice says that passages can include text other members wrote.
   Agreeing stores a row in `rag_consents` (user, provider, notice version, time); it is separate
   from Fix mistakes' consent and is asked again when the text changes (it lives in
   `backend/app/rag/consent.py`; a test fails until the version is raised). A person who agreed
   to Anthropic is asked again before the first question that goes to OpenAI. There is **no way to
   withdraw** in the app; deleting a user's rows makes the dialog return.

Questions are also capped per person per day (`RAG_DAILY_QUESTIONS`, 50) and replies in length
(`RAG_MAX_OUTPUT_TOKENS`, 700).

### Turning it on

**1. Download the model once** (on the VM, in the checkout; the script uses only the standard
library):

```bash
cd /opt/coedit
python3 scripts/rag/fetch_embedding_model.py deploy/prod/rag-model
ls -l deploy/prod/rag-model        # model.onnx (133 MB) and tokenizer.json
```

It fetches `BAAI/bge-small-en-v1.5` (MIT, per its model card; see [RAG.md](RAG.md)) from
huggingface.co at one pinned revision and **checks the SHA-256 of both files against hashes pinned
in the script**. A file that does not match is deleted and the script exits 1; running it again
when the files are right prints "already there". The API checks the same hashes again each time it
loads the model and refuses a directory that does not match, so a swapped file never runs: the
button still shows, and questions get "Workspace search is not configured". The directory is in the checkout (so Docker never creates it as root) and everything in it is gitignored.

**2. Set two lines in `deploy/prod/.env`** (they are commented out in `.env.example`):

```
RAG_EMBED_DIR=/models/rag
API_MEM_LIMIT=2g
```

`/models/rag` is where the compose file mounts `deploy/prod/rag-model` into the API, read-only (to
keep the model elsewhere, set `RAG_MODEL_DIR` to its path on this machine). Only the API gets the
settings and the mount.

**3. Recreate the API:**

```bash
dc config -q && dc up -d --no-build --wait api
```

**4. Check** that the button "Ask workspace" shows when signed in, that the first question in a
workspace where an owner has switched hosted answers on shows the notice, and that
`docker stats` stays under the limit while a large document is first indexed.

**Turning it off:** empty `RAG_EMBED_DIR` (and set `API_MEM_LIMIT` back) and recreate the API. The
tables and the index stay in the database; the migrations still run on every start.

### Extra memory

**Measured on a development machine (x86, CPU only, ONNX Runtime 1.32), not on this VM.** The
API process alone was about 180 MB after importing the app. The embedding model works on batches
of 32 passages (800 characters at most), and a batch's memory depends on how many tokens its
passages have:

| What | Resident memory, on top of the 180 MB |
|---|---|
| The model loaded | about **245 MB** (the file is 133 MB) |
| A batch of 32 ordinary English passages (about 170 tokens each) | about **+140 MB** |
| The same of numbers and punctuation (about 230 tokens each) | about **+220 MB** |
| The same of Chinese-style text, where one character is about one token, so every passage hits the model's 512-token limit | about **+960 MB** |

**The memory is kept**, not given back: after the 512-token batch, a following ordinary batch left
the process at the same size. So one process's peak is what counts: about 0.18 + 0.25 + 0.96 =
**1.4 GB** for one worst-case batch, which is why `API_MEM_LIMIT=2g` is the setting to use (the
default 1g would be exceeded for that text and the API killed and restarted).

**2g assumes one batch at a time, and nothing enforces that.** Indexing locks one file at a time,
not the whole model, and each batch runs in a thread, so several people's first questions in
different workspaces can embed at once. With ordinary text that stays well inside 2g; several
worst-case batches at once (a lot of non-Latin text indexed by several people in the same
minute) could pass it. A limit on concurrent embedding is not built. Watch `docker stats` in the
first days.

Sum of all limits with `API_MEM_LIMIT=2g`: 7680 MB of the 12 GB ([budget](#what-runs-and-the-memory-budget);
a test keeps the total, with the one-off migrate container, under 9 GB). Disk: 133 MB of model
plus the index in Postgres (a 384-number vector, the passage text and a search index per passage:
not measured), which is part of every backup.

**Speed on 2 Ampere cores is not measured.** On the development machine 32 passages took about
0.5 s. A first question in a workspace waits while its files are indexed.

### Not verified here

Never run in a container: the image with Ask workspace on, the model mount, the memory figures
above on the VM or on arm64 (the lockfile has ONNX Runtime wheels for aarch64 and Python 3.12, the
image's), the download script from the VM (it was run on the development machine), real providers,
the notice and dialog in a browser against this stack.

## NexusCloud on this VM

NexusCloud **runs, but nothing uses it** until you choose `STORAGE_BACKEND=nexuscloud`
([Connect the storage pool](#connect-the-storage-pool)). By default Coedit's files stay on the
`blobs` volume.

It has no web interface here and no public route. Production mode demands `https` addresses and mail
settings: the compose file gives it `.invalid` names, so **its password-reset mail does not work**
(set `NEXUS_SMTP_HOST` and `NEXUS_SMTP_FROM` only if you have a mail relay; NexusCloud may need
further mail settings the compose file does not pass). Administer it from the VM with
[`nexus_admin.py`](../deploy/prod/scripts/nexus_admin.py). **While you do not use it**, you can
leave it stopped and free about 2 GB of the budget:
`dc stop nexus-beat nexus-worker nexus-api redis` (the next `dc up -d` starts it again).

## Connect the storage pool

"The pool" is your own buckets at Cloudflare R2 and Backblaze B2, filled through NexusCloud. New
uploads go there; Coedit's API sends and fetches the bytes.

> **Status: never done.** No real R2 or B2 account, key or bucket has been used with any of this,
> and this compose file has never been started. Read
> [What is not verified here](#what-is-not-verified-here). **Nothing here guarantees a zero
> bill.** NexusCloud's guard works from its own records, so every usage figure is an estimate.

### What limits the pool

The smallest of these applies. With the caps below, **Coedit's own total cap stops uploads long
before NexusCloud's plan or the buckets' caps do**.

| Limit | Value | Notes |
|---|---|---|
| Coedit's `STORAGE_TOTAL_QUOTA_BYTES` | 4 GiB by default, for everyone | Counts pool files too. 500 MiB per user. |
| NexusCloud's free plan | 2 bucket connections and 5 GiB per NexusCloud account **in NexusCloud itself; this compose raises them to 6 and 40 GiB** | Set with `FREE_PLAN_MAX_CONNECTIONS` and `FREE_PLAN_MAX_BYTES` in `.env` (6 and `42949672960`). NexusCloud takes only values at or above its own and stops starting below them. Coedit uses one account, and its API refuses plan upgrades. R2 plus B2 use two of the six connections. |
| Your guard caps below | 5.5 GB (decimal) per provider account | What stops the pool in practice once `STORAGE_TOTAL_QUOTA_BYTES` is raised. |

**The pool only grows.** Deleting a file in Coedit marks it deleted and keeps the stored object
([Access and limits](#access-and-limits)).

A user who meets the NexusCloud plan limit or a guard cap is told **"The storage pool is full."**
Coedit's own caps keep their own messages.

### 1. Pin NexusCloud to a build with the guard

The pin is NexusCloud commit **`f580ac7eb4c9c8525ddbe2675a3c5719325543d0`** ("chore(deps): upgrade
packages with published advisories"). On 2026-12-02 it was an ancestor of NexusCloud's `origin/dev`
(`git merge-base --is-ancestor`), and that build has the free-tier guard, the limits file and the
`FREE_PLAN_MAX_*` settings. The first deployment already checks it out
([step 4 above](#4-code-and-settings)). **Do not use an older build** (`941e7c5`, the first pin,
included): it has no guard and **silently ignores** the limits file.

Coedit enforces this. With `STORAGE_BACKEND=nexuscloud` it **refuses to start** unless

1. `NEXUSCLOUD_LIMITS_FILE` is set (the compose file takes it from the same
   `NEXUS_BACKEND_LIMITS_FILE` that gives NexusCloud its file, so one setting feeds both), and
2. NexusCloud answers its guard route, `GET /api/v1/admin/backends`. A build without the guard
   has no such route and answers 404; a guard build answers 401.

The route is for operators and refuses API keys, which is all Coedit holds, so Coedit asks it
**without any credential** and sees only whether the route exists. It **cannot** see that the guard
is switched on or which caps it loaded: `nx guard` in step 3 does. And it checks at startup only: a
NexusCloud replaced later by an older build is not noticed until Coedit restarts. While Coedit
refuses, `api` restarts in a loop and the log says why.

Upgrading from an older build: take a backup first, check out the pin, set `NEXUSCLOUD_TAG` in
`.env` to its short hash and `dc build nexus-migrate`. The guard adds one NexusCloud database
migration (`0009_free_tier_guard`), so going back means [restoring the database](#updating-and-rolling-back) too.

### 2. Write the limits file

Create `deploy/prod/nexus-limits/limits.toml` (git ignores it; it holds no secret and must be
readable by the containers). Each cap is `limit - margin`. These caps are **55% of each free
limit**; stay between 50% and 60%.

```toml
# Figures read 2026-12-01 from the providers' pages. They change: check before you rely on them.
# "refuse": no uploads go to a provider that has no table below. Keep it.
unlisted_providers = "refuse"

# Cloudflare R2, Standard storage. Free each month: 10 GB-month, 1 million Class A (write)
# and 10 million Class B (read) operations.  https://developers.cloudflare.com/r2/pricing/
[backends.r2]
stored_bytes = { limit = 10_000_000_000, margin = 4_500_000_000 }        # cap 5.5 GB
write_ops_per_month = { limit = 1_000_000, margin = 450_000 }            # cap 550,000
read_ops_per_month = { limit = 10_000_000, margin = 4_500_000 }          # cap 5,500,000

# Backblaze B2, pay as you go. First 10 GB free. The pages listed Class A, B and C calls as
# free with no count, so there is nothing to take 55% of.
# https://www.backblaze.com/cloud-storage/transaction-pricing
[backends.b2]
stored_bytes = { limit = 10_000_000_000, margin = 4_500_000_000 }        # cap 5.5 GB
write_ops_per_month = "unlimited"
read_ops_per_month = "unlimited"
```

The setting that blocks other providers is spelled `"refuse"`. **`"block"` is not a value**: a file
with it does not load, and the NexusCloud API does not start. If your B2 account shows operation
limits of its own (an account without a payment method may), replace `"unlimited"` with a
`limit` and `margin` too. The guard counts by month and cannot express a daily limit. Set a
billing alert at each provider as well.

In `.env`:

```bash
NEXUS_BACKEND_LIMITS_FILE=/etc/nexus-limits/limits.toml   # the path inside the containers
```

Then `dc up -d --no-build nexus-api nexus-worker nexus-beat`, and again after any change to the
file. `STORAGE_BACKEND` stays `local` for now.

### 3. Make the NexusCloud account, and check that the guard is on

NexusCloud publishes nothing, so run the helper inside its container. It asks for secrets without
showing them.

```bash
dc cp deploy/prod/scripts/nexus_admin.py nexus-api:/tmp/nexus_admin.py
nx() { dc exec nexus-api python /tmp/nexus_admin.py "$@"; }
nx register      # one account, for Coedit alone: a long random password, kept in your password manager
nx whoami        # prints its user id
```

Put the id in `.env` as `NEXUS_ADMIN_USER_IDS=<id>`, run `dc up -d --no-build nexus-api`, copy the
script in again (a new container has no `/tmp` file), then:

```bash
nx guard
```

**Do not go on unless** it shows `"guard_enabled": true`, `"unlisted_providers": "refuse"`, and
under `"configured"` the caps from your file (`5500000000` bytes for `r2` and `b2`).
**HTTP 404 means this build has no guard** (step 1). `403` means the user id is not in
`NEXUS_ADMIN_USER_IDS`. Coedit's own startup check cannot do this one for you (step 1).

### 4. Create the buckets and their keys

You create these; nothing in this repository does. Use buckets **only for the pool**.

**Never create or use an account-wide key**: not R2's Admin permissions, not B2's master
application key. If a bucket-scoped key is refused, stop and find out why. Do not widen it.

**Cloudflare R2**

- [ ] A new bucket, **Standard** storage class (Infrequent Access has no free tier), with public
      access off: no `r2.dev` address and no custom domain.
- [ ] No jurisdiction (such as EU). NexusCloud only calls
      `https://<account id>.r2.cloudflarestorage.com`.
- [ ] An R2 API token with **Object Read & Write**, **Apply to specific buckets only**: this bucket
      alone ([Cloudflare's page](https://developers.cloudflare.com/r2/api/tokens/)).
- [ ] No CORS policy (see below).

**Backblaze B2**

- [ ] A new **private** bucket. Object Lock off.
- [ ] Lifecycle setting **Keep only the last version of the file**. Without it B2
      [keeps old versions for ever](https://www.backblaze.com/docs/cloud-storage-lifecycle-rules):
      an S3 delete only hides the file, the guard stops counting it, and you go on storing it.
      With the rule, a hidden version is deleted about a day later.
- [ ] An application key **restricted to this bucket**, read and write, with
      **Allow List All Bucket Names** (`listAllBucketNames`). Backblaze
      [says restricted keys need it](https://www.backblaze.com/docs/cloud-storage-s3-compatible-app-keys)
      for S3 clients. It shows the key the **names** of your other buckets, not their contents.
- [ ] **One key per B2 account** in NexusCloud: the guard tells B2 accounts apart by key id, so two
      keys would each get a full cap.
- [ ] No CORS rules.

**The backups share the free allowance** (see [Keep the backups apart from the pool](#keep-the-backups-apart-from-the-pool-and-do-not-treat-the-pool-as-a-backup)). If the [off-VM backup](#backups) bucket is in the same R2
or B2 account as a pool bucket, both draw on that account's free 10 GB, and **the guard cannot see
the backups**. Keep them at a provider the pool does not use, or lower that provider's
`stored_bytes` cap by what the backups take (about seven full copies). Anything else stored in the
account counts too. Either way, the backups keep their own bucket and key.

Connect each bucket. A connection NexusCloud cannot check (it calls `HeadBucket`) is refused with
`HTTP 502`:

```bash
nx connect-r2
nx connect-b2
nx guard          # one entry per connected account under "backends"
```

### 5. Make a scoped API key and switch Coedit over

```bash
nx key
```

This makes a key with exactly `storage:read`, `storage:write` and `storage:delete`, valid for 365
days (the longest NexusCloud allows) and 600 requests a minute, and **shows it once**. It cannot
make keys, manage connections or read the guard page. Do not paste it anywhere but `.env`:

```bash
STORAGE_BACKEND=nexuscloud
NEXUSCLOUD_TOKEN=<the nct_ key>
```

`dc up -d --no-build --wait api`. If `api` will not start, read its log: it refuses without
`NEXUS_BACKEND_LIMITS_FILE` in `.env` or when NexusCloud has no guard. Then upload a file, download it, compare the two, look for the
object in a bucket's console, and run `nx guard` to see the counts move. Close the terminal that
showed the key, or clear it.

- **The address is fixed in the compose file**: `NEXUSCLOUD_BASE_URL=http://nexus-api:7575`, with
  `NEXUSCLOUD_INTERNAL_HOST=nexus-api:7575`. The second is empty (off) in the code. It lets
  NexusCloud **API calls** use plain http to exactly that name and port, while every address the
  name resolves to is a private IPv4 one (10/8, 172.16/12, 192.168/16). Upload and download links
  from NexusCloud must still be public https, and `NEXUSCLOUD_ALLOW_PRIVATE` stays 0
  ([tests](../backend/tests/test_nexuscloud_internal_host.py)). The key travels unencrypted on a Docker
  network that `api` and `nexus-api` share. They share two: `data` (internal; sync and Postgres
  are on it too) and `egress` (which `nexus-worker` is on too). Which one the name `nexus-api`
  leads to has not been checked.
- **NexusCloud must now stay up.** The API checks the address when it starts and will not start
  while the name `nexus-api` does not resolve; Docker restarts it until it does. Do not stop the
  NexusCloud services.
- **Renew the key before it expires.** Nothing warns you; uploads and downloads of pool files just
  start failing. Make a new one (`nx key`), put it in `.env`, `dc up -d --no-build api`, check a
  download, then `nx keys` and `nx revoke` for the old one.
- **Older files stay where they are.** Each version records its backend, and nothing migrates.
  **Going back to `local`**: change `STORAGE_BACKEND` only and **keep the token**, or files already
  in the pool cannot be downloaded.
- **Pool files are not in the [off-VM backup](#backups)**, which reads local uploads only. It does
  hold NexusCloud's database; keep `NEXUS_ENCRYPTION_KEY` safe or the stored bucket keys in it
  cannot be read. A restored database does not know about objects uploaded after the backup.

### Do browsers upload directly to the providers? No

**No bucket needs CORS rules. Set none.** Read from the code:

| Step | Where |
|---|---|
| The browser posts the file to Coedit's own origin, `/api/files/upload` | [`frontend/src/api/workspaces.ts`](../frontend/src/api/workspaces.ts) |
| Next.js passes `/api/*` to the Coedit API | [`route.ts`](../frontend/src/app/api/%5B...path%5D/route.ts) |
| The API hands the stream to the storage backend | [`routers/blobs.py`](../backend/app/routers/blobs.py) |
| **The API container** gets a presigned URL from NexusCloud and sends the `PUT` itself | [`services/nexuscloud.py`](../backend/app/services/nexuscloud.py) (`_send`) |
| A download is fetched by the API and streamed to the browser | `download_version` in `routers/blobs.py` |

No route returns a presigned URL to the browser (`share_link` exists and nothing calls it), and the
web app's Content-Security-Policy lets the browser connect only to its own origin and the sync
socket ([`security-headers.ts`](../frontend/src/lib/security-headers.ts)). CORS governs requests
from browsers only. Every uploaded and downloaded byte therefore **passes through your VM**.

### What the guard counts, and what it cannot

An upload counts 1 write and 2 reads, a download link 1 read. **Uploads that would pass a cap are
refused; downloads never are**, so reads can go past their cap. NexusCloud's own background
listings count as writes and are not refused. Not seen at all: other use of the same account,
reuse of a presigned link, bytes downloaded (B2 charges egress past three times what you store),
and retries inside the cloud SDK. R2 bills storage on the average of daily peaks, and a
provider's month may not be the UTC calendar month. Details: `docs/BACKEND_RUNBOOK.md` in
NexusCloud's `pool-guard` branch, "Free-tier guard".

### Keep the backups apart from the pool, and do not treat the pool as a backup

**The pool is not a backup.** It only grows and keeps no old versions of anything. A file in the
pool lives in one bucket at one provider (or is split over two), and **the nightly archive does
not contain it**: `backup.sh` collects only uploads stored on the VM (`storage_backend = 'local'`).
What the archive does hold is the database rows that point at pool files, and NexusCloud's own
database with its encrypted connection keys. That lets you reconnect after a loss of the VM, **not**
get back a bucket that was deleted, emptied or lost its key.

**Where the backups go.** Pool: R2 and B2, each capped at 55% (5.5 GB) by the guard, which leaves
4.5 GB of each account's free 10 GB. The backups are **full copies** and **the guard cannot see
them** (it counts only what NexusCloud itself sends). So:

- Put them in a **different bucket, with its own key**, as in [Backups](#backups), and preferably
  at a **different provider or account** from the pool. A second bucket in the same R2 or B2
  account protects against a mistake in one bucket or a leaked key, but **not against the
  account's free allowance**: both buckets draw on it.
- **Keep two or three copies, not seven.** In `/etc/coedit-backup.env`:
  `BACKUP_REMOTE_KEEP_DAYS='2'` and `BACKUP_REMOTE_KEEP_MIN='2'` (a nightly job then holds two,
  sometimes three; the newest two always stay). Each copy is the size of your data on the VM, so
  three copies of 1.5 GB fill the 4.5 GB the pool's cap leaves in a shared account, and three
  copies of the 4 GiB total cap would not fit.
- If they must share an account with a pool bucket anyway, **lower that provider's `stored_bytes`
  cap** in the limits file by what the copies take, and `dc up -d --no-build nexus-api nexus-worker
  nexus-beat` again.

### What is not verified here

- **Anything with a real R2 or B2 account.** That either accepts NexusCloud's requests and
  presigned URLs, counts operations or bills storage the way the guard does, or still has the free
  limits quoted above.
- **Whether bucket-scoped keys pass the `HeadBucket` check** made on connect. For R2, Cloudflare's
  page describes object read, write and list and does not mention it. For B2, Backblaze says
  `listAllBucketNames` is needed; [another project reports](https://github.com/nextcloud/server/issues/60791)
  `HeadBucket` failing with restricted keys without it. A
  [Cloudflare community thread](https://community.cloudflare.com/t/r2-object-read-write-tokens-fail-with-403-accessdenied-on-writes-admin-read-wr/928498)
  also reports bucket-scoped R2 tokens refused on writes. If yours is refused, do not use a wider key.
- The B2 lifecycle rule's effect through the S3 API, and the console labels above.
- **The internal link as deployed**: this compose file has never been started, so Coedit reaching
  `nexus-api:7575` by name on a Docker network has not been seen. The rule itself is tested with a
  fake resolver and no network. The [integration tests](NEXUSCLOUD_CONTRACT.md) use loopback,
  which this setting refuses, so they run with `NEXUSCLOUD_ALLOW_PRIVATE` instead.
- Start order after a reboot, and `up --wait` while the API waits for `nexus-api`.
- `nexus_admin.py` against NexusCloud in production mode; `connect-r2` and `connect-b2` against
  anything but a stub.
- The mount of `nexus-limits/` and the guard inside these containers.
- Coedit's startup check against a production-mode NexusCloud. It was run against two real builds
  on a scratch stack (the pin answers 401, `941e7c5` answers 404) and against stubs, not in this
  compose file. It cannot see that the guard is switched on (step 1).
- Memory and speed with every byte passing through the VM; files over 50 MB are refused by Coedit.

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

## Plan B: a home PC behind a Cloudflare Tunnel

The same compose file on your own computer, reached through a
[Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/):
`cloudflared` dials **out** to Cloudflare, so the router needs no port forwarding and the home
address is not published in DNS. **Nothing here has been run.** The tunnel commands are from
general knowledge of `cloudflared`: check them against Cloudflare's current documentation.

### Risks. Read them before choosing this

| Risk | What it means | What reduces it |
|---|---|---|
| **Home network exposure** | The tunnel hides your address; **it does not protect the application.** Anyone on the internet reaches Coedit on your PC. Containers with outbound access (`api`, the NexusCloud services) can reach **services running on the PC itself and other devices on your home network**: router, NAS, cameras, anything listening on all interfaces. A flaw in the app or a dependency becomes a foothold at home, on a computer that may hold your files, keys and other projects. | A **separate machine**, or at least a dedicated VM, on its own network segment or VLAN. Otherwise: firewall rules on the host that stop the `coedit-prod` networks from reaching the host and private address ranges (in Docker's `DOCKER-USER` chain, and the host's `INPUT` chain for the host itself; **none are provided or tested**), and no unauthenticated services listening on all interfaces. Never add `ports:`. |
| **Uptime** | The site is down whenever the PC sleeps, reboots, updates or hangs, your ISP drops, or `cloudflared` stops. No second machine takes over, and there is no guarantee from anyone. A heavy job of your own competes for memory and CPU (the stack may use up to 6.5 GB). | Turn off sleep; start Docker and `cloudflared` at boot; monitor from outside; tell users it is best effort. |
| **Power** | An outage takes the site down and can cut off writes in progress. Postgres is built to recover, but not from a failing disk or one that falsely reports data as written. After power returns the PC may stay off. | A UPS with clean shutdown; the firmware setting that powers on after an outage; off-VM backups (they matter **more** here); the restore rehearsal. |
| **Theft, damage, shared use** | Users' data sits on a PC at home. Anyone who can use Docker on it, or is root, can read everything, `.env` included. A clean-up command for other work (`docker system prune`, `docker volume prune`) can remove images, or volumes of a stopped stack. | Disk encryption; no other users; no volume pruning on this machine. |
| **Third parties** | Cloudflare ends the TLS connection, so **it can read all traffic**: passwords, session cookies, documents. Your ISP's terms may forbid running a public server, and Cloudflare's free plan has its own terms. | Say so in the privacy notice; read both sets of terms. |

### Setting it up

The compose project is `coedit-prod`, apart from a development stack (`coedit`) on the same PC.
**Never combine the two compose files**, and take care which directory a `docker compose`
command runs in. The root `docker-compose.yml`, `make up` and `make down` belong to development.

Follow [First deployment](#first-deployment) steps 4 to 8, skipping steps 1 to 3 (no cloud
firewall, VM or A record). Use a separate clone with its own freshly generated `.env`. In it:

```bash
PUBLISH_ADDR=127.0.0.1                      # nothing is published to your network
SITE_ADDRESS=http://coedit.example.com      # your host name; Caddy serves plain HTTP, no certificate
CADDY_TRUSTED_PROXIES=172.28.11.1/32        # the gateway of the "edge" network (EDGE_SUBNET)
# SITE_DOMAIN stays the bare host name: the browser still uses https:// and wss://
```

- Ports **80 and 443 on 127.0.0.1** must be free. If Compose reports that an address pool
  overlaps, change `EDGE_SUBNET` (and the trusted address to its `.1`) or `FRONT_SUBNET`.
- The images build natively on an x86 PC.

Then the tunnel, with a Cloudflare account and a domain on it (**you create these**; they involve
credentials this repository never handles). Install `cloudflared` from Cloudflare's instructions:

```bash
cloudflared tunnel login
cloudflared tunnel create coedit
cloudflared tunnel route dns coedit coedit.example.com
```

`/etc/cloudflared/config.yml` (keep the credentials file private):

```yaml
tunnel: <tunnel id>
credentials-file: /etc/cloudflared/<tunnel id>.json
ingress:
  - hostname: coedit.example.com
    service: http://127.0.0.1:80
  - service: http_status:404        # nothing else on this PC is reachable through the tunnel
```

```bash
sudo cloudflared service install
```

- **Add no other ingress rule** to this tunnel (no SSH, no other local service).
- In Cloudflare, turn on **Always Use HTTPS**, and add no caching rule for this host.
- Cloudflare's free plan limits a request body to
  [100 MB](https://developers.cloudflare.com/support/troubleshooting/http-status-codes/4xx-client-error/error-413/),
  above the 51 MiB limit here.

### Check these before anyone uses it

1. **Visitor addresses.** Caddy takes the address from
   [`CF-Connecting-IP`](https://developers.cloudflare.com/fundamentals/reference/http-headers/),
   only from `CADDY_TRUSTED_PROXIES`. **If that address is wrong, every visitor looks like one**:
   ten sign-up attempts would then block sign-up for everyone, and thirty sign-ins would block
   sign-in. Test it: from one network make 31 failed sign-ins with different addresses until you
   get "Too many attempts", then sign in from another network (a phone). It must work. Which
   address Caddy sees depends on how Docker forwards loopback ports; this was **not verified**.
   A program running on the PC itself can connect to 127.0.0.1 and claim any visitor address.
2. **Nothing else is open.** `ss -ltn` on the PC shows 80 and 443 on `127.0.0.1` only. From
   another device on your network, ports 80 and 443 of the PC do not answer. From outside, check
   that your **home public address** has no open port and the router forwards nothing.
3. `python3 deploy/prod/smoke_test.py https://coedit.example.com`, from another network. Its
   closed-port check then tests **Cloudflare's** servers, not your home: check 2 is the one that
   covers your PC.

Backups and restore work as on the VM. Adjust the paths in the cron file. Moving to a VM later
is a restore there, then pointing the host name at it. **To take the site offline at once:**
`sudo systemctl stop cloudflared`.

## What has not been verified

**Never run:** the consent dialogs (Fix mistakes and Ask workspace), the invite-code field and the disabled `/admin` in a browser;
the off-VM backup against a real bucket (R2, B2 or other) or through `docker compose exec api`;
any image build (either architecture); any container of this stack, so no
healthcheck, memory limit, network separation, restart policy or start order has been seen working
(including whether `up --wait` accepts the one-shot `nexus-migrate`);
Caddy as a running server, so certificates, redirects, `/sync` routing, the body
size caps and the client address behind the rate limit are untested; NexusCloud in production mode
with these settings; the backup and restore scripts through `docker compose exec`; the cron file.

**Needs real cloud access:** Terraform `validate`, `plan` and `apply` for both providers; the real
firewall behaviour; budgets and their mail; DNS and certificate issue; the OCI image's host
firewall; whether an A1 instance is available in your region; idle reclaim; real memory use and
speed on 2 vCPUs; Fix mistakes against any real provider (tests use fakes, so a current model may
wrap or cut its reply differently).

**What was checked:** `caddy validate` and `caddy fmt` on the Caddyfile (Caddy 2.11.9, VM and plan B
settings, in a one-off container with no network), and the route order, body-limit matchers and
trusted-proxy settings in the configuration Caddy generates from it: this shows it parses and is
wired as meant, **not** that requests behave; `docker compose config`, with each required value removed in turn
([test](../deploy/prod/tests/test_compose.py)); backend and
web tests (the API against a throwaway Postgres); the database init, backup and restore scripts
against a throwaway Postgres 16 on this machine's own copy of the tools
([test](../deploy/prod/tests/test_backup_restore.sh)); the smoke test against a stub server
([test](../deploy/prod/tests/test_smoke_test.py)); the off-VM archive, upload, retention and restore
against a **mock** bucket on this machine with the local gpg, with request signing matching AWS's
published examples ([test](../deploy/prod/tests/test_offsite.py)); a web production build with the deployment's
settings; the lockfile check above. A web production build with the console off prerenders `/admin` as 404.

## Council worker

By default the API process runs council and survey runs itself (`COUNCIL_EXECUTION=inline`). With
`COUNCIL_EXECUTION=worker` in `.env`, a run that needs no key typed into the request is left `queued`
and the `worker` service runs it: it claims the oldest queued run (any number of workers can share the
queue), rebuilds the seats from the creator's key vault, and holds a lease while it works.

- Runs that carry a key typed into the request (custom OpenAI-compatible seats, a stage seat) still run
  in the API process: such a key is used for that run only and is never stored, so a worker cannot have it.
- Needs `STORAGE_BACKEND=local`: the worker shares the `blobs` volume and gets no NexusCloud settings.
- A run no worker claims within 10 minutes (`WORKER_UNCLAIMED_SECONDS`) is failed with "No worker picked
  this run up", so a stopped worker shows. A worker that dies mid-run lets its lease lapse and the run is
  failed ("Interrupted by a server restart"); it is not resumed.
- Order of upgrade: migrate (0029), then API and worker. Scale with `docker compose up -d --scale worker=N`
  and `WORKER_CONCURRENCY` (runs per worker, default 4); each run holds a database connection only while
  it writes, but size `max_connections` for the extra processes.

# Storage contract and NexusCloud: test results

**What was tested:** Coedit's NexusCloud client against a real NexusCloud (branch `nexus-hardening`
at `941e7c5`; the build that ran was `96f3aec`, which differs only in one NexusCloud test file) running locally with MinIO as its only provider, on 2026-12-01. **No cloud account,
cloud credential or deployment was involved.** MinIO stands in for AWS S3, so nothing here says
how any real cloud behaves.

## The contract

[`backend/app/services/storage_contract.py`](../backend/app/services/storage_contract.py) holds
the semantics. It adds `list`, `quota` and `share_link`, and four named errors
(`StoragePermissionDenied`, `StorageUnavailable`, `StorageQuotaExceeded`, `StorageUnsupported`),
all kinds of the existing `StorageError`.

- `StorageBackend` and the local backend are unchanged. **No route calls the new operations.**
- Quota is labelled: `measured=False` (so `estimated` is true) for NexusCloud, whatever else its
  reply says.

## Signing in: an API key

`NEXUSCLOUD_TOKEN` should hold a NexusCloud API key (`nct_…`) with the scopes `storage:read`,
`storage:write` and `storage:delete`. Make it in NexusCloud with a login token
(`POST /api/v1/api-keys`); it is shown once. **Keys always expire, after a year at most**, so
put the renewal in a calendar. Nothing in Coedit warns before expiry: storage then answers
"unavailable" to users. This needs `nexus-hardening` or later, which NexusCloud's `dev` now contains
(as of 2026-12-02). Each key has a rate limit (600 a minute unless set otherwise); over it, Coedit reports
storage as unavailable.

The tests now make a key for each test user and run NexusCloud with its normal 15-minute
login-token lifetime.

## How it was run

Commands and addresses: [`deploy/nexus-integration/README.md`](../deploy/nexus-integration/README.md).
Tests: `backend/tests/storage_contract/`. Two drivers run the same 21 cases: a local fake (the
reference) and NexusCloud. **The 21 cases and the fake are unchanged since the first round**;
the NexusCloud driver now uses API keys.

## Results

**Fake: 21 of 21. NexusCloud: 20 passed, 1 failed** (before the test below was changed to expect the refusal; not re-run on the stack), the same in three runs. In the first round
(NexusCloud `dev`) it was 17 and 4. The failure is not marked as expected. Without the stack the
NexusCloud cases are skipped.

| Case (`test_…`) | First round | Now | What changed it |
|---|---|---|---|
| `small_object_round_trips_byte_exact` | pass | pass | |
| `empty_object_round_trips` | fail | pass | **Coedit only** (marker key, below) |
| `large_stream_round_trips_without_holding_it_in_memory` (256 MiB) | pass | pass | |
| `put_over_the_limit_leaves_nothing` | pass | pass | |
| `list_names_exactly_the_stored_objects` | pass | pass | |
| `quota_follows_puts_and_deletes` | pass | pass, **as an estimate** | |
| `put_without_room_is_quota_exceeded` | pass | pass (room used up by a reservation) | |
| `delete_removes_and_is_idempotent` | pass | pass | |
| `bad_credential_is_denied_on_every_operation` | pass | pass (now a never-issued API key) | |
| `another_tenant_cannot_read_share_list_or_delete` | pass | pass | |
| `share_link_works_without_credentials_and_states_its_expiry` | pass | pass | |
| `share_link_stops_working_after_a_short_expiry` | fail | pass, **as a refusal** | test now asserts NexusCloud refuses a 3 s link (see below) |
| `share_link_cannot_be_extended_by_editing_it` | pass | pass | |
| `share_link_stops_working_after_delete` | pass | pass | |
| `share_link_for_a_missing_object_is_missing` | pass | pass | |
| `provider_down_put_is_unavailable_and_leaves_nothing` | pass | pass (see backoff, below) | |
| `provider_down_get_is_unavailable_not_missing` | pass | pass | |
| `provider_down_delete_fails_and_a_later_success_means_gone` | fail | pass | **NexusCloud:** delete retries |
| `one_broken_provider_put_goes_to_the_next` | fail | pass | **Both:** NexusCloud's connection health and Coedit's report-and-retry |
| `concurrent_uploads_all_round_trip` (12 at once) | pass | pass | |
| `errors_carry_only_a_status` | pass | pass | |

### The remaining failure: short share links

`StorageUnsupported: storage backend error (status none)`. **The shortest lifetime NexusCloud
offers is 3600 seconds, and that is the minimum ttl the client accepts.** Asked for less, it
refuses rather than hand out a longer link. Enforcing a shorter expiry inside Coedit would need
Coedit to serve shared files through a new public route of its own. That was not built: no
Coedit feature shares storage links today. A shared link also cannot be revoked except by
deleting the file.

### Passes that need a caveat

- **Empty files** pass because Coedit never sends them to NexusCloud, which still refuses a size
  of zero. The key is `empty-` and 32 hex characters, and exists only in Coedit's records. Such
  a file is not in `list()`, has no share link, takes no quota, and `get()` of a deleted one
  still returns zero bytes: Coedit's database is what says it is gone. Any caller with the
  marker also gets zero bytes; there is nothing else to protect.
- **A broken provider** is not detected when the upload URL is made. The first PUT fails, Coedit
  reports it and asks once more, and NexusCloud then offers another connection.
- **Backoff affects one-connection setups.** After a failed upload, NexusCloud leaves that
  connection out of new uploads for 30 s, doubling to 900 s until an upload is confirmed. With
  only one connection, uploads are refused during that wait **even if the provider is already
  back**. No contract case uploads right after restoring the provider, so none shows this.
- **Quota** is the published free-tier size minus NexusCloud's records.
- **Streaming:** the client's memory stays flat, but `put` writes the whole object to a
  temporary file first, because NexusCloud needs the size before it issues a URL.
- **Permission denial** on another tenant's file shows as "missing".
- **List** returns only objects stored under the fixed name `coedit-blob`. Two Coedit
  installations on one NexusCloud account would see each other's objects. It is not paged.

### API key checks (not among the 21)

`test_api_keys_stack.py`, real stack only, 4 passed in one run: each scope allows only its own
operations; a revoked key is refused at once; a key over its limit reads as unavailable; and no
key or login token from the run appeared in NexusCloud's API log. Key expiry is tested in
NexusCloud's own tests, not here.

### The real one-hour expiry (measured in the first round, not repeated)

One real download link was minted through NexusCloud and fetched three times, with no credential:

| When | Result |
|---|---|
| At once | 200, bytes identical |
| After 3570 s | 200 |
| After 3670 s | **403**, and the reply said the link had expired |

NexusCloud only chooses the lifetime (`X-Amz-Expires=3600`). **MinIO enforced it**; this does not
show how AWS or any other provider behaves. It was one link and one run, made by a throwaway
script that is not part of the suite.

## What still limits real use

1. API keys expire (a year at most), with no warning in Coedit and no automatic rotation.
2. (Resolved: `nexus-hardening` is in NexusCloud's `dev`, checked 2026-12-02.)
3. With one connection, one failed upload blocks new uploads for at least 30 seconds.
4. No share link shorter than an hour, and no revoking one.

## Not verified

- Any real cloud provider, deployment, TLS, or presigned URL to a public host.
- NexusCloud's R2, B2, IBM, Azure, GCP and Oracle code: only its `aws` provider ran.
- Objects above 256 MiB; long or heavy load; multipart; concurrent deletes.
- Coedit's own upload and download routes against this real NexusCloud (they are covered with
  canned replies), and any browser use.
- NexusCloud's scheduled tasks running from its scheduler (no worker runs in the scratch stack).
- These cases in CI: the workflow does not start the stack.

# Storage contract and NexusCloud: test results

**What was tested:** Coedit's NexusCloud client against a real NexusCloud (`dev` at `e0a8ead`,
unchanged) running locally with MinIO as its only provider, on 2026-12-01. **No cloud account,
cloud credential or deployment was involved.** MinIO stands in for AWS S3, so nothing here says
how any real cloud behaves.

## The contract

[`backend/app/services/storage_contract.py`](../backend/app/services/storage_contract.py) holds
the semantics. It adds `list`, `quota` and `share_link`, and four named errors
(`StoragePermissionDenied`, `StorageUnavailable`, `StorageQuotaExceeded`, `StorageUnsupported`),
all kinds of the existing `StorageError`.

- `StorageBackend` and the local backend are unchanged. **No route calls the new operations.**
- The NexusCloud client changed in one visible way: some failures are now a named subclass. An
  empty upload and a transport failure were already errors.

## How it was run

Commands and addresses: [`deploy/nexus-integration/README.md`](../deploy/nexus-integration/README.md).
Tests: `backend/tests/storage_contract/`. NexusCloud needed **no code change**: it refuses custom
endpoints on a connection, but boto3 reads `AWS_ENDPOINT_URL_S3` itself.

Two drivers run the same 21 cases: a local fake (the reference) and NexusCloud.

## Results

**Fake: 21 of 21 passed. NexusCloud: 17 passed, 4 failed.** The same result in three runs. The
failures are real differences and are not marked as expected, so the suite is red when run
against NexusCloud. Without the stack the NexusCloud cases are skipped.

Before the client was extended, the same suite against NexusCloud was 2 passed and 19 failed (the
two: a small and a 256 MiB round trip). That was the first run of the earlier client against a
real NexusCloud that is recorded here.

| Case (`test_…`) | Fake | NexusCloud |
|---|---|---|
| `small_object_round_trips_byte_exact` | pass | pass |
| `empty_object_round_trips` | pass | **FAIL** |
| `large_stream_round_trips_without_holding_it_in_memory` (256 MiB real, 128 MiB fake) | pass | pass: client Python peak 11.3 MiB |
| `put_over_the_limit_leaves_nothing` | pass | pass |
| `list_names_exactly_the_stored_objects` | pass | pass |
| `quota_follows_puts_and_deletes` | pass | pass, **as an estimate** (see below) |
| `put_without_room_is_quota_exceeded` | pass | pass (room used up by a reservation, not by 5 GiB of data) |
| `delete_removes_and_is_idempotent` | pass | pass |
| `bad_credential_is_denied_on_every_operation` | pass | pass |
| `another_tenant_cannot_read_share_list_or_delete` | pass | pass |
| `share_link_works_without_credentials_and_states_its_expiry` | pass | pass |
| `share_link_stops_working_after_a_short_expiry` | pass | **FAIL** |
| `share_link_cannot_be_extended_by_editing_it` | pass | pass |
| `share_link_stops_working_after_delete` | pass | pass |
| `share_link_for_a_missing_object_is_missing` | pass | pass |
| `provider_down_put_is_unavailable_and_leaves_nothing` | pass | pass |
| `provider_down_get_is_unavailable_not_missing` | pass | pass |
| `provider_down_delete_fails_and_a_later_success_means_gone` | pass | **FAIL** |
| `one_broken_provider_put_goes_to_the_next` | pass | **FAIL** |
| `concurrent_uploads_all_round_trip` (12 at once, about 1 MiB each) | pass | pass |
| `errors_carry_only_a_status` | pass | pass |

### The four failures, exactly

1. **Empty object:** `StorageUnsupported: storage backend error (status none)`, raised by the
   client before sending anything. NexusCloud requires `size_bytes` above 0 (from its schema).
2. **Short share link** (3 s asked): `StorageUnsupported: storage backend error (status none)`.
   NexusCloud's download URL lasts 3600 s and takes no lifetime. The client refuses to hand out a
   longer link than asked for.
3. **Delete after an outage:** `AssertionError: delete reported success; object remains` /
   `assert 1 == 0`. With MinIO stopped, delete raised `StorageUnavailable` (502). After MinIO
   came back, the retry returned success, because NexusCloud answers 404 for a file it is still
   deleting. Checked separately: after the retry the bucket still held 1 object, nothing was
   listed, and quota still counted its 8 bytes. **One cleanup pass run by hand removed it** and
   quota returned to 0. NexusCloud schedules that pass every 5 minutes; the scratch stack runs no
   worker. **Coedit cannot tell the two 404s apart.**
4. **One broken provider:** `StorageUnavailable: storage backend error (status 404)`. With two
   connections, the bucket of the one the router preferred was deleted. NexusCloud still issued an
   upload URL for it, the PUT got 404, and nothing tried the healthy one. NexusCloud's API takes no
   connection choice or exclusion, so the client cannot route around it.

For a provider that is wholly down, the passing cases show a clear `StorageUnavailable`.

### Passing results that need a caveat

- **Quota** is NexusCloud's estimate (the provider's published free-tier size minus NexusCloud's
  own records), reported with `measured=False`. It follows NexusCloud's uploads. It was not
  tested against data written to the bucket by anything else, which by its design it cannot see.
- **Streaming:** the client's memory stays flat, but `put` **writes the whole object to a
  temporary file first**, because NexusCloud needs the size before it issues a URL. The 11.3 MiB
  figure is Python allocations in the client (`tracemalloc`), not process or server memory.
- **Share links** are NexusCloud's presigned URLs. Anyone holding one can read the object until it
  expires. NexusCloud has no way to revoke a link short of deleting the object.
- **One-hour expiry:** see below.
- **Permission denial** on another tenant's file shows as "missing".
- **List** returns only objects this client stored, matched by the fixed name `coedit-blob`. Two
  Coedit installations sharing one NexusCloud account would see each other's objects. NexusCloud's
  list is not paged.

### The real one-hour expiry

One real download link was minted through NexusCloud and fetched three times, with no credential:

| When | Result |
|---|---|
| At once | 200, bytes identical |
| After 3570 s | 200 |
| After 3670 s | **403**, and the reply said the link had expired |

NexusCloud only chooses the lifetime (`X-Amz-Expires=3600`). **MinIO enforced it**; this does not
show how AWS or any other provider behaves. It was one link and one run, made by a throwaway
script that is not part of the suite.

## What stops real use today

1. **No service credential.** NexusCloud issues only user access tokens (15 minutes by default),
   so a configured `NEXUSCLOUD_TOKEN` stops working. The tests raise the lifetime to 120 minutes
   and log in as throwaway users.
2. Empty files cannot be stored.
3. A retried delete can report success early.
4. No failover between providers.

## Not verified

- Any real cloud provider, deployment, TLS, or presigned URL to a public host.
- NexusCloud's R2, B2, IBM, Azure, GCP and Oracle code: only its `aws` provider ran.
- Objects above 256 MiB; long or heavy load; multipart; concurrent deletes.
- Coedit's own upload and download routes against this real NexusCloud (they are covered with a
  stub), and any browser use.
- NexusCloud's cleanup worker running on its schedule.
- These cases in CI: the workflow does not start the stack.

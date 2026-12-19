# Google Drive storage (per user)

A user can connect their own Google Drive and keep new uploaded files there instead of on the
server. NexusCloud and the local volume work as before. **Status: the code is tested only against
a fake Drive (`backend/tests/storage_contract/fake_drive.py`). It has never run against real
Google.** The settings page is not built yet; the API below is.

## Turning it on
Set `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` and `GOOGLE_OAUTH_REDIRECT_URI`
(`https://<api host>/api/storage/gdrive/callback`, registered on the OAuth client). Without all
three the feature is off. The consent screen must be **In production**: in "Testing" Google expires
refresh tokens after 7 days. Scope requested: `drive.file` (Coedit sees only files it created) plus
`openid email`.

## API (all need a signed-in user)
| Call | What it does |
|---|---|
| `GET /api/storage/gdrive` | availability, connected account, status (`ok` / `needs_reconnect`), choice, versions held in Drive |
| `POST /api/storage/gdrive/connect` | returns the Google consent URL (PKCE, single-use state) |
| `GET /api/storage/gdrive/callback` | Google returns here; redirects to `<WEB_ORIGIN>/settings?gdrive=<result>` |
| `PUT /api/storage/gdrive/preference` | `{"enabled": true}`: new files you own go to your Drive |
| `POST /api/storage/gdrive/move-back` | moves up to 20 versions back to server storage; repeat until `remaining` is 0 |
| `DELETE /api/storage/gdrive` | revokes at Google and forgets the token; refused while versions are still in Drive |

## Rules
- **The file owner's Drive holds the file.** A new version uploaded by an editor goes to the owner's
  Drive if the owner chose it. Generated files (council output) stay on the server.
- A chosen Drive that needs reconnecting **refuses uploads** (409); it never falls back quietly.
- Drive bytes do not count against the server's per-user or total quota; they use the owner's Google
  space. Files are in a "Coedit" folder under the name `coedit-blob`.
- Downloads always go through Coedit (permission checks); Drive links are never shared, because they
  cannot expire. `share_link` is unsupported for Drive.
- Refresh tokens are AES-GCM encrypted with `KEY_ENCRYPTION_KEY`, bound to user and kind.

## Limits and unknowns
- If the user trashes or deletes a Coedit file in Drive, that version reads as missing.
- Revoking Coedit in the Google account is noticed only on the next call (then `needs_reconnect`).
- Google caps (about 750 GB/day upload per user, API rate limits) are not tested.
- Google can read the bytes; this is not end-to-end encrypted.

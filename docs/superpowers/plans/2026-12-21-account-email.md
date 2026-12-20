# Account email: verification, password reset, account settings: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Unverified accounts cannot create or share; a user can reset a forgotten password and change name, password and email, all by email links.

**Architecture:** A `Mailer` interface (SMTP via stdlib, in-memory outbox for tests) sends mails; a hashed single-use `email_tokens` table backs verify / reset / change links; a `verified_user` dependency guards creating routes; the web app gets four pages and three Settings sections.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic, Pydantic v2, argon2 (existing), stdlib `smtplib`; Next.js 16 / React 19, TanStack Query, vitest; Playwright (`e2e/`).

**Spec:** `docs/superpowers/specs/2026-12-21-account-email-design.md`

## Global Constraints
- No new dependency (stdlib `smtplib`, `hashlib`, `secrets`). The e2e mail sink is stdlib too.
- Tokens: 32 random bytes (`secrets.token_urlsafe(32)`), only SHA-256 stored, compared with `hmac.compare_digest`; lifetimes verify 24 h, reset 1 h, change 24 h; a new token of a kind cancels the user's open ones.
- `users.email_verified_at` backfilled to `now()` for every existing row (nobody is locked out).
- `REQUIRE_VERIFIED_EMAIL` defaults on when `APP_ENV=production`, off in development; `MAIL_BACKEND` is `smtp` | `outbox`; production with `REGISTRATION=open` and `MAIL_BACKEND=outbox` fails at start-up.
- Never log a token, a link, or `str(exc)` of a mail error (class name only). SMTP password is `SecretStr`. No user-supplied text in mail headers (fixed subjects).
- AGENTS.md: every mutating route has a row in `MUTATING` (workspace-scoped) or `EXEMPT` (auth routes, with a reason) in `backend/tests/test_permissions.py`; 422 bodies never echo input; CSRF header on mutating requests; `make test`, `make lint`, `make e2e` green; one commit per green gate.
- Web: token pages must not leak the token (Referer): remove it from the URL with `history.replaceState` after reading; never echo whether an address exists.

## Review Focus
1. **Replay and concurrency:** a token used twice, or two requests racing on one token, succeeds once (single `UPDATE ... WHERE used_at IS NULL AND expires_at > now() RETURNING`).
2. **Expired, wrong-kind and cancelled tokens:** a verify token cannot reset a password; an older token stops working when a new one is issued.
3. **No account enumeration:** `forgot` answers identically for known and unknown addresses; `email/change` to an already-registered address answers 202 and sends nothing.
4. **Reset ends every session:** browser cookies and mobile device sessions stop working after reset and after password change; this browser stays signed in after a change.
5. **Guard coverage:** every creating route refuses an unverified user with 403, while reading, signing out and the verification routes still work; bearer (mobile) users are guarded the same way.

---

### Task 1: Mail service and settings

**Files:**
- Create: `backend/app/services/mail.py`, `backend/tests/test_mail.py`
- Modify: `backend/app/config.py`, `.env.example`

**Interfaces:**
- Produces: `class Mail(BaseModel)`: `to: str`, `subject: str`, `text: str`. `class Mailer(Protocol)`: `async def send(self, mail: Mail) -> None`. `class OutboxMailer` with `sent: list[Mail]` and `clear()`. `class SmtpMailer(Mailer)`. `def get_mailer() -> Mailer` (process-wide, `lru_cache`; overridable in tests via `app.dependency_overrides` is not needed: tests read `get_mailer().sent`). Settings: `mail_backend: Literal["smtp","outbox"] = "outbox"`, `smtp_host: str = ""`, `smtp_port: int = 587`, `smtp_username: str = ""`, `smtp_password: SecretStr`, `smtp_starttls: bool = True` (off only for a local mail sink), `mail_from: str = ""`, `require_verified_email: bool` (default `app_env == "production"`).

- [ ] **Step 1: Write failing tests** in `test_mail.py`: `test_outbox_records_mails_in_order`; `test_smtp_mailer_uses_starttls_login_and_sends_one_message` (monkeypatch `smtplib.SMTP` with a recording fake; assert `starttls()` before `login(user, password)` (and no `starttls()` when `smtp_starttls=False`), one `send_message`, `From` equals `MAIL_FROM`, `To` and the fixed subject set); `test_smtp_error_is_logged_by_class_only_and_does_not_raise_the_password` (fake raises `smtplib.SMTPAuthenticationError(535, b"secret-pw")`; `caplog` must not contain `secret-pw`; `send` raises `MailError`); `test_production_with_open_registration_requires_smtp` (building `Settings(app_env="production", registration="open", mail_backend="outbox", ...)` raises `ValidationError` naming `MAIL_BACKEND`).
- [ ] **Step 2: Run** `cd backend && uv run pytest -q tests/test_mail.py`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `mail.py` as above; `SmtpMailer.send` builds an `EmailMessage` and runs the blocking `smtplib.SMTP(host, port, timeout=10)` calls in `asyncio.to_thread`; wraps any `OSError`/`smtplib.SMTPException` in `class MailError(Exception)` after logging `type(exc).__name__` only. Add the settings and the production validator to `config.py` (same style as the existing `@model_validator`s); document each in `.env.example`.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat(mail): SMTP and outbox mailers, mail settings`.

### Task 2: Token storage and verified flag

**Files:**
- Create: `backend/alembic/versions/0032_email_tokens.py`, `backend/app/services/email_tokens.py`, `backend/tests/test_email_tokens.py`
- Modify: `backend/app/models.py`

**Interfaces:**
- Consumes: `User`, `get_settings`.
- Produces: model `EmailToken(id, user_id FK users ON DELETE CASCADE, kind: Literal["verify","reset","change"], token_hash: bytes unique, new_email: str|None, expires_at, used_at|None, created_at)`; `User.email_verified_at: datetime|None`. `async def issue(db, user_id: UUID, kind: str, *, new_email: str | None = None) -> str` (returns the raw token, cancels the user's open tokens of that kind by setting `used_at`, commits). `async def consume(db, raw: str, kind: str) -> EmailToken | None` (atomic single-use; returns the row or `None` for unknown, wrong kind, used or expired). `TTL = {"verify": 24h, "reset": 1h, "change": 24h}`.

- [ ] **Step 1: Write failing tests**: `test_consume_returns_row_once` (second `consume` is `None`); `test_wrong_kind_expired_and_unknown_are_none` (freeze time by writing `expires_at` in the past); `test_new_token_cancels_older_of_same_kind_only`; `test_only_the_hash_is_stored` (raw token not in any column); `test_two_concurrent_consumes_yield_one_winner` (`asyncio.gather` of two sessions); `test_backfill_marks_existing_users_verified` (run migration upgrade on a row inserted at revision 0031 via the existing alembic test helper, or assert the migration SQL sets `now()` where null).
- [ ] **Step 2: Run** `uv run pytest -q tests/test_email_tokens.py`. Expected: FAIL.
- [ ] **Step 3: Implement** the migration (add `users.email_verified_at`, `UPDATE users SET email_verified_at = now()`, create `email_tokens` with index on `user_id`; downgrade drops both; header comment states the backfill), the model, and the service. `consume` is one `UPDATE email_tokens SET used_at = now() WHERE token_hash = :h AND kind = :k AND used_at IS NULL AND expires_at > now() RETURNING *`.
- [ ] **Step 4: Run** the tests, then `TEST_AS_APP_ROLE=1 uv run pytest -q tests/test_email_tokens.py` (the app role must be able to use the new table). Expected: PASS both.
- [ ] **Step 5: Commit** `feat(auth): email_tokens table, users.email_verified_at, token service`.

### Task 3: Email verification and the guard

**Files:**
- Create: `backend/tests/test_email_verification.py`
- Modify: `backend/app/routers/auth.py`, `backend/app/deps.py`, `backend/app/routers/{workspaces,files,folders,blobs,council,rag,fix,storage_connections}.py`, `backend/tests/test_permissions.py`, `backend/tests/conftest.py`

**Interfaces:**
- Consumes: Task 1 `get_mailer`, Task 2 `issue`/`consume`.
- Produces: `async def verified_user(user: CurrentUser) -> User` and `VerifiedUser = Annotated[User, Depends(verified_user)]` in `deps.py` (403 `"Verify your email first"` when `require_verified_email` and `email_verified_at is None`). `UserOut.email_verified: bool`. Routes: `POST /api/auth/verify/resend` (CurrentUser; 204; rate limited per address; 204 and no mail when already verified), `POST /api/auth/verify` (body `{token}`; 204; 400 `"This link is invalid or has expired"`). `register` sends the verify mail (link `{web_origin}/verify?token=...`) and stays 201 even if the mailer fails. `conftest.register()` unchanged (tests default to `require_verified_email=False`).

- [ ] **Step 1: Write failing tests**: `test_register_sends_one_verify_mail_with_a_link`; `test_verify_marks_user_and_token_is_single_use`; `test_resend_cancels_the_old_link`; `test_resend_is_rate_limited`; `test_unverified_is_blocked_from_every_creating_route` (parametrized over the guarded list below with `require_verified_email=True` via `monkeypatch.setattr(get_settings(), ...)`: 403 body `Verify your email first`); `test_verified_user_passes_the_same_routes`; `test_unverified_can_still_read_logout_and_verify`; `test_bearer_session_is_guarded_like_a_cookie_session`; `test_register_survives_a_mail_failure`. Guarded list: `POST /api/workspaces`, `POST /api/workspaces/{id}/files`, `POST /api/workspaces/{id}/folders`, `POST /api/files/upload`, `POST /api/files/{id}/versions`, `POST /api/workspaces/{id}/members`, council run, `POST /api/workspaces/{id}/ask`, `POST /api/files/{id}/fix`, `POST /api/storage/connect`.
- [ ] **Step 2: Run** `uv run pytest -q tests/test_email_verification.py`. Expected: FAIL.
- [ ] **Step 3: Implement** the dependency, swap `CurrentUser` for `VerifiedUser` on exactly the guarded routes, add the two routes and the mail on register, add `email_verified` to `UserOut`. Add `EXEMPT` rows for both new routes with reasons ("own account only", "token is the credential").
- [ ] **Step 4: Run** `uv run pytest -q tests/test_email_verification.py tests/test_permissions.py`. Expected: PASS (including `test_every_mutating_route_is_listed`).
- [ ] **Step 5: Commit** `feat(auth): verify email, block unverified users from creating or sharing`.

### Task 4: Forgot and reset password

**Files:**
- Create: `backend/tests/test_password_reset.py`
- Modify: `backend/app/routers/auth.py`, `backend/tests/test_permissions.py`

**Interfaces:**
- Consumes: `issue`, `consume`, `get_mailer`, `hash_password`, `User.session_version`, `DeviceSession`.
- Produces: `POST /api/auth/password/forgot` (body `{email}`; always 202 `{}`; mails `{web_origin}/reset-password?token=...` only if the address exists; rate limited like login); `POST /api/auth/password/reset` (body `{token, password}` min length 8; 204; marks `email_verified_at` if null; bumps `session_version`; revokes the user's `DeviceSession`s; 400 for a bad token).

- [ ] **Step 1: Write failing tests**: `test_forgot_answers_identically_for_known_and_unknown` (same status and body; only the known one is in the outbox); `test_reset_changes_the_password_and_logs_in_with_it`; `test_reset_token_is_single_use_and_expires`; `test_verify_token_cannot_reset_a_password`; `test_reset_signs_out_cookies_and_devices` (old cookie gets 401 on `/api/auth/me`; mobile access token refused); `test_reset_marks_the_address_verified`; `test_forgot_is_rate_limited_per_address_and_ip`; `test_short_password_is_422_without_echo`.
- [ ] **Step 2: Run** `uv run pytest -q tests/test_password_reset.py`. Expected: FAIL.
- [ ] **Step 3: Implement** both routes in `auth.py`; for unknown addresses still call `hash_password("x")` so the timing class matches. Add `EXEMPT` rows (public / token is the credential).
- [ ] **Step 4: Run** `uv run pytest -q tests/test_password_reset.py tests/test_permissions.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(auth): password reset by email`.

### Task 5: Account changes

**Files:**
- Create: `backend/tests/test_account_changes.py`
- Modify: `backend/app/routers/auth.py`, `backend/tests/test_permissions.py`

**Interfaces:**
- Produces (all `CurrentUser`): `PATCH /api/auth/me` body `{display_name}` (1-80 chars) returns `UserOut`; `POST /api/auth/password/change` body `{current_password, new_password}` (204; wrong current password 400 `"Current password is wrong"`; bumps `session_version`, revokes devices, re-issues this browser's cookie); `POST /api/auth/email/change` body `{new_email, current_password}` (202 `{}`; mails the new address a `{web_origin}/confirm-email?token=...` link; same answer and no mail if the address is taken); `POST /api/auth/email/confirm` body `{token}` (204; sets `email`, `email_verified_at = now()`, bumps `session_version`; 409 if the address was taken in the meantime).

- [ ] **Step 1: Write failing tests**: `test_rename_updates_the_display_name`; `test_password_change_needs_the_current_password`; `test_password_change_signs_out_other_sessions_but_not_this_one`; `test_email_change_does_nothing_until_confirmed` (login with the old email still works, `/me` unchanged); `test_email_change_to_a_taken_address_looks_the_same_and_sends_nothing`; `test_confirm_switches_email_and_is_single_use`; `test_confirm_conflict_when_address_taken_since` (409); `test_email_change_wrong_password_is_400`.
- [ ] **Step 2: Run** `uv run pytest -q tests/test_account_changes.py`. Expected: FAIL.
- [ ] **Step 3: Implement** the four routes. A pending change is the open `change` token's `new_email`. Add `EXEMPT` rows ("own account only").
- [ ] **Step 4: Run** `uv run pytest -q tests/test_account_changes.py tests/test_permissions.py`, then the whole backend suite with `make test-backend` and `TEST_AS_APP_ROLE=1 uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(auth): change name, password and email`.

### Task 6: Web pages, banner and Settings

**Files:**
- Create: `frontend/src/components/auth/{forgot-form,reset-form,token-page}.tsx`, `frontend/src/app/(auth)/{forgot-password,reset-password,verify,confirm-email}/page.tsx`, `frontend/src/components/app/verify-banner.tsx`, `frontend/src/components/settings/{profile,password,email}-section.tsx`, matching `*.test.ts` files
- Modify: `frontend/src/api/auth.ts`, `frontend/src/components/auth/auth-form.tsx` (a "Forgot password?" link on login), `frontend/src/app/app/layout.tsx` (banner), `frontend/src/app/app/settings/page.tsx` (replace the "isn't available yet" text)

**Interfaces:**
- Consumes: Task 3-5 routes. `useMe()` data gains `email_verified: boolean`.
- Produces hooks in `src/api/auth.ts` (typed, no `any`): `useVerifyEmail()`, `useResendVerification()`, `useForgotPassword()`, `useResetPassword()`, `useUpdateProfile()`, `useChangePassword()`, `useRequestEmailChange()`, `useConfirmEmail()`.

- [ ] **Step 1: Write failing tests** (jsdom, as `members-panel.test.ts`): `verify-banner` shows only when `email_verified` is false and calls resend; `forgot-form` shows the same confirmation text for any outcome and never the address back as a claim of existence; `token-page` reads `?token=`, calls the hook once, then `history.replaceState` removes the token from the URL; `password-section` blocks submit when the new password is under 8 characters; `profile-section` and `email-section` render and call their hooks.
- [ ] **Step 2: Run** `cd frontend && pnpm exec vitest run src/components`. Expected: FAIL.
- [ ] **Step 3: Implement** the pages with the existing `Input`/`Button`/`Label` components and `sonner` toasts; no emojis; copy: reset requested "If that address has an account, we've sent a link."
- [ ] **Step 4: Run** `pnpm test && pnpm lint && pnpm exec tsc --noEmit && pnpm build`. Expected: all green.
- [ ] **Step 5: Commit** `feat(web): verify, forgot and reset pages, verification banner, account settings`.

### Task 7: End-to-end, mail sink and docs

**Files:**
- Create: `e2e/mailsink.py`, `e2e/tests/account.spec.ts`
- Modify: `e2e/docker-compose.e2e.yml`, `e2e/make_env.py`, `e2e/run.sh`, `README.md`, `docs/DEPLOY.md`, `docs/SCALE_AUDIT.md` (G15), `AGENTS.md`

**Interfaces:**
- Produces: `mailsink.py`: stdlib `asyncio` SMTP sink on port 2525 that keeps messages in memory and serves `GET /messages?to=<addr>` (JSON `[{to, subject, text}]`) on port 2526; run as a compose service `mailsink` (python:3.12-alpine, the file mounted) with the API configured `MAIL_BACKEND=smtp`, `SMTP_HOST=mailsink`, `SMTP_PORT=2525`, `REQUIRE_VERIFIED_EMAIL=1` in `.env.e2e`. The sink advertises no STARTTLS, so the e2e env sets `SMTP_STARTTLS=0` (defined in Task 1; production validation rejects it when `APP_ENV=production`).

- [ ] **Step 1: Write the spec** `account.spec.ts`: `sign up, see the banner, get blocked from creating a workspace, follow the mailed link, then create one`; `forgot password mails a link, reset works, old session is signed out, new password signs in`; `change email needs confirmation`; `reset link cannot be used twice`.
- [ ] **Step 2: Run** `e2e/run.sh account`. Expected: FAIL until the sink and settings exist.
- [ ] **Step 3: Implement** the sink, compose wiring and env; update `e2e/tests/helpers.ts` so existing specs that register users via the API verify them first through the sink (or the e2e env sets `REQUIRE_VERIFIED_EMAIL=0` for them: pick the former so the guard is exercised).
- [ ] **Step 4: Run** `make e2e` and `make lint`. Expected: all specs pass.
- [ ] **Step 5: Docs and commit.** README: mail settings table and "verified email" behaviour; DEPLOY.md: SMTP provider setup, SPF/DKIM/DMARC checklist, how to test delivery; SCALE_AUDIT G15 marked done with the caveat that real delivery was not tested; AGENTS.md: the `verified_user` convention and `make e2e`. Commit `feat(auth): e2e for account email flows; docs`.

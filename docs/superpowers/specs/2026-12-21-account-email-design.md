# Account email: verification, password reset, account settings

Approved by the owner in conversation on 2026-12-21 ("block unverified users and go ahead").

## Intent
Registration can only be opened to the public if an address is proven to belong to the person who
signed up and a forgotten password can be recovered. Today sign-up trusts any address, nothing sends
mail, and Settings says changing name, email or password "isn't available yet". This is step 6 of the
launch-readiness review (`docs/SCALE_AUDIT.md` gap G15).

## Goals
- A new account must verify its email before it can create or share anything.
- A user can reset a forgotten password by email.
- A user can change display name, password and email in Settings.
- Works with any SMTP provider; testable with no provider.

## Non-goals
Social login, MFA, magic-link sign-in, marketing mail, mail templates in several languages, a bounce or
complaint webhook, an admin UI for users. The admin console stays "Preview".

## Anti-goals (would make it a failure)
Revealing whether an address has an account; a token that works twice or never expires; a token or link
in a production log; a reset that leaves old sessions alive; a change of email that takes effect before
the new address is confirmed.

## Approaches considered
1. **Plain SMTP via the standard library (chosen).** No new dependency, any provider, one sender
   class behind an interface. Cost: no provider-specific features (templates, webhooks).
2. A provider SDK (SES, Postmark, Resend). Better analytics, but ties the product to one vendor and adds
   a dependency (README note required).
3. Passwordless magic links only. Removes the reset flow but changes sign-in for everyone: out of scope.

## Design
**Mail.** `app/services/mail.py`: `Mailer` interface; `SmtpMailer` (stdlib `smtplib`, STARTTLS, run in a
thread); `OutboxMailer` for tests and `APP_ENV=development`. Settings: `MAIL_BACKEND` (`smtp` | `outbox`),
`SMTP_HOST/PORT/USERNAME/PASSWORD/FROM`. In production `smtp` is required when registration is open;
missing settings fail at start-up, not at the first send. The SMTP password is a `SecretStr` and never
logged. A send failure is logged by exception class only (never `str(exc)`).

**Data (migration 0032).** `users.email_verified_at timestamptz null` (existing rows set to now, so no
current user is locked out). `email_tokens(id, user_id, kind in verify|reset|change, token_hash,
new_email null, expires_at, used_at null, created_at)`; the token is 32 random bytes, only its SHA-256 is
stored, compared in constant time. A new token of a kind cancels that user's open ones. Verify 24 h,
reset 1 h, change 24 h.

**Routes** (all under `/api/auth`, CSRF header required, rate limited by IP and address):
`POST /verify/resend` (signed in); `POST /verify` (token); `POST /password/forgot` (always 202, same
body, same timing class); `POST /password/reset` (token + new password; bumps `session_version`, revokes
device sessions; marks the address verified, since the link proved control); `POST /password/change`
(current + new; bumps `session_version`, signs this browser back in); `PATCH /me` (display name);
`POST /email/change` (current password; mails the new address); `POST /email/confirm` (token).
`UserOut` gains `email_verified`.

**Blocking.** A dependency `verified_user` (wrapping `current_user`) returns 403 "Verify your email
first" for unverified accounts. It guards workspace creation, file and folder creation, uploads, member
and share changes, and the AI features. Reading what you already have access to, signing out and the
verification routes stay open. Editing an existing doc over sync is unchanged: it is the owner of the
workspace who decides who is a member. Applies when `REQUIRE_VERIFIED_EMAIL=1` (default on in production,
off in development, so local use needs no mail).

**Web.** `/verify?token=`, `/forgot-password`, `/reset-password?token=` pages; a banner with "Resend" for
unverified users; Settings gets Profile (name), Password and Email sections replacing the "isn't
available yet" text. Pages never echo whether an address exists.

## Constraints
AGENTS.md conventions: every route depends on `current_user` except the public token routes; each mutating
route has a row in `MUTATING` in `tests/test_permissions.py`; 422 bodies never echo input; no new
dependency; `make test`, `make lint`, `make e2e` stay green; one commit per green gate.

## Left to the builder
Exact wording of the mails and error texts; the SMTP timeout; the layout of the settings sections. Marked
as the builder's calls in the plan.

## Not verifiable here
Real delivery, SPF/DKIM/DMARC and spam placement need a provider and a sending domain. Tests use the
outbox; the end-to-end run uses a local mail catcher over SMTP to prove the SMTP path itself.

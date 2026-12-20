#!/usr/bin/env python3
"""Write e2e/.env.e2e with fresh random secrets. Prints none of them. Safe to overwrite: the
database it belongs to lives in the throwaway `coedit_e2e` project, removed at the end of a run."""

import base64
import secrets
from pathlib import Path

out = Path(__file__).with_name(".env.e2e")
pw = secrets.token_urlsafe(24)
lines = {
    "POSTGRES_USER": "coedit",
    "POSTGRES_DB": "coedit",
    "POSTGRES_PASSWORD": pw,
    "APP_SECRET": secrets.token_urlsafe(48),
    "WS_TICKET_SECRET": secrets.token_urlsafe(48),
    "KEY_ENCRYPTION_KEY": base64.b64encode(secrets.token_bytes(32)).decode(),
    # one client address for every test: the production limits would stop the run
    "RATE_LIMIT_IP_MAX": "1000",
    "RATE_LIMIT_EMAIL_MAX": "1000",
    "COUNCIL_FAKE": "0",
    # mail goes to the throwaway sink (e2e/mailsink.py); the rule is on, as in production, so the
    # specs exercise it: helpers.register verifies each account through the sink
    "MAIL_BACKEND": "smtp",
    "SMTP_HOST": "mailsink",
    "SMTP_PORT": "2525",
    "SMTP_STARTTLS": "0",
    "MAIL_FROM": "Coedit <no-reply@coedit.test>",
    "REQUIRE_VERIFIED_EMAIL": "1",
    "WEB_ORIGIN": "http://127.0.0.1:15173",
}
out.write_text("".join(f"{k}={v}\n" for k, v in lines.items()))
out.chmod(0o600)
print(f"wrote {out.name} ({len(lines)} settings)")

"""Google OAuth for the Drive storage option: authorization code flow with PKCE.

Scope: `drive.file` only (Coedit sees just the files it creates) plus `openid email` so the user
can see which account is connected. Calls go only to Google's three hosts, through the same
address guard as every other outbound call. Errors carry a short reason, never a response body,
code, token or client secret.
"""

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from app.config import get_settings
from app.council.netguard import guarded_client

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105  (an address, not a secret)
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file"
SCOPES = f"openid email {DRIVE_FILE_SCOPE}"
_HOSTS = frozenset({"accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com"})


class OAuthError(Exception):
    """The connect failed. `reason` is safe to log and to show."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class Grant:
    refresh_token: str
    scopes: str
    email: str


def configured() -> bool:
    s = get_settings()
    return bool(
        s.google_oauth_client_id.strip()
        and s.google_oauth_client_secret.get_secret_value()
        and s.google_oauth_redirect_uri.strip()
    )


def new_client() -> httpx.AsyncClient:
    """The HTTP client for Google calls. Tests replace this."""
    return guarded_client(allow_local=False, preset_hosts=_HOSTS, timeout=20.0)


def hash_state(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def new_pkce() -> tuple[str, str, str]:
    """(state, code_verifier, code_challenge)."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    return secrets.token_urlsafe(32), verifier, challenge.rstrip(b"=").decode()


def authorization_url(state: str, challenge: str) -> str:
    s = get_settings()
    query = urlencode(
        {
            "client_id": s.google_oauth_client_id,
            "redirect_uri": s.google_oauth_redirect_uri,
            "response_type": "code",
            "scope": SCOPES,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "false",
        }
    )
    return f"{AUTH_URL}?{query}"


def _email_from_id_token(id_token: str) -> str:
    # Received straight from Google's token endpoint over TLS, so the signature check the
    # OpenID spec allows skipping in that case is skipped; it is only a label for the user.
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        email = claims["email"]
    except (IndexError, KeyError, ValueError):
        raise OAuthError("no_email") from None
    if not isinstance(email, str) or not email or len(email) > 320:
        raise OAuthError("no_email")
    return email


async def exchange_code(code: str, verifier: str) -> Grant:
    s = get_settings()
    try:
        async with new_client() as http:
            resp = await http.post(
                TOKEN_URL,
                data={
                    "client_id": s.google_oauth_client_id,
                    "client_secret": s.google_oauth_client_secret.get_secret_value(),
                    "code": code,
                    "code_verifier": verifier,
                    "grant_type": "authorization_code",
                    "redirect_uri": s.google_oauth_redirect_uri,
                },
            )
    except httpx.HTTPError:
        raise OAuthError("google_unreachable") from None
    if resp.status_code != 200:
        raise OAuthError("code_rejected")
    try:
        body = resp.json()
        refresh, scopes, id_token = body["refresh_token"], body["scope"], body["id_token"]
    except (ValueError, KeyError):
        raise OAuthError("no_refresh_token") from None
    if DRIVE_FILE_SCOPE not in str(scopes).split():
        raise OAuthError("drive_scope_not_granted")
    return Grant(str(refresh), str(scopes), _email_from_id_token(str(id_token)))


async def revoke(refresh_token: str) -> bool:
    """Best effort; True when Google accepted the revocation."""
    try:
        async with new_client() as http:
            resp = await http.post(REVOKE_URL, data={"token": refresh_token})
    except httpx.HTTPError:
        return False
    return resp.status_code == 200

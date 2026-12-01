"""What the scripts that use YOUR provider key share (rag_smoke_real.py, rag_eval_real.py):
what is removed from the environment, the checks on where the key will be sent, and printing
that cannot show it. Nothing here runs on import."""

import logging
import os
import warnings

PROVIDERS = ("anthropic", "openai", "google")
#: where each provider's client must send the key
OFFICIAL_HOSTS = {
    "anthropic": "api.anthropic.com",
    "openai": "api.openai.com",
    "google": "generativelanguage.googleapis.com",
}
# Environment variables removed before anything runs, matched in any letter case. Families and
# endings rather than a list of names, so a variable a newer SDK adds is covered too. They can
# change where the key is sent, hold another credential, add headers, switch on logging or
# request recording, or change which certificates are trusted.
CLEAR_PREFIXES = (
    "ANTHROPIC_",
    "OPENAI_",
    "AZURE_OPENAI_",
    "GOOGLE_",
    "GEMINI_",
    "AWS_",
    "CLOUD_ML_",
)
CLEAR_SUFFIXES = ("_BASE_URL", "_ENDPOINT", "_PROXY")  # _PROXY: http, https, all, no, ...
CLEAR_NAMES = (
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE",
    "NETRC",
    "SSLKEYLOGFILE",
)
#: the app settings of a script's in-process app, whatever the shell holds (a shell with deploy
#: values would otherwise refuse registration, rate-limit the run or refuse to start)
APP_SETTINGS = {
    "APP_ENV": "development",
    "REGISTRATION": "open",
    "REGISTRATION_INVITE_CODES": "",
    "REGISTRATION_ALLOWLIST": "",
    "RATE_LIMIT_IP_MAX": "0",
    "RATE_LIMIT_EMAIL_MAX": "0",
    "RATE_LIMIT_REGISTER_IP_MAX": "0",
    "RAG_DAILY_QUESTIONS": "10000",
    "COUNCIL_FAKE": "0",
    "STORAGE_BACKEND": "local",
}


class CannotRun(Exception):
    """A setup problem. Its message is written by the script and never holds a secret."""


class Printer:
    """Everything a script shows goes through here."""

    def __init__(self, secret: str) -> None:
        self._secret = secret

    def clean(self, text: str) -> str:
        if self._secret:
            text = text.replace(self._secret, "[redacted]")
        return "".join(c if c.isprintable() else "?" for c in text)

    def line(self, text: str) -> None:
        print(self.clean(text), flush=True)


def quieten() -> None:
    """No log record or warning from any library is written anywhere."""
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")


def must_clear(name: str) -> bool:
    upper = name.upper()
    return (
        upper.startswith(CLEAR_PREFIXES) or upper.endswith(CLEAR_SUFFIXES) or upper in CLEAR_NAMES
    )


def clear_environment() -> None:
    for name in [n for n in os.environ if must_clear(n)]:
        os.environ.pop(name)
    # also turns off a proxy set in the operating system's settings (macOS, Windows)
    os.environ["NO_PROXY"] = "*"


def pin_app_settings() -> None:
    """Call before the app's settings are first read."""
    wanted = {name.upper() for name in APP_SETTINGS}
    for name in [n for n in os.environ if n.upper() in wanted]:  # settings ignore case
        os.environ.pop(name)
    os.environ.update(APP_SETTINGS)


def check_settings() -> None:
    """The app's own base-URL settings must be unset, whatever set them."""
    from app.config import get_settings

    for name in ("anthropic_base_url", "openai_base_url", "google_base_url"):
        if getattr(get_settings(), name):
            raise CannotRun(f"The setting {name} must be unset for this script.")


def _clients(adapter, provider: str) -> tuple[str, list]:
    """(the base URL the SDK client will use, its HTTP clients). Reads SDK internals, so a
    changed SDK fails here, closed, before the key is sent anywhere."""
    client = adapter._client
    if provider == "google":
        api = client._api_client
        return str(api._http_options.base_url), [api._httpx_client, api._async_httpx_client]
    return str(client.base_url), [client._client]


def check_destination(adapter, provider: str) -> None:
    """Looks at the client that will send the key: official host over HTTPS, and no proxy."""
    from urllib.parse import urlsplit

    base_url, http_clients = _clients(adapter, provider)
    parts = urlsplit(base_url)
    if (parts.scheme, parts.hostname, parts.port) not in (
        ("https", OFFICIAL_HOSTS[provider], None),
        ("https", OFFICIAL_HOSTS[provider], 443),
    ):
        raise CannotRun(f"The {provider} client does not point at the provider's own address.")
    for http_client in http_clients:
        if any(transport is not None for transport in http_client._mounts.values()):
            raise CannotRun(f"The {provider} client would use a proxy.")

import ipaddress
import re
from collections.abc import Mapping
from functools import lru_cache
from typing import Literal
from urllib.parse import quote

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.council.netguard import parse_internal_host


def build_database_url(env: Mapping[str, str | None]) -> str:
    """asyncpg URL from POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_HOST / POSTGRES_PORT (or DB_PORT) /
    POSTGRES_DB. There is deliberately no password default."""

    def get(*names: str, default: str = "") -> str:
        for name in names:
            if env.get(name):
                return str(env[name])
        return default

    password = get("POSTGRES_PASSWORD")
    if not password:
        raise ValueError(
            "POSTGRES_PASSWORD is not set (and DATABASE_URL is not set). Run `make env` to create "
            ".env with generated secrets, or set DATABASE_URL."
        )
    user = quote(get("POSTGRES_USER", default="coedit"), safe="")
    host = get("POSTGRES_HOST", default="localhost")
    port = get("POSTGRES_PORT", "DB_PORT", default="5433")
    db = get("POSTGRES_DB", default="coedit")
    return f"postgresql+asyncpg://{user}:{quote(password, safe='')}@{host}:{port}/{db}"


#: an exact model name: no wildcard, slash or space, so a file path cannot be one either
_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_ADDRESS = re.compile(r"[^@\s*]+@[^@\s*]+\.[^@\s*]+")
#: what serve_doclm.py answers with when the adapter is off; never a docLM answer
DOCLM_BASE_NAME = "phi4-mini-base"


def split_names(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


class Settings(BaseSettings):
    # hide_input_in_errors: a refused setting may be a secret, and the error reaches the log
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), extra="ignore", hide_input_in_errors=True
    )

    # Full URL, or leave empty and set the POSTGRES_* parts below (no password default).
    database_url: str = ""
    # Used only by `alembic upgrade`: the role that owns the tables and may change them. Leave
    # empty to migrate with database_url (single-role setups, development). In production the API
    # runs as a separate role that owns nothing (docs/DEPLOY.md, "Database roles"), which is what
    # makes row-level security on rag_chunks apply to it.
    migration_database_url: str = ""
    # Connection pool of this API process. Postgres allows max_connections in all, shared by every
    # API replica, the sync service and migrations: replicas * (pool_size + max_overflow) must fit.
    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    # Seconds a request waits for a free connection before failing (503-class error, not a hang).
    db_pool_timeout: int = Field(default=30, ge=1)
    # Recycle connections older than this many seconds, so a pgbouncer or a failover cannot keep
    # a dead one in the pool.
    db_pool_recycle: int = Field(default=1800, ge=30)
    postgres_user: str = "coedit"
    postgres_password: SecretStr = SecretStr("")
    postgres_host: str = "localhost"
    postgres_port: int = Field(
        default=5433, validation_alias=AliasChoices("POSTGRES_PORT", "DB_PORT")
    )
    postgres_db: str = "coedit"
    # Required, no defaults: the app must not start with guessable secrets.
    app_secret: str = Field(min_length=32)
    ws_ticket_secret: str = Field(min_length=32)
    key_encryption_key: str = Field(min_length=40)  # base64 of 32 bytes
    # Master keys retired by a rotation, comma-separated base64. They only unwrap; new keys are
    # always wrapped under KEY_ENCRYPTION_KEY. Drop one after `python -m app.keyvault_cli rewrap`.
    key_encryption_key_previous: str = ""
    web_origin: str = "http://localhost:5173"
    # "production" (fixed in deploy/prod): Fix mistakes sends text to a provider only with a
    # stored record of the user's consent to the current notice (council/consent.py).
    app_env: Literal["development", "production"] = "development"
    # Where the browser reaches the sync server; a path is resolved against the page origin
    # (the web container proxies /sync to the sidecar).
    sync_public_url: str = "/sync"
    # Session JWT and cookie lifetime. Logout only clears the cookie; a copied token stays valid
    # until it expires (no server-side revocation list).
    session_ttl_hours: int = Field(default=24, ge=1)
    # Login/register rate limits (in-memory, per process; 0 disables a limit). See app/ratelimit.py.
    # Who runs council runs. "inline": tasks in the API process (default). "worker": runs that need
    # no key typed into the request wait for `python -m app.worker`; the rest still run inline, because
    # a key typed into a request is used for that run only and is never stored (docs/SCALE_AUDIT.md, G3).
    council_execution: Literal["inline", "worker"] = "inline"
    worker_concurrency: int = Field(default=4, ge=1, le=64)
    worker_poll_seconds: float = Field(default=2.0, gt=0)
    # A worker-run run nobody claimed for this long is failed, so a missing worker is seen, not silent.
    worker_unclaimed_seconds: int = Field(default=600, ge=30)
    # Shared store for rate limits (redis://host:6379/0). Empty = per-process memory, which is
    # only correct with a single API process. See app/ratelimit.py.
    redis_url: str = ""
    # Bearer token for GET /metrics; empty = no check (the route is internal-network only).
    metrics_token: SecretStr = SecretStr("")
    # Worker only: serve /metrics on this port (0 = off).
    worker_metrics_port: int = Field(default=0, ge=0, le=65535)
    rate_limit_window_seconds: int = Field(default=900, ge=1)
    rate_limit_ip_max: int = Field(default=30, ge=0)
    rate_limit_email_max: int = Field(default=8, ge=0)
    # Sign-ups per client address per window; empty = the same as rate_limit_ip_max.
    rate_limit_register_ip_max: int | None = Field(default=None, ge=0)
    # Who may create an account. "open" = anyone (development). "closed" = only with one of the
    # invite codes, or with an e-mail address on the allowlist. deploy/prod defaults to "closed".
    registration: Literal["open", "closed"] = "open"
    # Comma-separated secrets, at least 16 characters each. A code works until it is removed.
    registration_invite_codes: SecretStr = SecretStr("")
    # Comma-separated exact addresses. NOTE: addresses are not verified, so whoever knows a
    # listed address can register it first. Invite codes do not have that weakness.
    registration_allowlist: str = ""
    # Comma-separated CIDRs of proxies whose X-Forwarded-For may be believed (the last entry is the
    # client). Empty = never trust the header. See app/ratelimit.py for what this does and does not protect.
    rate_limit_trusted_proxies: str = ""
    blob_dir: str = "./data/blobs"
    max_upload_bytes: int = 50 * 1024 * 1024
    # Any other request body. Uploads have the limit above and canvas saves their own.
    max_json_body_bytes: int = Field(default=2 * 1024 * 1024, ge=1024)
    # Storage caps in bytes; 0 = no cap. The total is sized for a 20 GB disk, which must also
    # hold the system, the images, the databases and the staged backup (docs/DEPLOY.md).
    storage_user_quota_bytes: int = Field(default=500 * 1024 * 1024, ge=0)
    storage_total_quota_bytes: int = Field(default=4 * 1024 * 1024 * 1024, ge=0)
    # Where new blob versions are written. "local" (default) is the volume above; "nexuscloud"
    # uses a NexusCloud API key to get presigned URLs (see docs/NEXUSCLOUD_CONTRACT.md).
    storage_backend: Literal["local", "nexuscloud"] = "local"
    nexuscloud_base_url: str = ""
    nexuscloud_token: SecretStr = SecretStr("")
    # Lets the NexusCloud API and the presigned URLs it returns be plain http / private or
    # loopback addresses (a compose network, a stub). MUST stay off in any hosted deployment.
    nexuscloud_allow_private: bool = False
    # The narrow alternative for a NexusCloud on the same private network: ONE service name and
    # port, e.g. nexus-api:7575, which NexusCloud API calls may reach over plain http at a private
    # (RFC 1918) address. Presigned URLs and everything else keep the usual rules. Empty = off.
    nexuscloud_internal_host: str = ""
    # Fail closed: nexuscloud also needs the limits file NexusCloud's free-tier guard reads (the
    # compose file passes the same NEXUS_BACKEND_LIMITS_FILE to both). Coedit only checks that it
    # is set; startup then checks that NexusCloud has a guard (services/nexuscloud.py).
    nexuscloud_limits_file: str = ""
    # Google Drive as a per-user storage option (services/gdrive_oauth.py). Off unless all three
    # are set. The redirect URI must be registered with the OAuth client and point at
    # /api/storage/gdrive/callback on this API.
    google_oauth_client_id: str = ""
    google_oauth_client_secret: SecretStr = SecretStr("")
    google_oauth_redirect_uri: str = ""

    council_fake: bool = False
    # On save, ask the provider once whether a user's key works (services/keycheck.py).
    key_check_enabled: bool = True
    council_model_anthropic: str = "claude-sonnet-5-5"
    anthropic_base_url: str | None = None  # tests point this at a local stub
    openai_base_url: str | None = None
    google_base_url: str | None = None
    council_model_openai: str = "gpt-6.1-terra"
    council_model_google: str = "gemini-3.8-flash"
    # Optional JSON {"model-id": [input_usd_per_mtok, output_usd_per_mtok]} added to prices.py
    council_prices: str = ""
    # Extra OpenAI-compatible presets: JSON {"id": {"label": "...", "base_url": "https://...",
    # "needs_key": true}}. Their hosts are allowed like the built-in ones (Groq, NVIDIA NIM, Ollama).
    council_provider_presets: str = ""
    # Lets seats point at private / loopback / link-local addresses and at hosts that are not a
    # preset (Ollama on this machine, a LAN vLLM). MUST stay off in any hosted deployment:
    # with it on, a user can make the API server call internal services.
    council_allow_local_providers: bool = False
    # A declaration, not a switch: the web port is published on 127.0.0.1 only. The API cannot see
    # how Docker publishes it, so set this only in whatever file restricts the port. While it is
    # false, local providers cause a warning at startup. It changes nothing else.
    web_loopback_only: bool = False
    # Base URL of scripts/doclm/serve_doclm.py, e.g. http://127.0.0.1:8009. Empty = docLM is off.
    # Operator setting only (never user input), so it does not pass the seat SSRF guard.
    doclm_url: str = ""
    # Who answers "Fix mistakes". "doclm" (default) = the server at DOCLM_URL; without one the
    # feature is off. "anthropic", "openai" or "google" = that provider is sent the text, with the
    # requesting user's own saved key, and the editor says so. "off" = no Fix mistakes.
    # deploy/prod defaults this to a provider.
    fix_backend: Literal["doclm", "anthropic", "openai", "google", "off"] = "doclm"
    # Model names Fix accepts from DOCLM_URL besides docLM-v2 and docLM-v3, comma-separated
    # and exact, e.g. "docLM-v3-Q8_0" (llama-server --alias). A name proves nothing about the
    # weights behind it: add only builds that have passed a gate.
    doclm_extra_models: str = ""
    # "Fix mistakes" when docLM fails: "none" (an error; the document goes nowhere else) or a
    # provider. A provider is sent the document, with the requesting user's own saved key, only
    # for a request that carries allow_fallback: true.
    doclm_fallback: Literal["none", "anthropic", "openai", "google"] = "none"
    # Founder survey: persona calls in flight at once. The local server generates one at a time,
    # so more mostly queues them.
    survey_concurrency: int = Field(default=2, ge=1, le=8)
    # A finding may be cited for a plan change only if at least this share of the valid
    # respondents raised it.
    survey_min_cite_share: float = Field(default=0.10, ge=0, le=1)
    # The most component schemas a contract may have (repeated names count once). A contract
    # over this is refused whole.
    survey_contract_max_components: int = Field(default=30, ge=1, le=200)

    # Directory with the embedding model for workspace search (docs/RAG.md; fetched by
    # scripts/rag/fetch_embedding_model.py). Empty = workspace search is off.
    rag_embed_dir: str = ""
    # Workspace questions one user may ask per day (00:00 UTC to 00:00 UTC), and the most a
    # model may write per answer. Neither can be switched off.
    rag_daily_questions: int = Field(default=50, ge=1, le=10_000)
    rag_max_output_tokens: int = Field(default=700, ge=100, le=2_000)

    # Mail (docs/superpowers/specs/2026-12-21-account-email-design.md). "outbox" keeps messages in
    # memory (tests, local development); "smtp" sends through any SMTP server.
    mail_backend: Literal["smtp", "outbox"] = "outbox"
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_starttls: bool = True  # off only for a local mail sink; production refuses that
    mail_from: str = ""
    # Block accounts whose address is unverified from creating or sharing. None = on in production
    # when mail can be delivered (MAIL_BACKEND=smtp); without a mailer nobody could get past it.
    require_verified_email: bool | None = None

    @property
    def verification_required(self) -> bool:
        if self.require_verified_email is None:
            return self.app_env == "production" and self.mail_backend == "smtp"
        return self.require_verified_email

    @model_validator(mode="after")
    def _mail_settings_are_usable(self) -> "Settings":
        if self.mail_backend == "smtp":
            if not self.smtp_host.strip() or not self.mail_from.strip():
                raise ValueError("MAIL_BACKEND=smtp needs SMTP_HOST and MAIL_FROM")
            if self.app_env == "production" and not self.smtp_starttls:
                raise ValueError("SMTP_STARTTLS=0 is not allowed in production")
        elif self.app_env == "production" and self.require_verified_email:
            raise ValueError(
                "REQUIRE_VERIFIED_EMAIL=1 needs MAIL_BACKEND=smtp: without a mailer nobody "
                "could verify an address"
            )
        elif self.app_env == "production" and self.registration == "open":
            raise ValueError(
                "MAIL_BACKEND=outbox cannot send mail: set MAIL_BACKEND=smtp (or close "
                "registration with REGISTRATION=closed) in production"
            )
        return self

    @model_validator(mode="after")
    def _database_url_from_parts(self) -> "Settings":
        if not self.database_url.strip():
            self.database_url = build_database_url(
                {
                    "POSTGRES_USER": self.postgres_user,
                    "POSTGRES_PASSWORD": self.postgres_password.get_secret_value(),
                    "POSTGRES_HOST": self.postgres_host,
                    "POSTGRES_PORT": str(self.postgres_port),
                    "POSTGRES_DB": self.postgres_db,
                }
            )
        return self

    @field_validator("rate_limit_trusted_proxies")
    @classmethod
    def _trusted_proxies_are_cidrs(cls, value: str) -> str:
        for part in (p.strip() for p in value.split(",") if p.strip()):
            ipaddress.ip_network(part, strict=False)  # ValueError -> startup fails loudly
        return value

    @field_validator("registration_invite_codes")
    @classmethod
    def _invite_codes_are_long(cls, value: SecretStr) -> SecretStr:
        if any(len(code) < 16 for code in split_names(value.get_secret_value())):
            raise ValueError("REGISTRATION_INVITE_CODES: each code needs at least 16 characters")
        return value

    @field_validator("registration_allowlist")
    @classmethod
    def _allowlist_holds_addresses(cls, value: str) -> str:
        if any(not _ADDRESS.fullmatch(entry) for entry in split_names(value)):
            raise ValueError(
                "REGISTRATION_ALLOWLIST: give exact e-mail addresses (no domains or wildcards)"
            )
        return value

    @property
    def invite_codes(self) -> list[str]:
        return split_names(self.registration_invite_codes.get_secret_value())

    @property
    def allowed_addresses(self) -> set[str]:
        return {entry.lower() for entry in split_names(self.registration_allowlist)}

    @field_validator("doclm_extra_models")
    @classmethod
    def _extra_models_are_exact_names(cls, value: str) -> str:
        for name in split_names(value):
            if not _MODEL_NAME.fullmatch(name) or name.lower() == DOCLM_BASE_NAME:
                raise ValueError(
                    f"DOCLM_EXTRA_MODELS: {name!r} is not allowed. Give exact model names "
                    f"(letters, digits, '.', '_', '-'; no wildcards or paths), never the base model"
                )
        return value

    @property
    def consent_required(self) -> bool:
        return self.app_env == "production"

    @property
    def fix_provider(self) -> str | None:
        """The provider "Fix mistakes" sends text to; None with docLM or with the feature off."""
        return None if self.fix_backend in ("doclm", "off") else self.fix_backend

    @property
    def fix_available(self) -> bool:
        return self.fix_provider is not None or (
            self.fix_backend == "doclm" and bool(self.doclm_url.strip())
        )

    @property
    def trusted_proxy_networks(self) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
        return [
            ipaddress.ip_network(p.strip(), strict=False)
            for p in self.rate_limit_trusted_proxies.split(",")
            if p.strip()
        ]

    @model_validator(mode="after")
    def _nexuscloud_needs_settings(self) -> "Settings":
        if self.storage_backend == "nexuscloud" and not (
            self.nexuscloud_base_url.strip() and self.nexuscloud_token.get_secret_value()
        ):
            raise ValueError(
                "STORAGE_BACKEND=nexuscloud needs NEXUSCLOUD_BASE_URL and NEXUSCLOUD_TOKEN"
            )
        if self.storage_backend == "nexuscloud" and not self.nexuscloud_limits_file.strip():
            raise ValueError(
                "STORAGE_BACKEND=nexuscloud needs NEXUSCLOUD_LIMITS_FILE, the free-tier guard's "
                "limits file. See 'Connect the storage pool' in docs/DEPLOY.md."
            )
        return self

    @model_validator(mode="after")
    def _nexuscloud_internal_host_is_one_service(self) -> "Settings":
        value = self.nexuscloud_internal_host.strip()
        self.nexuscloud_internal_host = value
        if not value:
            return self
        try:
            host, port = parse_internal_host(value)
        except ValueError as exc:
            raise ValueError(f"NEXUSCLOUD_INTERNAL_HOST: {exc}") from None
        base = self.nexuscloud_base_url.strip().rstrip("/")
        if base and base.lower() != f"http://{host}:{port}":
            raise ValueError(
                f"NEXUSCLOUD_BASE_URL must be http://{host}:{port} while NEXUSCLOUD_INTERNAL_HOST "
                "is set"
            )
        return self

    @field_validator(
        "council_model_anthropic",
        "council_model_openai",
        "council_model_google",
        "doclm_fallback",
        "fix_backend",
        "registration",
        "app_env",
        "rate_limit_register_ip_max",
        "mail_backend",
        "require_verified_email",
        mode="before",
    )
    @classmethod
    def _empty_means_default(cls, value: object, info) -> object:
        """`COUNCIL_MODEL_X=` (as in an old .env copied from the template) keeps the default."""
        if isinstance(value, str) and not value.strip():
            return cls.model_fields[info.field_name].default
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()

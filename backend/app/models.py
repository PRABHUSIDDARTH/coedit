"""ORM models. Tables are added slice by slice."""

import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    REAL,
    BigInteger,
    Boolean,
    Computed,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Integer,
    LargeBinary,
    Numeric,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, CITEXT, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

__all__ = [
    "Base",
    "CouncilRun",
    "CouncilStep",
    "DeviceSession",
    "DocState",
    "File",
    "FileKind",
    "FileVersion",
    "FixConsent",
    "Folder",
    "Membership",
    "Provider",
    "ProviderKey",
    "ProviderKeyEvent",
    "RagChunk",
    "RagConsent",
    "RagFile",
    "RagUsage",
    "Role",
    "RunStatus",
    "Stage",
    "SurveyAnswer",
    "SurveyArtifact",
    "SurveyRun",
    "User",
    "Workspace",
]


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Browser session tokens carry the value they were issued under; "sign out everywhere"
    # bumps it, which invalidates all of them (app/security.py).
    session_version: Mapped[int] = mapped_column(server_default="0", default=0)
    # None until the address is proven (a mailed link, or a password reset). Rows that existed when
    # migration 0032 ran were marked verified, so the column only gates accounts created after it.
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )

    @property
    def email_verified(self) -> bool:
        return self.email_verified_at is not None


class EmailToken(Base):
    """A one-time link sent by mail: verify an address, reset a password, or confirm a new address.
    Only the SHA-256 of the token is stored; see app/services/email_tokens.py."""

    __tablename__ = "email_tokens"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    new_email: Mapped[str | None] = mapped_column(Text, default=None)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Role(enum.StrEnum):
    owner = "owner"
    editor = "editor"
    viewer = "viewer"


class FileKind(enum.StrEnum):
    doc = "doc"
    sheet = "sheet"
    blob = "blob"
    canvas = "canvas"
    slides = "slides"


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    #: may workspace text be sent to a hosted model for "Ask workspace"? Owner's choice.
    rag_hosted_answers: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_at: Mapped[datetime] = _created_at()


class Membership(Base):
    __tablename__ = "memberships"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True, index=True)
    role: Mapped[Role] = mapped_column(Enum(Role, name="member_role"))
    created_at: Mapped[datetime] = _created_at()


class Folder(Base):
    __tablename__ = "folders"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "parent_id",
            "name",
            name="uq_folders_workspace_parent_name",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("folders.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class File(Base):
    __tablename__ = "files"

    id: Mapped[uuid.UUID] = _uuid_pk()
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    folder_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("folders.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(Text)
    kind: Mapped[FileKind] = mapped_column(Enum(FileKind, name="file_kind"))
    current_version: Mapped[int | None]
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (UniqueConstraint("id", "workspace_id", name="uq_files_id_workspace_id"),)


class DocState(Base):
    """Yjs state of a doc or sheet. Written only by the sync sidecar; the API never edits it."""

    __tablename__ = "doc_states"

    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), primary_key=True
    )
    state: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DocUpdate(Base):
    """One appended Yjs update. Current state of a doc or sheet = its DocState snapshot plus its
    DocUpdate rows in id order (app/services/docstate.py). Written only by the sync sidecar."""

    __tablename__ = "doc_updates"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), index=False
    )
    update: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = _created_at()


class CanvasScene(Base):
    """The one stored scene of a canvas file: {elements, appState (background and grid only)}.
    `revision` goes up by one per save; a save must name the revision it was based on."""

    __tablename__ = "canvas_scenes"

    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), primary_key=True
    )
    scene: Mapped[dict] = mapped_column(JSONB)
    revision: Mapped[int]
    size_bytes: Mapped[int]
    updated_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class FileVersion(Base):
    """One uploaded revision of a blob file. `storage_key` is the key in `storage_backend`:
    the sha256 of the bytes for "local", NexusCloud's file id for "nexuscloud"."""

    __tablename__ = "file_versions"
    __table_args__ = (
        UniqueConstraint("file_id", "version_no", name="uq_file_versions_file_version"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"))
    version_no: Mapped[int]
    storage_key: Mapped[str] = mapped_column(Text)
    storage_backend: Mapped[str] = mapped_column(Text, server_default="local")
    # Set for backends that need one user's credential (Google Drive); NULL for local/nexuscloud.
    storage_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("storage_connections.id", ondelete="RESTRICT"), nullable=True
    )
    sha256: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    mime: Mapped[str] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _created_at()


class StorageConnection(Base):
    """A user's own storage account (Google Drive). The refresh token is AES-256-GCM encrypted
    (services/crypto.py); access tokens are never stored. RESTRICT on file_versions: a connection
    cannot be deleted while versions still live in it."""

    __tablename__ = "storage_connections"
    __table_args__ = (UniqueConstraint("user_id", "kind", name="uq_storage_connections_user_kind"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)  # "gdrive"
    account_email: Mapped[str] = mapped_column(Text)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    scopes: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="ok")  # "ok" | "needs_reconnect"
    folder_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # New files this user owns (and new versions of them) go to this Drive. Off until chosen.
    use_for_new_files: Mapped[bool] = mapped_column(Boolean, server_default=false())
    created_at: Mapped[datetime] = _created_at()


class OAuthState(Base):
    """A pending storage connect: single use, short lived. Only the sha256 of the state is kept;
    the PKCE verifier is needed to finish the exchange, so it is stored (never sent to the
    browser)."""

    __tablename__ = "oauth_states"

    state_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    code_verifier: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Provider(enum.StrEnum):
    anthropic = "anthropic"
    openai = "openai"
    google = "google"


class RunStatus(enum.StrEnum):
    queued = "queued"
    drafting = "drafting"
    critiquing = "critiquing"
    synthesizing = "synthesizing"
    done = "done"
    failed = "failed"
    capped = "capped"
    # added with the founder survey
    surveying = "surveying"
    revising = "revising"
    contracting = "contracting"
    cancelled = "cancelled"


class Stage(enum.StrEnum):
    draft = "draft"
    critique = "critique"
    synthesis = "synthesis"
    revision = "revision"
    contracts = "contracts"
    architecture = "architecture"


class ProviderKey(Base):
    """A user's API key for one LLM provider, AES-256-GCM encrypted (see services/crypto.py)."""

    __tablename__ = "provider_keys"
    __table_args__ = (
        UniqueConstraint("user_id", "provider", name="uq_provider_keys_user_provider"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[Provider] = mapped_column(Enum(Provider, name="llm_provider"))
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    last4: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    # enc_version 1: ciphertext sealed directly under the master key (legacy). 2: envelope, a
    # random per-row data key seals the secret and the master key (kek_id) wraps the data key.
    enc_version: Mapped[int] = mapped_column(Integer, server_default="1")
    wrapped_dek: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    kek_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    use_count: Mapped[int] = mapped_column(BigInteger, server_default="0")


class ProviderKeyEvent(Base):
    """What happened to a user's provider key, never the key: saved, rotated, revoked."""

    __tablename__ = "provider_key_events"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[Provider] = mapped_column(Enum(Provider, name="llm_provider"))
    event: Mapped[str] = mapped_column(Text)  # "saved" | "rotated" | "revoked"
    created_at: Mapped[datetime] = _created_at()


class FixConsent(Base):
    """A user's agreement, to one version of the notice, that Fix mistakes may send document text
    to one provider. Rows are only added (see council/consent.py)."""

    __tablename__ = "fix_consents"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "provider", "notice_version", name="uq_fix_consents_user_provider_version"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(Text)
    notice_version: Mapped[int]
    consented_at: Mapped[datetime] = _created_at()


class RagConsent(Base):
    """A user's agreement, to one version of the notice, that "Ask workspace" may send their
    question and passages of the workspace's documents to one provider. Rows are only added
    (see rag/consent.py). Its own table: the Fix notice and this one have their own versions."""

    __tablename__ = "rag_consents"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "provider", "notice_version", name="uq_rag_consents_user_provider_version"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(Text)
    notice_version: Mapped[int]
    consented_at: Mapped[datetime] = _created_at()


class CouncilRun(Base):
    __tablename__ = "council_runs"

    id: Mapped[uuid.UUID] = _uuid_pk()
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    output_folder_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("folders.id", ondelete="SET NULL")
    )
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    brief: Mapped[str] = mapped_column(Text)
    synth_provider: Mapped[str] = mapped_column(Text)  # seat id: a Provider value or a custom id
    status: Mapped[RunStatus] = mapped_column(
        Enum(RunStatus, name="council_run_status"), default=RunStatus.queued
    )
    token_cap: Mapped[int]
    cost_cap_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    tokens_used: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal(0))
    error: Mapped[str | None] = mapped_column(Text)
    # every seat is the same model: the UI must not call it a multi-model debate
    single_model: Mapped[bool] = mapped_column(default=False, server_default=false())
    # Which API process runs this, and until when it vouches for it (app/council/pipeline.py).
    # Set = a worker process runs this (docs/SCALE_AUDIT.md, G3); null = the API process does.
    worker_job: Mapped[dict | None] = mapped_column(JSONB)
    owner_id: Mapped[str | None] = mapped_column(Text)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CouncilStep(Base):
    """One model call. `error` holds an error class or HTTP status only, never provider text."""

    __tablename__ = "council_steps"

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("council_runs.id", ondelete="CASCADE"), index=True
    )
    stage: Mapped[Stage] = mapped_column(Enum(Stage, name="council_stage"))
    provider: Mapped[str] = mapped_column(Text)  # seat id: a Provider value or a custom seat id
    model: Mapped[str] = mapped_column(Text)
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal(0))
    output_text: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str | None] = mapped_column(Text)
    scores: Mapped[dict | None] = mapped_column(JSONB)  # critique stage: {draft seat: 0..10}
    # known only while the call is made (seats are never stored):
    timeout_seconds: Mapped[int | None]  # the seat's time limit per attempt
    sdk_retries: Mapped[int | None]  # requests the client library repeated; NULL = not counted
    retry_of: Mapped[str | None] = mapped_column(Text)  # why this call repeats an earlier one
    created_at: Mapped[datetime] = _created_at()


class SurveyRun(Base):
    """The founder survey of one council run (a run without a row here has no survey)."""

    __tablename__ = "survey_runs"

    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("council_runs.id", ondelete="CASCADE"), primary_key=True
    )
    n: Mapped[int]
    seed: Mapped[int] = mapped_column(BigInteger)
    concurrency: Mapped[int]
    weights: Mapped[dict] = mapped_column(JSONB)  # the resolved persona config
    stats: Mapped[dict | None] = mapped_column(JSONB)
    findings: Mapped[dict | None] = mapped_column(JSONB)
    revised_plan: Mapped[str | None] = mapped_column(Text)
    changes: Mapped[list | None] = mapped_column(JSONB)
    rejected_changes: Mapped[list | None] = mapped_column(JSONB)
    # {file: [problem]}; {} = both contract kinds passed; NULL = the stage has not run
    contract_problems: Mapped[dict | None] = mapped_column(JSONB)
    architecture_problems: Mapped[dict | None] = mapped_column(JSONB)  # same convention
    # Respondents answered by one of the user's own seats (their API key) instead of the local
    # server. NULL respondent_seat = the local server. The spend is the survey's own and is
    # capped separately from the run's.
    respondent_seat: Mapped[str | None] = mapped_column(Text)
    batch_size: Mapped[int | None]
    respondent_cost_cap_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    respondent_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), default=Decimal(0), server_default="0"
    )
    respondent_tokens: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    created_at: Mapped[datetime] = _created_at()


class SurveyAnswer(Base):
    """One simulated respondent. Written as soon as it arrives, so a run can resume."""

    __tablename__ = "survey_answers"
    __table_args__ = (
        UniqueConstraint("run_id", "persona_index", name="uq_survey_answers_persona"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("survey_runs.run_id", ondelete="CASCADE"), index=True
    )
    persona_index: Mapped[int]
    persona: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text)  # "valid" | "invalid"
    answers: Mapped[dict | None] = mapped_column(JSONB)
    attempts: Mapped[int]
    reason: Mapped[str | None] = mapped_column(Text)  # why it is invalid: a code, no text
    created_at: Mapped[datetime] = _created_at()


class SurveyArtifact(Base):
    """An exported file of a survey run, stored with the label in it."""

    __tablename__ = "survey_artifacts"
    __table_args__ = (UniqueConstraint("run_id", "name", name="uq_survey_artifacts_name"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("survey_runs.run_id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class RagFile(Base):
    """What a file's chunks were made from (see rag/index.py)."""

    __tablename__ = "rag_files"

    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), primary_key=True
    )
    stamp: Mapped[str] = mapped_column(Text)
    #: the file had more chunks than are indexed: answers say "document truncated"
    truncated: Mapped[bool] = mapped_column(default=False, server_default=false())
    indexed_at: Mapped[datetime] = _created_at()


class RagChunk(Base):
    """A piece of a file's text with its embedding. Derived data: a trigger removes it when the
    file is soft-deleted, and it can be rebuilt. `workspace_id` is a copy for indexing only;
    permission checks use the file's own workspace (rag/retrieve.py)."""

    __tablename__ = "rag_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["file_id", "workspace_id"],
            ["files.id", "files.workspace_id"],
            ondelete="CASCADE",
            name="fk_rag_chunks_file_workspace",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), index=True
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    kind: Mapped[str] = mapped_column(Text)
    locator: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    embedder: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(ARRAY(REAL))
    tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', content)", persisted=True), deferred=True
    )


class RagUsage(Base):
    """One workspace question that reached a model (see rag/usage.py). Mirrors the spend fields of CouncilStep; it
    holds no question or answer text."""

    __tablename__ = "rag_usage"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="SET NULL")
    )
    provider: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    input_tokens: Mapped[int] = mapped_column(default=0, server_default="0")
    output_tokens: Mapped[int] = mapped_column(default=0, server_default="0")
    cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), default=Decimal(0), server_default="0"
    )
    error: Mapped[str | None] = mapped_column(Text)  # an error class or HTTP status only
    created_at: Mapped[datetime] = _created_at()


class DeviceSession(Base):
    """One signed-in phone or tablet. The refresh token is stored only as a SHA-256 hash; the
    previous hash is kept so that replaying a rotated token revokes the whole session."""

    __tablename__ = "device_sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    refresh_hash: Mapped[str] = mapped_column(Text, unique=True)
    previous_hash: Mapped[str | None] = mapped_column(Text, default=None)
    device_name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

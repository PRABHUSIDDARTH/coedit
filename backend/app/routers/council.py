import secrets
import uuid
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Annotated
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.council import consent, netguard, pipeline
from app.council.adapters import AdapterFactory, get_adapter_factory, provider_modes
from app.council.adapters.base import LLMAdapter
from app.council.adapters.openai_compat import OpenAICompatAdapter
from app.council.models_list import list_models
from app.council.presets import get_presets, preset_hosts
from app.council.prices import Price, UnknownModelPrice, price_for
from app.council.seats import SeatConfig
from app.council.survey import job, outputs, personas, seat_runner
from app.council.survey.runner import MAX_CONCURRENCY
from app.deps import CurrentUser, DbSession, VerifiedUser, require_role
from app.models import (
    CouncilRun,
    CouncilStep,
    Provider,
    ProviderKey,
    Role,
    RunStatus,
    Stage,
    SurveyRun,
    User,
)
from app.routers.folders import folder_in_workspace
from app.services import keyvault, quota

router = APIRouter(prefix="/api", tags=["council"])


SeatFactory = Callable[[SeatConfig], LLMAdapter]


def get_seat_factory() -> SeatFactory:
    """FastAPI dependency (tests override it): builds the adapter for a custom seat."""
    settings = get_settings()
    return lambda seat: OpenAICompatAdapter(
        seat,
        allow_local=settings.council_allow_local_providers,
        preset_hosts=preset_hosts(),
        local_server=_same_server(seat.base_url, settings.doclm_url),
    )


def _same_server(url: str, other: str) -> bool:
    """Same scheme, host and port. (Two names for one host are not recognised.)"""
    a, b = urlsplit(url.strip()), urlsplit(other.strip())
    return bool(b.netloc) and (a.scheme, a.netloc.lower()) == (b.scheme, b.netloc.lower())


class SeatIn(BaseModel):
    """An OpenAI-compatible seat: a preset (Groq, NVIDIA NIM, Ollama, ...) or a base URL, the
    model the user picked, its price and its own token cap. The key is used for this run only
    and is never stored."""

    id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,30}$")]
    preset: str | None = None
    base_url: Annotated[str, StringConstraints(max_length=500)] | None = None
    model: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    # Required: 0 means free/local. Left out = the run is refused with a clear message.
    price_in: Decimal | None = Field(default=None, ge=0, le=10_000)
    price_out: Decimal | None = Field(default=None, ge=0, le=10_000)
    token_cap: int = Field(gt=0)
    api_key: SecretStr | None = None
    #: per attempt; left out = 300 for a local server, 110 for any other
    timeout_seconds: int | None = Field(default=None, ge=10, le=900)


def get_survey_transport() -> httpx.AsyncBaseTransport | None:
    """FastAPI dependency: how persona calls reach DOCLM_URL (tests override it with a mock)."""
    return None


class SurveyIn(BaseModel):
    """Run a founder survey before the council. `weights` replaces whole persona attributes."""

    # up to MAX_N on the local server; up to seat_runner.MAX_N_SEAT with `respondent_seat`
    n: int = Field(default=personas.DEFAULT_N, ge=1, le=seat_runner.MAX_N_SEAT)
    #: one of this run's seats (its key is yours): it answers the respondents in batches
    #: instead of the local server. The survey then has its own spend cap.
    respondent_seat: Annotated[str, StringConstraints(max_length=40)] | None = None
    batch_size: int = Field(
        default=seat_runner.DEFAULT_BATCH, ge=seat_runner.MIN_BATCH, le=seat_runner.MAX_BATCH
    )
    #: survey spend cap in USD, for respondent_seat surveys; required there
    respondent_cost_cap_usd: Decimal | None = Field(default=None, gt=0)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)  # None = pick one and store it
    concurrency: int | None = Field(default=None, ge=1, le=MAX_CONCURRENCY)
    weights: dict[str, dict[str, float]] | None = None


class RunIn(BaseModel):
    brief: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000)]
    output_folder_id: uuid.UUID | None = None
    synth_provider: str  # a native provider name or the id of a custom seat
    seats: list[SeatIn] = Field(default_factory=list, max_length=5)
    # Larger values are accepted and clamped to the server maximum (200k tokens / $5).
    token_cap: int = Field(gt=0)
    cost_cap_usd: Decimal = Field(gt=0)
    survey: SurveyIn | None = None
    #: survey runs only: a seat that does revision, contracts and architecture and NOTHING else
    #: (no drafts, critiques, final files or personas). The run's cost cap is then at most $1.
    stage_seat: Annotated[str, StringConstraints(max_length=40)] | None = None


#: hard spending cap of a survey answered by a user's own seat
HARD_SURVEY_COST_CAP_USD = Decimal(10)

#: hard spending cap of a run (or re-run) that uses a stage seat
STAGE_SEAT_COST_CAP_USD = Decimal(1)


def split_stage_seat(
    adapters: dict[str, LLMAdapter], stage_seat: str | None, synth_provider: str
) -> tuple[dict[str, LLMAdapter], tuple[str, LLMAdapter] | None]:
    """(the seats that draft, critique and write, the stage seat or None); 409 if unusable."""
    if stage_seat is None:
        return adapters, None

    def refuse(message: str) -> HTTPException:
        return HTTPException(status.HTTP_409_CONFLICT, message)

    if stage_seat not in adapters:
        raise refuse("The stage seat is not one of the seats of this run.")
    if stage_seat == synth_provider:
        raise refuse("The stage seat cannot also write the final files: pick another seat.")
    council = {seat: a for seat, a in adapters.items() if seat != stage_seat}
    if len(council) < 2:
        raise refuse("Besides the stage seat, the council needs at least two other seats.")
    return council, (stage_seat, adapters[stage_seat])


class StepOut(BaseModel):
    stage: Stage
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    ok: bool
    error: str | None
    scores: dict[str, int] | None = None
    timeout_seconds: int | None = None
    sdk_retries: int | None = None
    retry_of: str | None = None


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    output_folder_id: uuid.UUID | None
    synth_provider: str
    status: RunStatus
    token_cap: int
    cost_cap_usd: Decimal
    tokens_used: int
    cost_usd: Decimal
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    steps: list[StepOut] = []
    #: one line per failed step ("critique by groq: critique scores could not be parsed")
    report: list[str] = []
    #: this run began with a founder survey (see /survey)
    has_survey: bool = False
    #: every seat is one underlying model: not a multi-model debate
    single_model: bool = False
    #: calls that ran out of time, and calls repeated (by the pipeline or the client library)
    timeouts: int = 0
    retries: int = 0
    #: a survey run that ended with something missing: what is kept, and where a re-run goes on
    partial: bool = False
    failed_stage: str | None = None
    resume_stages: list[str] = []


class ProviderInfo(BaseModel):
    provider: Provider
    mode: str  # "live" | "demo" | "missing"
    model: str


class PresetInfo(BaseModel):
    id: str
    label: str
    base_url: str
    needs_key: bool


class FixNoticeOut(BaseModel):
    provider: str
    version: int
    text: str


class ConfigOut(BaseModel):
    providers: list[ProviderInfo]
    presets: list[PresetInfo]
    allow_local_providers: bool
    max_token_cap: int
    max_cost_cap_usd: Decimal
    survey_available: bool  # DOCLM_URL is set; the URL itself is never sent
    fix_available: bool  # "Fix mistakes" in documents has a backend (FIX_BACKEND)
    #: the provider "Fix mistakes" sends text to, which the editor must say; None = docLM or off
    fix_provider: str | None
    fix_notice: FixNoticeOut | None  # what to show for that provider (council/consent.py)
    fix_consent_required: bool  # production: nothing is sent without a stored consent
    fix_consented: bool  # this user has agreed to the current notice
    rag_available: bool  # RAG_EMBED_DIR is set: the "Ask workspace" panel is shown
    survey_default_n: int
    survey_max_n: int
    survey_max_n_seat: int  # with a respondent seat (your own key)
    survey_default_batch: int = seat_runner.DEFAULT_BATCH
    max_survey_cost_cap_usd: Decimal = HARD_SURVEY_COST_CAP_USD


@router.get("/council/config", response_model=ConfigOut)
async def council_config(user: CurrentUser, db: DbSession) -> ConfigOut:
    """What a run started by this user would use (no secrets)."""
    have = set(await db.scalars(select(ProviderKey.provider).where(ProviderKey.user_id == user.id)))
    settings = get_settings()
    live_model = {
        Provider.anthropic: settings.council_model_anthropic,
        Provider.openai: settings.council_model_openai,
        Provider.google: settings.council_model_google,
    }
    fix_to = settings.fix_provider
    return ConfigOut(
        providers=[
            ProviderInfo(
                provider=p,
                mode=mode,
                model=live_model.get(p, "")
                if mode == "live"
                else ("canned text" if mode == "demo" else ""),
            )
            for p, mode in provider_modes(have).items()
        ],
        presets=[
            PresetInfo(id=p.id, label=p.label, base_url=p.base_url, needs_key=p.needs_key)
            for p in get_presets().values()
        ],
        allow_local_providers=settings.council_allow_local_providers,
        max_token_cap=pipeline.HARD_TOKEN_CAP,
        max_cost_cap_usd=pipeline.HARD_COST_CAP_USD,
        survey_available=bool(settings.doclm_url.strip()),
        fix_available=settings.fix_available,
        fix_provider=settings.fix_provider,
        fix_notice=FixNoticeOut(
            provider=fix_to,
            version=consent.NOTICE_VERSION,
            text=consent.notice_text(fix_to),
        )
        if fix_to
        else None,
        fix_consent_required=settings.consent_required and fix_to is not None,
        fix_consented=bool(fix_to) and await consent.has_consent(db, user.id, fix_to),
        rag_available=bool(settings.rag_embed_dir.strip()),
        survey_default_n=personas.DEFAULT_N,
        survey_max_n=personas.MAX_N,
        survey_max_n_seat=seat_runner.MAX_N_SEAT,
    )


def _bad(message: str) -> HTTPException:
    return HTTPException(422, message)


async def _seat_url(seat: SeatIn) -> str:
    """The seat's base URL, validated against the SSRF policy."""
    presets = get_presets()
    preset = presets.get(seat.preset) if seat.preset else None
    if seat.preset and preset is None:
        raise _bad(f"Seat '{seat.id}': unknown preset.")
    url = seat.base_url or (preset.base_url if preset else None)
    if not url:
        raise _bad(f"Seat '{seat.id}': choose a preset or enter a base URL.")
    try:
        return await netguard.validate_base_url(
            url,
            allow_local=get_settings().council_allow_local_providers,
            preset_hosts=preset_hosts(),
        )
    except netguard.UnsafeURL as exc:
        raise _bad(f"Seat '{seat.id}': {exc}") from None


async def _validated_seats(seats: list[SeatIn]) -> list[SeatConfig]:
    if len({s.id for s in seats}) != len(seats) or any(s.id in Provider for s in seats):
        raise _bad("Seat ids must be unique and must not reuse a built-in provider name.")
    presets = get_presets()
    out: list[SeatConfig] = []
    for seat in seats:
        if seat.price_in is None or seat.price_out is None:
            raise _bad(
                f"Seat '{seat.id}' (model '{seat.model}') has no price set, so the cost cap "
                "cannot be enforced. Enter the input and output price per million tokens "
                "(0 for a free or local model)."
            )
        if seat.token_cap > pipeline.HARD_TOKEN_CAP:
            raise _bad(
                f"Seat '{seat.id}': the per-seat token cap is at most {pipeline.HARD_TOKEN_CAP}."
            )
        key = seat.api_key.get_secret_value().strip() if seat.api_key else None
        preset = presets.get(seat.preset) if seat.preset else None
        if preset is not None and preset.needs_key and not key:
            raise _bad(f"Seat '{seat.id}': {preset.label} needs an API key.")
        out.append(
            SeatConfig(
                seat.id,
                await _seat_url(seat),
                seat.model,
                seat.price_in,
                seat.price_out,
                seat.token_cap,
                key or None,
                seat.timeout_seconds,
            )
        )
    return out


class ModelsIn(BaseModel):
    preset: str | None = None
    base_url: Annotated[str, StringConstraints(max_length=500)] | None = None
    api_key: SecretStr | None = None


class ModelsOut(BaseModel):
    ok: bool
    models: list[str]
    source: str
    error: str | None


@router.post("/workspaces/{workspace_id}/council/models", response_model=ModelsOut)
async def council_models(
    workspace_id: uuid.UUID, body: ModelsIn, user: CurrentUser, db: DbSession
) -> ModelsOut:
    """Models offered by a preset / base URL (GET {base}/models, Ollama's /api/tags as a
    fallback). Also the "Test connection" check. The key is used for this call only."""
    await require_role(db, user, workspace_id, Role.owner)
    settings = get_settings()
    seat = SeatIn(id="probe", preset=body.preset, base_url=body.base_url, model="-", token_cap=1)
    try:
        base_url = await _seat_url(seat)
    except HTTPException as exc:
        raise _bad(str(exc.detail).removeprefix("Seat 'probe': ")) from None
    result = await list_models(
        base_url,
        body.api_key.get_secret_value().strip() if body.api_key else None,
        allow_local=settings.council_allow_local_providers,
        preset_hosts=preset_hosts(),
        resolver=netguard.system_resolver,
    )
    return ModelsOut(ok=result.ok, models=result.models, source=result.source, error=result.error)


async def _decrypted_keys(db: AsyncSession, user: User) -> dict[Provider, str]:
    """The caller's own keys from the vault; a key the vault cannot open counts as not saved."""
    return await keyvault.get_keys(db, user.id)


@router.post(
    "/workspaces/{workspace_id}/council/runs",
    response_model=RunOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_run(
    workspace_id: uuid.UUID,
    body: RunIn,
    user: VerifiedUser,
    db: DbSession,
    factory: Annotated[AdapterFactory, Depends(get_adapter_factory)],
    seat_factory: Annotated[SeatFactory, Depends(get_seat_factory)],
    survey_transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_survey_transport)],
) -> RunOut:
    await require_role(db, user, workspace_id, Role.owner)
    await folder_in_workspace(db, body.output_folder_id, workspace_id)
    await quota.require_room(db, user.id)  # before any model is paid for
    if body.stage_seat is not None and body.survey is None:
        raise _bad("A stage seat is only for a run with a founder survey.")
    adapters = await council_adapters(
        db, user, body.seats, body.synth_provider, factory, seat_factory
    )
    adapters, stage = split_stage_seat(adapters, body.stage_seat, body.synth_provider)
    survey = _survey_row(body.survey, adapters, body.brief) if body.survey else None
    cost_cap = min(body.cost_cap_usd, pipeline.HARD_COST_CAP_USD)
    if stage is not None:
        cost_cap = min(cost_cap, STAGE_SEAT_COST_CAP_USD)
    # a worker rebuilds the adapters from the vault, so only a run that needs nothing typed into
    # this request can go to one
    on_worker = pipeline.worker_eligible(bool(body.seats), stage, survey_transport)
    run = CouncilRun(
        id=uuid.uuid4(),
        workspace_id=workspace_id,
        output_folder_id=body.output_folder_id,
        created_by=user.id,
        brief=body.brief,
        synth_provider=body.synth_provider,
        status=RunStatus.queued,
        single_model=pipeline.single_model(adapters),
        token_cap=min(body.token_cap, pipeline.HARD_TOKEN_CAP),
        cost_cap_usd=cost_cap,
        tokens_used=0,
        cost_usd=Decimal(0),
        worker_job={"v": 1} if on_worker else None,
    )
    db.add(run)
    if survey is not None:
        await db.flush()
        survey.run_id = run.id
        db.add(survey)
    await db.commit()
    await db.refresh(run)
    if not on_worker:
        # the decrypted keys live only inside these adapters
        pipeline.launch(run.id, adapters, survey_transport, stage_seat=stage)
    return run_summary(run, survey is not None)


def run_summary(run: CouncilRun, has_survey: bool) -> RunOut:
    out = RunOut.model_validate(run)
    out.has_survey = has_survey
    return out


def require_survey_available() -> None:
    if not get_settings().doclm_url.strip():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The founder survey is not available: DOCLM_URL is not set.",
        )


def _survey_row(body: SurveyIn, adapters: dict[str, LLMAdapter], brief: str) -> SurveyRun:
    if body.respondent_seat is None:
        if body.n > personas.MAX_N:
            raise _bad(
                f"N is at most {personas.MAX_N} with the local server; use a respondent seat."
            )
        require_survey_available()
    else:
        _check_seat_survey(body, adapters, brief)
    try:
        weights = personas.resolve_config(body.weights)
    except ValueError as exc:
        raise _bad(f"Survey weights: {exc}") from None
    seed = body.seed if body.seed is not None else secrets.randbelow(2**31)
    seat = body.respondent_seat is not None
    return SurveyRun(
        n=body.n,
        seed=seed,
        concurrency=body.concurrency or get_settings().survey_concurrency,
        weights=weights,
        respondent_seat=body.respondent_seat,
        batch_size=body.batch_size if seat else None,
        respondent_cost_cap_usd=(
            min(body.respondent_cost_cap_usd or Decimal(0), HARD_SURVEY_COST_CAP_USD)
            if seat
            else None
        ),
    )


def _check_seat_survey(body: SurveyIn, adapters: dict[str, LLMAdapter], brief: str) -> None:
    """Refuse before any call is paid for: the seat must exist, have a price, and the estimated
    spend must fit the survey's cap."""
    adapter = adapters.get(body.respondent_seat or "")
    if adapter is None:
        raise _bad("The respondent seat is not one of the seats of this run.")
    if body.respondent_cost_cap_usd is None:
        raise _bad("Set a spend cap for the survey (respondent_cost_cap_usd).")
    try:
        price = pipeline.seat_price(adapter)
    except UnknownModelPrice as exc:
        raise _bad(f"No price is configured for model '{exc.model}'.") from None
    cap = min(body.respondent_cost_cap_usd, HARD_SURVEY_COST_CAP_USD)
    est = seat_runner.estimate(body.n, body.batch_size, len(brief), price)
    if est["cost_usd"] > cap:
        raise _bad(
            f"This survey would cost about ${est['cost_usd']:.2f} but its cap is ${cap:.2f}. "
            "Lower N, use a cheaper model, or raise the cap."
        )


async def council_adapters(
    db: AsyncSession,
    user: User,
    seats: list[SeatIn],
    synth_provider: str,
    factory: AdapterFactory,
    seat_factory: SeatFactory,
) -> dict[str, LLMAdapter]:
    """The seats a run (or a resumed run) works with; 409 if they cannot make a council."""
    keys = await _decrypted_keys(db, user)
    adapters: dict[str, LLMAdapter] = dict(factory(keys))
    if seats:
        # Custom seats make their own council: native providers take part only with a key of
        # their own (no demo seats next to real ones), unless the demo mode is switched on.
        if not get_settings().council_fake:
            adapters = {p: a for p, a in adapters.items() if Provider(p) in keys}
        for seat in await _validated_seats(seats):
            adapters[seat.seat_id] = seat_factory(seat)
    if len(adapters) < 2 or synth_provider not in adapters:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The council needs at least two seats, and the synthesis seat must be one of them. "
            "Add a provider API key under Settings or add an OpenAI-compatible seat.",
        )
    await keyvault.mark_used(db, user.id, [p for p in keys if p.value in adapters])
    await db.commit()
    return adapters


async def _mark_partial(out: RunOut, run: CouncilRun) -> bool:
    """For a survey run: "partial" is worked out from what is stored; `status` stays as it is."""
    if resume := await job.resume_point(run):
        out.partial, out.failed_stage = True, resume.failed_stage
        out.resume_stages = list(resume.stages)
    return out.partial


async def _run_out(db: AsyncSession, run: CouncilRun) -> RunOut:
    steps = (
        await db.scalars(
            select(CouncilStep).where(CouncilStep.run_id == run.id).order_by(CouncilStep.created_at)
        )
    ).all()
    survey = await db.get(SurveyRun, run.id)
    out = run_summary(run, survey is not None)
    out.steps = [
        StepOut(
            stage=s.stage,
            provider=s.provider,
            model=s.model,
            input_tokens=s.input_tokens,
            output_tokens=s.output_tokens,
            cost_usd=s.cost_usd,
            ok=s.error is None,
            error=s.error,
            scores=s.scores,
            timeout_seconds=s.timeout_seconds,
            sdk_retries=s.sdk_retries,
            retry_of=s.retry_of,
        )
        for s in steps
    ]
    out.report = [f"{s.stage.value} by {s.provider}: {s.error}" for s in steps if s.error]
    out.timeouts = sum(1 for s in steps if (s.error or "").startswith("timed out"))
    out.retries = sum((s.retry_of is not None) + (s.sdk_retries or 0) for s in steps)
    if survey is not None and await _mark_partial(out, run):
        out.report.append(f"partial: failed at {out.failed_stage}")
    if survey is not None and (dropped := await job.dropped_duplicates(run.id)):
        out.report.append(
            f"contracts: {len(dropped)} repeated endpoint or schema left out (the first was "
            f"kept): {', '.join(dropped)}"
        )
    if survey is not None and survey.revised_plan is not None:
        if not survey.changes:
            out.report.append("survey did not change the plan")
        if survey.rejected_changes:
            counts = outputs.rejected_by_reason(survey.rejected_changes)
            reasons = ", ".join(f"{k.replace('_', ' ')} x{v}" for k, v in counts.items())
            out.report.append(f"{len(survey.rejected_changes)} patches rejected: {reasons}")
    if survey is not None and run.status not in pipeline.ACTIVE:
        files = await job.artifacts(run.id)
        if earlier := sorted(n for n, c in files.items() if outputs.is_earlier(c)):
            out.report.append(
                f"not regenerated, kept from an earlier plan and marked: {', '.join(earlier)}"
            )
        if run.status == RunStatus.done and "PRD.md" not in files:
            out.report.append("the synthesis stage did not produce PRD.md")
    if survey is not None:  # files that failed their checks are not saved: say so here
        for problems in (survey.contract_problems, survey.architecture_problems):
            out.report += [
                f"{name} not saved: {'; '.join(found)}" for name, found in (problems or {}).items()
            ]
    return out


@router.get("/workspaces/{workspace_id}/council/runs", response_model=list[RunOut])
async def list_runs(workspace_id: uuid.UUID, user: CurrentUser, db: DbSession) -> list[RunOut]:
    await require_role(db, user, workspace_id, Role.owner)
    runs = await db.scalars(
        select(CouncilRun)
        .where(CouncilRun.workspace_id == workspace_id)
        .order_by(CouncilRun.created_at.desc())
        .limit(10)
    )
    runs = list(runs)
    surveyed = set(
        await db.scalars(select(SurveyRun.run_id).where(SurveyRun.run_id.in_([r.id for r in runs])))
    )
    out = [run_summary(run, run.id in surveyed) for run in runs]
    for row, run in zip(out, runs, strict=True):
        if row.has_survey:  # at most ten rows; each needs a few queries of its own
            await _mark_partial(row, run)
    return out


@router.get("/council/runs/{run_id}", response_model=RunOut)
async def get_run(run_id: uuid.UUID, user: CurrentUser, db: DbSession) -> RunOut:
    run = await db.get(CouncilRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    await require_role(db, user, run.workspace_id, Role.owner)
    return await _run_out(db, run)


class EstimateIn(BaseModel):
    model: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    n: int = Field(ge=1, le=seat_runner.MAX_N_SEAT)
    batch_size: int = Field(
        default=seat_runner.DEFAULT_BATCH, ge=seat_runner.MIN_BATCH, le=seat_runner.MAX_BATCH
    )
    brief_chars: int = Field(ge=1, le=20_000)
    #: a custom seat's own price (USD per million tokens); left out = the price table
    price_in: Decimal | None = Field(default=None, ge=0, le=10_000)
    price_out: Decimal | None = Field(default=None, ge=0, le=10_000)


class EstimateOut(BaseModel):
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    max_cost_cap_usd: Decimal = HARD_SURVEY_COST_CAP_USD
    note: str = (
        "An estimate. Simulated respondents are hypotheses to test, not market evidence. "
        "The cap you set is enforced on the metered spend and stops the survey, resumable."
    )


@router.post("/workspaces/{workspace_id}/council/survey/estimate", response_model=EstimateOut)
async def estimate_survey(
    workspace_id: uuid.UUID, body: EstimateIn, user: CurrentUser, db: DbSession
) -> EstimateOut:
    """What a survey answered by your own model would roughly cost, before you start it. Sends
    nothing to any provider."""
    await require_role(db, user, workspace_id, Role.owner)
    if (body.price_in is None) != (body.price_out is None):
        raise _bad("Give both prices or neither.")
    if body.price_in is not None and body.price_out is not None:
        price = Price(body.price_in, body.price_out)
    else:
        try:
            price = price_for(body.model)
        except UnknownModelPrice:
            raise _bad(
                "No price is configured for this model; give price_in and price_out."
            ) from None
    return EstimateOut(**seat_runner.estimate(body.n, body.batch_size, body.brief_chars, price))

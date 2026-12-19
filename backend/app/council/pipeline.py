"""Council run: drafts in parallel -> each critiques the others -> one synthesis -> files.

Runs as an in-process asyncio task. All database writes happen here in the orchestrator, one
short session at a time; the parallel provider calls never touch the database.
"""

import asyncio
import hashlib
import logging
import uuid
from collections.abc import Coroutine
from dataclasses import dataclass, field, replace
from datetime import timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import httpx
from sqlalchemy import and_, func, not_, or_, select, update

from app.council import model_text, prompts
from app.council.adapters.base import (
    SENT_REQUESTS,
    Completion,
    LLMAdapter,
    ProviderError,
    ProviderTimeout,
)
from app.council.prices import Price, UnknownModelPrice, price_for
from app.db import SessionLocal
from app.models import (
    CouncilRun,
    CouncilStep,
    File,
    FileKind,
    Folder,
    RunStatus,
    Stage,
    SurveyRun,
)
from app.observability import COUNCIL_RUNS_FINISHED
from app.services import storage
from app.services.storage_contract import POOL_FULL, StorageQuotaExceeded

if TYPE_CHECKING:  # job imports this module
    from app.council.survey.job import Resume

logger = logging.getLogger(__name__)

HARD_TOKEN_CAP = 200_000
HARD_COST_CAP_USD = Decimal(5)
#: a seat's time limit per attempt, where the seat has none of its own
DEFAULT_SEAT_TIMEOUT_SECONDS = 110
#: the pipeline gives up this long after the seat's limit, which also bounds the client
#: library's own retry
TIMEOUT_MARGIN_SECONDS = 10
# Output allowance per call (for Claude this includes thinking tokens).
MAX_TOKENS = {
    Stage.draft: 4000,
    Stage.critique: 3000,
    Stage.synthesis: 12000,
    Stage.revision: 4000,
    Stage.contracts: 6000,
    Stage.architecture: 3000,
}
# drafts and critiques of seats that are one model are sampled at these, by seat order
SEAT_TEMPERATURES = (0.3, 0.8, 0.55, 1.0, 0.7)
LOOP_PENALTY = 1.15
# A seat with less than this left under its own token cap sits the stage out.
MIN_OUTPUT_TOKENS = 200
ACTIVE = (
    RunStatus.queued,
    RunStatus.surveying,
    RunStatus.revising,
    RunStatus.contracting,
    RunStatus.drafting,
    RunStatus.critiquing,
    RunStatus.synthesizing,
)

# Replicas share one database but each run is a task in one process. That process writes its id and
# a lease into the run and renews it; a run whose lease lapsed lost its process. LEASE_SECONDS must
# stay well above HEARTBEAT_SECONDS so one slow database call does not look like a death.
PROCESS_ID = uuid.uuid4().hex
LEASE_SECONDS = 60
HEARTBEAT_SECONDS = 15

# strong references so running tasks are not collected, and so one run can be cancelled
_tasks: dict[uuid.UUID, asyncio.Task[None]] = {}


def seat_price(adapter: LLMAdapter) -> Price:
    """The seat's own price (custom OpenAI-compatible seats carry one, 0 = free) or the table
    price for its model. Raises UnknownModelPrice: a model without a price cannot be run."""
    own = getattr(adapter, "price", None)
    return own if own is not None else price_for(adapter.model)


def seat_timeout(adapter: LLMAdapter) -> float:
    return getattr(adapter, "timeout_seconds", None) or DEFAULT_SEAT_TIMEOUT_SECONDS


@dataclass(frozen=True)
class Call:
    provider: str  # seat id: a native provider name or a custom seat id
    adapter: LLMAdapter
    stage: Stage
    system: str
    user: str
    #: tokens the seat may still use under its own cap (None = no per-seat cap)
    seat_tokens_left: int | None = None
    #: draft seat ids a critique should score
    expect: tuple[str, ...] = ()
    #: temperature, seed, repetition_penalty; None = the provider's defaults
    sampling: dict | None = None
    #: why this call repeats an earlier one: "repetition loop", "token limit", "unusable reply"
    retry_of: str | None = None
    #: filled while the call is made: timeout_seconds, sdk_retries, timed_out
    record: dict = field(default_factory=dict, compare=False)

    @property
    def input_estimate(self) -> int:
        return (len(self.system) + len(self.user)) // 4 + 1

    @property
    def max_tokens(self) -> int:
        allowance = MAX_TOKENS[self.stage]
        if self.seat_tokens_left is None:
            return allowance
        return max(0, min(allowance, self.seat_tokens_left - self.input_estimate))

    def estimate(self) -> tuple[int, Decimal]:
        """Worst-case (tokens, cost): input at ~4 chars per token plus the full output allowance."""
        cost = seat_price(self.adapter).cost(self.input_estimate, self.max_tokens)
        return self.input_estimate + self.max_tokens, cost


@dataclass
class Budget:
    token_cap: int
    cost_cap: Decimal
    tokens: int = 0
    cost: Decimal = Decimal(0)
    seat_tokens: dict[str, int] = field(default_factory=dict)

    def call(
        self,
        seat: str,
        adapter: LLMAdapter,
        stage: Stage,
        system: str,
        user: str,
        expect: tuple[str, ...] = (),
        sampling: dict | None = None,
        retry_of: str | None = None,
    ) -> Call:
        cap = getattr(adapter, "token_cap", None)
        left = None if cap is None else cap - self.seat_tokens.get(seat, 0)
        return Call(seat, adapter, stage, system, user, left, expect, sampling, retry_of)

    def affordable(self, calls: list[Call]) -> bool:
        """Would this whole stage fit? Checked once for all its parallel calls together, so
        three calls cannot each pass the same check and overshoot between them."""
        estimates = [call.estimate() for call in calls]
        return (
            self.tokens + sum(t for t, _ in estimates) <= self.token_cap
            and self.cost + sum(c for _, c in estimates) <= self.cost_cap
        )

    def charge(self, call: Call, completion: Completion) -> Decimal:
        cost = seat_price(call.adapter).cost(completion.input_tokens, completion.output_tokens)
        used = completion.input_tokens + completion.output_tokens
        self.tokens += used
        self.cost += cost
        self.seat_tokens[call.provider] = self.seat_tokens.get(call.provider, 0) + used
        return cost


def stage_estimate_tokens(adapters: list[LLMAdapter], brief: str) -> int:
    """Token reservation for the draft stage with these adapters (used to size caps)."""
    user = prompts.draft_user(brief)
    return sum(
        Call("seat", a, Stage.draft, prompts.DRAFT_SYSTEM, user).estimate()[0] for a in adapters
    )


def single_model(adapters: dict) -> bool:
    """True when every seat resolves to the same underlying model."""
    keys = {getattr(a, "model_key", f"{type(a).__name__}|{a.model}") for a in adapters.values()}
    return len(adapters) >= 2 and len(keys) == 1


def seat_sampling(base_seed: int, order: int, seat: str, stage: Stage) -> dict:
    digest = hashlib.sha256(f"{base_seed}:{seat}:{stage.value}".encode()).digest()
    return {
        "temperature": SEAT_TEMPERATURES[order % len(SEAT_TEMPERATURES)],
        "seed": int.from_bytes(digest[:4], "big") % 2**31,
    }


def safe_error(exc: BaseException) -> str:
    """A description that is safe to store and show: never the exception's own message, which
    can quote request details such as an API key."""
    if isinstance(exc, ProviderError):
        return f"provider returned HTTP {exc.status}" if exc.status else "provider call failed"
    if isinstance(exc, TimeoutError):
        return "timed out"
    return type(exc).__name__


async def _invoke(call: Call) -> Completion | BaseException:
    options = {}
    if call.sampling and getattr(call.adapter, "accepts_sampling", False):
        options["sampling"] = call.sampling
    limit = seat_timeout(call.adapter)
    call.record["timeout_seconds"] = int(limit)
    sent = [0]
    SENT_REQUESTS.set(sent)  # each call runs in its own task or one after another
    try:
        completion = await asyncio.wait_for(
            call.adapter.complete(call.system, call.user, call.max_tokens, **options),
            limit + TIMEOUT_MARGIN_SECONDS,
        )
        # cleaned before anything stores it, compares it or passes it to another call
        return replace(completion, text=model_text.sanitise(completion.text))
    except Exception as exc:  # noqa: BLE001  (any provider failure is recorded, not raised)
        if isinstance(exc, TimeoutError | ProviderTimeout):
            call.record["timed_out"] = f"timed out after {limit:g} s"
        logger.warning(
            "council call failed: provider=%s stage=%s error=%s",
            call.provider,
            call.stage.value,
            call.record.get("timed_out") or safe_error(exc),
        )
        return exc
    finally:
        if sent[0]:  # only some adapters can count
            call.record["sdk_retries"] = sent[0] - 1


async def _set_status(run_id: uuid.UUID, status: RunStatus, error: str | None = None) -> None:
    values: dict = {"status": status}
    if status not in ACTIVE:
        values |= {"error": error, "finished_at": func.now()}
        COUNCIL_RUNS_FINISHED.labels(status.value).inc()
    async with SessionLocal() as db:
        # a cancelled run stays cancelled, whatever its dying task still tries to record
        await db.execute(
            update(CouncilRun)
            .where(CouncilRun.id == run_id, CouncilRun.status != RunStatus.cancelled)
            .values(**values)
        )
        await db.commit()


def _degenerate(call: Call, result: Completion | BaseException) -> str | None:
    """Why a reply should be asked for again. Servers do not all say that a reply was cut
    off, so the token limit is read from the token count."""
    if isinstance(result, BaseException):
        return None
    if model_text.is_looping(result.text):
        return "repetition loop"
    return "token limit" if result.output_tokens >= call.max_tokens else None


async def _attempts(
    budget: Budget, call: Call, result: Completion | BaseException
) -> list[tuple[Call, Completion | BaseException, Decimal, str | None]]:
    """One call and, if it looped or hit the token limit, its single retry with a repetition
    penalty: [(call, result, cost, why its output is not used)]."""

    def charge(made: Call, got: Completion | BaseException) -> Decimal:
        return Decimal(0) if isinstance(got, BaseException) else budget.charge(made, got)

    cost = charge(call, result)
    why = _degenerate(call, result)
    if why is None:
        return [(call, result, cost, None)]
    again = budget.call(
        call.provider,
        call.adapter,
        call.stage,
        call.system,
        call.user,
        call.expect,
        (call.sampling or {}) | {"repetition_penalty": LOOP_PENALTY},
        retry_of=why,
    )
    if again.max_tokens < MIN_OUTPUT_TOKENS or not budget.affordable([again]):
        # a cut-off reply is still usable by the checks that follow; a looping one is not
        unused = f"discarded: {why}, and no budget to retry" if "loop" in why else None
        return [(call, result, cost, unused)]
    second = await _invoke(again)
    still = _degenerate(again, second)
    unused = "discarded: still repeating after the retry" if still == "repetition loop" else None
    return [
        (call, result, cost, f"discarded: {why}; retried once with a repetition penalty"),
        (again, second, charge(again, second), unused),
    ]


async def _run_stage(
    run_id: uuid.UUID,
    budget: Budget,
    status: RunStatus,
    all_calls: list[Call],
    *,
    retry_loops: bool = False,
) -> dict[str, str] | None:
    """Run one stage's calls in parallel and record them. Returns the successful outputs by
    seat, or None if the stage did not fit in the budget (the run is then `capped`). A seat that
    is out of its own token cap sits the stage out; a critique whose scores cannot be parsed is
    recorded as failed. Neither stops the run. With `retry_loops` (survey runs), a reply that
    loops or hits the token limit is asked for once more; both calls are recorded and paid."""
    calls = [c for c in all_calls if c.max_tokens >= MIN_OUTPUT_TOKENS]
    over_cap = [c for c in all_calls if c not in calls]
    if not budget.affordable(calls):
        why = None
        if retry_loops and calls:  # a survey run: say which stage did not fit
            why = f"Stopped at the cap before the {calls[0].stage.value} stage."
        await _set_status(run_id, RunStatus.capped, why)
        return None
    await _set_status(run_id, status)
    results = await asyncio.gather(*(_invoke(call) for call in calls))
    made: list[tuple[Call, Completion | BaseException, Decimal, str | None]] = []
    for call, result in zip(calls, results, strict=True):
        if retry_loops:
            made += await _attempts(budget, call, result)
        else:
            failed = isinstance(result, BaseException)
            cost = Decimal(0) if failed else budget.charge(call, result)
            made.append((call, result, cost, None))

    outputs: dict[str, str] = {}
    for call in over_cap:
        await _record(run_id, call, error="seat token cap reached")
    for call, result, cost, unused in made:
        values: dict = {"error": unused}
        if isinstance(result, BaseException):
            values["error"] = call.record.get("timed_out") or safe_error(result)
        else:
            values |= {
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "cost_usd": cost,
                "output_text": result.text,
            }
            if call.stage == Stage.critique and not unused:
                values["scores"] = prompts.parse_scores(result.text, call.expect)
                if values["scores"] is None:
                    values["error"] = "critique scores could not be parsed"
            if values["error"] is None:
                outputs[call.provider] = result.text
        await _record(run_id, call, **values)
    async with SessionLocal() as db:
        await db.execute(
            update(CouncilRun)
            .where(CouncilRun.id == run_id)
            .values(tokens_used=budget.tokens, cost_usd=budget.cost)
        )
        await db.commit()
    return outputs


async def _record(run_id: uuid.UUID, call: Call, **values: object) -> None:
    """One step row. Committed one at a time so `created_at` keeps their order."""
    async with SessionLocal() as db:
        db.add(
            CouncilStep(
                run_id=run_id,
                stage=call.stage,
                provider=call.provider,
                model=call.adapter.model,
                timeout_seconds=call.record.get("timeout_seconds"),
                sdk_retries=call.record.get("sdk_retries"),
                retry_of=call.retry_of,
                **values,
            )
        )
        await db.commit()


async def _save_files(run: CouncilRun, files: dict[str, str], *, survey: bool = False) -> None:
    if survey:  # exports of a survey run carry the "simulated respondents" line
        from app.council.survey import job, outputs

        for name, content in files.items():
            await job.save_artifact(run.id, name, content)
        files = {name: outputs.labelled(name, content) for name, content in files.items()}
    await write_folder_files(run, files)


async def write_folder_files(run: CouncilRun, files: dict[str, str]) -> None:
    """The council's files, as they are, into the run's output folder."""
    from app.routers.blobs import add_version  # local import: routers import this module

    async with SessionLocal() as db:
        folder_id = run.output_folder_id
        if folder_id is not None and await db.get(Folder, folder_id) is None:
            folder_id = None  # the folder was deleted while the run was in flight
        for name in prompts.ALLOWED_FILES:
            if name not in files:
                continue
            stored = await storage.save_bytes(files[name].encode())
            row = File(
                id=uuid.uuid4(),
                workspace_id=run.workspace_id,
                folder_id=folder_id,
                name=name,
                kind=FileKind.blob,
                created_by=run.created_by,
            )
            db.add(row)
            await db.flush()
            await add_version(db, row, run.created_by, stored, "text/markdown")
        await db.commit()


async def _run(
    run_id: uuid.UUID,
    adapters: dict[str, LLMAdapter],
    survey_transport: httpx.AsyncBaseTransport | None = None,
    later_stages_only: bool = False,
    stage_seat: tuple[str, LLMAdapter] | None = None,
    resume: "Resume | None" = None,
) -> None:
    adapters = {str(seat): adapter for seat, adapter in adapters.items()}
    async with SessionLocal() as db:
        run = await db.get_one(CouncilRun, run_id)
    try:
        for adapter in [*adapters.values(), *([stage_seat[1]] if stage_seat else [])]:
            seat_price(adapter)
    except UnknownModelPrice as exc:
        await _set_status(
            run_id,
            RunStatus.failed,
            f"No price is configured for model '{exc.model}', so the cost cap cannot be "
            "enforced. Add it to COUNCIL_PRICES and try again.",
        )
        return

    async with SessionLocal() as db:
        survey_row = await db.get(SurveyRun, run_id)
        survey = survey_row is not None
        survey_seed = survey_row.seed if survey_row else 0
        # a resumed run keeps what it already spent, so the caps hold across resumes
        used = await db.execute(
            select(
                CouncilStep.provider,
                func.sum(CouncilStep.input_tokens + CouncilStep.output_tokens),
            )
            .where(CouncilStep.run_id == run_id)
            .group_by(CouncilStep.provider)
        )
        seat_tokens = {provider: int(total) for provider, total in used.all()}
    budget = Budget(
        run.token_cap,
        run.cost_cap_usd,
        tokens=run.tokens_used or 0,
        cost=run.cost_usd or Decimal(0),
        seat_tokens=seat_tokens,
    )
    if not survey:
        await _council_stages(run, adapters, budget, run.brief)
        return

    from app.council.survey import job  # local import: job imports this module

    # revision, contracts and architecture: the stage seat if one was chosen, else the writer
    editor = stage_seat or (run.synth_provider, adapters[run.synth_provider])
    if resume is not None:  # a partial run: only what is missing
        prepared = await job.prepare_resume(run, editor, budget, resume)
    elif later_stages_only:  # a finished survey: no persona is asked
        prepared = await job.prepare_rerun(run, editor, budget)
    else:
        prepared = await job.run_survey_stages(
            run, editor, budget, survey_transport, adapters=adapters
        )
    if prepared is None:
        return
    plan, contract = prepared  # the stages below work from this plan
    await _council_stages(
        run,
        adapters,
        budget,
        plan,
        survey_seed=survey_seed,
        editor=editor,
        contract=contract,
        resume=resume,
    )


async def _council_stages(
    run: CouncilRun,
    adapters: dict[str, LLMAdapter],
    budget: Budget,
    brief: str,
    *,
    survey_seed: int | None = None,
    editor: tuple[str, LLMAdapter] | None = None,
    contract: str | None = None,
    resume: "Resume | None" = None,
) -> None:
    """Drafts, critiques, synthesis and the files. The same code for a plain run, a survey run,
    a re-run and a resumed one. In a survey run (`editor` set) the synthesis files are saved as
    soon as they exist, and ARCHITECTURE.md comes last, from the contract. A resumed run skips
    the stages whose output it still has."""
    run_id = run.id
    survey = editor is not None
    # one model in several seats would answer alike, so each seat then samples differently
    base_seed = survey_seed if survey_seed is not None else run.id.int % 2**31
    order = {seat: i for i, seat in enumerate(adapters)}

    def varied(seat: str, stage: Stage) -> dict | None:
        if not single_model(adapters):
            return None
        return seat_sampling(base_seed, order[seat], seat, stage)

    if resume is None or "synthesis" in resume.stages:
        drafts = resume.drafts if resume else None
        if drafts is None:
            drafts = await _run_stage(
                run_id,
                budget,
                RunStatus.drafting,
                [
                    budget.call(
                        p,
                        a,
                        Stage.draft,
                        prompts.DRAFT_SYSTEM,
                        prompts.draft_user(brief),
                        sampling=varied(p, Stage.draft),
                    )
                    for p, a in adapters.items()
                ],
                retry_loops=survey,
            )
        if drafts is None:
            return
        if len(drafts) < 2:
            await _set_status(
                run_id, RunStatus.failed, "Fewer than two providers produced a draft."
            )
            return

        critiques = resume.critiques if resume else None
        if critiques is None:
            critiques = await _run_stage(
                run_id,
                budget,
                RunStatus.critiquing,
                [
                    budget.call(
                        p,
                        adapters[p],
                        Stage.critique,
                        prompts.CRITIQUE_SYSTEM,
                        prompts.critique_user(brief, {q: d for q, d in drafts.items() if q != p}),
                        expect=tuple(q for q in drafts if q != p),
                        sampling=varied(p, Stage.critique),
                    )
                    for p in drafts
                ],
                retry_loops=survey,
            )
        if critiques is None:
            return

        synth = run.synth_provider
        synthesis = await _run_stage(
            run_id,
            budget,
            RunStatus.synthesizing,
            [
                budget.call(
                    synth,
                    adapters[synth],
                    Stage.synthesis,
                    prompts.SYNTHESIS_SYSTEM,
                    prompts.synthesis_user(brief, drafts, critiques),
                )
            ],
            retry_loops=survey,
        )
        if synthesis is None:
            return
        if synth not in synthesis:
            await _set_status(run_id, RunStatus.failed, "The synthesis call failed.")
            return

        files = prompts.parse_files(synthesis[synth])
        # in a survey run ARCHITECTURE.md is written by its own stage, from the contracts
        required = ("AGENTS.md",) if survey else prompts.REQUIRED_FILES
        if survey:  # kept at once: whatever fails from here on, these exist
            files.pop("ARCHITECTURE.md", None)
            await _save_survey_files(run, files, brief)
        missing = [name for name in required if name not in files]
        if missing:
            await _set_status(
                run_id,
                RunStatus.failed,
                f"The synthesis output is missing {' and '.join(missing)}.",
            )
            return
        if not survey:
            await _save_files(run, files)

    if editor is not None and (resume is None or "architecture" in resume.stages):
        from app.council.survey import job

        architecture, stopped = await job.write_architecture(run, editor, budget, brief, contract)
        if stopped:
            return
        if architecture:
            await _save_survey_files(run, {"ARCHITECTURE.md": architecture}, brief)
    await _set_status(run_id, RunStatus.done)


async def _save_survey_files(run: CouncilRun, files: dict[str, str], plan: str) -> None:
    from app.council.survey import job

    await job.record_plan(run.id, [n for n in prompts.ALLOWED_FILES if n in files], plan)
    await _save_files(run, files, survey=True)


async def run_council(
    run_id: uuid.UUID,
    adapters: dict[str, LLMAdapter],
    survey_transport: httpx.AsyncBaseTransport | None = None,
    later_stages_only: bool = False,
    stage_seat: tuple[str, LLMAdapter] | None = None,
    resume: "Resume | None" = None,
) -> None:
    from app.council.survey import job

    try:
        await _run(run_id, adapters, survey_transport, later_stages_only, stage_seat, resume)
    except StorageQuotaExceeded:
        logger.error("council run %s: the storage pool is full", run_id)
        await _set_status(run_id, RunStatus.failed, POOL_FULL)
    except Exception as exc:  # noqa: BLE001
        logger.error("council run %s crashed: %s", run_id, type(exc).__name__)
        await _set_status(run_id, RunStatus.failed, f"Internal error ({type(exc).__name__}).")
    finally:  # also after a cancel: files that were not replaced must say so in the folder
        try:
            await job.publish_earlier(run_id)
        except Exception as exc:  # noqa: BLE001
            logger.error("council run %s: marking files failed: %s", run_id, type(exc).__name__)


def launch(
    run_id: uuid.UUID,
    adapters: dict[str, LLMAdapter],
    survey_transport: httpx.AsyncBaseTransport | None = None,
    later_stages_only: bool = False,
    stage_seat: tuple[str, LLMAdapter] | None = None,
    resume: "Resume | None" = None,
) -> None:
    task = asyncio.create_task(
        _leased(
            run_id,
            run_council(run_id, adapters, survey_transport, later_stages_only, stage_seat, resume),
        ),
        name=f"council-{run_id}",
    )
    _tasks[run_id] = task

    def forget(done: asyncio.Task[None]) -> None:
        if _tasks.get(run_id) is done:
            del _tasks[run_id]

    task.add_done_callback(forget)


async def _renew(run_id: uuid.UUID) -> bool:
    """Extend this process's lease. False if the run is no longer active (cancelled by another
    replica, or failed by a sweep): the caller must stop."""
    async with SessionLocal() as db:
        owned = await db.scalar(
            update(CouncilRun)
            .where(CouncilRun.id == run_id, CouncilRun.status.in_(ACTIVE))
            .values(
                owner_id=PROCESS_ID,
                lease_expires_at=func.now() + timedelta(seconds=LEASE_SECONDS),
            )
            .returning(CouncilRun.id)
        )
        await db.commit()
    return owned is not None


async def _leased(run_id: uuid.UUID, work: Coroutine[Any, Any, None]) -> None:
    """Run `work` while holding the run's lease; stop it if the run stops being active."""
    inner = asyncio.ensure_future(work)
    try:
        await _renew(run_id)
        while True:
            done, _ = await asyncio.wait([inner], timeout=HEARTBEAT_SECONDS)
            if done:
                break
            try:
                alive = await _renew(run_id)
            except Exception as exc:  # noqa: BLE001  a database blip is not a reason to stop
                logger.error("council run %s: lease renewal failed: %s", run_id, type(exc).__name__)
                continue
            if not alive:  # cancelled on another replica, or swept as dead
                inner.cancel()
                break
        await asyncio.wait([inner])
        if inner.cancelled():
            return
        inner.result()
    except asyncio.CancelledError:
        inner.cancel()
        await asyncio.wait([inner])
        raise
    finally:
        try:
            async with SessionLocal() as db:
                await db.execute(
                    update(CouncilRun)
                    .where(CouncilRun.id == run_id, CouncilRun.owner_id == PROCESS_ID)
                    .values(owner_id=None, lease_expires_at=None)
                )
                await db.commit()
        except Exception as exc:  # noqa: BLE001
            logger.error("council run %s: lease release failed: %s", run_id, type(exc).__name__)


def is_running(run_id: uuid.UUID) -> bool:
    task = _tasks.get(run_id)
    return task is not None and not task.done()


async def cancel(run_id: uuid.UUID) -> bool:
    """Mark an active run cancelled and stop its task. False if it was not active."""
    async with SessionLocal() as db:
        changed = await db.scalar(
            update(CouncilRun)
            .where(CouncilRun.id == run_id, CouncilRun.status.in_(ACTIVE))
            .values(status=RunStatus.cancelled, error=None, finished_at=func.now())
            .returning(CouncilRun.id)
        )
        await db.commit()
    if changed is None:
        return False
    if task := _tasks.get(run_id):
        task.cancel()
        await asyncio.wait([task], timeout=10)
    return True


def _waiting_for_worker():
    """Queued for a worker that has not claimed it yet: nothing has died."""
    return and_(
        CouncilRun.worker_job.is_not(None),
        CouncilRun.status == RunStatus.queued,
        CouncilRun.lease_expires_at.is_(None),
    )


def _not_leased():
    """Active, and no live process vouches for it."""
    return and_(
        CouncilRun.status.in_(ACTIVE),
        not_(_waiting_for_worker()),
        or_(CouncilRun.lease_expires_at.is_(None), CouncilRun.lease_expires_at < func.now()),
    )


async def fail_interrupted_runs(*, grace_for_unleased: bool = False) -> int:
    """Fail active runs whose process is gone: no lease, or a lapsed one. A run another replica is
    still renewing is left alone, so restarting one replica no longer kills the others' runs.
    `grace_for_unleased` (the periodic sweep) skips runs that never had a lease: a run claimed a
    moment ago has none until its task starts."""
    async with SessionLocal() as db:
        cond = (
            and_(CouncilRun.status.in_(ACTIVE), CouncilRun.lease_expires_at < func.now())
            if grace_for_unleased
            else _not_leased()
        )
        ids = (await db.scalars(select(CouncilRun.id).where(cond))).all()
        if ids:
            await db.execute(
                update(CouncilRun)
                .where(CouncilRun.id.in_(ids), CouncilRun.status.in_(ACTIVE))
                .values(
                    status=RunStatus.failed,
                    error="Interrupted by a server restart.",
                    finished_at=func.now(),
                    owner_id=None,
                    lease_expires_at=None,
                )
            )
            await db.commit()
        return len(ids)


def worker_eligible(
    custom_seats: bool, stage_seat: object, survey_transport: object, resumed: bool = False
) -> bool:
    """Can a worker process run this? Only if nothing it needs lives only in the request: a key
    typed into a custom seat (never stored), a stage seat (same), a test transport, a resume point."""
    from app.config import get_settings

    settings = get_settings()
    return (
        settings.council_execution == "worker"
        and settings.storage_backend == "local"  # the worker is given no NexusCloud settings
        and not custom_seats
        and stage_seat is None
        and survey_transport is None
        and not resumed
    )


async def fail_unclaimed(max_age_seconds: int) -> int:
    """Fail worker-run runs no worker picked up: usually there is no worker."""
    async with SessionLocal() as db:
        ids = (
            await db.scalars(
                select(CouncilRun.id).where(
                    _waiting_for_worker(),
                    CouncilRun.created_at < func.now() - timedelta(seconds=max_age_seconds),
                )
            )
        ).all()
        for run_id in ids:
            await db.execute(
                update(CouncilRun)
                .where(CouncilRun.id == run_id, _waiting_for_worker())
                .values(
                    status=RunStatus.failed,
                    error="No worker picked this run up. Is the worker running?",
                    finished_at=func.now(),
                )
            )
        await db.commit()
        return len(ids)

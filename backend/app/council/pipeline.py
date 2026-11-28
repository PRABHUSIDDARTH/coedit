"""Council run: drafts in parallel -> each critiques the others -> one synthesis -> files.

Runs as an in-process asyncio task. All database writes happen here in the orchestrator, one
short session at a time; the parallel provider calls never touch the database.
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

import httpx
from sqlalchemy import func, select, update

from app.council import prompts
from app.council.adapters.base import Completion, LLMAdapter, ProviderError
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
from app.services import storage

logger = logging.getLogger(__name__)

HARD_TOKEN_CAP = 200_000
HARD_COST_CAP_USD = Decimal(5)
CALL_TIMEOUT_SECONDS = 120
# Output allowance per call (for Claude this includes thinking tokens).
MAX_TOKENS = {
    Stage.draft: 4000,
    Stage.critique: 3000,
    Stage.synthesis: 12000,
    Stage.revision: 4000,
    Stage.contracts: 6000,
}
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

# strong references so running tasks are not collected, and so one run can be cancelled
_tasks: dict[uuid.UUID, asyncio.Task[None]] = {}


def seat_price(adapter: LLMAdapter) -> Price:
    """The seat's own price (custom OpenAI-compatible seats carry one, 0 = free) or the table
    price for its model. Raises UnknownModelPrice: a model without a price cannot be run."""
    own = getattr(adapter, "price", None)
    return own if own is not None else price_for(adapter.model)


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
    ) -> Call:
        cap = getattr(adapter, "token_cap", None)
        left = None if cap is None else cap - self.seat_tokens.get(seat, 0)
        return Call(seat, adapter, stage, system, user, left, expect)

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


def safe_error(exc: BaseException) -> str:
    """A description that is safe to store and show: never the exception's own message, which
    can quote request details such as an API key."""
    if isinstance(exc, ProviderError):
        return f"provider returned HTTP {exc.status}" if exc.status else "provider call failed"
    if isinstance(exc, TimeoutError):
        return "timed out"
    return type(exc).__name__


async def _invoke(call: Call) -> Completion | BaseException:
    try:
        return await asyncio.wait_for(
            call.adapter.complete(call.system, call.user, call.max_tokens), CALL_TIMEOUT_SECONDS
        )
    except Exception as exc:  # noqa: BLE001  (any provider failure is recorded, not raised)
        logger.warning(
            "council call failed: provider=%s stage=%s error=%s",
            call.provider,
            call.stage.value,
            safe_error(exc),
        )
        return exc


async def _set_status(run_id: uuid.UUID, status: RunStatus, error: str | None = None) -> None:
    values: dict = {"status": status}
    if status not in ACTIVE:
        values |= {"error": error, "finished_at": func.now()}
    async with SessionLocal() as db:
        # a cancelled run stays cancelled, whatever its dying task still tries to record
        await db.execute(
            update(CouncilRun)
            .where(CouncilRun.id == run_id, CouncilRun.status != RunStatus.cancelled)
            .values(**values)
        )
        await db.commit()


async def _run_stage(
    run_id: uuid.UUID, budget: Budget, status: RunStatus, all_calls: list[Call]
) -> dict[str, str] | None:
    """Run one stage's calls in parallel and record them. Returns the successful outputs by
    seat, or None if the stage did not fit in the budget (the run is then `capped`). A seat that
    is out of its own token cap sits the stage out; a critique whose scores cannot be parsed is
    recorded as failed. Neither stops the run."""
    calls = [c for c in all_calls if c.max_tokens >= MIN_OUTPUT_TOKENS]
    over_cap = [c for c in all_calls if c not in calls]
    if not budget.affordable(calls):
        await _set_status(run_id, RunStatus.capped)
        return None
    await _set_status(run_id, status)
    results = await asyncio.gather(*(_invoke(call) for call in calls))

    outputs: dict[str, str] = {}
    async with SessionLocal() as db:
        for call in over_cap:
            db.add(
                CouncilStep(
                    run_id=run_id,
                    stage=call.stage,
                    provider=call.provider,
                    model=call.adapter.model,
                    error="seat token cap reached",
                )
            )
        for call, result in zip(calls, results, strict=True):
            step = CouncilStep(
                run_id=run_id, stage=call.stage, provider=call.provider, model=call.adapter.model
            )
            if isinstance(result, BaseException):
                step.error = safe_error(result)
            else:
                step.input_tokens = result.input_tokens
                step.output_tokens = result.output_tokens
                step.cost_usd = budget.charge(call, result)
                step.output_text = result.text
                if call.stage == Stage.critique:
                    step.scores = prompts.parse_scores(result.text, call.expect)
                    if step.scores is None:
                        step.error = "critique scores could not be parsed"
                if step.error is None:
                    outputs[call.provider] = result.text
            db.add(step)
        await db.execute(
            update(CouncilRun)
            .where(CouncilRun.id == run_id)
            .values(tokens_used=budget.tokens, cost_usd=budget.cost)
        )
        await db.commit()
    return outputs


async def _save_files(run: CouncilRun, files: dict[str, str], *, survey: bool = False) -> None:
    from app.routers.blobs import add_version  # local import: routers import this module

    if survey:  # exports of a survey run carry the "simulated respondents" line
        from app.council.survey import job, outputs

        for name, content in files.items():
            await job.save_artifact(run.id, name, content)
        files = {name: outputs.labelled(name, content) for name, content in files.items()}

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
) -> None:
    adapters = {str(seat): adapter for seat, adapter in adapters.items()}
    async with SessionLocal() as db:
        run = await db.get_one(CouncilRun, run_id)
    try:
        for adapter in adapters.values():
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
        survey = await db.get(SurveyRun, run_id) is not None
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
    brief = run.brief
    if survey:  # survey -> revision -> contracts; the stages below then use the revised plan
        from app.council.survey import job  # local import: job imports this module

        revised = await job.run_survey_stages(run, adapters, budget, survey_transport)
        if revised is None:
            return
        brief = revised

    drafts = await _run_stage(
        run_id,
        budget,
        RunStatus.drafting,
        [
            budget.call(p, a, Stage.draft, prompts.DRAFT_SYSTEM, prompts.draft_user(brief))
            for p, a in adapters.items()
        ],
    )
    if drafts is None:
        return
    if len(drafts) < 2:
        await _set_status(run_id, RunStatus.failed, "Fewer than two providers produced a draft.")
        return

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
            )
            for p in drafts
        ],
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
    )
    if synthesis is None:
        return
    if synth not in synthesis:
        await _set_status(run_id, RunStatus.failed, "The synthesis call failed.")
        return

    files = prompts.parse_files(synthesis[synth])
    missing = [name for name in prompts.REQUIRED_FILES if name not in files]
    if missing:
        await _set_status(
            run_id, RunStatus.failed, f"The synthesis output is missing {' and '.join(missing)}."
        )
        return
    await _save_files(run, files, survey=survey)
    await _set_status(run_id, RunStatus.done)


async def run_council(
    run_id: uuid.UUID,
    adapters: dict[str, LLMAdapter],
    survey_transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    try:
        await _run(run_id, adapters, survey_transport)
    except Exception as exc:  # noqa: BLE001
        logger.error("council run %s crashed: %s", run_id, type(exc).__name__)
        await _set_status(run_id, RunStatus.failed, f"Internal error ({type(exc).__name__}).")


def launch(
    run_id: uuid.UUID,
    adapters: dict[str, LLMAdapter],
    survey_transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    task = asyncio.create_task(
        run_council(run_id, adapters, survey_transport), name=f"council-{run_id}"
    )
    _tasks[run_id] = task

    def forget(done: asyncio.Task[None]) -> None:
        if _tasks.get(run_id) is done:
            del _tasks[run_id]

    task.add_done_callback(forget)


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


async def fail_interrupted_runs() -> int:
    """Runs are in-process tasks, so any run still active at startup died with the last process."""
    async with SessionLocal() as db:
        ids = (await db.scalars(select(CouncilRun.id).where(CouncilRun.status.in_(ACTIVE)))).all()
        if ids:
            await db.execute(
                update(CouncilRun)
                .where(CouncilRun.id.in_(ids))
                .values(
                    status=RunStatus.failed,
                    error="Interrupted by a server restart.",
                    finished_at=func.now(),
                )
            )
            await db.commit()
        return len(ids)

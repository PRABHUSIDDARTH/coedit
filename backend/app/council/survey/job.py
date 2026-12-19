"""The stages a survey run does before the council's own: survey -> aggregation -> plan revision
-> contracts. It runs inside the council's background task, so cancelling that task stops it.

Persona calls go only to the local server (runner.py has no other path). They are free and do not
count against the council's token and cost caps. Revision and contracts are council calls by the
synthesis seat: they are budgeted, recorded as steps and retried once.
"""

import asyncio
import hashlib
import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

import httpx
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.config import get_settings
from app.council import pipeline, prompts
from app.council.adapters.base import LLMAdapter
from app.council.prices import Price, UnknownModelPrice
from app.council.survey import aggregate, outputs, personas, runner, seat_runner
from app.db import SessionLocal
from app.models import (
    CouncilRun,
    CouncilStep,
    RunStatus,
    Stage,
    SurveyAnswer,
    SurveyArtifact,
    SurveyRun,
)

logger = logging.getLogger(__name__)

#: the seat that does revision, contracts and architecture: (seat id, adapter)
Editor = tuple[str, LLMAdapter]

#: one generation on the local server; calls queue behind each other, so it is scaled by
#: the concurrency
CALL_TIMEOUT_SECONDS = 90.0
STAGE_ATTEMPTS = 2
#: what the contracts stage left out as repeated
CONTRACTS_REPORT = "contracts_report.json"


async def save_artifacts(run_id: uuid.UUID, files: dict[str, str]) -> None:
    """All in one transaction: a set is saved whole or not at all."""
    async with SessionLocal() as db:
        for name, text in files.items():
            content = outputs.labelled(name, text)
            statement = insert(SurveyArtifact).values(
                id=uuid.uuid4(), run_id=run_id, name=name, content=content
            )
            await db.execute(
                statement.on_conflict_do_update(
                    constraint="uq_survey_artifacts_name", set_={"content": content}
                )
            )
        await db.commit()


async def save_artifact(run_id: uuid.UUID, name: str, content: str) -> None:
    await save_artifacts(run_id, {name: content})


async def _update(run_id: uuid.UUID, **values: object) -> None:
    async with SessionLocal() as db:
        await db.execute(update(SurveyRun).where(SurveyRun.run_id == run_id).values(**values))
        await db.commit()


#: never marked: the user's own plan, findings rebuilt on every pass, and the record itself
_ALWAYS_CURRENT = ("original_plan.md", "findings.json", "provenance.json")
#: the files that also go into the workspace folder
FOLDER_FILES = ("AGENTS.md", "PRD.md", "ARCHITECTURE.md")


async def artifacts(run_id: uuid.UUID) -> dict[str, str]:
    async with SessionLocal() as db:
        rows = await db.scalars(select(SurveyArtifact).where(SurveyArtifact.run_id == run_id))
        return {a.name: a.content for a in rows}


async def earlier_files(run_id: uuid.UUID) -> list[str]:
    return sorted(n for n, c in (await artifacts(run_id)).items() if outputs.is_earlier(c))


async def mark_files_earlier(
    run: CouncilRun, only: tuple[str, ...] | None = None, basis: str | None = None
) -> None:
    """Before stages run again: keep every file they made, marked as coming from an earlier
    plan. A stage that succeeds then replaces its files; whatever fails stays marked."""
    async with SessionLocal() as db:
        survey = await db.get_one(SurveyRun, run.id)
        basis = basis or (
            "the original plan"
            if survey.revised_plan in (None, run.brief)
            else "an earlier revised plan"
        )
        rows = await db.scalars(select(SurveyArtifact).where(SurveyArtifact.run_id == run.id))
        for row in rows:
            if row.name not in _ALWAYS_CURRENT and (only is None or row.name in only):
                row.content = outputs.mark_earlier(row.name, row.content, basis)
        await db.commit()


def plan_hash(plan: str) -> str:
    return hashlib.sha256(plan.strip().encode()).hexdigest()


async def record_plan(run_id: uuid.UUID, names: list[str], plan: str) -> None:
    """provenance.json: for each file, the SHA-256 of the plan text its stage was given."""
    stored = (await artifacts(run_id)).get("provenance.json")
    files = json.loads(stored)["files"] if stored else {}
    files.update(dict.fromkeys(names, plan_hash(plan)))
    await save_artifact(run_id, "provenance.json", json.dumps({"files": files}))


async def _drop_replaced_contracts(run_id: uuid.UUID, new: set[str]) -> None:
    """After a fully valid contract set: old contract files it did not replace are removed."""
    old = [
        n
        for n in await artifacts(run_id)
        if (n == "openapi.yaml" or n.startswith("schemas/")) and n not in new
    ]
    async with SessionLocal() as db:
        await db.execute(
            delete(SurveyArtifact).where(
                SurveyArtifact.run_id == run_id, SurveyArtifact.name.in_(old)
            )
        )
        await db.commit()


async def publish_earlier(run_id: uuid.UUID) -> None:
    """When stages have ended: put the marked copy of each file that was not replaced into the
    workspace folder, so the newest copy there says it is from an earlier plan."""
    stale = {
        n: c
        for n, c in (await artifacts(run_id)).items()
        if n in FOLDER_FILES and outputs.is_earlier(c)
    }
    if stale:
        async with SessionLocal() as db:
            run = await db.get_one(CouncilRun, run_id)
        await pipeline.write_folder_files(run, stale)


async def begin_survey_again(run: CouncilRun) -> None:
    """Before a resume: keep the stored answers and mark the files; later results are recomputed."""
    await mark_files_earlier(run)
    await _update(
        run.id,
        stats=None,
        findings=None,
        revised_plan=None,
        changes=None,
        rejected_changes=None,
        contract_problems=None,
        architecture_problems=None,
    )


async def progress(run_id: uuid.UUID, total: int, stats: dict | None) -> dict[str, int]:
    """From the saved totals once the survey has been aggregated (they remain when answer rows
    do not); while it is running, from the answers stored so far."""
    if respondents := (stats or {}).get("respondents"):
        return {
            "total": respondents["requested"],
            "valid": respondents["valid"],
            "invalid": respondents["invalid"],
            "remaining": respondents["unanswered"],
        }
    async with SessionLocal() as db:
        rows = await db.execute(
            select(SurveyAnswer.status, func.count())
            .where(SurveyAnswer.run_id == run_id)
            .group_by(SurveyAnswer.status)
        )
        by_status = dict(rows.all())
    valid, invalid = by_status.get("valid", 0), by_status.get("invalid", 0)
    return {"total": total, "valid": valid, "invalid": invalid,
            "remaining": total - valid - invalid}  # fmt: skip


def _store(run_id: uuid.UUID) -> Callable:
    async def store(result: runner.AnswerResult) -> None:
        async with SessionLocal() as db:
            await db.execute(
                insert(SurveyAnswer)
                .values(
                    id=uuid.uuid4(),
                    run_id=run_id,
                    persona_index=result.persona.index,
                    persona=result.persona.attributes,
                    status=result.status,
                    answers=result.answers,
                    attempts=result.attempts,
                    reason=(result.reason or "")
                    + (aggregate.LOOP_MARK if result.loop_retry else "")
                    or None,
                )
                .on_conflict_do_nothing(constraint="uq_survey_answers_persona")
            )
            await db.commit()

    return store


async def _rows(run_id: uuid.UUID) -> list[dict]:
    async with SessionLocal() as db:
        answers = await db.scalars(select(SurveyAnswer).where(SurveyAnswer.run_id == run_id))
        return [
            {
                "index": a.persona_index,
                "attributes": a.persona,
                "status": a.status,
                "answers": a.answers,
                "reason": a.reason,
                "attempts": a.attempts,
            }
            for a in answers
        ]


def _charger(run_id: uuid.UUID, price: Price, cap: Decimal) -> Callable:
    """Counts a seat survey's spend after every call; False once the cap is reached."""
    spent = {"lock": asyncio.Lock()}

    async def charge(tokens_in: int, tokens_out: int) -> bool:
        cost = price.cost(tokens_in, tokens_out)
        async with spent["lock"], SessionLocal() as db:
            total = await db.scalar(
                update(SurveyRun)
                .where(SurveyRun.run_id == run_id)
                .values(
                    respondent_cost_usd=SurveyRun.respondent_cost_usd + cost,
                    respondent_tokens=SurveyRun.respondent_tokens + tokens_in + tokens_out,
                )
                .returning(SurveyRun.respondent_cost_usd)
            )
            await db.commit()
        return total is not None and total < cap

    return charge


async def _ask_seat_respondents(
    run: CouncilRun, survey: SurveyRun, adapters: dict[str, LLMAdapter]
) -> bool:
    """Respondents answered in batches by the user's own seat. The survey has its own spend cap
    (respondent_cost_cap_usd), separate from the run's."""
    adapter = adapters.get(survey.respondent_seat or "")
    if adapter is None:
        await pipeline._set_status(
            run.id,
            RunStatus.failed,
            "The respondent seat is not available. Send its key again and resume the run.",
        )
        return False
    try:
        price = pipeline.seat_price(adapter)
    except UnknownModelPrice as exc:
        await pipeline._set_status(
            run.id,
            RunStatus.failed,
            f"No price is configured for model '{exc.model}', so the survey cap cannot be "
            "enforced. Add it to COUNCIL_PRICES and try again.",
        )
        return False
    async with SessionLocal() as db:
        done = set(
            await db.scalars(
                select(SurveyAnswer.persona_index).where(SurveyAnswer.run_id == run.id)
            )
        )
        fresh = await db.get_one(SurveyRun, run.id)
    cap = fresh.respondent_cost_cap_usd or Decimal(0)
    if fresh.respondent_cost_usd >= cap:
        await pipeline._set_status(
            run.id, RunStatus.failed, "The survey spend cap was reached. Raise it and resume."
        )
        return False
    people = personas.generate(
        survey.n, seed=survey.seed, config=survey.weights, limit=seat_runner.MAX_N_SEAT
    )
    try:
        await seat_runner.run_seat_survey(
            run.brief,
            people,
            adapter,
            batch_size=survey.batch_size or seat_runner.DEFAULT_BATCH,
            concurrency=min(survey.concurrency, seat_runner.MAX_CONCURRENCY),
            store=_store(run.id),
            charge=_charger(run.id, price, cap),
            timeout=pipeline.seat_timeout(adapter) + pipeline.TIMEOUT_MARGIN_SECONDS,
            done=done,
        )
    except seat_runner.SurveyStopped as exc:
        logger.warning("survey run %s stopped: respondent seat", run.id)
        await pipeline._set_status(run.id, RunStatus.failed, str(exc))
        return False
    return True


async def _ask_respondents(
    run: CouncilRun,
    survey: SurveyRun,
    transport: httpx.AsyncBaseTransport | None,
    adapters: dict[str, LLMAdapter] | None = None,
) -> bool:
    if survey.respondent_seat:
        return await _ask_seat_respondents(run, survey, adapters or {})
    url = get_settings().doclm_url.strip()
    if not url:
        await pipeline._set_status(
            run.id, RunStatus.failed, "DOCLM_URL is not set, so the founder survey cannot run."
        )
        return False
    async with SessionLocal() as db:
        done = set(
            await db.scalars(
                select(SurveyAnswer.persona_index).where(SurveyAnswer.run_id == run.id)
            )
        )
    people = personas.generate(survey.n, seed=survey.seed, config=survey.weights)
    timeout = CALL_TIMEOUT_SECONDS * survey.concurrency
    try:
        async with runner.LocalModel(url, timeout=timeout, transport=transport) as model:
            await model.check()
            await runner.run_survey(
                run.brief,
                people,
                model,
                run_seed=survey.seed,
                concurrency=survey.concurrency,
                store=_store(run.id),
                done=done,
            )
    except runner.ModelUnavailable as exc:
        logger.warning("survey run %s stopped: local model server unavailable", run.id)
        await pipeline._set_status(run.id, RunStatus.failed, str(exc))
        return False
    return True


async def _council_call[T](
    run: CouncilRun,
    editor: Editor,
    budget: "pipeline.Budget",
    stage: Stage,
    status: RunStatus,
    system: str,
    user: str,
    parse: Callable[[str], T],
    shortfall: Callable[[T], str],
    *,
    fatal: bool = False,
) -> tuple[list[T], str, bool]:
    """Ask the synthesis seat, once more if the first reply has a `shortfall` ("" = good).
    Returns (parsed replies, last reason, stopped) - stopped means the run has already ended.
    A call that fails ends the run only when `fatal`; otherwise the caller reports it."""
    seat, adapter = editor
    parsed: list[T] = []
    reason, ask = "", user
    for attempt in range(STAGE_ATTEMPTS):
        again = "unusable reply" if attempt else None
        got = await pipeline._run_stage(
            run.id,
            budget,
            status,
            [budget.call(seat, adapter, stage, system, ask, retry_of=again)],
            retry_loops=True,
        )
        if got is None:  # over a cap: _run_stage has set the status
            return parsed, reason, True
        if seat not in got:
            if fatal:
                await pipeline._set_status(
                    run.id, RunStatus.failed, f"The {stage.value} call failed."
                )
                return parsed, reason, True
            return parsed, "the call produced no usable reply", False
        try:
            parsed.append(parse(got[seat]))
        except outputs.UnusableOutput as exc:
            reason = str(exc)
        else:
            reason = shortfall(parsed[-1])
            if not reason:
                break
        ask = (
            f"{user}\n\nYour previous reply could not be used: {reason}. Reply again in "
            "exactly the format described."
        )
    return parsed, reason, False


def _revision_shortfall(revision: outputs.Revision) -> str:
    if revision.applied:
        return ""
    why = ", ".join(r.replace("_", " ") for r in outputs.rejected_by_reason(revision.rejected))
    return f"no patch could be applied ({why or 'the list was empty'})"


def _contract_shortfall(contracts: outputs.Contracts) -> str:
    return "; ".join(
        f"{name}: {', '.join(found)}" for name, found in sorted(contracts.problems.items())
    )


async def write_architecture(
    run: CouncilRun,
    editor: Editor,
    budget: "pipeline.Budget",
    plan: str,
    contract: str | None,
) -> tuple[str | None, bool]:
    """(ARCHITECTURE.md if it passed its checks, whether the run has already ended). It is
    written after the contracts, from the plan and the contract's endpoint list."""

    async def report(found: list[str]) -> None:
        await _update(run.id, architecture_problems={"ARCHITECTURE.md": found} if found else {})

    if contract is None:
        await report(["not generated: there is no valid OpenAPI file to take endpoints from"])
        return None, False

    def parse(reply: str) -> tuple[str, list[str]]:
        text = outputs.architecture_text(reply)
        return text, outputs.check_architecture(text, contract)

    attempts, reason, stopped = await _council_call(
        run, editor, budget, Stage.architecture, RunStatus.synthesizing,
        prompts.ARCHITECTURE_SYSTEM,
        prompts.architecture_user(plan, outputs.openapi_endpoints(contract)),
        parse, lambda got: "; ".join(got[1]),
    )  # fmt: skip
    if stopped:
        return None, True
    if not attempts:
        await report([reason or "no usable reply"])
        return None, False
    text, problems = min(attempts, key=lambda a: len(a[1]))
    await report(problems)
    return (None if problems else text), False


async def run_survey_stages(
    run: CouncilRun,
    editor: Editor,
    budget: "pipeline.Budget",
    transport: httpx.AsyncBaseTransport | None = None,
    adapters: dict[str, LLMAdapter] | None = None,
) -> tuple[str, str | None] | None:
    """(the plan for the council's own stages, this pass's OpenAPI file or None), or None if
    the run has already ended."""
    async with SessionLocal() as db:
        survey = await db.get_one(SurveyRun, run.id)
    await save_artifact(run.id, "original_plan.md", run.brief)
    await pipeline._set_status(run.id, RunStatus.surveying)
    if not await _ask_respondents(run, survey, transport, adapters):
        return None

    stats, findings = aggregate.aggregate(
        await _rows(run.id), survey.n, get_settings().survey_min_cite_share
    )
    await _update(run.id, stats=stats, findings=findings)
    await save_artifact(run.id, "findings.json", json.dumps(findings))
    if not stats["respondents"]["valid"]:
        await pipeline._set_status(
            run.id,
            RunStatus.failed,
            f"No persona gave a valid answer ({stats['respondents']['invalid']} were dropped).",
        )
        return None
    return await _revise_and_contract(run, editor, budget, findings, stats["not_citable"])


async def _revise_and_contract(
    run: CouncilRun,
    editor: Editor,
    budget: "pipeline.Budget",
    findings: dict,
    not_citable: dict[str, dict],
) -> tuple[str, str | None] | None:
    """Plan patches, then contracts. (plan, OpenAPI file or None), or None if the run ended."""
    findings_json = json.dumps(findings, ensure_ascii=False)
    citable = aggregate.finding_ids(findings)
    blocked = {key: value["reason"] for key, value in not_citable.items()}
    revisions, reason, stopped = await _council_call(
        run, editor, budget, Stage.revision, RunStatus.revising,
        prompts.REVISION_SYSTEM, prompts.revision_user(run.brief, findings_json),
        lambda text: outputs.parse_patches(text, run.brief, citable, blocked),
        _revision_shortfall, fatal=True,
    )  # fmt: skip
    if stopped:
        return None
    if not revisions:
        await pipeline._set_status(
            run.id, RunStatus.failed, f"The plan revision was not usable: {reason}."
        )
        return None
    revision = max(revisions, key=lambda r: len(r.applied))
    await _update(
        run.id,
        revised_plan=revision.plan,  # the original itself when no patch applied
        changes=revision.applied,
        rejected_changes=revision.rejected,
    )
    await save_artifact(run.id, "revised_plan.md", revision.plan + "\n")
    await save_artifact(
        run.id,
        "changes.json",
        json.dumps(
            {
                "survey_changed_plan": bool(revision.applied),
                "patches_applied": revision.applied,
                "patches_rejected": len(revision.rejected),
                "rejected_by_reason": outputs.rejected_by_reason(revision.rejected),
            }
        ),
    )

    await record_plan(run.id, ["revised_plan.md", "changes.json"], revision.plan)
    contract, stopped = await _write_contracts(run, editor, budget, revision.plan)
    return None if stopped else (revision.plan, contract)


async def _write_contracts(
    run: CouncilRun, editor: Editor, budget: "pipeline.Budget", plan: str
) -> tuple[str | None, bool]:
    """The contracts stage: (this pass's OpenAPI file or None, whether the run has ended)."""
    attempts, reason, stopped = await _council_call(
        run, editor, budget, Stage.contracts, RunStatus.contracting,
        prompts.CONTRACTS_SYSTEM, prompts.contracts_user(plan),
        outputs.parse_contracts, _contract_shortfall,
    )  # fmt: skip
    if stopped:
        return None, True
    # the attempt with the fewest problems; a refused contract has no files at all
    best = min(
        attempts,
        key=lambda c: (len(c.problems), -len(c.files)),
        default=outputs.Contracts({}, {"openapi.yaml": [reason or "no usable reply"]}),
    )
    await save_artifacts(run.id, best.files)  # empty unless the whole contract was accepted
    report = {"duplicates_dropped": len(best.dropped), "dropped": best.dropped}
    await save_artifact(run.id, CONTRACTS_REPORT, json.dumps(report))
    await record_plan(run.id, [*best.files, CONTRACTS_REPORT], plan)
    if best.ok:
        await _drop_replaced_contracts(run.id, set(best.files))
    await _update(run.id, contract_problems=best.problems)
    # only a contract made in this pass may be used for the architecture
    return best.files.get("openapi.yaml"), False


async def dropped_duplicates(run_id: uuid.UUID) -> list[str]:
    """What the last contracts stage left out as repeated; [] if that report is an earlier one."""
    stored = (await artifacts(run_id)).get(CONTRACTS_REPORT)
    if stored is None or outputs.is_earlier(stored):
        return []
    return json.loads(stored)["dropped"]


# ---------------------------------------------------------------- partial runs

#: the stages after the revision, in pipeline order
STAGE_NAMES = ("contracts", "drafts", "critiques", "synthesis", "architecture")


@dataclass(frozen=True)
class Resume:
    """What a partial run still lacks, and the stored outputs it can go on from."""

    stages: tuple[str, ...]  # in pipeline order; the first is the one that failed
    drafts: dict[str, str] | None = None  # None = ask again
    critiques: dict[str, str] | None = None

    @property
    def failed_stage(self) -> str:
        return self.stages[0]


def _latest(steps: list[CouncilStep], stage: Stage) -> dict[str, CouncilStep]:
    return {s.provider: s for s in steps if s.stage == stage}


async def resume_point(run: CouncilRun, seats: set[str] | None = None) -> Resume | None:
    """None unless a survey run has ended after its revision with something missing. Worked
    out from what is stored: a file counts only if it was made from the current revised plan
    and is not marked earlier. Drafts and critiques come from the steps since the last
    revision, and only when all their seats are among `seats` (None = do not check)."""
    if run.status in pipeline.ACTIVE or run.status == RunStatus.cancelled:
        return None
    async with SessionLocal() as db:
        survey = await db.get(SurveyRun, run.id)
        if survey is None or survey.revised_plan is None:
            return None
        steps = list(
            await db.scalars(
                select(CouncilStep)
                .where(CouncilStep.run_id == run.id)
                .order_by(CouncilStep.created_at)
            )
        )
    files = await artifacts(run.id)
    record = files.get("provenance.json")
    made_from = json.loads(record)["files"] if record else {}
    digest = plan_hash(survey.revised_plan)

    def current(name: str) -> bool:
        return (
            name in files and not outputs.is_earlier(files[name]) and made_from.get(name) == digest
        )

    missing: list[str] = []
    drafts = critiques = None
    if not (survey.contract_problems == {} and current("openapi.yaml")):
        missing.append("contracts")
    if not (current("AGENTS.md") and current("PRD.md")):
        start = max((i for i, s in enumerate(steps) if s.stage == Stage.revision), default=-1)
        this_pass = steps[start + 1 :]
        stored = {
            seat: s
            for seat, s in _latest(this_pass, Stage.draft).items()
            if s.error is None and s.output_text
        }
        if len(stored) < 2 or (seats is not None and not set(stored) <= seats):
            missing += ["drafts", "critiques"]
        else:
            drafts = {seat: s.output_text for seat, s in stored.items()}
            last = max(this_pass.index(s) for s in stored.values())
            asked = _latest(this_pass[last + 1 :], Stage.critique)
            if not asked:  # critiques never ran on these drafts
                missing.append("critiques")
            else:
                critiques = {q: s.output_text for q, s in asked.items() if s.error is None}
        missing.append("synthesis")
    if missing or not current("ARCHITECTURE.md"):
        missing.append("architecture")
    return Resume(tuple(missing), drafts, critiques) if missing else None


async def prepare_resume(
    run: CouncilRun, editor: Editor, budget: "pipeline.Budget", resume: Resume
) -> tuple[str, str | None] | None:
    """The start of a resumed run: the revision stands. The contracts are written again only if
    they are what is missing. Returns what run_survey_stages returns."""
    async with SessionLocal() as db:
        survey = await db.get_one(SurveyRun, run.id)
    if "architecture" in resume.stages:
        await _update(run.id, architecture_problems=None)
    if "contracts" not in resume.stages:
        return survey.revised_plan, (await artifacts(run.id)).get("openapi.yaml")
    await mark_files_earlier(run, only=("ARCHITECTURE.md",), basis="an earlier contract")
    await _update(run.id, contract_problems=None)
    contract, stopped = await _write_contracts(run, editor, budget, survey.revised_plan)
    return None if stopped else (survey.revised_plan, contract)


async def prepare_rerun(
    run: CouncilRun, editor: Editor, budget: "pipeline.Budget"
) -> tuple[str, str | None] | None:
    """The start of a re-run on a finished survey: no persona is asked. The findings are
    rebuilt from the stored statistics under the current rules, the earlier files are marked,
    and revision and contracts run. The pipeline then does the council's own stages exactly as
    in a first run. Returns what run_survey_stages returns."""
    async with SessionLocal() as db:
        survey = await db.get_one(SurveyRun, run.id)
    findings, not_citable = aggregate.findings_from_stats(
        survey.stats, get_settings().survey_min_cite_share
    )
    assigned = sorted(set(survey.stats["segments"]) & set(aggregate.ASSIGNED_ATTRIBUTES))
    await mark_files_earlier(run)
    await _update(
        run.id,
        findings=findings,
        stats=survey.stats | {"not_citable": not_citable, "assigned_attributes": assigned},
        revised_plan=None,
        changes=None,
        rejected_changes=None,
        contract_problems=None,
        architecture_problems=None,
    )
    await save_artifact(run.id, "original_plan.md", run.brief)
    await save_artifact(run.id, "findings.json", json.dumps(findings))
    return await _revise_and_contract(run, editor, budget, findings, not_citable)

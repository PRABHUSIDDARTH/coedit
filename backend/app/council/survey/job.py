"""The stages a survey run does before the council's own: survey -> aggregation -> plan revision
-> contracts. It runs inside the council's background task, so cancelling that task stops it.

Persona calls go only to the local server (runner.py has no other path). They are free and do not
count against the council's token and cost caps. Revision and contracts are council calls by the
synthesis seat: they are budgeted, recorded as steps and retried once.
"""

import json
import logging
import uuid
from collections.abc import Callable

import httpx
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.config import get_settings
from app.council import pipeline, prompts
from app.council.adapters.base import LLMAdapter
from app.council.survey import aggregate, outputs, personas, runner
from app.db import SessionLocal
from app.models import CouncilRun, RunStatus, Stage, SurveyAnswer, SurveyArtifact, SurveyRun

logger = logging.getLogger(__name__)

#: one generation on the local server; calls queue behind each other, so it is scaled by
#: the concurrency
CALL_TIMEOUT_SECONDS = 90.0
STAGE_ATTEMPTS = 2


async def save_artifact(run_id: uuid.UUID, name: str, content: str) -> None:
    content = outputs.labelled(name, content)
    async with SessionLocal() as db:
        statement = insert(SurveyArtifact).values(
            id=uuid.uuid4(), run_id=run_id, name=name, content=content
        )
        await db.execute(
            statement.on_conflict_do_update(
                constraint="uq_survey_artifacts_name", set_={"content": content}
            )
        )
        await db.commit()


async def _update(run_id: uuid.UUID, **values: object) -> None:
    async with SessionLocal() as db:
        await db.execute(update(SurveyRun).where(SurveyRun.run_id == run_id).values(**values))
        await db.commit()


async def clear_later_results(run_id: uuid.UUID) -> None:
    """Before a re-run of the later stages: drop their results and files. Survey results stay."""
    await _update(
        run_id,
        revised_plan=None,
        changes=None,
        rejected_changes=None,
        contract_problems=None,
        architecture_problems=None,
    )
    async with SessionLocal() as db:
        await db.execute(
            delete(SurveyArtifact).where(
                SurveyArtifact.run_id == run_id,
                SurveyArtifact.name.in_(_LATER_FILES) | SurveyArtifact.name.like("schemas/%"),
            )
        )
        await db.commit()


async def clear_results(run_id: uuid.UUID) -> None:
    """Before a resume: drop what the later stages made. Stored answers are kept."""
    await _update(
        run_id,
        stats=None,
        findings=None,
        revised_plan=None,
        changes=None,
        rejected_changes=None,
        contract_problems=None,
        architecture_problems=None,
    )
    async with SessionLocal() as db:
        await db.execute(delete(SurveyArtifact).where(SurveyArtifact.run_id == run_id))
        await db.commit()


async def progress(run_id: uuid.UUID, total: int) -> dict[str, int]:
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


async def _ask_respondents(
    run: CouncilRun, survey: SurveyRun, transport: httpx.AsyncBaseTransport | None
) -> bool:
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
    adapters: dict[str, LLMAdapter],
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
    seat = run.synth_provider
    parsed: list[T] = []
    reason, ask = "", user
    for _ in range(STAGE_ATTEMPTS):
        got = await pipeline._run_stage(
            run.id,
            budget,
            status,
            [budget.call(seat, adapters[seat], stage, system, ask)],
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


#: files the later stages make; a re-run removes them first, so none survives a failure
_LATER_FILES = ("revised_plan.md", "changes.json", "openapi.yaml", "ARCHITECTURE.md")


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
    adapters: dict[str, LLMAdapter],
    budget: "pipeline.Budget",
    plan: str,
) -> tuple[str | None, bool]:
    """(ARCHITECTURE.md if it passed its checks, whether the run has already ended). It is
    written after the contracts, from the plan and the contract's endpoint list."""
    async with SessionLocal() as db:
        contract = await db.scalar(
            select(SurveyArtifact.content).where(
                SurveyArtifact.run_id == run.id, SurveyArtifact.name == "openapi.yaml"
            )
        )

    async def report(found: list[str]) -> None:
        await _update(run.id, architecture_problems={"ARCHITECTURE.md": found} if found else {})

    if contract is None:
        await report(["not generated: there is no valid OpenAPI file to take endpoints from"])
        return None, False

    def parse(reply: str) -> tuple[str, list[str]]:
        text = outputs.architecture_text(reply)
        return text, outputs.check_architecture(text, contract)

    attempts, reason, stopped = await _council_call(
        run, adapters, budget, Stage.architecture, RunStatus.synthesizing,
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
    adapters: dict[str, LLMAdapter],
    budget: "pipeline.Budget",
    transport: httpx.AsyncBaseTransport | None = None,
) -> str | None:
    """The revised plan for the council's own stages, or None if the run has already ended."""
    async with SessionLocal() as db:
        survey = await db.get_one(SurveyRun, run.id)
    await save_artifact(run.id, "original_plan.md", run.brief)
    await pipeline._set_status(run.id, RunStatus.surveying)
    if not await _ask_respondents(run, survey, transport):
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
    return await _revise_and_contract(run, adapters, budget, findings, stats["not_citable"])


async def _revise_and_contract(
    run: CouncilRun,
    adapters: dict[str, LLMAdapter],
    budget: "pipeline.Budget",
    findings: dict,
    not_citable: dict[str, dict],
) -> str | None:
    """Plan patches, then contracts. The plan for what follows, or None if the run has ended."""
    findings_json = json.dumps(findings, ensure_ascii=False)
    citable = aggregate.finding_ids(findings)
    blocked = {key: value["reason"] for key, value in not_citable.items()}
    revisions, reason, stopped = await _council_call(
        run, adapters, budget, Stage.revision, RunStatus.revising,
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

    attempts, reason, stopped = await _council_call(
        run, adapters, budget, Stage.contracts, RunStatus.contracting,
        prompts.CONTRACTS_SYSTEM, prompts.contracts_user(revision.plan),
        outputs.parse_contracts, _contract_shortfall,
    )  # fmt: skip
    if stopped:
        return None
    # the attempt with the fewest problems; invalid files are never saved
    best = min(
        attempts,
        key=lambda c: (len(c.problems), -len(c.files)),
        default=outputs.Contracts({}, {"openapi.yaml": [reason or "no usable reply"]}),
    )
    for name, content in best.files.items():
        await save_artifact(run.id, name, content)
    await _update(run.id, contract_problems=best.problems)
    return revision.plan


async def rerun_later_stages(
    run: CouncilRun, adapters: dict[str, LLMAdapter], budget: "pipeline.Budget"
) -> None:
    """Revision, contracts and architecture again on a finished survey. No persona is asked:
    the findings are rebuilt from the stored statistics under the current rules. The files the
    council's other stages made (AGENTS.md, PRD.md) are left as they were."""
    async with SessionLocal() as db:
        survey = await db.get_one(SurveyRun, run.id)
    findings, not_citable = aggregate.findings_from_stats(
        survey.stats, get_settings().survey_min_cite_share
    )
    assigned = sorted(set(survey.stats["segments"]) & set(aggregate.ASSIGNED_ATTRIBUTES))
    await clear_later_results(run.id)
    await _update(
        run.id,
        findings=findings,
        stats=survey.stats | {"not_citable": not_citable, "assigned_attributes": assigned},
    )
    await save_artifact(run.id, "original_plan.md", run.brief)
    await save_artifact(run.id, "findings.json", json.dumps(findings))
    plan = await _revise_and_contract(run, adapters, budget, findings, not_citable)
    if plan is None:
        return
    architecture, stopped = await write_architecture(run, adapters, budget, plan)
    if stopped:
        return
    if architecture:
        await pipeline._save_files(run, {"ARCHITECTURE.md": architecture}, survey=True)
    await pipeline._set_status(run.id, RunStatus.done)

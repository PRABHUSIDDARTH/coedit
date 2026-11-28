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
                    reason=result.reason,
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
    good: Callable[[T], bool],
) -> tuple[list[T], str, bool]:
    """Ask the synthesis seat, once more if the first reply is not good enough.
    Returns (parsed replies, last reason, stopped) - stopped means the run has already ended."""
    seat = run.synth_provider
    parsed: list[T] = []
    reason, ask = "", user
    for _ in range(STAGE_ATTEMPTS):
        got = await pipeline._run_stage(
            run.id, budget, status, [budget.call(seat, adapters[seat], stage, system, ask)]
        )
        if got is None:  # over a cap: _run_stage has set the status
            return parsed, reason, True
        if seat not in got:
            await pipeline._set_status(run.id, RunStatus.failed, f"The {stage.value} call failed.")
            return parsed, reason, True
        try:
            parsed.append(parse(got[seat]))
        except outputs.UnusableOutput as exc:
            reason = str(exc)
        else:
            if good(parsed[-1]):
                break
            reason = "some files did not pass their checks"
        ask = (
            f"{user}\n\nYour previous reply could not be used: {reason}. Reply again with the "
            "files in exactly the format described."
        )
    return parsed, reason, False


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

    stats, findings = aggregate.aggregate(await _rows(run.id), survey.n)
    await _update(run.id, stats=stats, findings=findings)
    await save_artifact(run.id, "findings.json", json.dumps(findings))
    if not stats["respondents"]["valid"]:
        await pipeline._set_status(
            run.id,
            RunStatus.failed,
            f"No persona gave a valid answer ({stats['respondents']['invalid']} were dropped).",
        )
        return None

    findings_json = json.dumps(findings, ensure_ascii=False)
    known = aggregate.finding_ids(findings)
    revisions, reason, stopped = await _council_call(
        run, adapters, budget, Stage.revision, RunStatus.revising,
        prompts.REVISION_SYSTEM, prompts.revision_user(run.brief, findings_json),
        lambda text: outputs.parse_revision(text, known), lambda _: True,
    )  # fmt: skip
    if stopped:
        return None
    if not revisions:
        await pipeline._set_status(
            run.id, RunStatus.failed, f"The plan revision was not usable: {reason}."
        )
        return None
    revision = revisions[-1]
    await _update(
        run.id,
        revised_plan=revision.plan,
        changes=revision.changes,
        rejected_changes=revision.rejected,
    )
    await save_artifact(run.id, "revised_plan.md", revision.plan + "\n")
    await save_artifact(
        run.id,
        "changes.json",
        json.dumps({"changes": revision.changes, "rejected_uncited": revision.rejected}),
    )

    attempts, _, stopped = await _council_call(
        run, adapters, budget, Stage.contracts, RunStatus.contracting,
        prompts.CONTRACTS_SYSTEM, prompts.contracts_user(revision.plan),
        outputs.parse_contracts, lambda c: c.ok,
    )  # fmt: skip
    if stopped:
        return None
    # the attempt with the fewest problems; invalid files are never saved
    best = min(attempts, key=lambda c: (len(c.problems), -len(c.files)))
    for name, content in best.files.items():
        await save_artifact(run.id, name, content)
    await _update(run.id, contract_problems=best.problems)
    return revision.plan

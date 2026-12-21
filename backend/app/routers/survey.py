"""The founder survey of a council run: progress and findings, artifacts, cancel and resume.
Starting one is `POST .../council/runs` with a `survey` object. Owner only, like the council."""

import uuid
from decimal import Decimal
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.council import pipeline
from app.council.adapters import AdapterFactory, get_adapter_factory
from app.council.survey import LABEL, job, outputs
from app.deps import CurrentUser, DbSession, VerifiedUser, require_role
from app.models import CouncilRun, Role, RunStatus, SurveyArtifact, SurveyRun, User
from app.routers.council import (
    STAGE_SEAT_COST_CAP_USD,
    RunOut,
    SeatFactory,
    SeatIn,
    council_adapters,
    get_seat_factory,
    get_survey_transport,
    require_survey_available,
    run_summary,
    split_stage_seat,
)
from app.services import quota

router = APIRouter(prefix="/api/workspaces/{workspace_id}/council/runs", tags=["survey"])
RESUMABLE = (RunStatus.failed, RunStatus.cancelled)


class ProgressOut(BaseModel):
    total: int
    valid: int
    invalid: int
    remaining: int


class SurveyOut(BaseModel):
    label: str = LABEL  # must be shown with every result
    run_id: uuid.UUID
    status: RunStatus
    error: str | None
    n: int
    seed: int
    concurrency: int
    weights: dict
    #: the seat that answered the respondents (None = the local server), and its own spend
    respondent_seat: str | None = None
    batch_size: int | None = None
    respondent_cost_usd: Decimal = Decimal(0)
    respondent_cost_cap_usd: Decimal | None = None
    respondent_tokens: int = 0
    progress: ProgressOut
    stats: dict | None
    findings: dict | None
    original_plan: str
    revised_plan: str | None
    diff: list[dict[str, str]]
    changes: list[dict] | None  # the patches that were applied
    rejected_changes: list[dict] | None  # patches that were not, each with a reason
    rejected_by_reason: dict[str, int]
    #: None until the revision stage ran; False = no patch applied, the plan is unchanged
    survey_changed_plan: bool | None
    #: the revision, contracts and architecture stages can be run again
    can_rerun: bool
    #: files a later pass did not replace; each says so in its header
    earlier_files: list[str]
    #: a partial run: the stage that failed and what a re-run will do (see RunOut)
    failed_stage: str | None
    resume_stages: list[str]
    #: repeated endpoints or schemas the contracts stage left out
    contract_duplicates_dropped: list[str]
    contracts_ok: bool | None  # None = the contracts stage has not run
    contract_problems: dict[str, list[str]] | None
    architecture_ok: bool | None  # None = that stage has not been reached
    architecture_problems: dict[str, list[str]] | None


class ArtifactOut(BaseModel):
    name: str
    content: str


class ArtifactsOut(BaseModel):
    label: str = LABEL
    artifacts: list[ArtifactOut]


class ResumeIn(BaseModel):
    """Custom seats must be sent again: their keys are never stored."""

    seats: list[SeatIn] = Field(default_factory=list, max_length=5)
    stage_seat: str | None = Field(default=None, max_length=40)  # see RunIn.stage_seat


async def _load(
    db: AsyncSession, user: User, workspace_id: uuid.UUID, run_id: uuid.UUID
) -> tuple[CouncilRun, SurveyRun]:
    # the role comes first, so a viewer gets 403 whether or not the run exists
    await require_role(db, user, workspace_id, Role.owner)
    run = await db.get(CouncilRun, run_id)
    survey = await db.get(SurveyRun, run_id)
    if run is None or survey is None or run.workspace_id != workspace_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return run, survey


def _completed(survey: SurveyRun) -> bool:
    """Every persona was handled and at least one answered: statistics are all the later
    stages need."""
    respondents = (survey.stats or {}).get("respondents") or {}
    return bool(respondents.get("valid")) and respondents.get("unanswered") == 0


async def _view(run: CouncilRun, survey: SurveyRun) -> SurveyOut:
    resume = await job.resume_point(run)
    return SurveyOut(
        failed_stage=resume.failed_stage if resume else None,
        resume_stages=list(resume.stages) if resume else [],
        contract_duplicates_dropped=await job.dropped_duplicates(run.id),
        run_id=run.id,
        status=run.status,
        error=run.error,
        n=survey.n,
        seed=survey.seed,
        concurrency=survey.concurrency,
        weights=survey.weights,
        respondent_seat=survey.respondent_seat,
        batch_size=survey.batch_size,
        respondent_cost_usd=survey.respondent_cost_usd,
        respondent_cost_cap_usd=survey.respondent_cost_cap_usd,
        respondent_tokens=survey.respondent_tokens,
        progress=ProgressOut(**await job.progress(run.id, survey.n, survey.stats)),
        earlier_files=await job.earlier_files(run.id),
        stats=survey.stats,
        findings=survey.findings,
        original_plan=run.brief,
        revised_plan=survey.revised_plan,
        diff=outputs.plan_diff(run.brief, survey.revised_plan) if survey.revised_plan else [],
        changes=survey.changes,
        rejected_changes=survey.rejected_changes,
        rejected_by_reason=outputs.rejected_by_reason(survey.rejected_changes or []),
        survey_changed_plan=None if survey.revised_plan is None else bool(survey.changes),
        can_rerun=_completed(survey) and run.status not in pipeline.ACTIVE,
        contracts_ok=None if survey.contract_problems is None else not survey.contract_problems,
        contract_problems=survey.contract_problems,
        architecture_ok=None
        if survey.architecture_problems is None
        else not survey.architecture_problems,
        architecture_problems=survey.architecture_problems,
    )


@router.get("/{run_id}/survey", response_model=SurveyOut)
async def get_survey(
    workspace_id: uuid.UUID, run_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> SurveyOut:
    return await _view(*await _load(db, user, workspace_id, run_id))


@router.get("/{run_id}/survey/artifacts", response_model=ArtifactsOut)
async def get_artifacts(
    workspace_id: uuid.UUID, run_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> ArtifactsOut:
    await _load(db, user, workspace_id, run_id)
    rows = await db.scalars(
        select(SurveyArtifact)
        .where(SurveyArtifact.run_id == run_id)
        .order_by(SurveyArtifact.created_at, SurveyArtifact.name)
    )
    return ArtifactsOut(artifacts=[ArtifactOut(name=a.name, content=a.content) for a in rows])


@router.post("/{run_id}/survey/cancel", response_model=SurveyOut)
async def cancel_survey(
    workspace_id: uuid.UUID, run_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> SurveyOut:
    run, survey = await _load(db, user, workspace_id, run_id)
    if not await pipeline.cancel(run_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "This run is not running.")
    await db.refresh(run)
    await db.refresh(survey)
    return await _view(run, survey)


@router.post("/{run_id}/survey/rerun", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def rerun_survey_stages(
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    body: ResumeIn,
    user: VerifiedUser,
    db: DbSession,
    factory: Annotated[AdapterFactory, Depends(get_adapter_factory)],
    seat_factory: Annotated[SeatFactory, Depends(get_seat_factory)],
) -> RunOut:
    """No persona is asked and the survey's model server is not needed; the run's caps and
    spend carry over. A PARTIAL run goes on from the stage that failed: the revision and
    everything already made from it are kept. Otherwise everything after the survey runs again
    as in a first run, and files that are not replaced stay, marked as from an earlier plan."""
    run, survey = await _load(db, user, workspace_id, run_id)
    await quota.require_room(db, run.created_by)
    if not _completed(survey):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This survey has not finished, so there is nothing to re-run the later stages from.",
        )
    adapters = await council_adapters(
        db, user, body.seats, run.synth_provider, factory, seat_factory
    )
    adapters, stage = split_stage_seat(adapters, body.stage_seat, run.synth_provider)
    cap = run.cost_cap_usd if stage is None else min(run.cost_cap_usd, STAGE_SEAT_COST_CAP_USD)
    resume = await job.resume_point(run, set(adapters))  # before the status changes
    claimed = None
    if not pipeline.is_running(run_id):
        # one atomic step, so two requests cannot both start the run
        claimed = await db.scalar(
            update(CouncilRun)
            .where(CouncilRun.id == run_id, CouncilRun.status.not_in(pipeline.ACTIVE))
            .values(
                status=RunStatus.queued,
                error=None,
                finished_at=None,
                cost_cap_usd=cap,
                single_model=pipeline.single_model(adapters),
            )
            .returning(CouncilRun.id)
        )
        await db.commit()
    if claimed is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This run is still working.")
    await db.refresh(run)
    pipeline.launch(run_id, adapters, later_stages_only=True, stage_seat=stage, resume=resume)
    return run_summary(run, True)


@router.post("/{run_id}/survey/resume", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def resume_survey(
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    body: ResumeIn,
    user: VerifiedUser,
    db: DbSession,
    factory: Annotated[AdapterFactory, Depends(get_adapter_factory)],
    seat_factory: Annotated[SeatFactory, Depends(get_seat_factory)],
    survey_transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_survey_transport)],
) -> RunOut:
    """Continue a failed or cancelled survey run: stored answers are kept, only the remaining
    personas are asked, and the later stages run again. The run's caps and spend carry over."""
    run, survey = await _load(db, user, workspace_id, run_id)
    await quota.require_room(db, run.created_by)
    if survey.respondent_seat is None:
        require_survey_available()
    adapters = await council_adapters(
        db, user, body.seats, run.synth_provider, factory, seat_factory
    )
    adapters, stage = split_stage_seat(adapters, body.stage_seat, run.synth_provider)
    cap = run.cost_cap_usd if stage is None else min(run.cost_cap_usd, STAGE_SEAT_COST_CAP_USD)
    claimed = None
    if not pipeline.is_running(run_id):
        # one atomic step, so two resume requests cannot both start the run
        claimed = await db.scalar(
            update(CouncilRun)
            .where(CouncilRun.id == run_id, CouncilRun.status.in_(RESUMABLE))
            .values(
                status=RunStatus.queued,
                error=None,
                finished_at=None,
                cost_cap_usd=cap,
                single_model=pipeline.single_model(adapters),
            )
            .returning(CouncilRun.id)
        )
        await db.commit()
    if claimed is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Only a failed or cancelled run can be resumed."
        )
    await db.refresh(run)
    await job.begin_survey_again(run)
    pipeline.launch(run_id, adapters, survey_transport, stage_seat=stage)
    return run_summary(run, True)

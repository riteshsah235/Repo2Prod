"""Jobs: create (idempotent), list, inspect, stream events, diff, artifacts, cancel, rerun."""

from __future__ import annotations

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    status,
)
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app import events
from app.api.auth import runs_today
from app.api.deps import create_limiter
from app.config import get_settings
from app.db import get_db
from app.models import ACTIVE_STATUSES, Job, JobStatus, User
from app.pipeline.context import PipelineError
from app.pipeline.publisher import ARTIFACTS, load_artifact
from app.pipeline.workspace import parse_repo_url
from app.schemas import DiffOut, JobCreate, JobOut, JobSummary
from app.security import current_user
from app.worker_wake import wake_worker

router = APIRouter(prefix="/jobs", tags=["jobs"])
MAX_PATCH_BYTES = 1_500_000


def _owned_job(db: Session, job_id: str, user: User) -> Job:
    job = db.scalar(select(Job).options(selectinload(Job.scorecard)).where(Job.id == job_id))
    if job is None or job.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


def _enforce_limits(db: Session, user: User) -> None:
    settings = get_settings()
    active = (
        db.scalar(
            select(func.count())
            .select_from(Job)
            .where(
                Job.user_id == user.id,
                Job.status.in_([JobStatus.QUEUED, *ACTIVE_STATUSES]),
            )
        )
        or 0
    )
    limit = settings.free_concurrent_jobs if user.plan == "free" else 3
    if active >= limit:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "You already have a run in progress. Wait for it to finish.",
        )
    if user.plan == "free" and runs_today(db, user.id) >= settings.free_daily_runs:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Daily limit of {settings.free_daily_runs} runs reached.",
        )


@router.post("", response_model=JobOut, status_code=status.HTTP_201_CREATED)
def create_job(
    body: JobCreate,
    response: Response,
    background: BackgroundTasks,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=100),
    user: User = Depends(current_user),
    db: Session = Depends(get_db, scope="function"),
) -> Job:
    existing = db.scalar(
        select(Job)
        .options(selectinload(Job.scorecard))
        .where(Job.user_id == user.id, Job.idempotency_key == idempotency_key)
    )
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return existing
    if not create_limiter.allow(user.id):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Slow down a little")
    try:
        ref = parse_repo_url(body.repo_url, allow_local=get_settings().allow_local_repos)
    except PipelineError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    _enforce_limits(db, user)
    job = Job(
        user_id=user.id,
        idempotency_key=idempotency_key,
        repo_url=ref.url,
        repo_full_name=ref.full_name,
        branch=body.branch,
        deploy_target=body.deploy_target,
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError:  # concurrent retry with the same key
        db.rollback()
        return db.scalar(
            select(Job).where(Job.user_id == user.id, Job.idempotency_key == idempotency_key)
        )
    events.emit_in_session(
        db, job.id, "QUEUED", "Queued. A worker will pick it up shortly.", kind="stage"
    )
    db.refresh(job, ["scorecard"])
    background.add_task(wake_worker)  # runs after the response, so the job is committed
    return job


@router.get("", response_model=list[JobSummary])
def list_jobs(
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(current_user),
    db: Session = Depends(get_db, scope="function"),
) -> list[Job]:
    return list(
        db.scalars(
            select(Job).where(Job.user_id == user.id).order_by(Job.created_at.desc()).limit(limit)
        )
    )


@router.get("/{job_id}", response_model=JobOut)
def get_job(
    job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")
) -> Job:
    return _owned_job(db, job_id, user)


@router.get("/{job_id}/events")
async def stream_events(
    job_id: str,
    request: Request,
    after: int = Query(0, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    user: User = Depends(current_user),
    db: Session = Depends(get_db, scope="function"),
) -> StreamingResponse:
    _owned_job(db, job_id, user)
    db.close()  # do not hold a pooled connection for the whole stream
    cursor = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

    async def body():
        async for frame in events.stream(job_id, cursor):
            if await request.is_disconnected():
                return
            yield frame

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{job_id}/diff", response_model=DiffOut)
def get_diff(
    job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")
) -> DiffOut:
    job = _owned_job(db, job_id, user)
    data = load_artifact(job.id, ARTIFACTS["patch"])
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No diff yet")
    truncated = len(data) > MAX_PATCH_BYTES
    files = (job.report or {}).get("files", [])
    return DiffOut(
        files=files, patch=data[:MAX_PATCH_BYTES].decode(errors="replace"), truncated=truncated
    )


@router.get("/{job_id}/artifacts/{kind}")
def download(
    job_id: str,
    kind: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db, scope="function"),
) -> Response:
    job = _owned_job(db, job_id, user)
    media = {"patch": "text/x-diff", "zip": "application/zip"}
    if kind not in ARTIFACTS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown artifact")
    data = load_artifact(job.id, ARTIFACTS[kind])
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Artifact not ready")
    slug = job.repo_full_name.replace("/", "-")
    filename = f"{slug}-repo2prod-{ARTIFACTS[kind]}"
    return Response(
        data,
        media_type=media[kind],
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{job_id}/cancel", response_model=JobOut)
def cancel(
    job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")
) -> Job:
    job = _owned_job(db, job_id, user)
    if job.status.is_terminal:
        raise HTTPException(status.HTTP_409_CONFLICT, "This run has already finished")
    job.cancel_requested = True
    if job.status == JobStatus.QUEUED:
        job.status = JobStatus.CANCELLED
        events.emit_in_session(
            db,
            job.id,
            "CANCELLED",
            "Cancelled before it started",
            kind="done",
            data={"status": "CANCELLED", "outcome": None},
        )
    else:
        events.emit_in_session(db, job.id, job.status.value, "Cancellation requested")
    return job


@router.post("/{job_id}/rerun", response_model=JobOut, status_code=status.HTTP_201_CREATED)
def rerun(
    job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")
) -> Job:
    old = _owned_job(db, job_id, user)
    if not old.status.is_terminal:
        raise HTTPException(status.HTTP_409_CONFLICT, "This run is still in progress")
    _enforce_limits(db, user)
    job = Job(
        user_id=user.id,
        repo_url=old.repo_url,
        repo_full_name=old.repo_full_name,
        branch=old.branch,
        deploy_target=old.deploy_target,
        rerun_of=old.id,
    )
    db.add(job)
    db.flush()
    events.emit_in_session(db, job.id, "QUEUED", f"Re-run of {old.id[:8]}. Queued.", kind="stage")
    db.refresh(job, ["scorecard"])
    return job

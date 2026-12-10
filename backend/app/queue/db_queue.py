"""Postgres/SQLite-backed queue.

Postgres: SELECT ... FOR UPDATE SKIP LOCKED lets many workers claim without blocking.
SQLite:   a single conditional UPDATE is atomic under SQLite's database-level write lock.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, update

from app.db import session_scope
from app.models import ACTIVE_STATUSES, Job, JobStatus, utcnow


class DatabaseQueue:
    def __init__(self, *, is_sqlite: bool) -> None:
        self.is_sqlite = is_sqlite

    def claim(self, worker_id: str) -> str | None:
        with session_scope() as session:
            if self.is_sqlite:
                candidate = session.scalar(
                    select(Job.id)
                    .where(Job.status == JobStatus.QUEUED, Job.cancel_requested.is_(False))
                    .order_by(Job.created_at)
                    .limit(1)
                )
                if candidate is None:
                    return None
                result = session.execute(
                    update(Job)
                    .where(Job.id == candidate, Job.status == JobStatus.QUEUED)
                    .values(
                        status=JobStatus.CLONING,
                        worker_id=worker_id,
                        heartbeat_at=utcnow(),
                        started_at=utcnow(),
                    )
                )
                return candidate if result.rowcount == 1 else None

            job = session.scalar(
                select(Job)
                .where(Job.status == JobStatus.QUEUED, Job.cancel_requested.is_(False))
                .order_by(Job.created_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if job is None:
                return None
            job.status = JobStatus.CLONING
            job.worker_id = worker_id
            job.heartbeat_at = utcnow()
            job.started_at = utcnow()
            return job.id

    def heartbeat(self, job_id: str, worker_id: str) -> None:
        with session_scope() as session:
            session.execute(
                update(Job)
                .where(Job.id == job_id, Job.worker_id == worker_id)
                .values(heartbeat_at=utcnow())
            )

    def reap_stale(self, stale_after_seconds: int) -> list[str]:
        cutoff = utcnow() - timedelta(seconds=stale_after_seconds)
        with session_scope() as session:
            stale = session.scalars(
                select(Job).where(
                    Job.status.in_(list(ACTIVE_STATUSES)),
                    (Job.heartbeat_at.is_(None)) | (Job.heartbeat_at < cutoff),
                )
            ).all()
            for job in stale:
                job.status = JobStatus.FAILED
                job.error_summary = "The worker stopped before finishing (it may have restarted)."
                job.finished_at = utcnow()
            return [j.id for j in stale]

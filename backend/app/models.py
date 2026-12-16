"""Relational model: users, jobs, job events (queue + SSE replay), scorecards and LLM usage."""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return str(uuid.uuid4())


class JobStatus(enum.StrEnum):
    QUEUED = "QUEUED"
    CLONING = "CLONING"
    ANALYZING = "ANALYZING"
    CHARACTERIZING = "CHARACTERIZING"
    REFACTORING = "REFACTORING"
    PACKAGING = "PACKAGING"
    TESTING = "TESTING"
    HEALING = "HEALING"
    DOCUMENTING = "DOCUMENTING"
    PUBLISHING = "PUBLISHING"
    COMPLETED = "COMPLETED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

    @property
    def is_terminal(self) -> bool:
        return self in TERMINAL_STATUSES


TERMINAL_STATUSES = frozenset(
    {JobStatus.COMPLETED, JobStatus.NEEDS_REVIEW, JobStatus.FAILED, JobStatus.CANCELLED}
)
ACTIVE_STATUSES = frozenset(set(JobStatus) - TERMINAL_STATUSES - {JobStatus.QUEUED})


class JobOutcome(enum.StrEnum):
    READY = "READY"  # every gate passed: Ready PR (or clean patch)
    DRAFT = "DRAFT"  # some gate failed or budget hit: Draft PR with diagnostics
    REPORT = "REPORT"  # language without an adapter: readiness report only


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    github_id: Mapped[int | None] = mapped_column(Integer, unique=True, nullable=True)
    github_login: Mapped[str | None] = mapped_column(String(100), nullable=True)
    plan: Mapped[str] = mapped_column(String(20), default="free")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    jobs: Mapped[list[Job]] = relationship(back_populates="user")


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_jobs_user_idempotency"),
        Index("ix_jobs_status_created", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    repo_url: Mapped[str] = mapped_column(String(512))
    repo_full_name: Mapped[str] = mapped_column(String(255))
    branch: Mapped[str | None] = mapped_column(String(255), nullable=True)
    commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    language: Mapped[str | None] = mapped_column(String(40), nullable=True)
    deploy_target: Mapped[str] = mapped_column(String(40), default="render")
    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus, native_enum=False, length=20), default=JobStatus.QUEUED
    )
    outcome: Mapped[JobOutcome | None] = mapped_column(
        Enum(JobOutcome, native_enum=False, length=10), nullable=True
    )
    heal_attempts: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    worker_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pr_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    preview_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    gates: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    rerun_of: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship(back_populates="jobs")
    scorecard: Mapped[Scorecard | None] = relationship(
        back_populates="job", uselist=False, cascade="all, delete-orphan"
    )
    events: Mapped[list[JobEvent]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="JobEvent.seq"
    )

    @property
    def diagnosis(self) -> dict | None:
        """What went wrong and how to fix it (see app/pipeline/diagnose.py)."""
        from app.pipeline.diagnose import diagnose

        if self.status not in TERMINAL_STATUSES:
            return None
        return diagnose(self.status.value, self.error_summary, self.gates)


class JobEvent(Base):
    __tablename__ = "job_events"
    __table_args__ = (UniqueConstraint("job_id", "seq", name="uq_job_events_seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20), default="log")  # stage | log | gate | done
    stage: Mapped[str] = mapped_column(String(20))
    level: Mapped[str] = mapped_column(String(10), default="info")
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    job: Mapped[Job] = relationship(back_populates="events")


class Scorecard(Base):
    __tablename__ = "scorecards"

    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    coverage_before: Mapped[float | None] = mapped_column(Float, nullable=True)
    coverage_after: Mapped[float | None] = mapped_column(Float, nullable=True)
    complexity_before: Mapped[float | None] = mapped_column(Float, nullable=True)
    complexity_after: Mapped[float | None] = mapped_column(Float, nullable=True)
    maintainability_before: Mapped[float | None] = mapped_column(Float, nullable=True)
    maintainability_after: Mapped[float | None] = mapped_column(Float, nullable=True)
    lint_errors_before: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lint_errors_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    secrets_found: Mapped[int] = mapped_column(Integer, default=0)
    hardcoded_paths_fixed: Mapped[int] = mapped_column(Integer, default=0)
    vulns_before: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vulns_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tests_generated: Mapped[int] = mapped_column(Integer, default=0)
    tests_passed: Mapped[int] = mapped_column(Integer, default=0)
    golden_tests_recorded: Mapped[int] = mapped_column(Integer, default=0)
    golden_tests_passed: Mapped[int] = mapped_column(Integer, default=0)
    endpoints_generated: Mapped[int] = mapped_column(Integer, default=0)
    mutation_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    job: Mapped[Job] = relationship(back_populates="scorecard")


class LlmUsage(Base):
    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    node: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(60))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, default=0)
    usd: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )


class JobArtifact(Base):
    """A run's downloads (patch and zip). Kept in the database so the API can serve them when
    the worker runs on another machine, and so they survive a restart of a host whose disk is
    wiped (Render's free plan)."""

    __tablename__ = "job_artifacts"

    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

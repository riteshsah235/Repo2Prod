"""Bounded state machine: clone -> analyze -> characterize -> refactor -> package -> test
-> (heal <= N) -> document -> publish. Deterministic gates decide the outcome."""

from __future__ import annotations

import logging
import shutil
import threading
import time
from pathlib import Path

from sqlalchemy import select

from app.adapters.base import LanguageAdapter, select_adapter
from app.analyzers.secrets import redact, scan_repo
from app.config import Settings
from app.db import session_scope
from app.events import emit, seconds_since_last_event
from app.integrations.github import GitHubClient
from app.models import Job, JobOutcome, JobStatus, Scorecard, utcnow
from app.pipeline import workspace as ws
from app.pipeline.context import (
    BudgetExceeded,
    JobCancelled,
    PipelineContext,
    PipelineError,
)
from app.pipeline.llm import LlmClient
from app.pipeline.publisher import build_artifacts, pr_body, publish
from app.sandbox import get_sandbox, sandbox_status

logger = logging.getLogger(__name__)
QUIET_SECONDS = 40
STAGE_VERBS = {
    JobStatus.CLONING: "cloning and scanning the repository",
    JobStatus.ANALYZING: "analyzing the code",
    JobStatus.CHARACTERIZING: "installing dependencies and recording behaviour",
    JobStatus.REFACTORING: "refactoring",
    JobStatus.PACKAGING: "packaging",
    JobStatus.TESTING: "building and running the checks",
    JobStatus.HEALING: "fixing the failing checks",
    JobStatus.DOCUMENTING: "writing the docs",
    JobStatus.PUBLISHING: "preparing the pull request",
}
SCORECARD_FIELDS = {c.name for c in Scorecard.__table__.columns} - {"job_id"}


def crash_reference(exc: BaseException) -> str:
    """Exception type and the innermost Repo2Prod frame, e.g. "KeyError at
    adapters/mixed.py:120", so a report can be traced without the server logs. It names no
    values, so nothing from the repository leaks into it."""
    import traceback

    frames = [f for f in traceback.extract_tb(exc.__traceback__) if "/app/" in f.filename]
    where = ""
    if frames:
        last = frames[-1]
        where = f" at {last.filename.split('/app/', 1)[1]}:{last.lineno}"
    return f"{type(exc).__name__}{where}"


class JobRunner:
    def __init__(self, job_id: str, worker_id: str, settings: Settings) -> None:
        self.job_id = job_id
        self.worker_id = worker_id
        self.settings = settings
        self._stop = threading.Event()
        self._cancelled = threading.Event()
        self._current_stage: JobStatus | None = None
        self._stage_started = time.monotonic()

    # ----------------------------------------------------------------- lifecycle helpers
    def _heartbeat_loop(self) -> None:
        while not self._stop.wait(5):
            try:
                with session_scope() as session:
                    job = session.get(Job, self.job_id)
                    if job is None:
                        return
                    job.heartbeat_at = utcnow()
                    if job.cancel_requested:
                        self._cancelled.set()
                self._still_working()
            except Exception:  # a database blip must not kill the heartbeat
                logger.exception("heartbeat for job %s failed", self.job_id)

    def _still_working(self) -> None:
        """Post a progress line when a long step has been quiet, so the run never looks stuck."""
        stage = self._current_stage
        if stage is None or seconds_since_last_event(self.job_id) < QUIET_SECONDS:
            return
        elapsed = int(time.monotonic() - self._stage_started)
        took = f"{elapsed // 60}m {elapsed % 60:02d}s" if elapsed >= 60 else f"{elapsed}s"
        emit(
            self.job_id,
            stage.value,
            f"Still {STAGE_VERBS.get(stage, 'working')} ({took} in this step)",
            data={"heartbeat": True, "elapsed_s": elapsed},
        )

    def _stage(self, ctx: PipelineContext, status: JobStatus, message: str) -> None:
        if self._cancelled.is_set():
            raise JobCancelled()
        ctx.check_budget()
        with session_scope() as session:
            job = session.get(Job, self.job_id)
            assert job is not None
            if job.cancel_requested:
                raise JobCancelled()
            job.status = status
        self._current_stage = status
        self._stage_started = time.monotonic()
        emit(self.job_id, status.value, message, kind="stage")

    def _finish(
        self,
        ctx: PipelineContext | None,
        status: JobStatus,
        outcome: JobOutcome | None,
        *,
        error: str | None = None,
        pr_url: str | None = None,
    ) -> None:
        with session_scope() as session:
            job = session.get(Job, self.job_id)
            assert job is not None
            job.status = status
            job.outcome = outcome
            job.error_summary = error
            job.pr_url = pr_url
            job.finished_at = utcnow()
            if ctx is not None:
                job.commit_sha = ctx.commit_sha
                job.language = ctx.language
                job.heal_attempts = ctx.heal_attempts
                job.gates = [g.as_dict() for g in ctx.gates]
                job.report = ctx.report or None
                values = {k: v for k, v in ctx.scorecard.items() if k in SCORECARD_FIELDS}
                card = session.get(Scorecard, self.job_id) or Scorecard(job_id=self.job_id)
                for key, value in values.items():
                    setattr(card, key, value)
                session.add(card)
        level = "error" if status is JobStatus.FAILED else "info"
        emit(
            self.job_id,
            status.value,
            error or f"Finished: {status.value}",
            kind="done",
            level=level,
            data={"status": status.value, "outcome": outcome.value if outcome else None},
        )

    # -------------------------------------------------------------------------- the job
    def run(self) -> None:
        with session_scope() as session:
            job = session.scalar(select(Job).where(Job.id == self.job_id))
            if job is None:
                return
            repo_url, full_name, branch, target = (
                job.repo_url,
                job.repo_full_name,
                job.branch,
                job.deploy_target,
            )

        workspace = self.settings.workspaces_dir / self.job_id
        ctx = PipelineContext(
            job_id=self.job_id,
            repo_url=repo_url,
            repo_full_name=full_name,
            settings=self.settings,
            sandbox=get_sandbox(),
            workspace=workspace,
            branch=branch,
            deploy_target=target,
            llm=LlmClient(self.settings, self.job_id) if self.settings.llm_enabled else None,
        )
        beat = threading.Thread(target=self._heartbeat_loop, daemon=True)
        beat.start()
        try:
            self._pipeline(ctx)
        except JobCancelled:
            self._finish(ctx, JobStatus.CANCELLED, None, error="Cancelled by user")
        except PipelineError as exc:
            self._finish(ctx, JobStatus.FAILED, None, error=str(exc))
        except BudgetExceeded as exc:
            self._finish(ctx, JobStatus.FAILED, None, error=f"Stopped: {exc}")
        except Exception as exc:
            logger.exception("job %s crashed", self.job_id)
            self._finish(
                ctx,
                JobStatus.FAILED,
                None,
                error="Repo2Prod hit an internal error. The team has the logs. "
                f"Reference: {crash_reference(exc)}",
            )
        finally:
            self._stop.set()
            if workspace.exists() and not self.settings.keep_workspaces:
                shutil.rmtree(workspace, ignore_errors=True)
                shutil.rmtree(ctx.git_dir, ignore_errors=True)

    def _pipeline(self, ctx: PipelineContext) -> None:
        settings = self.settings
        sandbox = sandbox_status(settings)
        if not sandbox["ready"]:
            raise PipelineError(
                "This server's sandbox is not safe enough to run repository code: "
                f"{sandbox['reason']}."
            )
        # 1. Clone (no LLM)
        self._stage(ctx, JobStatus.CLONING, f"Cloning {ctx.repo_full_name}")
        ref = ws.parse_repo_url(ctx.repo_url, allow_local=settings.allow_local_repos)
        github = GitHubClient(settings)
        token = None
        if not ref.is_local and github.configured:
            try:
                token = github.token_for(ref.full_name)
            except Exception:
                token = None
        ws.clone(
            ref,
            ctx.repo_dir,
            branch=ctx.branch,
            token=token,
            timeout=settings.clone_timeout_seconds,
            stall_timeout=settings.clone_stall_seconds,
            on_progress=lambda line: emit(ctx.job_id, "CLONING", line),
        )
        removed = ws.remove_symlinks(ctx.repo_dir)
        if removed:
            emit(ctx.job_id, "CLONING", f"Ignored {removed} symlinks for safety", level="warning")
        caps = ws.enforce_caps(ctx.repo_dir, settings)
        ctx.commit_sha, ctx.commit_date = ws.head_info(ctx.repo_dir)
        emit(
            ctx.job_id,
            "CLONING",
            f"Cloned {caps['source_files']} source files "
            f"({caps['size_bytes'] / 1024:.0f} KB) at {(ctx.commit_sha or '')[:7]}",
        )
        if caps["data_files"]:
            emit(
                ctx.job_id,
                "CLONING",
                f"{len(caps['data_files'])} data/model files are present and were left untouched",
            )
        emit(ctx.job_id, "CLONING", "Scanning every file for leaked secrets")
        ctx.secrets = scan_repo(ctx.repo_dir)
        for s in ctx.secrets:
            emit(
                ctx.job_id,
                "CLONING",
                f"Secret found: {s.rule} in {s.file}:{s.line} ({s.masked})",
                level="warning",
            )
        emit(
            ctx.job_id,
            "CLONING",
            f"Secret scan done: {len({s.value for s in ctx.secrets})} found. "
            "Preparing a private working copy",
        )
        ws.make_working_copy(ctx.repo_dir, ctx.out_dir, ctx.git_dir)

        # 2. Analyze
        self._stage(ctx, JobStatus.ANALYZING, "Analyzing code (no AI involved yet)")
        adapter, language = select_adapter(ctx.repo_dir)
        ctx.language = language
        emit(ctx.job_id, "ANALYZING", f"Language: {language}")
        adapter.analyze(ctx)

        # 3-5. Characterize, refactor, package
        self._stage(ctx, JobStatus.CHARACTERIZING, "Recording how the original code behaves")
        adapter.characterize(ctx)
        self._stage(ctx, JobStatus.REFACTORING, "Extracting logic, fixing paths and secrets")
        adapter.refactor(ctx)
        self._stage(ctx, JobStatus.PACKAGING, "Wrapping the logic in an API and a container")
        adapter.package(ctx)

        # 6. Tests + gates, 7. bounded heal loop
        self._stage(ctx, JobStatus.TESTING, "Generating tests and running every gate")
        adapter.generate_tests(ctx)
        self._verify(ctx, adapter)
        while ctx.failing_gates and ctx.heal_attempts < settings.max_heal_attempts:
            self._stage(
                ctx,
                JobStatus.HEALING,
                f"Heal attempt {ctx.heal_attempts + 1} of {settings.max_heal_attempts}",
            )
            ctx.heal_attempts += 1
            try:
                changed = adapter.heal(ctx)
            except BudgetExceeded as exc:
                emit(ctx.job_id, "HEALING", str(exc), level="warning")
                break
            if not changed:
                break
            self._verify(ctx, adapter)

        if not adapter.supported:
            outcome = JobOutcome.REPORT
        else:
            outcome = JobOutcome.READY if ctx.all_gates_passed else JobOutcome.DRAFT

        # 8. Document and publish
        self._stage(ctx, JobStatus.DOCUMENTING, "Writing the README and the PR description")
        adapter.document(ctx)
        self._stage(ctx, JobStatus.PUBLISHING, "Preparing the pull request")
        artifacts = build_artifacts(ctx)
        ctx.report["files"] = artifacts["files"]
        ctx.report["pr_body"] = pr_body(ctx, outcome, artifacts["files"])
        ctx.report["secrets"] = [s.public() for s in {s.value: s for s in ctx.secrets}.values()]
        ctx.report["analysis"] = ctx.analysis
        ctx.report["notes"] = ctx.notes
        ctx.report["sandbox"] = ctx.sandbox.name
        if ctx.llm is not None:
            ctx.report["llm_usd"] = round(ctx.llm.spent_usd, 4)
        pr_url = publish(ctx, outcome, github) if not ref.is_local else None
        status = JobStatus.COMPLETED if outcome is JobOutcome.READY else JobStatus.NEEDS_REVIEW
        self._finish(ctx, status, outcome, pr_url=pr_url)

    def _verify(self, ctx: PipelineContext, adapter: LanguageAdapter) -> None:
        ctx.gates = adapter.verify(ctx)
        for gate in ctx.gates:
            gate.output = redact(gate.output, ctx.secrets)
            level = "info" if gate.passed or gate.skipped else "error"
            emit(
                ctx.job_id,
                "TESTING",
                f"{gate.label}: {gate.summary}",
                kind="gate",
                level=level,
                data=gate.as_dict(),
            )


def run_job(job_id: str, worker_id: str, settings: Settings) -> None:
    JobRunner(job_id, worker_id, settings).run()


def workspace_path(settings: Settings, job_id: str) -> Path:
    return settings.workspaces_dir / job_id

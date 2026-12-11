"""Shared state passed between pipeline stages. Holds paths and summaries, never whole files."""

from __future__ import annotations

import copy
import dataclasses
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.analyzers.secrets import SecretFinding
from app.config import Settings
from app.sandbox.base import Sandbox

if TYPE_CHECKING:
    from app.pipeline.llm import LlmClient


class JobCancelled(Exception):
    pass


class BudgetExceeded(Exception):
    pass


class PipelineError(Exception):
    """A user-facing failure (bad URL, repo too big, clone failed...)."""


@dataclass(slots=True)
class GateResult:
    name: str
    label: str
    passed: bool
    summary: str
    output: str = ""
    skipped: bool = False
    duration_s: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "passed": self.passed,
            "skipped": self.skipped,
            "summary": self.summary,
            "output": self.output[-4000:],
            "duration_s": self.duration_s,
        }


@dataclass
class PipelineContext:
    job_id: str
    repo_url: str
    repo_full_name: str
    settings: Settings
    sandbox: Sandbox
    workspace: Path
    branch: str | None = None
    deploy_target: str = "render"
    llm: LlmClient | None = None

    repo_dir: Path = field(init=False)  # pristine clone (never modified)
    out_dir: Path = field(init=False)  # working copy that becomes the PR
    commit_sha: str | None = None
    commit_date: str | None = None
    language: str | None = None
    secrets: list[SecretFinding] = field(default_factory=list)
    analysis: dict[str, Any] = field(default_factory=dict)
    scorecard: dict[str, Any] = field(default_factory=dict)
    gates: list[GateResult] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    heal_attempts: int = 0
    started: float = field(default_factory=time.monotonic)
    part: str = ""  # sub-folder handled by this context in a mixed repo ("" = whole repo)

    def __post_init__(self) -> None:
        self.repo_dir = self.workspace / "original"
        self.out_dir = self.workspace / "output"

    @property
    def cache_dir(self) -> Path:
        """Package caches. Shared between jobs only where the server allows it (not production),
        so one repository can never poison the dependencies another repository runs with."""
        return (
            self.settings.cache_dir if self.settings.shared_cache else self.workspace / "cache"
        ).resolve()

    @property
    def git_dir(self) -> Path:
        """The working copy's git metadata, kept outside the workspace the sandbox can write:
        a hook, filter or fsmonitor planted in .git/config would otherwise run as the server
        the next time it calls git."""
        return (self.settings.data_dir / "gitdirs" / self.job_id).resolve()

    @property
    def log_prefix(self) -> str:
        return f"[{self.part}] " if self.part else ""

    @property
    def project_name(self) -> str:
        name = self.repo_full_name.split("/")[-1]
        return f"{name}-{self.part.replace('/', '-')}" if self.part else name

    def for_part(self, subdir: str) -> PipelineContext:
        """A context scoped to one sub-project of a mixed repo. Notes and budgets are shared."""
        child = copy.copy(self)
        child.part = subdir
        child.repo_dir = self.repo_dir / subdir
        child.out_dir = self.out_dir / subdir
        prefix = subdir.rstrip("/") + "/"
        child.secrets = [
            dataclasses.replace(s, file=s.file[len(prefix) :])
            for s in self.secrets
            if s.file.startswith(prefix)
        ]
        child.analysis, child.scorecard, child.report = {}, {}, {}
        child.gates = []
        return child

    # -- budgets ---------------------------------------------------------------------------
    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def remaining(self) -> int:
        return max(1, int(self.settings.job_timeout_seconds - self.elapsed()))

    def step_timeout(self, wanted: int | None = None) -> int:
        return max(1, min(wanted or self.settings.step_timeout_seconds, self.remaining()))

    def check_budget(self) -> None:
        if self.elapsed() > self.settings.job_timeout_seconds:
            raise BudgetExceeded(
                f"Job time budget of {self.settings.job_timeout_seconds}s was used up"
            )

    @property
    def all_gates_passed(self) -> bool:
        return bool(self.gates) and all(g.passed or g.skipped for g in self.gates)

    @property
    def failing_gates(self) -> list[GateResult]:
        return [g for g in self.gates if not g.passed and not g.skipped]

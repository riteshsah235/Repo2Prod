"""API request/response models."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class GuestSession(BaseModel):
    token: str
    user_id: str
    plan: str


class Me(BaseModel):
    user_id: str
    plan: str
    github_login: str | None
    runs_today: int
    daily_limit: int
    github_signin: bool = False


class JobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repo_url: str = Field(min_length=8, max_length=300)
    branch: str | None = Field(default=None, max_length=200, pattern=r"^[A-Za-z0-9._/\-]+$")
    deploy_target: Literal["render", "cloudrun", "docker"] = "render"


class ScorecardOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    coverage_before: float | None = None
    coverage_after: float | None = None
    complexity_before: float | None = None
    complexity_after: float | None = None
    maintainability_before: float | None = None
    maintainability_after: float | None = None
    lint_errors_before: int | None = None
    lint_errors_after: int | None = None
    secrets_found: int = 0
    hardcoded_paths_fixed: int = 0
    vulns_before: int | None = None
    vulns_after: int | None = None
    tests_generated: int = 0
    tests_passed: int = 0
    golden_tests_recorded: int = 0
    golden_tests_passed: int = 0
    endpoints_generated: int = 0
    mutation_score: float | None = None


class JobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    repo_url: str
    repo_full_name: str
    status: str
    outcome: str | None
    language: str | None
    created_at: datetime
    finished_at: datetime | None


class JobOut(JobSummary):
    branch: str | None
    commit_sha: str | None
    deploy_target: str
    heal_attempts: int
    pr_url: str | None
    preview_url: str | None
    error_summary: str | None
    started_at: datetime | None
    gates: list[dict[str, Any]] | None
    report: dict[str, Any] | None
    scorecard: ScorecardOut | None
    rerun_of: str | None
    diagnosis: dict[str, Any] | None = None


class DiffOut(BaseModel):
    files: list[dict[str, Any]]
    patch: str
    truncated: bool


class Meta(BaseModel):
    version: str
    languages: list[dict[str, str]]
    limits: dict[str, int]
    features: dict[str, bool | str | None]
    sandbox: dict[str, Any] = Field(default_factory=dict)

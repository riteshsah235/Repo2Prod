"""Application settings, read from the environment (and an optional .env file)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "sqlite:///./.data/repo2prod.db"
    data_dir: Path = Path("./.data")
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )
    static_dir: Path | None = None
    embedded_worker: bool = True
    worker_poll_seconds: float = 1.0
    worker_concurrency: int = 1
    # Standalone worker on another machine (see docs/WORKER.md). With a wake port, the worker
    # sleeps between jobs instead of polling, so a serverless database (Neon) can suspend.
    worker_wake_port: int = 0
    worker_idle_poll_seconds: float = 1800.0
    worker_wake_secret: str | None = None
    # API side: where to send the wake-up call when a job is queued.
    worker_wake_url: str | None = None

    # Sandbox
    sandbox_backend: Literal["local", "docker"] = "local"
    sandbox_docker_image: str = "ghcr.io/astral-sh/uv:python3.12-bookworm-slim"
    sandbox_docker_runtime: str = ""
    allow_local_repos: bool = False
    # Run sandboxed commands as this unprivileged user (needs the server to run as root).
    sandbox_run_as_user: str = ""
    # auto: strongest isolation the host allows; namespaces: refuse jobs without it;
    # basic: privilege drop + Landlock + seccomp only (no private network or filesystem view).
    sandbox_isolation: Literal["auto", "namespaces", "basic"] = "auto"
    # Production refuses to run strangers' code without namespaces. Setting this accepts the
    # weaker "basic" tier, where IP sockets are blocked outright for tests and boot checks.
    sandbox_allow_weak_isolation: bool = False
    # Escape hatch for trusted single-user setups: run even with no isolation at all.
    sandbox_allow_unsafe_local: bool = False
    # writable memory per process (RLIMIT_DATA). V8 reserves address space it never touches,
    # so a Next.js build needs about 4 GB here while using far less real memory.
    sandbox_memory_mb: int = 4096
    # per sandbox user (RLIMIT_NPROC). Threads count too: one Next.js build runs hundreds.
    sandbox_max_processes: int = 2048
    # All sandbox processes together (resident memory), checked twice a second. 0 = off. Set it
    # on small hosts: a 512 MB Render instance is killed outright if a job eats the memory.
    sandbox_total_memory_mb: int = 0
    sandbox_disk_mb: int = 10240  # whole job workspace, checked while commands run
    sandbox_max_file_mb: int = 1024  # largest single file (RLIMIT_FSIZE)
    sandbox_max_output_kb: int = 1024  # stdout/stderr kept per command (the rest is dropped)
    # Extra hosts installs may reach, on top of the package-registry allowlist.
    sandbox_egress_allow: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Share package caches between jobs. Faster, but one job could poison another's cache, so
    # it defaults to on only outside production.
    sandbox_shared_cache: bool | None = None
    keep_workspaces: bool = False  # debugging only: keep cloned code after a job

    # Limits and budgets
    # 0 = no limit. Large repositories are bounded by the sandbox's disk, memory and time
    # limits instead, and a job works on the parts it can handle.
    max_repo_mb: int = 0
    max_source_files: int = 0
    job_timeout_seconds: int = 3600
    step_timeout_seconds: int = 900
    max_heal_attempts: int = 3
    free_daily_runs: int = 10
    free_concurrent_jobs: int = 1
    guest_signups_per_hour: int = 20
    artifact_retention_days: int = 30
    artifact_max_mb: int = 25

    # LLM (optional)
    anthropic_api_key: SecretStr | None = None
    llm_model_heavy: str = "claude-opus-5-5"
    llm_model_light: str = "claude-haiku-5-5"
    llm_max_usd_per_job: float = 1.50
    llm_max_tokens_per_job: int = 2_000_000

    # GitHub (optional)
    github_app_id: str = ""
    github_app_private_key_path: Path | None = None
    # Alternative for hosts without secret files (Render): the PEM itself, "\n" escapes allowed
    github_app_private_key: SecretStr | None = None
    github_webhook_secret: SecretStr | None = None
    github_token: SecretStr | None = None
    github_api_url: str = "https://api.github.com"

    @field_validator("cors_origins", "sandbox_egress_allow", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip().startswith("["):
            return [v.strip() for v in value.split(",") if v.strip()]
        return value

    @field_validator(
        "anthropic_api_key",
        "github_token",
        "github_webhook_secret",
        "github_app_private_key",
        "sandbox_shared_cache",
        "worker_wake_secret",
        "worker_wake_url",
        mode="before",
    )
    @classmethod
    def _empty_secret_is_none(cls, value: object) -> object:
        return None if value in ("", None) else value

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def workspaces_dir(self) -> Path:
        return self.data_dir / "workspaces"

    @property
    def artifacts_dir(self) -> Path:
        return self.data_dir / "artifacts"

    @property
    def cache_dir(self) -> Path:
        """Package caches shared by jobs (npm, Go modules, Maven), never part of a PR."""
        return self.data_dir / "cache"

    @property
    def shared_cache(self) -> bool:
        if self.sandbox_shared_cache is not None:
            return self.sandbox_shared_cache
        return self.environment != "production"

    @property
    def github_app_key(self) -> str | None:
        if self.github_app_private_key:
            return self.github_app_private_key.get_secret_value().replace("\\n", "\n")
        if self.github_app_private_key_path:
            return self.github_app_private_key_path.read_text()
        return None

    @property
    def llm_enabled(self) -> bool:
        return self.anthropic_api_key is not None


@lru_cache
def get_settings() -> Settings:
    return Settings()

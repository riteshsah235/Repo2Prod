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

    # Sandbox
    sandbox_backend: Literal["local", "docker"] = "local"
    sandbox_docker_image: str = "ghcr.io/astral-sh/uv:python3.12-bookworm-slim"
    sandbox_docker_runtime: str = ""
    allow_local_repos: bool = False
    # The local backend is not a security boundary. In production it must be opted into.
    sandbox_allow_unsafe_local: bool = False
    # Run sandboxed commands as this unprivileged user (needs the server to run as root).
    sandbox_run_as_user: str = ""
    keep_workspaces: bool = False  # debugging only: keep cloned code after a job

    # Limits and budgets
    max_repo_mb: int = 50
    max_source_files: int = 100
    job_timeout_seconds: int = 900
    step_timeout_seconds: int = 300
    max_heal_attempts: int = 3
    free_daily_runs: int = 10
    free_concurrent_jobs: int = 1
    guest_signups_per_hour: int = 20
    artifact_retention_days: int = 30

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

    @field_validator("cors_origins", mode="before")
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
    def sandbox_is_safe(self) -> bool:
        return (
            self.sandbox_backend != "local"
            or self.environment != "production"
            or self.sandbox_allow_unsafe_local
            or bool(self.sandbox_run_as_user)
        )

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

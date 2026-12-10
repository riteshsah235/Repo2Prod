"""Readiness report for languages without an adapter yet: secrets, Dockerfile hint, README."""

from __future__ import annotations

from pathlib import Path

from app.adapters.base import LanguageAdapter
from app.events import emit
from app.pipeline.context import GateResult, PipelineContext

DOCKER_HINTS = {
    "JavaScript": "node:22-slim",
    "TypeScript": "node:22-slim",
    "Go": "golang:1.25 (build) + distroless",
    "Java": "eclipse-temurin:21-jre",
    "Kotlin": "eclipse-temurin:21-jre",
    "Rust": "rust:1 (build) + debian-slim",
    "Ruby": "ruby:3.4-slim",
    "PHP": "php:8.4-apache",
    "C#": "mcr.microsoft.com/dotnet/aspnet:9.0",
}


class ReadinessReportAdapter(LanguageAdapter):
    name = "report"
    supported = False

    def __init__(self, language: str) -> None:
        self.language = language
        self.display_name = f"{language} (readiness report)"

    def detect(self, repo: Path) -> float:
        return 0.0

    def analyze(self, ctx: PipelineContext) -> None:
        emit(
            ctx.job_id,
            "ANALYZING",
            f"Detected {self.language}. A full adapter is on the "
            "roadmap; producing a readiness report instead.",
            level="warning",
        )
        ctx.analysis["language"] = self.language

    def characterize(self, ctx: PipelineContext) -> None:
        return None

    def refactor(self, ctx: PipelineContext) -> None:
        for finding in ctx.secrets:
            path = ctx.out_dir / finding.file
            if path.is_file():
                text = path.read_text(errors="replace")
                path.write_text(text.replace(finding.value, f"<{finding.env_name}>"))
        ctx.scorecard["secrets_found"] = len({s.value for s in ctx.secrets})

    def package(self, ctx: PipelineContext) -> None:
        return None

    def generate_tests(self, ctx: PipelineContext) -> None:
        return None

    def verify(self, ctx: PipelineContext) -> list[GateResult]:
        return [
            GateResult(
                "adapter",
                f"{self.language} adapter",
                True,
                "Not available yet: readiness report only",
                skipped=True,
            )
        ]

    def heal(self, ctx: PipelineContext) -> bool:
        return False

    def document(self, ctx: PipelineContext) -> None:
        secrets = sorted({s.env_name for s in ctx.secrets})
        lines = [
            "# Production readiness report",
            "",
            f"Repo2Prod does not have a {self.language} adapter yet, so it did not refactor "
            "this code. Here is what it found and what to do next.",
            "",
            "## Secrets",
            "",
        ]
        lines += [
            f"- `{name}`: replaced with a placeholder. Rotate it now; it is still in git history."
            for name in secrets
        ] or ["- None found."]
        lines += [
            "",
            "## Suggested container",
            "",
            f"Start from `{DOCKER_HINTS.get(self.language, 'an official slim image')}`, "
            "run as a non-root user and expose a `/health` endpoint.",
            "",
            "## Checklist",
            "",
            "- [ ] Move configuration to environment variables",
            "- [ ] Add a lockfile and pin dependencies",
            "- [ ] Add unit tests and a CI workflow",
            "- [ ] Add a Dockerfile and a health check",
            "",
        ]
        path = ctx.out_dir / "REPO2PROD_REPORT.md"
        path.write_text("\n".join(lines))
        ctx.report["readiness"] = True

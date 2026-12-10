"""Readiness report for languages without an adapter yet.

Nothing is refactored. Secrets are replaced with placeholders, and REPO2PROD_REPORT.md lists
what the repo already has, what is missing and a starter Dockerfile for its language, so the
Draft PR is useful on day one.
"""

from __future__ import annotations

from pathlib import Path

from app.adapters.base import LanguageAdapter, language_census
from app.events import emit
from app.pipeline.context import GateResult, PipelineContext

# language -> (manifest, lockfile, build+test commands, starter Dockerfile)
PROFILES: dict[str, dict[str, str]] = {
    "Rust": {
        "manifest": "Cargo.toml",
        "lock": "Cargo.lock",
        "test": "cargo test",
        "docker": "FROM rust:1 AS build\nWORKDIR /src\nCOPY . .\n"
        "RUN cargo build --release\n\nFROM debian:bookworm-slim\n"
        "COPY --from=build /src/target/release/app /usr/local/bin/app\n"
        'USER 10001\nENV PORT=8080\nCMD ["app"]',
    },
    "Ruby": {
        "manifest": "Gemfile",
        "lock": "Gemfile.lock",
        "test": "bundle exec rake test",
        "docker": "FROM ruby:3.4-slim\nWORKDIR /app\nCOPY Gemfile* ./\n"
        "RUN bundle install --without development test\nCOPY . .\n"
        "USER 10001\nENV PORT=8080\n"
        'CMD ["bundle", "exec", "rackup", "-o", "0.0.0.0", "-p", "8080"]',
    },
    "PHP": {
        "manifest": "composer.json",
        "lock": "composer.lock",
        "test": "vendor/bin/phpunit",
        "docker": "FROM php:8.4-apache\nCOPY . /var/www/html/\n"
        "RUN sed -i 's/80/${PORT}/' /etc/apache2/ports.conf\nENV PORT=8080",
    },
    "C#": {
        "manifest": "*.csproj",
        "lock": "packages.lock.json",
        "test": "dotnet test",
        "docker": "FROM mcr.microsoft.com/dotnet/sdk:9.0 AS build\nWORKDIR /src\nCOPY . .\n"
        "RUN dotnet publish -c Release -o /out\n\n"
        "FROM mcr.microsoft.com/dotnet/aspnet:9.0\nCOPY --from=build /out /app\n"
        'WORKDIR /app\nUSER app\nENV ASPNETCORE_URLS=http://+:8080\nCMD ["dotnet", "App.dll"]',
    },
    "Kotlin": {
        "manifest": "build.gradle.kts",
        "lock": "gradle.lockfile",
        "test": "./gradlew test",
        "docker": "FROM gradle:8-jdk21 AS build\nWORKDIR /src\nCOPY . .\n"
        "RUN gradle installDist --no-daemon\n\nFROM eclipse-temurin:21-jre\n"
        "COPY --from=build /src/build/install/app /app\n"
        'USER 10001\nENV PORT=8080\nCMD ["/app/bin/app"]',
    },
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
            f"{ctx.log_prefix}Detected {self.language}. Its adapter is on the roadmap; "
            "producing a readiness report instead.",
            level="warning",
        )
        ctx.analysis["language"] = self.language
        ctx.analysis["languages"] = dict(language_census(ctx.repo_dir).most_common(6))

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

    def _checks(self, root: Path) -> list[tuple[bool, str]]:
        profile = PROFILES.get(self.language, {})
        manifest = profile.get("manifest", "")
        has = (lambda pattern: any(root.glob(pattern))) if manifest else (lambda _p: False)
        tests = (
            any(
                p.is_dir()
                for p in (root / "tests", root / "test", root / "spec", root / "src" / "test")
            )
            or any(root.rglob("*_test.*"))
            or any(root.rglob("*Test.*"))
        )
        return [
            (has(manifest) if manifest else False, f"Build manifest ({manifest or 'none known'})"),
            (bool(profile) and has(profile.get("lock", "-")), "Lockfile with pinned dependencies"),
            (tests, "Automated tests"),
            ((root / ".github" / "workflows").is_dir(), "CI workflow"),
            ((root / "Dockerfile").exists(), "Dockerfile"),
            ((root / "README.md").exists(), "README"),
            (any(root.glob("LICENSE*")), "License"),
        ]

    def document(self, ctx: PipelineContext) -> None:
        secrets = sorted({s.env_name for s in ctx.secrets})
        profile = PROFILES.get(self.language, {})
        lines = [
            "# Production readiness report",
            "",
            f"Repo2Prod does not have a {self.language} adapter yet, so it did not refactor or "
            "run this code. Here is what it found and what to do next. Adapters ship one language "
            "at a time, each only after it passes its own benchmark.",
            "",
            "## What the repo has",
            "",
            *[f"- [{'x' if ok else ' '}] {label}" for ok, label in self._checks(ctx.repo_dir)],
            "",
            "## Secrets",
            "",
        ]
        lines += [
            f"- `{name}`: replaced with a placeholder. Rotate it now; it is still in git history."
            for name in secrets
        ] or ["- None found."]
        if profile:
            lines += [
                "",
                "## Starter Dockerfile",
                "",
                "A starting point (adjust the binary or entry point name):",
                "",
                "```dockerfile",
                profile["docker"],
                "```",
                "",
                f"Run the tests with `{profile['test']}` in CI before building the image.",
            ]
        else:
            lines += [
                "",
                "## Suggested container",
                "",
                "Start from your language's official slim image, run as a non-root user, read "
                "the port from `$PORT` and expose a `/health` endpoint.",
            ]
        lines += [
            "",
            "## Checklist",
            "",
            "- [ ] Move configuration and keys to environment variables",
            "- [ ] Add a lockfile and pin dependencies",
            "- [ ] Add unit tests and a CI workflow",
            "- [ ] Add a Dockerfile and a health check",
            "",
        ]
        (ctx.out_dir / "REPO2PROD_REPORT.md").write_text("\n".join(lines))
        ctx.report["readiness"] = True
        ctx.report["mode"] = "report"

"""Mixed repos: one adapter per top-level sub-project, one PR, one compose file.

A repo such as ``api/`` (Python) + ``web/`` (TypeScript) + ``worker/`` (Go) gets each part
hardened by its own adapter in its own folder. Repo-wide files that only work at the root
(CI workflows, Dependabot, the Render blueprint) are merged there, and a docker-compose.yml
runs every service together.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from app.adapters.base import IGNORED_DIRS, LanguageAdapter, language_census
from app.events import emit
from app.pipeline.context import GateResult, PipelineContext, PipelineError

MANIFESTS: dict[str, str] = {
    "package.json": "javascript",
    "tsconfig.json": "javascript",
    "go.mod": "go",
    "pom.xml": "java",
    "build.gradle": "java",
    "build.gradle.kts": "java",
    "pyproject.toml": "python",
    "requirements.txt": "python",
    "setup.py": "python",
    "Cargo.toml": "rust",
    "Gemfile": "ruby",
    "composer.json": "php",
    "mix.exs": "elixir",
    "build.sbt": "scala",
    "Package.swift": "swift",
    "pubspec.yaml": "dart",
    "CMakeLists.txt": "cpp",
}
KIND_LANGUAGES = {
    "javascript": {"JavaScript", "TypeScript"},
    "go": {"Go"},
    "java": {"Java", "Kotlin"},
    "python": {"Python"},
    "rust": {"Rust"},
    "ruby": {"Ruby"},
    "php": {"PHP"},
    "csharp": {"C#", "F#"},
    "elixir": {"Elixir"},
    "scala": {"Scala"},
    "swift": {"Swift"},
    "dart": {"Dart"},
    "cpp": {"C", "C++"},
}
NOT_PARTS = {"docs", "doc", "examples", "scripts", "tools", ".github", "test", "tests"}
SUM_FIELDS = (
    "tests_generated",
    "tests_passed",
    "golden_tests_recorded",
    "golden_tests_passed",
    "endpoints_generated",
    "hardcoded_paths_fixed",
    "lint_errors_before",
    "lint_errors_after",
)
MEAN_FIELDS = (
    "coverage_before",
    "coverage_after",
    "complexity_before",
    "complexity_after",
    "maintainability_before",
    "maintainability_after",
)


def _kind_of(folder: Path) -> str | None:
    kinds = {kind for name, kind in MANIFESTS.items() if (folder / name).is_file()}
    if any(folder.glob("*.csproj")) or any(folder.glob("*.fsproj")) or any(folder.glob("*.sln")):
        kinds.add("csharp")
    census = language_census(folder)
    if "java" in kinds and census.get("Kotlin", 0) > census.get("Java", 0):
        kinds = (kinds - {"java"}) | {"kotlin"}
    if len(kinds) <= 1:
        return next(iter(kinds), None)
    # e.g. package.json for tooling next to pyproject.toml
    return max(
        kinds,
        key=lambda k: sum(census.get(lang, 0) for lang in KIND_LANGUAGES.get(k, {k})),
    )


def find_parts(repo: Path) -> list[tuple[str, str]]:
    """Top-level folders that are projects of their own, when they span two or more languages."""
    parts = []
    for child in sorted(repo.iterdir()):
        if (
            not child.is_dir()
            or child.name.startswith(".")
            or child.name in IGNORED_DIRS | NOT_PARTS
        ):
            continue
        if kind := _kind_of(child):
            parts.append((child.name, kind))
    return parts if len({kind for _, kind in parts}) > 1 else []


def _make(kind: str, folder: Path) -> LanguageAdapter:
    from app.adapters.base import registry
    from app.adapters.generic import GenericAdapter

    for adapter in registry():
        if adapter.name == kind:
            return adapter
    return GenericAdapter.for_repo(folder)


SHORT = {
    "python": "Python",
    "javascript": "JS/TS",
    "go": "Go",
    "java": "Java",
    "rust": "Rust",
    "ruby": "Ruby",
    "php": "PHP",
    "csharp": "C#",
    "kotlin": "Kotlin",
    "scala": "Scala",
    "swift": "Swift",
    "elixir": "Elixir",
    "dart": "Dart",
    "cpp": "C/C++",
}


class MixedRepoAdapter(LanguageAdapter):
    name = "mixed"

    def __init__(self, parts: list[tuple[str, str]], repo: Path | None = None) -> None:
        self.kinds = dict(parts)
        self.adapters: dict[str, LanguageAdapter] = {}
        self.repo = repo
        self.ctxs: dict[str, PipelineContext] = {}
        langs = []
        for _, kind in parts:
            label = SHORT.get(kind, kind)
            if label not in langs:
                langs.append(label)
        self.display_name = "Mixed: " + " + ".join(langs)

    @property
    def supported(self) -> bool:  # type: ignore[override]
        return any(a.supported for a in self.adapters.values()) or not self.adapters

    def detect(self, repo: Path) -> float:
        return 0.0

    # ------------------------------------------------------------------ plumbing
    def _child(self, ctx: PipelineContext, part: str) -> PipelineContext:
        if part not in self.ctxs:
            self.ctxs[part] = ctx.for_part(part)
        return self.ctxs[part]

    def _each(self, ctx: PipelineContext, step: str) -> None:
        for part, adapter in self.adapters.items():
            getattr(adapter, step)(self._child(ctx, part))

    # -------------------------------------------------------------------- stages
    def analyze(self, ctx: PipelineContext) -> None:
        from app.adapters.generic import GenericAdapter

        for part, kind in self.kinds.items():
            adapter = _make(kind, ctx.repo_dir / part)
            child = self._child(ctx, part)
            emit(ctx.job_id, "ANALYZING", f"{part}/: {adapter.display_name}")
            try:
                adapter.analyze(child)
            except PipelineError as exc:
                emit(ctx.job_id, "ANALYZING", f"[{part}] {exc}", level="warning")
                ctx.notes.append(f"`{part}/` could not be handled ({exc}); it got a report.")
                census = language_census(ctx.repo_dir / part)
                adapter = GenericAdapter(census.most_common(1)[0][0] if census else kind)
                adapter.analyze(child)
            self.adapters[part] = adapter
        ctx.analysis["parts"] = [
            {"part": p, "language": a.display_name, **self.ctxs[p].analysis}
            for p, a in self.adapters.items()
        ]

    def characterize(self, ctx: PipelineContext) -> None:
        self._each(ctx, "characterize")
        self._aggregate(ctx)

    def refactor(self, ctx: PipelineContext) -> None:
        self._each(ctx, "refactor")
        ctx.scorecard["secrets_found"] = len({s.value for s in ctx.secrets})

    def package(self, ctx: PipelineContext) -> None:
        self._each(ctx, "package")
        self._hoist_repo_files(ctx)
        self._aggregate(ctx)

    def generate_tests(self, ctx: PipelineContext) -> None:
        self._each(ctx, "generate_tests")

    def verify(self, ctx: PipelineContext) -> list[GateResult]:
        gates: list[GateResult] = []
        for part, adapter in self.adapters.items():
            child = self._child(ctx, part)
            emit(ctx.job_id, "TESTING", f"Running the checks for {part}/")
            child.gates = adapter.verify(child)
            for g in child.gates:
                gates.append(
                    GateResult(
                        f"{part}/{g.name}",
                        f"{part} · {g.label}",
                        g.passed,
                        g.summary,
                        g.output,
                        skipped=g.skipped,
                        duration_s=g.duration_s,
                    )
                )
        self._aggregate(ctx)
        ctx.scorecard["secrets_found"] = len({s.value for s in ctx.secrets})
        return gates

    def heal(self, ctx: PipelineContext) -> bool:
        changed = False
        for part, adapter in self.adapters.items():
            child = self._child(ctx, part)
            if child.failing_gates:
                changed = adapter.heal(child) or changed
        return changed

    def document(self, ctx: PipelineContext) -> None:
        self._each(ctx, "document")
        rows = []
        endpoints = []
        for i, (part, adapter) in enumerate(self.adapters.items()):
            child = self._child(ctx, part)
            passed = sum(1 for g in child.gates if g.passed and not g.skipped)
            failed = sum(1 for g in child.gates if not g.passed and not g.skipped)
            rows.append(
                {
                    "part": part,
                    "language": adapter.display_name,
                    "mode": child.report.get("mode") or ("report" if not adapter.supported else ""),
                    "endpoints": len(child.report.get("endpoints", [])),
                    "gates_passed": passed,
                    "gates_failed": failed,
                    "port": 8000 + i + 1,
                }
            )
            endpoints += [{**e, "part": part} for e in child.report.get("endpoints", [])]
        ctx.report["parts"] = rows
        ctx.report["endpoints"] = endpoints
        ctx.report["excluded"] = [
            {**e, "name": f"{part}/{e['name']}"}
            for part in self.adapters
            for e in self._child(ctx, part).report.get("excluded", [])
        ]
        section = [
            "## Services",
            "",
            "Repo2Prod hardened each part of this repo with its own language adapter.",
            "Run them all with `docker compose up --build`.",
            "",
            "| Folder | Language | Local port |",
            "| --- | --- | --- |",
            *[
                f"| [`{r['part']}/`]({r['part']}/) | {r['language']} | {r['port']} |"
                for r in rows
                if self.adapters[r["part"]].supported
            ],
            "",
        ]
        readme = ctx.out_dir / "README.md"
        if readme.exists():
            readme.write_text(readme.read_text().rstrip() + "\n\n" + "\n".join(section))
        else:
            readme.write_text(f"# {ctx.project_name}\n\n" + "\n".join(section))

    # ------------------------------------------------------------------- helpers
    def _aggregate(self, ctx: PipelineContext) -> None:
        cards = [self._child(ctx, p).scorecard for p in self.adapters]
        for key in SUM_FIELDS:
            values = [c[key] for c in cards if c.get(key) is not None]
            if values:
                ctx.scorecard[key] = sum(values)
        for key in MEAN_FIELDS:
            values = [c[key] for c in cards if c.get(key) is not None]
            if values:
                ctx.scorecard[key] = round(sum(values) / len(values), 2)

    def _hoist_repo_files(self, ctx: PipelineContext) -> None:
        """CI, Dependabot and Render only read the repo root: merge each part's copy there."""
        out = ctx.out_dir
        services, ecosystems = [], []
        compose = ["# Generated by Repo2Prod: every part of the repo, side by side.", "services:"]
        for i, (part, adapter) in enumerate(self.adapters.items()):
            if not adapter.supported:
                continue
            part_dir = out / part
            workflow = part_dir / ".github" / "workflows" / "ci.yml"
            if workflow.exists() and not (ctx.repo_dir / part / ".github").exists():
                text = workflow.read_text()
                text = text.replace("name: CI\n", f"name: CI ({part})\n", 1)
                paths = f"    paths: ['{part}/**', '.github/workflows/ci-{part}.yml']\n"
                text = text.replace("  pull_request:\n", f"  pull_request:\n{paths}", 1)
                text = text.replace(
                    "    branches: [main, master]\n", f"    branches: [main, master]\n{paths}", 1
                )
                text = text.replace(
                    "    runs-on: ubuntu-latest\n",
                    "    runs-on: ubuntu-latest\n    defaults:\n      run:\n"
                    f"        working-directory: {part}\n",
                )
                text = text.replace(
                    "cache: npm\n",
                    f"cache: npm\n          cache-dependency-path: {part}/package-lock.json\n",
                )
                text = text.replace("go-version-file: go.mod", f"go-version-file: {part}/go.mod")
                text = text.replace(
                    "      - uses: Swatinem/rust-cache@v2\n",
                    "      - uses: Swatinem/rust-cache@v2\n"
                    f"        with:\n          workspaces: {part}\n",
                )
                text = text.replace(
                    "          bundler-cache: true\n",
                    f"          bundler-cache: true\n          working-directory: {part}\n",
                )
                target = out / ".github" / "workflows" / f"ci-{part}.yml"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text)
                shutil.rmtree(part_dir / ".github", ignore_errors=True)
            eco = getattr(adapter, "dependabot_ecosystem", "") or (
                "pip" if adapter.name == "python" else ""
            )
            if eco:
                ecosystems.append((eco, part))
            render = part_dir / "render.yaml"
            health = "/health"
            if render.exists() and not (ctx.repo_dir / part / "render.yaml").exists():
                if m := re.search(r"healthCheckPath: (\S+)", render.read_text()):
                    health = m.group(1)
                render.unlink()
            name = re.sub(r"[^a-z0-9-]", "-", ctx.project_name.lower()).strip("-")
            services.append(
                f"  - type: web\n    name: {name}-{part}\n    runtime: docker\n    plan: free\n"
                f"    rootDir: {part}\n    healthCheckPath: {health}\n    autoDeploy: true\n"
            )
            compose += [
                f"  {part}:",
                f"    build: ./{part}",
                "    environment:",
                '      PORT: "8080"',
                "    ports:",
                f'      - "{8000 + i + 1}:8080"',
            ]
        if ecosystems and not (ctx.repo_dir / ".github" / "dependabot.yml").exists():
            entries = "".join(
                f"  - package-ecosystem: {eco}\n    directory: /{part}\n"
                "    schedule:\n      interval: weekly\n"
                for eco, part in ecosystems
            )
            entries += (
                "  - package-ecosystem: github-actions\n    directory: /\n"
                "    schedule:\n      interval: weekly\n"
            )
            path = out / ".github" / "dependabot.yml"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("version: 2\nupdates:\n" + entries)
        if services and not (ctx.repo_dir / "render.yaml").exists():
            (out / "render.yaml").write_text(
                "# Render blueprint generated by Repo2Prod: one free web service per part.\n"
                "services:\n" + "".join(services)
            )
        if len(compose) > 2:
            name = "docker-compose.yml"
            if (ctx.repo_dir / name).exists() or (ctx.repo_dir / "compose.yaml").exists():
                name = "docker-compose.repo2prod.yml"
            (out / name).write_text("\n".join(compose) + "\n")

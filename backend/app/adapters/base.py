"""Language adapter contract. The core pipeline knows no language; adapters know one each."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.pipeline.context import GateResult, PipelineContext

LANGUAGE_BY_SUFFIX = {
    ".py": "Python",
    ".ipynb": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".mts": "TypeScript",
    ".tsx": "TypeScript",
    ".go": "Go",
    ".java": "Java",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".scala": "Scala",
    ".swift": "Swift",
    ".dart": "Dart",
    ".ex": "Elixir",
    ".c": "C",
    ".cpp": "C++",
    ".rs": "Rust",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cs": "C#",
    ".r": "R",
}


class LanguageAdapter(ABC):
    name: str
    display_name: str
    supported: bool = True

    @abstractmethod
    def detect(self, repo: Path) -> float:
        """Confidence 0..1 that this adapter should handle the repo."""

    @abstractmethod
    def analyze(self, ctx: PipelineContext) -> None: ...

    @abstractmethod
    def characterize(self, ctx: PipelineContext) -> None: ...

    @abstractmethod
    def refactor(self, ctx: PipelineContext) -> None: ...

    @abstractmethod
    def package(self, ctx: PipelineContext) -> None: ...

    @abstractmethod
    def generate_tests(self, ctx: PipelineContext) -> None: ...

    @abstractmethod
    def verify(self, ctx: PipelineContext) -> list[GateResult]: ...

    @abstractmethod
    def heal(self, ctx: PipelineContext) -> bool:
        """Try to fix failing gates by editing source (never tests). True if anything changed."""

    @abstractmethod
    def document(self, ctx: PipelineContext) -> None: ...


IGNORED_DIRS = {"node_modules", "venv", ".venv", "vendor", "target", "dist", "build", "__pycache__"}


def language_census(repo: Path) -> Counter[str]:
    counts: Counter[str] = Counter()
    for path in repo.rglob("*"):
        rel = path.relative_to(repo)
        if any(p.startswith(".") or p in IGNORED_DIRS for p in rel.parts):
            continue
        if rel.name.endswith(".d.ts"):
            continue
        if path.is_file() and (lang := LANGUAGE_BY_SUFFIX.get(path.suffix.lower())):
            counts[lang] += 1
    return counts


def registry() -> list[LanguageAdapter]:
    """Fresh adapter instances (adapters hold per-job state)."""
    from app.adapters.go.adapter import GoAdapter
    from app.adapters.java.adapter import JavaAdapter
    from app.adapters.javascript.adapter import JavaScriptAdapter
    from app.adapters.python.adapter import PythonAdapter

    return [PythonAdapter(), JavaScriptAdapter(), GoAdapter(), JavaAdapter()]


def select_adapter(repo: Path) -> tuple[LanguageAdapter, str]:
    """Pick one adapter, one per sub-project for mixed repos, or the readiness report."""
    from app.adapters.generic import ReadinessReportAdapter
    from app.adapters.mixed import MixedRepoAdapter, find_parts

    parts = find_parts(repo)
    if len(parts) > 1:
        mixed = MixedRepoAdapter(parts)
        return mixed, mixed.display_name
    scored = sorted(((a.detect(repo), a) for a in registry()), key=lambda t: t[0], reverse=True)
    if scored and scored[0][0] >= 0.3:
        return scored[0][1], scored[0][1].display_name
    census = language_census(repo)
    language = census.most_common(1)[0][0] if census else "Unknown"
    return ReadinessReportAdapter(language), language


# Rollout status: "stable" has been the default since v0.1.0; "beta" is new in v0.2.0 and
# verified end to end on demo repos; "report" gets a readiness-report Draft PR for now.
LANGUAGES = [
    {"name": "Python + Jupyter", "status": "stable", "detail": "FastAPI service, pytest"},
    {"name": "JavaScript / TypeScript", "status": "beta", "detail": "node:http service, node:test"},
    {"name": "Go", "status": "beta", "detail": "net/http service, go test"},
    {"name": "Java", "status": "beta", "detail": "JDK HttpServer, JUnit 5, Maven"},
    {
        "name": "Mixed repos",
        "status": "beta",
        "detail": "one adapter per folder, docker compose",
    },
    {
        "name": "Kotlin, Rust, Ruby, PHP, C#",
        "status": "report",
        "detail": "readiness report as a Draft PR",
    },
]


def supported_languages() -> list[dict]:
    return [dict(row) for row in LANGUAGES]

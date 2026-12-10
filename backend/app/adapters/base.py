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
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".go": "Go",
    ".java": "Java",
    ".kt": "Kotlin",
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


def language_census(repo: Path) -> Counter[str]:
    counts: Counter[str] = Counter()
    for path in repo.rglob("*"):
        rel = path.relative_to(repo)
        if any(p.startswith(".") or p in {"node_modules", "venv", ".venv"} for p in rel.parts):
            continue
        if path.is_file() and (lang := LANGUAGE_BY_SUFFIX.get(path.suffix.lower())):
            counts[lang] += 1
    return counts


def registry() -> list[LanguageAdapter]:
    from app.adapters.python.adapter import PythonAdapter

    return [PythonAdapter()]


def select_adapter(repo: Path) -> tuple[LanguageAdapter, str]:
    """Pick the most confident adapter, or the readiness-report adapter for other languages."""
    from app.adapters.generic import ReadinessReportAdapter

    scored = sorted(((a.detect(repo), a) for a in registry()), key=lambda t: t[0], reverse=True)
    if scored and scored[0][0] >= 0.3:
        return scored[0][1], scored[0][1].display_name
    census = language_census(repo)
    language = census.most_common(1)[0][0] if census else "Unknown"
    return ReadinessReportAdapter(language), language


def supported_languages() -> list[dict]:
    rows = [{"name": a.display_name, "status": "supported"} for a in registry()]
    rows += [
        {"name": "JavaScript / TypeScript", "status": "next"},
        {"name": "Go", "status": "planned"},
        {"name": "Java / Kotlin", "status": "planned"},
        {"name": "Rust, Ruby, PHP, C#", "status": "later"},
    ]
    return rows

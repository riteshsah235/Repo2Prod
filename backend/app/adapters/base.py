"""Language adapter contract. The core pipeline knows no language; adapters know one each."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

from app.pipeline.files import iter_files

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
    ".sc": "Scala",
    ".swift": "Swift",
    ".dart": "Dart",
    ".ex": "Elixir",
    ".exs": "Elixir",
    ".erl": "Erlang",
    ".c": "C",
    ".h": "C",
    ".cc": "C++",
    ".cpp": "C++",
    ".cxx": "C++",
    ".hpp": "C++",
    ".rs": "Rust",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cs": "C#",
    ".fs": "F#",
    ".r": "R",
    ".hs": "Haskell",
    ".lua": "Lua",
    ".pl": "Perl",
    ".pm": "Perl",
    ".jl": "Julia",
    ".zig": "Zig",
    ".clj": "Clojure",
    ".ml": "OCaml",
    ".cr": "Crystal",
    ".nim": "Nim",
    ".sh": "Shell",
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


IGNORED_DIRS = {
    "node_modules",
    "venv",
    ".venv",
    "vendor",
    "target",
    "dist",
    "build",
    "__pycache__",
    "obj",
    "_build",
}


def language_census(repo: Path) -> Counter[str]:
    counts: Counter[str] = Counter()
    for rel, path in iter_files(repo, skip_dirs=IGNORED_DIRS, skip_hidden_dirs=True):
        if rel.endswith(".d.ts") or path.name.startswith("."):
            continue
        if lang := LANGUAGE_BY_SUFFIX.get(path.suffix.lower()):
            counts[lang] += 1
    return counts


def registry() -> list[LanguageAdapter]:
    """Fresh adapter instances (adapters hold per-job state)."""
    from app.adapters.go.adapter import GoAdapter
    from app.adapters.java.adapter import JavaAdapter
    from app.adapters.javascript.adapter import JavaScriptAdapter
    from app.adapters.php.adapter import PhpAdapter
    from app.adapters.python.adapter import PythonAdapter
    from app.adapters.ruby.adapter import RubyAdapter
    from app.adapters.rust.adapter import RustAdapter
    from app.adapters.universal.languages import (
        CppAdapter,
        CSharpAdapter,
        DartAdapter,
        ElixirAdapter,
        KotlinAdapter,
        ScalaAdapter,
        SwiftAdapter,
    )

    return [
        PythonAdapter(),
        JavaScriptAdapter(),
        GoAdapter(),
        JavaAdapter(),
        RustAdapter(),
        RubyAdapter(),
        PhpAdapter(),
        CSharpAdapter(),
        KotlinAdapter(),
        ScalaAdapter(),
        SwiftAdapter(),
        ElixirAdapter(),
        DartAdapter(),
        CppAdapter(),
    ]


def select_adapter(repo: Path) -> tuple[LanguageAdapter, str]:
    """One adapter, one per sub-project for mixed repos, or the generic fallback."""
    from app.adapters.generic import GenericAdapter
    from app.adapters.mixed import MixedRepoAdapter, find_parts

    parts = find_parts(repo)
    if len(parts) > 1:
        mixed = MixedRepoAdapter(parts)
        return mixed, mixed.display_name
    scored = sorted(((a.detect(repo), a) for a in registry()), key=lambda t: t[0], reverse=True)
    if scored and scored[0][0] >= 0.3:
        return scored[0][1], scored[0][1].display_name
    fallback = GenericAdapter.for_repo(repo)
    return fallback, fallback.display_name


# Rollout status: "stable" opens a ready PR for at least 80% of its real-repo benchmark
# (backend/benchmark/RESULTS.md) with no crashes; "beta" is verified end to end on demo
# repos; "build" languages are built, tested, booted and containerised with their own
# toolchain (functions are not wrapped); "any" covers everything else.
LANGUAGES = [
    {"name": "Python + Jupyter", "status": "stable", "detail": "FastAPI service, pytest"},
    {
        "name": "JavaScript / TypeScript",
        "status": "stable",
        "detail": "node:http service, node:test",
    },
    {"name": "Go", "status": "stable", "detail": "net/http service, go test"},
    {"name": "Java", "status": "stable", "detail": "JDK HttpServer, JUnit 5, Maven"},
    {"name": "Rust", "status": "stable", "detail": "std-only HTTP service, cargo test"},
    {"name": "Ruby", "status": "stable", "detail": "stdlib HTTP service, minitest"},
    {"name": "PHP", "status": "stable", "detail": "built-in router, FrankenPHP image"},
    {
        "name": "Mixed repos",
        "status": "stable",
        "detail": "one adapter per folder, docker compose",
    },
    {
        "name": "Dart, C/C++",
        "status": "stable",
        "detail": "build, test, boot, Dockerfile and CI",
    },
    {
        "name": "C#, Kotlin, Scala, Swift, Elixir",
        "status": "build",
        "detail": "build, test, boot, Dockerfile and CI",
    },
    {
        "name": "Static sites, any Dockerfile, every other language",
        "status": "any",
        "detail": "nginx image, CI, or a starter Dockerfile and report",
    },
]


def supported_languages() -> list[dict]:
    return [dict(row) for row in LANGUAGES]

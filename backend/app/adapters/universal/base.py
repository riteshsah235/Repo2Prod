"""Profile adapters: one small class per language, one shared flow for all of them.

Every language gets the same production baseline, whether or not Repo2Prod can wrap its
functions in an HTTP service:

* secrets move to environment variables and an existing server reads ``$PORT``;
* a multi-stage, non-root Dockerfile, a CI workflow, a Render blueprint, Dependabot,
  ``.env.example``, ``AGENTS.md`` and a README;
* gates that build the project, run its own tests and boot the service, using the worker's
  toolchain. When the worker has no toolchain for the language, the image build (where Docker
  is available) or the generated CI workflow verifies it, and the PR opens as a draft.

Languages whose functions can be called from a generated harness (Rust, Ruby, PHP) extend this
class with library mode: golden tests and a zero-dependency HTTP service, like Go and Java.
"""

from __future__ import annotations

import re
import shutil
import time
from pathlib import Path
from typing import Any

from app.adapters.base import language_census
from app.adapters.common.service import ServiceAdapter
from app.pipeline.context import GateResult, PipelineContext, PipelineError
from app.pipeline.diagnose import summarize_tool_error
from app.sandbox.base import CommandResult, NetworkPolicy

CI_HEADER = """name: CI

on:
  push:
    branches: [main, master]
  pull_request:

permissions:
  contents: read

jobs:
  test:
    runs-on: ubuntu-latest
__CONTAINER__    steps:
      - uses: actions/checkout@v5
"""

# Lines that mean "this program listens on a port", for any language.
GENERIC_SERVER = re.compile(
    r"\b(?:listen|bind|serve|run|start)\w*\s*\(\s*[^)]*\b(?:port|PORT|80\d\d|3000|5000|4000)\b"
)


class ProfileAdapter(ServiceAdapter):
    """Build, test, boot and package a project with its own toolchain."""

    ci_container = ""  # run CI inside this image instead of using a setup action
    install_hint = ""  # how to get the toolchain, for the "not verified" gate
    test_globs: tuple[str, ...] = ()  # files or folders that mean the repo has tests
    server_patterns: tuple[str, ...] = ()  # regexes over sources that mean "a server"
    framework_markers: dict[str, str] = {}  # manifest substring -> framework name
    env_template = ""  # expression that reads an environment variable, "{name}" filled in
    port_rules: tuple[tuple[str, str], ...] = ()  # (regex, replacement) that read $PORT

    def __init__(self) -> None:
        super().__init__()
        self.has_toolchain = True
        self.app_name = "app"
        self.facts: dict[str, Any] = {}

    # ============================================================== language hooks
    def inspect(self, ctx: PipelineContext) -> None:
        """Read manifests: project name, entry point, frameworks. Sets self.facts."""

    def can_wrap(self, ctx: PipelineContext) -> bool:
        """True when plain functions can be wrapped in an HTTP service (library mode)."""
        return False

    def install_cmd(self, ctx: PipelineContext) -> list[str] | None:
        return None

    def build_cmd(self, ctx: PipelineContext) -> list[str] | None:
        return None

    def test_cmd(self, ctx: PipelineContext) -> list[str] | None:
        return None

    def run_cmd(self, ctx: PipelineContext) -> list[str] | None:
        """Command that starts the service locally (boot gate), reading $PORT."""
        return None

    def count_tests(self, output: str) -> tuple[int, int] | None:
        """(tests, failures) parsed from the test runner output, when it says."""
        return None

    def dockerfile(self, ctx: PipelineContext) -> str:
        raise NotImplementedError

    def ci_steps(self, ctx: PipelineContext) -> str:
        raise NotImplementedError

    def dockerignore(self) -> str:
        return ".git\n.env\n" + "".join(f"{line.strip('/')}\n" for line in self.gitignore_lines)

    # ================================================================== discovery
    def detect(self, repo: Path) -> float:
        census = language_census(repo)
        total = sum(census.values())
        if not total:
            return 0.0
        score = sum(census.get(lang, 0) for lang in self.languages) / total
        if score and any(any(repo.glob(m)) for m in self.manifests):
            score = min(1.0, score + 0.3)
        return round(score, 2)

    def has_tests(self, root: Path) -> bool:
        for pattern in self.test_globs:
            for path in root.glob(pattern):
                rel = path.relative_to(root)
                if not any(p in {"vendor", "node_modules", "target", "build"} for p in rel.parts):
                    return True
        return False

    def detect_service(self, ctx: PipelineContext) -> bool:
        manifest_text = "\n".join(
            p.read_text(errors="replace")
            for m in self.manifests
            for p in ctx.repo_dir.glob(m)
            if p.is_file() and p.stat().st_size < 500_000
        )
        self.frameworks = sorted(
            {name for marker, name in self.framework_markers.items() if marker in manifest_text}
        )
        patterns = [re.compile(p) for p in self.server_patterns]
        for rel in self.sources:
            text = (ctx.repo_dir / rel).read_text(errors="replace")
            if any(p.search(text) for p in patterns):
                self.service_files.append(rel)
        return bool(self.service_files) or bool(self.facts.get("server"))

    def env_expr(self, name: str) -> str:
        return self.env_template.format(name=name)

    # ==================================================================== analyze
    def analyze(self, ctx: PipelineContext) -> None:
        log = self._log(ctx, "ANALYZING")
        self.sources = self.find_sources(ctx.repo_dir)
        if not self.sources:
            raise PipelineError(f"No {self.display_name} source files were found.")
        self.inspect(ctx)
        if self.has_tests(ctx.repo_dir):
            self.existing_test_cmd = ["tests"]
        if self.detect_service(ctx):
            self.mode = "service"
        elif self.can_wrap(ctx):
            self.mode = "library"
        else:
            self.mode = "app"
        log(f"Found {len(self.sources)} {self.display_name} sources")
        if self.frameworks:
            log(f"Frameworks detected: {', '.join(self.frameworks)}")
        if self.mode == "service":
            where = ", ".join(self.service_files[:3]) or "framework entry point"
            log(f"This is already a server ({where}); keeping it and making it production-ready")
        elif self.mode == "library":
            log("Library code: will wrap its functions in a standard-library HTTP service")
        else:
            log(
                "An application or library without a server: will build, test and containerise "
                "it as it is"
            )
        cc = self.complexity(ctx.repo_dir, self.sources)
        has_tests = self.existing_test_cmd is not None
        ctx.scorecard.update(complexity_before=cc, coverage_before=None if has_tests else 0.0)
        missing = [tool for tool in self.toolchain if not shutil.which(tool)]
        self.has_toolchain = not missing
        if missing:
            self.installed = False
            self.install_error = (
                f"This worker has no {self.toolchain_label or self.display_name} toolchain "
                f"({', '.join(missing)} not found)"
            )
            log(
                f"{self.install_error}. Repo2Prod will still produce the Dockerfile, CI and "
                "deploy files; the CI workflow verifies the build.",
                level="warning",
            )
        else:
            self.installed = self.install(ctx, log)
            if not self.installed:
                log(
                    "Dependencies could not be installed: "
                    f"{summarize_tool_error(self.install_error)}\n{self.install_error}",
                    level="error",
                )
        ctx.analysis.update(
            sources=len(self.sources),
            mode=self.mode,
            frameworks=self.frameworks,
            service_files=self.service_files,
            existing_tests=has_tests,
            toolchain=self.has_toolchain,
            **{k: v for k, v in self.facts.items() if isinstance(v, str | int | bool)},
        )

    def characterize(self, ctx: PipelineContext) -> None:
        if self.mode == "library":  # only wrapped functions get golden tests
            super().characterize(ctx)

    def install(self, ctx: PipelineContext, log) -> bool:
        cmd = self.install_cmd(ctx)
        if cmd is None:
            return True
        log(f"Installing dependencies ({' '.join(cmd[:3])})")
        result = self.run(ctx, cmd, timeout=600, network=NetworkPolicy.INSTALL)
        if not result.ok:
            self.install_error = result.tail(1500)
        return result.ok

    # ================================================================== refactor
    def fix_port(self, ctx: PipelineContext, log) -> None:
        for rel in self.service_files:
            path = ctx.out_dir / rel
            text = path.read_text(errors="replace")
            if re.search(r"\bPORT\b", text):
                continue
            new = text
            for pattern, replacement in self.port_rules:
                new = re.sub(pattern, replacement, new)
            if new != text:
                path.write_text(new)
                self.generated.append(rel)
                log(f"{rel}: the port now comes from the PORT environment variable")

    # =================================================================== package
    def package(self, ctx: PipelineContext) -> None:
        super().package(ctx)
        if self.mode == "app" and not (ctx.repo_dir / "render.yaml").exists():
            # A command-line program or library has no port to serve: no web service blueprint.
            (ctx.out_dir / "render.yaml").unlink(missing_ok=True)

    def deploy_files(self, ctx: PipelineContext) -> dict[str, str]:
        return {
            "Dockerfile": self.dockerfile(ctx),
            ".dockerignore": self.dockerignore(),
            ".github/workflows/ci.yml": CI_HEADER.replace(
                "__CONTAINER__",
                f"    container: {self.ci_container}\n" if self.ci_container else "",
            )
            + self.ci_steps(ctx),
        }

    def health_path(self) -> str:
        if self.mode == "library" or self.facts.get("health"):
            return "/health"
        return "/"

    # ==================================================================== verify
    def verify(self, ctx: PipelineContext) -> list[GateResult]:
        gates = [self._gate_honest_tests(ctx)]
        docker = self._gate_docker(ctx)
        if self.installed:
            gates += self.language_gates(ctx)
            gates.append(self._gate_golden(ctx))
            gates.append(self._gate_boot(ctx))
        elif not self.has_toolchain:
            gates.append(self._gate_unverified(docker))
        else:
            gates.append(self._not_installed())
        gates += [self._gate_secrets(ctx), docker]
        ctx.scorecard["complexity_after"] = self.complexity(ctx.out_dir, self.sources)
        return gates

    def _gate_unverified(self, docker: GateResult) -> GateResult:
        if docker.passed and not docker.skipped:
            return GateResult("build", "Builds", True, "Built inside the Docker image")
        hint = f" {self.install_hint}" if self.install_hint else ""
        return GateResult(
            "build",
            "Builds",
            False,
            "Not verified on this worker: the CI workflow builds and tests it",
            f"{self.install_error}.{hint}",
        )

    def language_gates(self, ctx: PipelineContext) -> list[GateResult]:
        gates = []
        build = self.build_cmd(ctx)
        if build is not None:
            gates.append(self.command_gate(ctx, "build", "Builds", build, "Builds", timeout=900))
        gates.append(self.project_tests_gate(ctx))
        return gates

    def command_gate(
        self,
        ctx: PipelineContext,
        name: str,
        label: str,
        cmd: list[str],
        ok_text: str,
        *,
        timeout: int = 300,
        env: dict[str, str] | None = None,
    ) -> GateResult:
        start = time.monotonic()
        result = self.run(ctx, cmd, timeout=timeout, env=env)
        summary = ok_text if result.ok else f"`{' '.join(cmd[:3])}` failed"
        if result.timed_out:
            summary = f"`{' '.join(cmd[:3])}` timed out"
        return GateResult(
            name,
            label,
            result.ok,
            summary,
            result.tail(3000),
            duration_s=round(time.monotonic() - start, 2),
        )

    def project_tests_gate(self, ctx: PipelineContext) -> GateResult:
        cmd = self.test_cmd(ctx)
        if cmd is None or (self.existing_test_cmd is None and not self.test_files):
            return GateResult(
                "tests",
                "Tests pass",
                True,
                "The project has no automated tests yet",
                skipped=True,
            )
        start = time.monotonic()
        result = self.run(ctx, cmd, timeout=900)
        return self.summarize_tests(ctx, result, start)

    def summarize_tests(self, ctx: PipelineContext, result: CommandResult, start: float):
        counted = self.count_tests(result.stdout + "\n" + result.stderr)
        if counted is not None:
            tests, failures = counted
            ctx.scorecard.update(tests_generated=tests, tests_passed=tests - failures)
            summary = f"{tests - failures}/{tests} passed"
            ok = result.ok and failures == 0 and tests > 0
        else:
            ok = result.ok
            summary = "Test suite passed" if ok else "Test suite failed"
        if result.timed_out:
            summary = "tests timed out"
        return GateResult(
            "tests",
            "Tests pass",
            ok,
            summary,
            result.tail(4000),
            duration_s=round(time.monotonic() - start, 2),
        )

    def boot_spec(self, ctx: PipelineContext) -> dict[str, Any] | None:
        cmd = self.run_cmd(ctx)
        if cmd is None or self.mode == "app":
            return None
        spec: dict[str, Any] = {"cmd": cmd, "wait": 60}
        if self.mode == "service":
            spec |= {"lenient": True, "health": "/health"}
        return spec

    def heal(self, ctx: PipelineContext) -> bool:
        if not self.has_toolchain:
            self._log(ctx, "HEALING")(
                "Nothing to repair here: the build could not be verified on this worker",
                level="warning",
            )
            return False
        return super().heal(ctx)

    # ================================================================== document
    def summary(self, ctx: PipelineContext) -> str:
        if self.mode == "app":
            return (
                f"`{ctx.project_name}` is a {self.display_name} project, packaged by Repo2Prod: "
                "configuration comes from the environment, and it ships with a Dockerfile, CI "
                "and deploy files."
            )
        return super().summary(ctx)

    def layout(self) -> list[tuple[str, str]]:
        return [
            ("Dockerfile", "multi-stage build, non-root runtime image"),
            (".github/workflows/ci.yml", "build and test on every push"),
            ("render.yaml", "free Render web service (Docker runtime)"),
        ]


def first_match(pattern: str, text: str, default: str = "") -> str:
    m = re.search(pattern, text, re.M)
    return m.group(1) if m else default


def read(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


def slug(name: str, default: str = "app") -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "-", name).strip("-") or default

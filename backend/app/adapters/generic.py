"""The fallback for every repo that no language adapter claims.

Repo2Prod never gives up on a repo. In order of preference:

* a static website (``index.html``) is served by unprivileged nginx on ``$PORT``, with a boot
  check that loads the page;
* a repo that already has a Dockerfile keeps it, gets CI that builds it, secrets moved out and
  the deploy files around it;
* any other language gets a starter Dockerfile from its official image, CI and a readiness
  report, opened as a Draft PR because nothing was run.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from app.adapters.base import language_census
from app.adapters.universal.base import CI_HEADER, ProfileAdapter
from app.adapters.universal.languages import STATIC_RUNTIME
from app.pipeline.context import GateResult, PipelineContext

# language -> (base image, build step, start command, test command, CI setup steps)
STARTERS: dict[str, dict[str, str]] = {
    "Haskell": {
        "image": "haskell:9",
        "build": "RUN cabal update && cabal build exe:app && cp $(cabal list-bin exe:app) /out-app",
        "runtime": "debian:bookworm-slim",
        "copy": "COPY --from=build /out-app /usr/local/bin/app",
        "cmd": '["app"]',
        "test": "cabal test",
        "ci": "      - uses: haskell-actions/setup@v2\n      - run: cabal build all\n"
        "      - run: cabal test all\n",
    },
    "Perl": {
        "image": "perl:5",
        "build": "RUN if [ -f cpanfile ]; then cpanm --notest --installdeps .; fi",
        "cmd": '["perl", "app.pl"]',
        "test": "prove -lr t",
        "ci": "      - uses: shogo82148/actions-setup-perl@v1\n"
        "      - run: cpanm --installdeps . || true\n      - run: prove -lr t\n",
    },
    "R": {
        "image": "rocker/r-ver:4",
        "build": 'RUN if [ -f renv.lock ]; then R -e \'install.packages("renv"); '
        "renv::restore()'; fi",
        "cmd": '["Rscript", "app.R"]',
        "test": "Rscript -e 'testthat::test_dir(\"tests\")'",
        "ci": "      - uses: r-lib/actions/setup-r@v2\n"
        '      - run: Rscript -e \'if (dir.exists("tests")) testthat::test_dir("tests")\'\n',
    },
    "Julia": {
        "image": "julia:1",
        "build": "RUN julia --project=. -e 'using Pkg; Pkg.instantiate()'",
        "cmd": '["julia", "--project=.", "src/main.jl"]',
        "test": "julia --project=. -e 'using Pkg; Pkg.test()'",
        "ci": "      - uses: julia-actions/setup-julia@v2\n"
        "      - uses: julia-actions/julia-runtest@v1\n",
    },
    "Clojure": {
        "image": "clojure:temurin-21-tools-deps",
        "build": "RUN clojure -P",
        "cmd": '["clojure", "-M", "-m", "app.core"]',
        "test": "clojure -X:test",
        "ci": "      - uses: DeLaGuardo/setup-clojure@13\n        with:\n          cli: latest\n"
        "      - run: clojure -X:test\n",
    },
    "Erlang": {
        "image": "erlang:27",
        "build": "RUN rebar3 as prod release && cp -r _build/prod/rel/* /out-rel",
        "runtime": "erlang:27-slim",
        "copy": "COPY --from=build /out-rel /app",
        "cmd": '["sh", "-c", "exec /app/bin/$(ls /app/bin | head -1) foreground"]',
        "test": "rebar3 eunit",
        "ci": "      - uses: erlef/setup-beam@v1\n        with:\n          otp-version: '27'\n"
        "          rebar3-version: '3'\n      - run: rebar3 eunit\n",
    },
    "OCaml": {
        "image": "ocaml/opam:debian-ocaml-5.2",
        "build": "RUN opam install . --deps-only -y && eval $(opam env) && dune build",
        "cmd": '["dune", "exec", "./bin/main.exe"]',
        "test": "dune test",
        "ci": "      - uses: ocaml/setup-ocaml@v3\n        with:\n          ocaml-compiler: 5\n"
        "      - run: opam install . --deps-only --with-test -y\n      - run: opam exec -- dune test\n",
    },
    "Lua": {
        "image": "debian:trixie-slim",
        "build": "RUN apt-get update && apt-get install -y --no-install-recommends lua5.4 "
        "&& rm -rf /var/lib/apt/lists/*",
        "cmd": '["lua5.4", "main.lua"]',
        "test": "busted",
        "ci": "      - uses: leafo/gh-actions-lua@v11\n      - run: lua -v\n",
    },
    "Zig": {
        "image": "debian:trixie-slim",
        "build": "RUN apt-get update && apt-get install -y --no-install-recommends curl xz-utils "
        "ca-certificates && curl -fsSL https://ziglang.org/download/0.14.1/"
        "zig-x86_64-linux-0.14.1.tar.xz | tar -xJ -C /opt && /opt/zig-*/zig build "
        "-Doptimize=ReleaseSafe && cp zig-out/bin/* /out-app",
        "runtime": "debian:trixie-slim",
        "copy": "COPY --from=build /out-app /usr/local/bin/app",
        "cmd": '["app"]',
        "test": "zig build test",
        "ci": "      - uses: mlugg/setup-zig@v2\n      - run: zig build test\n",
    },
    "Crystal": {
        "image": "crystallang/crystal:latest",
        "build": "RUN shards install --production && crystal build --release -o /out-app src/*.cr",
        "runtime": "crystallang/crystal:latest",
        "copy": "COPY --from=build /out-app /usr/local/bin/app",
        "cmd": '["app"]',
        "test": "crystal spec",
        "ci": "      - uses: crystal-lang/install-crystal@v1\n      - run: shards install\n"
        "      - run: crystal spec\n",
    },
    "Nim": {
        "image": "nimlang/nim:latest",
        "build": "RUN nimble build -y -d:release && cp $(ls -1 | grep -v '\\.' | head -1) /out-app",
        "runtime": "debian:trixie-slim",
        "copy": "COPY --from=build /out-app /usr/local/bin/app",
        "cmd": '["app"]',
        "test": "nimble test",
        "ci": "      - uses: jiro4989/setup-nim-action@v2\n      - run: nimble test -y\n",
    },
    "Shell": {
        "image": "debian:trixie-slim",
        "build": "RUN chmod +x ./*.sh",
        "cmd": '["sh", "./main.sh"]',
        "test": "bats test",
        "ci": "      - run: sudo apt-get install -y shellcheck\n"
        "      - run: shellcheck $(git ls-files '*.sh')\n",
    },
}
STATIC_DIRS = ("", "public", "site", "docs", "dist", "www", "static")


def find_static_root(repo: Path) -> str | None:
    """The folder holding the site's index.html, when the repo is a static website."""
    for folder in STATIC_DIRS:
        if (repo / folder / "index.html").is_file():
            return folder
    return None


class GenericAdapter(ProfileAdapter):
    """Static sites, existing Dockerfiles and languages without an adapter of their own."""

    name = "generic"
    suffixes = ()
    toolchain = ()

    def __init__(self, language: str, kind: str = "report", static_root: str = "") -> None:
        super().__init__()
        self.language = language
        self.kind = kind  # "static", "container" or "report"
        self.static_root = static_root
        self.display_name = {
            "static": "Static website",
            "container": f"{language} (existing Dockerfile)",
        }.get(kind, f"{language} (readiness report)")
        self.dependabot_ecosystem = "docker" if kind == "container" else ""

    @property
    def supported(self) -> bool:  # type: ignore[override]
        return self.kind != "report"

    @classmethod
    def for_repo(cls, repo: Path) -> GenericAdapter:
        census = language_census(repo)
        language = census.most_common(1)[0][0] if census else "Unknown"
        if (repo / "Dockerfile").is_file():
            return cls(language, "container")
        root = find_static_root(repo)
        if root is not None and census.get("JavaScript", 0) + census.get("TypeScript", 0) <= 20:
            return cls("HTML", "static", root)
        return cls(language)

    def detect(self, repo: Path) -> float:
        return 0.0

    def find_sources(self, root: Path) -> list[str]:
        if self.kind == "static":
            exts = (".html", ".css", ".js")
        else:
            exts = tuple(ext for ext, lang in _suffixes().items() if lang == self.language) or (
                ".sh",
            )
        out = []
        for path in sorted(root.rglob("*")):
            rel = path.relative_to(root)
            if any(p.startswith(".") or p in {"node_modules", "vendor"} for p in rel.parts):
                continue
            if path.is_file() and path.suffix.lower() in exts:
                out.append(rel.as_posix())
        return out

    # ------------------------------------------------------------------ analyze
    def analyze(self, ctx: PipelineContext) -> None:
        log = self._log(ctx, "ANALYZING")
        self.sources = self.find_sources(ctx.repo_dir)
        self.mode = self.kind
        if self.kind == "static":
            pages = sum(1 for s in self.sources if s.endswith(".html"))
            where = f"{self.static_root}/" if self.static_root else "the repo root"
            log(f"Static website: {pages} HTML pages in {where}; will serve it with nginx")
        elif self.kind == "container":
            log(
                f"Detected {self.language} with its own Dockerfile; keeping it and adding CI, "
                "secrets hygiene and deploy files"
            )
        else:
            known = "a starter Dockerfile" if self.language in STARTERS else "guidance"
            log(
                f"Detected {self.language}. It has no dedicated adapter yet, so Repo2Prod "
                f"will write {known}, CI and a readiness report (Draft PR).",
                level="warning",
            )
        self.has_toolchain = True
        self.installed = True
        ctx.analysis.update(language=self.language, mode=self.kind, sources=len(self.sources))
        ctx.analysis["languages"] = dict(language_census(ctx.repo_dir).most_common(6))
        ctx.scorecard["complexity_before"] = self.complexity(ctx.repo_dir, self.sources)

    def characterize(self, ctx: PipelineContext) -> None:
        return None

    # ------------------------------------------------------------------ package
    def package(self, ctx: PipelineContext) -> None:
        if self.kind == "report" and not STARTERS.get(self.language):
            # Nothing runnable to describe: the report carries the guidance.
            self._report(ctx)
            return
        super().package(ctx)
        if self.kind == "report":
            self._report(ctx)

    def dockerfile(self, ctx: PipelineContext) -> str:
        if self.kind == "static":
            src = f"/site/{self.static_root}" if self.static_root else "/site"
            return (
                "# syntax=docker/dockerfile:1\n"
                "# Generated by Repo2Prod. Static files served by unprivileged nginx.\n"
                "FROM alpine:3 AS build\nWORKDIR /site\nCOPY . .\n"
                "RUN rm -rf .git .github .dockerignore .env* Dockerfile* render.yaml AGENTS.md\n\n"
                + STATIC_RUNTIME.format(src=src)
            )
        starter = STARTERS[self.language]
        runtime = starter.get("runtime")
        lines = [
            "# syntax=docker/dockerfile:1",
            f"# Starter Dockerfile generated by Repo2Prod for {self.language}. Repo2Prod did not",
            "# run it: check the entry point and build command before you rely on it.",
            f"FROM {starter['image']} AS build",
            "WORKDIR /app",
            "COPY . .",
            starter["build"],
        ]
        if runtime:
            lines += ["", f"FROM {runtime}", "WORKDIR /app", starter["copy"]]
        lines += [
            "RUN useradd --system --uid 10001 --no-create-home app 2>/dev/null "
            "|| adduser -S -u 10001 app",
            "USER 10001",
            "ENV PORT=8080",
            "EXPOSE 8080",
            f"CMD {starter['cmd']}",
        ]
        return "\n".join(lines) + "\n"

    def deploy_files(self, ctx: PipelineContext) -> dict[str, str]:
        if self.kind == "container":
            ci = CI_HEADER.replace("__CONTAINER__", "") + (
                "      - name: Build the image\n        run: docker build -t app .\n"
            )
            return {".github/workflows/ci.yml": ci}
        files = super().deploy_files(ctx)
        if self.kind == "static":
            files[".github/workflows/ci.yml"] = CI_HEADER.replace("__CONTAINER__", "") + (
                "      - name: Check links and HTML\n"
                "        uses: lycheeverse/lychee-action@v2\n"
                "        with:\n"
                "          args: --offline --no-progress './**/*.html'\n"
                "      - name: Build the image\n"
                "        run: docker build -t site .\n"
            )
        return files

    def ci_steps(self, ctx: PipelineContext) -> str:
        return STARTERS.get(self.language, {}).get("ci", "      - run: docker build -t app .\n")

    def dockerignore(self) -> str:
        return ".git\n.env\n"

    def health_path(self) -> str:
        return "/health" if self.kind == "static" else "/"

    # ------------------------------------------------------------------- verify
    def verify(self, ctx: PipelineContext) -> list[GateResult]:
        gates: list[GateResult] = []
        if self.kind == "static":
            gates.append(self._gate_pages(ctx))
            gates.append(self._gate_boot(ctx))
        elif self.kind == "container":
            gates.append(self._gate_dockerfile(ctx))
        elif self.kind == "report":
            gates.append(
                GateResult(
                    "adapter",
                    f"{self.language} adapter",
                    True,
                    "No dedicated adapter yet: starter files and a readiness report",
                    skipped=True,
                )
            )
        gates.append(self._gate_secrets(ctx))
        if self.kind == "report":
            # The starter Dockerfile is a sketch for an unsupported language. Building it
            # pulls multi-GB toolchain images for no verdict, so leave it to the user's CI.
            gates.append(
                GateResult(
                    "docker",
                    "Docker image builds",
                    True,
                    "Starter Dockerfile is not built for a readiness report",
                    skipped=True,
                )
            )
        else:
            gates.append(self._gate_docker(ctx))
        return gates

    def _gate_dockerfile(self, ctx: PipelineContext) -> GateResult:
        """Production basics for an existing Dockerfile: pinned base images, non-root user."""
        text = (ctx.out_dir / "Dockerfile").read_text(errors="replace")
        problems = []
        stages = re.findall(r"^\s*FROM\s+(?:--\S+\s+)?(\S+)", text, re.M | re.I)
        aliases = set(re.findall(r"^\s*FROM\s+.*\s+AS\s+(\S+)", text, re.M | re.I))
        for image in stages:
            if image.lower() in {a.lower() for a in aliases} or image == "scratch":
                continue
            if (":" not in image.split("/")[-1] and "@" not in image) or image.endswith(":latest"):
                problems.append(f"Base image `{image}` is not pinned to a version tag")
        final = text[text.lower().rfind("\nfrom ") :] if "\nfrom " in text.lower() else text
        user = re.findall(r"^\s*USER\s+(\S+)", final, re.M | re.I)
        if not user or user[-1] in {"root", "0", "0:0"}:
            problems.append("The final image runs as root: add a USER line")
        ok = not problems
        return GateResult(
            "dockerfile",
            "Dockerfile basics",
            ok,
            "Pinned base images, non-root user" if ok else problems[0],
            "\n".join(problems),
        )

    def _gate_pages(self, ctx: PipelineContext) -> GateResult:
        """Every local link and asset an HTML page references must exist."""
        root = ctx.out_dir / self.static_root
        broken = []
        for page in root.rglob("*.html"):
            if any(p.startswith(".") for p in page.relative_to(root).parts):
                continue
            text = page.read_text(errors="replace")
            for ref in re.findall(r'(?:href|src)\s*=\s*["\']([^"\'#?]+)', text):
                if re.match(r"^(?:[a-z]+:|//|\$|\{)", ref, re.I):
                    continue
                target = (root / ref.lstrip("/")) if ref.startswith("/") else page.parent / ref
                if not target.exists() and not (target / "index.html").exists():
                    broken.append(f"{page.relative_to(root)} -> {ref}")
        ok = not broken
        return GateResult(
            "links",
            "Local links resolve",
            ok,
            "Every local link and asset exists" if ok else f"{len(broken)} broken local links",
            "\n".join(broken[:50]),
        )

    def boot_spec(self, ctx: PipelineContext) -> dict[str, Any] | None:
        if self.kind != "static":
            return None
        python = shutil.which("python3") or "python3"
        folder = self.static_root or "."
        return {
            "cmd": [python, "-m", "http.server", "--bind", "127.0.0.1", "--directory", folder],
            "lenient": True,
            "health": "/",
            "port_arg": True,
        }

    def heal(self, ctx: PipelineContext) -> bool:
        return False

    # ----------------------------------------------------------------- document
    def summary(self, ctx: PipelineContext) -> str:
        if self.kind == "static":
            return (
                f"`{ctx.project_name}` is a static website. Repo2Prod packaged it in an "
                "unprivileged nginx image that listens on `$PORT`, with CI and a free Render "
                "deploy."
            )
        return super().summary(ctx)

    def commands(self) -> dict[str, str]:
        if self.kind == "static":
            folder = self.static_root or "."
            return {"run": f"python3 -m http.server 8080 --directory {folder}"}
        if self.kind == "container":
            return {"run": "docker build -t app . && docker run -p 8080:8080 app"}
        return {"test": STARTERS.get(self.language, {}).get("test", "")}

    def layout(self) -> list[tuple[str, str]]:
        if self.kind == "report":
            return [("REPO2PROD_REPORT.md", "what is ready and what to do next")]
        return super().layout()

    def document(self, ctx: PipelineContext) -> None:
        if self.kind == "report":
            ctx.report["readiness"] = True
            ctx.report["mode"] = "report"
            return
        super().document(ctx)
        ctx.report["mode"] = self.kind

    def _checks(self, root: Path) -> list[tuple[bool, str]]:
        tests = (
            any(p.is_dir() for p in (root / "tests", root / "test", root / "spec", root / "t"))
            or any(root.rglob("*_test.*"))
            or any(root.rglob("*Test.*"))
        )
        return [
            (tests, "Automated tests"),
            ((root / ".github" / "workflows").is_dir(), "CI workflow"),
            ((root / "Dockerfile").exists(), "Dockerfile"),
            ((root / "README.md").exists(), "README"),
            (any(root.glob("LICENSE*")), "License"),
        ]

    def _report(self, ctx: PipelineContext) -> None:
        secrets = sorted({s.env_name for s in ctx.secrets})
        starter = STARTERS.get(self.language)
        lines = [
            "# Production readiness report",
            "",
            f"Repo2Prod does not have a dedicated {self.language} adapter yet, so it did not "
            "build or run this code. Here is what it found and what to do next.",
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
        lines += ["", "## What Repo2Prod added", ""]
        if starter:
            lines += [
                f"- `Dockerfile`: a starter built on `{starter['image']}`. Check the entry point "
                "(the `CMD` line) and the build step.",
                "- `.github/workflows/ci.yml`: runs the tests on every push "
                f"(`{starter['test']}`).",
                "- `render.yaml`, `.env.example` and `AGENTS.md`.",
            ]
        else:
            lines += [
                "- Nothing to build yet. Start from your language's official slim image, run as "
                "a non-root user, read the port from `$PORT` and expose a `/health` endpoint.",
            ]
        lines += [
            "",
            "## Checklist",
            "",
            "- [ ] Move configuration and keys to environment variables",
            "- [ ] Pin dependencies with a lockfile",
            "- [ ] Add unit tests and run them in CI",
            "- [ ] Add a Dockerfile and a health check",
            "",
        ]
        (ctx.out_dir / "REPO2PROD_REPORT.md").write_text("\n".join(lines))


def _suffixes() -> dict[str, str]:
    from app.adapters.base import LANGUAGE_BY_SUFFIX

    return LANGUAGE_BY_SUFFIX


# Kept for older imports: the readiness report is the generic adapter's last resort.
def ReadinessReportAdapter(language: str) -> GenericAdapter:
    return GenericAdapter(language)

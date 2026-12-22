"""Era-matched dependency install inside the sandbox, with uv."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from app.adapters.python.pypi_map import to_distribution
from app.pipeline.context import PipelineContext
from app.sandbox.base import NetworkPolicy

SERVICE_DEPS = ["fastapi", "uvicorn", "pydantic-settings"]
TEST_DEPS = ["pytest", "pytest-cov", "httpx"]
# Oldest cutoff per interpreter so wheels exist for that Python (numpy, pandas, ...).
CUTOFF_FLOOR = {
    "3.11": date(2023, 6, 1),
    "3.12": date(2024, 1, 15),
    "3.13": date(2024, 11, 15),
    "3.14": date(2025, 11, 1),
}
VENV = ".r2p/venv"
PY = f"{VENV}/bin/python"
NOT_FOUND = re.compile(
    r"(?:Because|because) ([A-Za-z0-9_.\-]+) was not found"
    r"|No solution found.*?\b([A-Za-z0-9_.\-]+) was not found",
    re.S,
)
MISSING_MODULE = re.compile(r"No module named '([A-Za-z0-9_.]+)'")


@dataclass
class PythonEnv:
    requirements: list[str]
    python_version: str = ""
    cutoff: str | None = None
    frozen: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    ready: bool = False
    error: str = ""


def _uv_env(ctx: PipelineContext) -> dict[str, str]:
    cache = ctx.cache_dir / "uv"
    cache.mkdir(parents=True, exist_ok=True)
    return {"UV_CACHE_DIR": str(cache), "UV_NO_PROGRESS": "1", "UV_PYTHON_DOWNLOADS": "never"}


def compute_cutoff(commit_date: str | None, python_version: str) -> str | None:
    floor = CUTOFF_FLOOR.get(python_version)
    if not commit_date:
        return None
    try:
        committed = date.fromisoformat(commit_date[:10])
    except ValueError:
        return None
    if floor and committed < floor:
        committed = floor
    if committed >= date.today():
        return None
    return committed.isoformat()


def requires_python(repo) -> str | None:
    """The project's own Python requirement (pyproject.toml requires-python), if it has one."""
    import tomllib

    path = repo / "pyproject.toml"
    if not path.is_file():
        return None
    try:
        spec = tomllib.loads(path.read_text(errors="replace")).get("project", {})
    except (tomllib.TOMLDecodeError, ValueError):
        return None
    value = spec.get("requires-python")
    return value.strip() if isinstance(value, str) and value.strip() else None


def create_env(ctx: PipelineContext, env: PythonEnv, log) -> bool:
    wanted = requires_python(ctx.repo_dir)

    def venv_with(python: str, downloads: bool):
        extra = _uv_env(ctx)
        if downloads:
            # A newer Python than the server's (code written for 3.14 annotations, say):
            # uv fetches a standalone build into the job's cache.
            extra |= {
                "UV_PYTHON_DOWNLOADS": "automatic",
                "UV_PYTHON_INSTALL_DIR": str(ctx.cache_dir / "uv-python"),
            }
        return ctx.sandbox.run(
            ["uv", "venv", VENV, "--python", python, "--seed", "--quiet", "--clear"],
            cwd=ctx.out_dir,
            timeout=ctx.step_timeout(300 if downloads else 120),
            network=NetworkPolicy.INSTALL,
            env=extra,
        )

    venv = None
    if wanted:
        venv = venv_with(wanted, downloads=False)
        if not venv.ok:
            venv = venv_with(wanted, downloads=True)
            if venv.ok:
                log(f"Downloaded a Python that matches the project's requires-python {wanted}")
    if venv is None or not venv.ok:
        venv = venv_with(">=3.11", downloads=False)
    if not venv.ok:
        env.error = "Could not create a Python 3.11+ virtualenv:\n" + venv.tail()
        return False
    ver = ctx.sandbox.run(
        [PY, "-c", "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}')"],
        cwd=ctx.out_dir,
        timeout=30,
    )
    env.python_version = ver.stdout.strip() or "3.12"
    env.cutoff = compute_cutoff(ctx.commit_date, env.python_version)
    log(
        f"Python {env.python_version} sandbox environment created"
        + (f"; resolving packages as of {env.cutoff}" if env.cutoff else "")
    )
    return install(ctx, env, log)


FAILED_BUILD = re.compile(r"Failed to build `([A-Za-z0-9][A-Za-z0-9._-]*)")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", re.split(r"[<>=!~;\[ @]", name, maxsplit=1)[0]).lower()


def install(ctx: PipelineContext, env: PythonEnv, log) -> bool:
    reqs = sorted(set(env.requirements) | set(SERVICE_DEPS), key=str.lower)
    for _attempt in range(4):
        req_file = ctx.out_dir / ".r2p" / "requirements.in"
        req_file.write_text("\n".join(reqs) + "\n")
        base = [
            "uv",
            "pip",
            "install",
            "--python",
            PY,
            "-r",
            str(req_file.relative_to(ctx.out_dir)),
        ]
        if env.cutoff:
            base += ["--exclude-newer", env.cutoff]
        result = ctx.sandbox.run(
            [*base, "--only-binary", ":all:"],
            cwd=ctx.out_dir,
            timeout=ctx.step_timeout(),
            network=NetworkPolicy.INSTALL,
            env=_uv_env(ctx),
        )
        if not result.ok:
            # Some packages only ship sdists; building them runs their setup code (sandboxed).
            result = ctx.sandbox.run(
                base,
                cwd=ctx.out_dir,
                timeout=ctx.step_timeout(),
                network=NetworkPolicy.INSTALL,
                env=_uv_env(ctx),
            )
        if result.ok:
            break
        missing = next(
            (m.group(1) or m.group(2) for m in NOT_FOUND.finditer(result.tail(6000))), None
        )
        if missing and missing in reqs and missing not in SERVICE_DEPS:
            reqs.remove(missing)
            env.dropped.append(missing)
            log(
                f"Package '{missing}' does not exist on PyPI; dropped it (probably a local name)",
                level="warning",
            )
            continue
        unbuildable = next(
            (
                r
                for m in FAILED_BUILD.finditer(result.tail(6000))
                for r in reqs
                if _norm(r) == _norm(m.group(1)) and r not in SERVICE_DEPS
            ),
            None,
        )
        if unbuildable:
            reqs.remove(unbuildable)
            env.dropped.append(unbuildable)
            log(
                f"Package '{unbuildable}' could not be built for Python {env.python_version} "
                "(it relies on something newer Pythons removed); continuing without it",
                level="warning",
            )
            continue
        env.error = "Dependency install failed:\n" + result.tail()
        return False
    else:
        env.error = "Dependency install failed after several attempts"
        return False

    env.requirements = [r for r in reqs if r not in SERVICE_DEPS]
    freeze = ctx.sandbox.run(
        ["uv", "pip", "freeze", "--python", PY], cwd=ctx.out_dir, timeout=60, env=_uv_env(ctx)
    )
    env.frozen = [
        line
        for line in freeze.stdout.splitlines()
        if line and not line.startswith(("-e", "#")) and "@ file:" not in line
    ]
    tools = ["uv", "pip", "install", "--python", PY, *TEST_DEPS]
    if env.cutoff:
        tools += ["--exclude-newer", env.cutoff]
    result = ctx.sandbox.run(
        tools,
        cwd=ctx.out_dir,
        timeout=ctx.step_timeout(),
        network=NetworkPolicy.INSTALL,
        env=_uv_env(ctx),
    )
    if not result.ok:
        env.error = "Test tooling install failed:\n" + result.tail()
        return False
    env.ready = True
    log(f"Installed {len(env.frozen)} pinned runtime packages")
    return True


def missing_distributions(output: str, local_modules: set[str], current: list[str]) -> list[str]:
    found = []
    have = {c.lower() for c in current}
    for module in MISSING_MODULE.findall(output):
        top = module.split(".")[0]
        if top in local_modules:
            continue
        dist = to_distribution(module)
        if dist and dist.lower() not in have and dist not in found:
            found.append(dist)
    return found

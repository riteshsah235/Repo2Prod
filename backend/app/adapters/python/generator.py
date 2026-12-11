"""Templates for the hardened service: config, API, tests, container, CI and docs."""

from __future__ import annotations

import json
import textwrap
from typing import Any

from app.adapters.python.characterize import EndpointSpec, disambiguate

UV_IMAGE = "ghcr.io/astral-sh/uv:0.11"


def _indent(text: str, spaces: int = 4) -> str:
    return textwrap.indent(text, " " * spaces)


# ------------------------------------------------------------------------------- config
def config_py(fields: dict[str, str]) -> str:
    lines = [
        '"""Runtime configuration. Every value can be overridden with an environment variable."""',
        "",
        "from pathlib import Path",
        "",
        "from pydantic_settings import BaseSettings, SettingsConfigDict",
        "",
        "BASE_DIR = Path(__file__).resolve().parent.parent",
        "",
        "",
        "class Settings(BaseSettings):",
        '    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", extra="ignore")',
        "",
        '    log_level: str = "INFO"',
        '    data_dir: Path = BASE_DIR / "data"',
    ]
    for name, kind in sorted(fields.items()):
        if name == "data_dir":
            continue
        comment = "  # secret: set it in the environment, never in code" if kind == "secret" else ""
        lines.append(f'    {name}: str = ""{comment}')
    lines += ["", "", "settings = Settings()", ""]
    return "\n".join(lines)


def env_example(fields: dict[str, str]) -> str:
    lines = [
        "# Copy to .env and fill in real values. Never commit .env.",
        "LOG_LEVEL=INFO",
        "DATA_DIR=./data",
    ]
    for name in sorted(fields):
        if name != "data_dir":
            lines.append(f"{name.upper()}=")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------------- API
def schemas_py(endpoints: list[EndpointSpec]) -> str:
    disambiguate(endpoints)
    out = [
        '"""Request and response models for the generated API."""',
        "",
        "from typing import Any",
        "",
        "from pydantic import BaseModel, ConfigDict, Field",
        "",
        "",
        "class RunResponse(BaseModel):",
        "    result: Any",
        "",
        "",
        "class ErrorResponse(BaseModel):",
        "    error: str",
        "    detail: str",
    ]
    for ep in endpoints:
        out += ["", "", f"class {ep.model_name}(BaseModel):"]
        out.append(f'    """Input for {ep.func}()."""')
        out.append("")
        out.append('    model_config = ConfigDict(extra="forbid")')
        if ep.fields:
            out.append("")
        for name, typ, default in ep.fields:
            attr = _field_attr(name)
            if attr != name:  # pydantic hides _private names and reserves BaseModel's own
                value = (
                    f"Field({default}, alias={name!r})"
                    if default is not None
                    else (f"Field(alias={name!r})")
                )
                out.append(f"    {attr}: {typ} = {value}")
            else:
                out.append(f"    {name}: {typ}" + (f" = {default}" if default is not None else ""))
    text = "\n".join(out) + "\n"
    if "Field(" not in text:
        text = text.replace("ConfigDict, Field\n", "ConfigDict\n", 1)
    return text


_RESERVED = {"json", "dict", "copy", "schema", "schema_json", "construct", "validate", "fields"}


def _field_attr(name: str) -> str:
    if name.startswith("_") or name.startswith("model_") or name in _RESERVED:
        return "field_" + name.lstrip("_")
    return name


def main_py(title: str, endpoints: list[EndpointSpec]) -> str:
    disambiguate(endpoints)
    modules = sorted({ep.module for ep in endpoints})
    aliases = {m: m.replace(".", "_") + "_module" for m in modules}
    imports = [f"import {m} as {aliases[m]}" for m in modules]
    schema_names = ", ".join(["ErrorResponse", "RunResponse", *[e.model_name for e in endpoints]])
    predict_targets = [e for e in endpoints if e.func in {"predict", "infer", "inference"}]
    routes = []
    for ep in endpoints:
        route = route_for(ep, endpoints)
        doc = (ep.doc or f"Run {ep.func}() from {ep.module}.").replace('"""', "'")
        call = f"{aliases[ep.module]}.{ep.func}(**body.model_dump(by_alias=True))"
        decorators = [f'@app.post("{route}", response_model=RunResponse, tags=["{ep.module}"])']
        if len(predict_targets) == 1 and ep is predict_targets[0]:
            decorators.append('@app.post("/predict", response_model=RunResponse, tags=["predict"])')
        routes.append(
            "\n".join(
                [
                    *decorators,
                    f"def run_{ep.module.replace('.', '_')}_{ep.func}(body: {ep.model_name}) -> RunResponse:",
                    f'    """{doc}"""',
                    f"    return RunResponse(result=jsonable_encoder({call}))",
                ]
            )
        )
    body = "\n\n\n".join(routes)
    return (
        f'''"""HTTP API generated by Repo2Prod.

Run locally:  uvicorn api.main:app --reload
Docs:         http://127.0.0.1:8000/docs
"""

import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

{chr(10).join(imports)}
from api.schemas import {schema_names}
from src.config import settings

logging.basicConfig(
    level=settings.log_level,
    format='{{"time": "%(asctime)s", "level": "%(levelname)s", "message": "%(message)s"}}',
)
logger = logging.getLogger("api")

app = FastAPI(
    title={title!r},
    version="1.0.0",
    description="Service generated by Repo2Prod from the original prototype.",
    responses={{400: {{"model": ErrorResponse}}, 500: {{"model": ErrorResponse}}}},
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - start) * 1000
    response.headers["x-request-id"] = request_id
    logger.info(
        "%s %s %s %.1fms id=%s",
        request.method, request.url.path, response.status_code, elapsed_ms, request_id,
    )
    return response


@app.exception_handler(ValueError)
@app.exception_handler(TypeError)
async def bad_input(_request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=400, content={{"error": "invalid_input", "detail": str(exc)}})


@app.exception_handler(Exception)
async def unhandled(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error")
    return JSONResponse(
        status_code=500, content={{"error": "internal_error", "detail": type(exc).__name__}}
    )


@app.get("/health", tags=["ops"])
def health() -> dict[str, str]:
    """Liveness probe used by the container platform."""
    return {{"status": "ok"}}


{body}
'''
        if endpoints
        else _main_without_endpoints(title)
    )


def _main_without_endpoints(title: str) -> str:
    return f'''"""HTTP API generated by Repo2Prod.

No function in the original code could be exposed automatically yet, so this service only
provides a health check. Add routes here that call into src/.
"""

from fastapi import FastAPI

app = FastAPI(title={title!r}, version="1.0.0")


@app.get("/health", tags=["ops"])
def health() -> dict[str, str]:
    """Liveness probe used by the container platform."""
    return {{"status": "ok"}}
'''


def route_for(ep: EndpointSpec, endpoints: list[EndpointSpec]) -> str:
    clash = sum(1 for e in endpoints if e.func == ep.func) > 1
    leaf = ep.module.rsplit(".", 1)[-1]
    return f"/run/{leaf}/{ep.func}" if clash else f"/run/{ep.func}"


# -------------------------------------------------------------------------------- tests
COMPARE_HELPER = '''

def _close(actual, expected):
    """Recursive equality that tolerates float rounding and tuple-vs-list differences."""
    if hasattr(actual, "tolist"):
        actual = actual.tolist()
    if isinstance(expected, float) or isinstance(actual, float):
        return isinstance(actual, int | float) and math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-12)
    if isinstance(expected, list):
        return isinstance(actual, list | tuple) and len(actual) == len(expected) and all(
            _close(a, e) for a, e in zip(actual, expected, strict=True)
        )
    if isinstance(expected, dict):
        return isinstance(actual, dict) and actual.keys() == expected.keys() and all(
            _close(actual[k], expected[k]) for k in expected
        )
    return actual == expected
'''


def test_golden_py(endpoints: list[EndpointSpec]) -> tuple[str, int]:
    cases = [(ep, g) for ep in endpoints for g in ep.golden]
    if not cases:
        return "", 0
    modules = sorted({ep.module for ep, _ in cases})
    lines = [
        '"""Characterization tests recorded by running the ORIGINAL code before any change.',
        "",
        "If one of these fails, the refactor changed behaviour. Fix the code, not the test.",
        '"""',
        "",
        "import math",
        "",
        "import pytest",
        "",
        *[f"import {m} as {m.replace('.', '_')}" for m in modules],
        COMPARE_HELPER,
        "",
        "CASES = [",
    ]
    for ep, g in cases:
        record: dict[str, Any] = {"module": ep.module, "func": ep.func, "args": g["args"]}
        if g.get("ok"):
            record["expected"] = g["result"]
        else:
            record["raises"] = g["error"]
        lines.append(f"    {json.dumps(record)!r},")
    lines += [
        "]",
        "MODULES = {" + ", ".join(f"{m!r}: {m.replace('.', '_')}" for m in modules) + "}",
        "",
        "",
        '@pytest.mark.parametrize("raw", CASES, ids=lambda raw: json_id(raw))',
        "def test_matches_original_behaviour(raw):",
        "    case = json.loads(raw)",
        '    fn = getattr(MODULES[case["module"]], case["func"])',
        '    if "raises" in case:',
        "        with pytest.raises(Exception) as excinfo:",
        '            fn(**case["args"])',
        '        assert type(excinfo.value).__name__ == case["raises"]',
        "    else:",
        '        assert _close(fn(**case["args"]), case["expected"])',
        "",
        "",
        "def json_id(raw):",
        "    case = json.loads(raw)",
        '    return case["func"]',
        "",
    ]
    text = "\n".join(lines).replace("import math\n", "import json\nimport math\n", 1)
    return text, len(cases)


def test_api_py(endpoints: list[EndpointSpec]) -> tuple[str, int]:
    lines = [
        '"""API tests generated by Repo2Prod."""',
        "",
        "import math",
        "",
        "from fastapi.testclient import TestClient",
        "",
        "from api.main import app",
        "",
        "client = TestClient(app)",
        COMPARE_HELPER,
        "",
        "def test_health():",
        '    response = client.get("/health")',
        "    assert response.status_code == 200",
        '    assert response.json() == {"status": "ok"}',
    ]
    count = 1
    for ep in endpoints:
        route = route_for(ep, endpoints)
        name = f"{ep.module.replace('.', '_')}_{ep.func}"
        ok_cases = [g for g in ep.golden if g.get("ok")]
        if ok_cases:
            g = ok_cases[0]
            lines += [
                "",
                "",
                f"def test_{name}_matches_original():",
                f"    response = client.post({route!r}, json={g['args']!r})",
                "    assert response.status_code == 200, response.text",
                f'    assert _close(response.json()["result"], {g["result"]!r})',
            ]
            count += 1
        if any(default is None for _, _, default in ep.fields):
            lines += [
                "",
                "",
                f"def test_{name}_rejects_missing_fields():",
                f"    response = client.post({route!r}, json={{}})",
                "    assert response.status_code == 422",
            ]
            count += 1
        lines += [
            "",
            "",
            f"def test_{name}_rejects_unknown_fields():",
            f"    response = client.post({route!r}, json={{'__unexpected__': 1}})",
            "    assert response.status_code == 422",
        ]
        count += 1
    return "\n".join(lines) + "\n", count


def test_core_py(modules: list[str]) -> tuple[str, int]:
    lines = [
        '"""Smoke tests: every generated module imports cleanly without side effects."""',
        "",
        "import importlib",
        "",
        "import pytest",
        "",
        f"MODULES = {modules!r}",
        "",
        "",
        '@pytest.mark.parametrize("name", MODULES)',
        "def test_module_imports(name):",
        "    module = importlib.import_module(name)",
        "    assert module.__doc__",
        "",
        "",
        "def test_settings_load_from_environment(monkeypatch):",
        '    monkeypatch.setenv("LOG_LEVEL", "DEBUG")',
        "    from src.config import Settings",
        "",
        '    assert Settings().log_level == "DEBUG"',
        "",
    ]
    return "\n".join(lines), 2


# ---------------------------------------------------------------------- packaging files
def pyproject_toml(name: str, runtime: list[str], python: str) -> str:
    deps = "\n".join(f'    "{d}",' for d in runtime)
    return f'''[project]
name = "{name}"
version = "1.0.0"
description = "Service generated by Repo2Prod"
readme = "README.md"
requires-python = ">={python}"
dependencies = [
{deps}
]

[dependency-groups]
dev = [
    "pytest>=8",
    "pytest-cov>=5",
    "httpx>=0.27",
    "ruff>=0.6",
]

[tool.uv]
package = false

[tool.ruff]
line-length = 100
extend-exclude = ["*.ipynb"]

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["."]
addopts = "-q"
'''


def dockerfile(python: str) -> str:
    return f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. Small, non-root image; deps pinned in requirements.txt.
FROM python:{python}-slim

ENV PYTHONDONTWRITEBYTECODE=1 \\
    PYTHONUNBUFFERED=1 \\
    PYTHONPATH=/app \\
    PORT=8000

WORKDIR /app
COPY --from={UV_IMAGE} /uv /bin/uv

COPY requirements.txt ./
RUN uv pip install --system --no-cache -r requirements.txt

COPY . .
RUN useradd --create-home --uid 10001 app && chown -R app:app /app
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \\
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{{os.environ.get(\\"PORT\\", \\"8000\\")}}/health', timeout=4)"

CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${{PORT}}"]
"""


DOCKERIGNORE = """.git
.venv
venv
__pycache__/
*.pyc
.env
.pytest_cache/
.ruff_cache/
.coverage
htmlcov/
tests/
*.ipynb
"""

GITIGNORE_LINES = [
    "# Added by Repo2Prod",
    "__pycache__/",
    "*.py[cod]",
    ".venv/",
    "venv/",
    ".env",
    ".env.*",
    "!.env.example",
    ".pytest_cache/",
    ".ruff_cache/",
    ".coverage",
    "htmlcov/",
    "dist/",
    "build/",
    "*.egg-info/",
    ".ipynb_checkpoints/",
    ".DS_Store",
]


def merged_gitignore(existing: str) -> str:
    present = {line.strip() for line in existing.splitlines()}
    missing = [line for line in GITIGNORE_LINES[1:] if line not in present]
    if not missing:
        return existing
    prefix = existing.rstrip() + "\n\n" if existing.strip() else ""
    return prefix + "\n".join([GITIGNORE_LINES[0], *missing]) + "\n"


def render_yaml(service: str, env_names: list[str]) -> str:
    env = "".join(f"      - key: {n}\n        sync: false\n" for n in env_names)
    env_block = f"    envVars:\n{env}" if env_names else ""
    return f"""# Render blueprint generated by Repo2Prod (free web service, Docker runtime).
# Free instances sleep after 15 idle minutes and take about a minute to wake.
services:
  - type: web
    name: {service}
    runtime: docker
    plan: free
    healthCheckPath: /health
    autoDeploy: true
{env_block}"""


def ci_yml(python: str) -> str:
    return f"""name: CI

on:
  push:
    branches: [main, master]
  pull_request:

permissions:
  contents: read

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: astral-sh/setup-uv@v7
        with:
          python-version: "{python}"
      - name: Install
        run: uv pip install --system -r requirements.txt pytest pytest-cov httpx ruff
      - name: Lint
        run: ruff check --select E9,F src api tests && ruff format --check src api tests
      - name: Test
        run: pytest --cov=src --cov=api --cov-report=term-missing
"""


DEPENDABOT = """version: 2
updates:
  - package-ecosystem: pip
    directory: /
    schedule:
      interval: weekly
  - package-ecosystem: github-actions
    directory: /
    schedule:
      interval: weekly
"""


def agents_md(src_dir: str, api_dir: str) -> str:
    return f"""# AGENTS.md

Guidance for AI coding agents and new contributors working on this repository.

## Layout
- `{src_dir}/` - core logic extracted from the original scripts and notebooks (no side effects on import)
- `{src_dir}/config.py` - all configuration and secrets, read from environment variables
- `{api_dir}/` - FastAPI service (`{api_dir}/main.py`) and request models (`{api_dir}/schemas.py`)
- `tests/` - pytest suite; `test_golden.py` holds behaviour recorded from the original code
- Original scripts and notebooks are kept in place for reference

## Commands
- Install: `uv pip install -r requirements.txt pytest pytest-cov httpx ruff`
- Run: `uvicorn {api_dir}.main:app --reload`
- Test: `pytest --cov={src_dir} --cov={api_dir}`
- Lint and format: `ruff check . && ruff format .`

## Rules
- Never edit `tests/test_golden.py` to make a test pass; fix the code instead.
- Never hardcode secrets or absolute paths; add a field to `{src_dir}/config.py`.
- Keep functions in `{src_dir}/` pure where possible so they stay testable.
"""


def readme_md(ctx: dict[str, Any]) -> str:
    title = ctx["title"]
    endpoints: list[EndpointSpec] = ctx["endpoints"]
    all_eps = endpoints
    rows = (
        "\n".join(
            f"| `POST {route_for(e, all_eps)}` | `{e.module}.{e.func}()` | {e.doc or '-'} |"
            for e in endpoints
        )
        or "| - | - | No functions could be exposed automatically yet |"
    )
    example = ""
    if endpoints:
        e = next((x for x in endpoints if x.cases), endpoints[0])
        payload = json.dumps(e.cases[0] if e.cases else {})
        example = f"""
```bash
curl -X POST http://127.0.0.1:8000{route_for(e, all_eps)} \\
  -H "Content-Type: application/json" \\
  -d '{payload}'
```
"""
    secrets = ctx.get("secrets") or []
    rotate = ""
    if secrets:
        items = "\n".join(
            f"- `{s['env_name']}` (found in `{s['file']}` line {s['line']})" for s in secrets
        )
        rotate = f"""
## Keys to rotate

These credentials were committed to git. They have been moved to environment variables,
but they are still in the repository history, so treat them as leaked and **rotate them now**:

{items}

To remove them from history as well, use [git filter-repo](https://github.com/newren/git-filter-repo).
"""
    env_names = ctx.get("env_names") or []
    env_section = "\n".join(f"- `{n}`" for n in env_names) or "- none required"
    return f"""# {title}

{ctx.get("summary") or "A production-ready service built from the original prototype."}

## Architecture

```mermaid
flowchart LR
    client([Client]) -->|HTTP JSON| api[FastAPI service<br/>{ctx["api_dir"]}/main.py]
    api --> core[Core logic<br/>{ctx["src_dir"]}/]
    core --> config[Settings<br/>{ctx["src_dir"]}/config.py]
    config -.->|reads| env[(Environment variables)]
```

## Quickstart

```bash
uv venv && source .venv/bin/activate
uv pip install -r requirements.txt
cp .env.example .env        # then fill in real values
uvicorn {ctx["api_dir"]}.main:app --reload
```

Open http://127.0.0.1:8000/docs for interactive API docs.

## Endpoints

| Route | Calls | Description |
| --- | --- | --- |
| `GET /health` | - | Liveness probe |
{rows}
{example}
## Configuration

Set these environment variables (see `.env.example`):

{env_section}
{rotate}
## Testing

```bash
uv pip install pytest pytest-cov httpx ruff
pytest --cov={ctx["src_dir"]} --cov={ctx["api_dir"]}
```

`tests/test_golden.py` was recorded by running the original code before any change, so a
passing suite means the refactor kept the original behaviour for those inputs.

## Deploy

**Render (free):** push this repo, then create a Blueprint from `render.yaml`.

**Any container host:**

```bash
docker build -t {ctx["service"]} .
docker run -p 8000:8000 --env-file .env {ctx["service"]}
```

---
Hardened by [Repo2Prod](https://github.com/riteshsah235/Repo2Prod).
"""

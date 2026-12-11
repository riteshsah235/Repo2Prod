<div align="center">

# Repo2Prod

**Messy prototype in. Tested service out.**

Paste a GitHub URL. Repo2Prod turns a hackathon notebook, script or small library into a
tested, containerized HTTP service, and proves the refactor did not change what the code does.

![Version](https://img.shields.io/badge/version-0.3.0-d7361f)
![Python](https://img.shields.io/badge/python-3.12%2B-3776ab)
![Stack](https://img.shields.io/badge/stack-FastAPI%20%2B%20Vue%203-14110d)
![Languages](https://img.shields.io/badge/languages-every%20repo%2C%20any%20language-0a7a52)
![Hosting](https://img.shields.io/badge/hosting-%240%20free%20tier-0a7a52)
![License](https://img.shields.io/badge/license-all%20rights%20reserved-lightgrey)

[How it works](#how-it-works) · [Languages](#language-support) · [Run locally](#getting-started) · [API](#api-reference) · [Deploy free](#deployment) · [Security](#security-model)

<img src="docs/home-desktop.png" alt="Repo2Prod home page" width="760">

</div>

Most student and hackathon projects end as a notebook with cells run out of order, an API key
pasted into the code and a path that only exists on one laptop. Repo2Prod fixes that in one
click. It moves the logic into importable modules, moves secrets and paths into config, wraps
everything in an API with a Dockerfile, CI and a free deploy file, and only calls the result
ready when hard checks pass.

Every repository gets a useful result. Python and Jupyter are stable; JavaScript / TypeScript,
Go, Java, Rust, Ruby and PHP get the full treatment in beta; C#, Kotlin, Scala, Swift, Elixir,
Dart and C/C++ are built, tested, booted and containerised with their own toolchain. Static
sites are served by nginx, a repository with its own Dockerfile keeps it, repositories that mix
languages get one adapter per part, and any other language gets a starter Dockerfile, CI and a
readiness report instead of an error.

## Overview

Repo2Prod is a job pipeline with a web UI. A run clones the repository into a sandbox,
analyzes it, **records what the original code returns**, refactors it, generates a service and
tests, and then runs a fixed set of quality gates. Deterministic tools do the work: each
language's own parser, formatter, linter and test runner, plus a shared secret scanner and
complexity meter. An LLM is optional and is only used to repair
failing code and to polish README prose. It never decides whether the result is ready: the
gates do.

Every run ends in one of three outcomes:

| Outcome | When | What you get |
| --- | --- | --- |
| **Ready** | Every gate passed | A ready-to-merge pull request, patch and zip |
| **Draft** | A gate still fails after healing, or a budget ran out | A draft PR with diagnostics on what is left for a human |
| **Report** | The language has no adapter yet (Haskell, Julia, Zig, ...) | A draft PR with a starter Dockerfile, CI and a readiness report |

## Screenshots

| Live run (desktop) | Phone |
| :---: | :---: |
| <img src="docs/run-desktop.png" alt="A finished run with every gate passed" width="520"> | <img src="docs/run-phone.png" alt="The same run on a phone" width="190"> |
| <img src="docs/home-desktop-dark.png" alt="Home page in dark mode" width="520"> | <img src="docs/home-phone.png" alt="Home page on a phone" width="190"> |

Captured from a local run on the bundled Rust demo (`stats-rust`, a library crate with a
committed key). Light and dark themes follow the
system setting and can be switched from the top bar.

## Features

### Hardening pipeline

- One language-agnostic core with a pluggable adapter per language (see
  [Language support](#language-support))
- Notebook support: `.ipynb` cells are converted to source, with shell and magic lines
  neutralized
- Safe extraction of side-effect-free functions and constants into `src/` modules, so code
  that used to run on import becomes importable
- Hardcoded absolute paths rewritten to `settings.data_dir`, committed secrets rewritten to
  environment variables, and both listed in the PR
- Generated FastAPI service with typed request and response schemas, one endpoint per pure
  function, plus `/health`
- Generated Dockerfile (`python:slim` + uv), `render.yaml`, GitHub Actions CI, Dependabot,
  `.env.example` (names only), merged `.gitignore` and an `AGENTS.md` for coding agents
- Dependency resolution matched to the repository's era (`uv --exclude-newer`), binary
  wheels first

### Every language

- **JavaScript / TypeScript:** pure exported functions are wrapped in a dependency-free
  `node:http` service; TypeScript runs through Node's built-in type stripping, tests use
  `node:test` with built-in coverage, and `tsc` type-checks when the repo has a `tsconfig.json`
- **Go:** exported functions are found with `go/ast` and served from `cmd/service` with
  `net/http`; gates run `gofmt`, `go vet`, `go build` and `go test` with coverage, and the
  Dockerfile ships a static binary on distroless
- **Java:** public static methods are found by reflection and served by the JDK's built-in
  `HttpServer`; plain `.java` files get a standard Maven layout and `pom.xml`, tests use
  JUnit 5 with JaCoCo coverage
- **Existing servers are kept:** Express, Fastify, Koa, `net/http` and similar apps keep their
  own routes; Repo2Prod reads the port and secrets from the environment, adds `/health` where
  it can, and boot-checks the real server
- **Mixed repositories:** a repo with, for example, `api/` in Python and `web/` in
  TypeScript is split into parts, each hardened by its own adapter, with one CI workflow per
  part, a root `render.yaml`, a `docker-compose.yml` and gates grouped by part
- **Rust:** public functions of a library crate (and its `pub mod` files) are recorded by a
  generated example binary, checked by golden integration tests and served by a
  standard-library HTTP service in `src/bin/repo2prod-service.rs`; gates run `cargo fmt`,
  `cargo build` and `cargo test`, and the image is a release binary on distroless
- **Ruby:** top-level methods and module methods are loaded and recorded (types from YARD
  `@param` tags or Sorbet `sig`s, otherwise from parameter names), tested with minitest and
  served by a `socket` + `json` service; Rails, Rack and Sinatra apps are kept and boot-checked
- **PHP:** functions are found with reflection (scalar types and `int[]`-style docblocks),
  tested by a dependency-free runner and served by a JSON front controller; Laravel, Symfony,
  Slim, WordPress and plain PHP pages are kept and served by FrankenPHP on `$PORT`
- **C#, Kotlin, Scala, Swift, Elixir, Dart, C/C++:** each project is built, its own tests are
  run and an existing server is boot-checked with the language's toolchain (`dotnet`, Gradle or
  Maven, sbt, SwiftPM, mix, `dart`, CMake or make). Each gets a multi-stage, non-root Dockerfile
  in the ecosystem's usual shape (ASP.NET, Spring Boot jar, `installDist`, mix release, Vapor,
  AOT Dart on `scratch`, static C++), a CI workflow with the official setup action and `$PORT`
  wiring. Plain C/C++ sources get a generated `CMakeLists.txt`
- **When the worker lacks a toolchain:** everything is still generated, the Docker image build
  verifies it where Docker is available, and otherwise the PR opens as a draft whose CI builds
  and tests it
- **Static sites:** an `index.html` at the root or in `public/`, `site/`, `docs/` or `dist/`
  is served by unprivileged nginx on `$PORT` with `/health`, after a gate that checks every
  local link and asset
- **Existing Dockerfiles:** kept as they are, with CI that builds the image, secrets moved
  out, deploy files, and a gate for pinned base images and a non-root user
- **Everything else:** Haskell, Perl, R, Julia, Clojure, Erlang, OCaml, Lua, Zig, Crystal,
  Nim and shell projects get a starter Dockerfile from the official image, a CI workflow and a
  readiness report, delivered as a draft PR

### Proof, not promises

- **Golden tests**: the original functions are run in the sandbox first and their outputs
  are recorded, then the refactored code must reproduce them exactly, in every language
- **Frozen tests**: once generated, tests are hashed. The repair loop may only edit source
  files, and skipped or assert-free tests fail a gate
- **Before and after scorecard** measured by tools: coverage (pytest-cov, `node --test`,
  `go test`, JaCoCo, cargo, minitest, ctest and more), complexity (radon for Python, lizard for the rest), lint errors, secrets
  found, paths fixed, tests and endpoints generated
- **Boot check**: the generated or existing service is started and called over HTTP

### Web app

- Live run view: nine-stage stepper, detected language and mode, parts and endpoints, streaming log with a warnings filter, gate list,
  scorecard, file-by-file diff viewer, PR text, downloads and a status badge
- Resumable live updates over Server-Sent Events: a dropped connection picks up exactly where
  it left off
- No sign-up: a guest session is created on first use, and "My runs" lists your history
- Responsive from a 320px phone to a 1920px desktop, with light and dark themes

### Engineering

- One container runs the API, the UI and the job worker, which fits a single free web service
- Postgres is the database, the job queue and the event log. No Redis or Celery to run
- Idempotent job creation, per-user daily and concurrent limits, rate-limited sign-ups
- Pluggable language adapters behind one interface, sharing one service kit for golden
  tests, boot checks, secrets, Dockerfile, CI and docs
- Shared, per-worker caches for uv, npm, Go modules, Maven, Gradle, Cargo, Bundler, Composer,
  NuGet and Hex, so repeat runs stay fast

## How it works

```mermaid
flowchart LR
  A[Clone] --> B[Analyze] --> C[Record] --> D[Refactor] --> E[Package] --> F[Verify]
  F -- a gate failed --> G[Heal, max 3 tries] --> F
  F -- all gates pass --> H[Document] --> I[Publish]
```

| # | Stage | Job state | What happens |
| --- | --- | --- | --- |
| 1 | Clone | `CLONING` | Shallow clone, size and file caps, symlinks removed, secret scan |
| 2 | Analyze | `ANALYZING` | Language census, adapter choice (or a split into parts), imports, entry points, hardcoded paths, complexity |
| 3 | Record | `CHARACTERIZING` | Runs the original functions in the sandbox and records their outputs as golden cases |
| 4 | Refactor | `REFACTORING` | Extracts logic into modules, rewrites paths and secrets to configuration |
| 5 | Package | `PACKAGING` | HTTP service, tests, Dockerfile, deploy file, CI, `AGENTS.md` |
| 6 | Verify | `TESTING` | Installs dependencies and runs every gate below |
| 7 | Heal | `HEALING` | Bounded repair loop (max 3). Deterministic fixes first, then Claude if a key is set |
| 8 | Document | `DOCUMENTING` | README with a Mermaid diagram, quickstart and curl examples |
| 9 | Publish | `PUBLISHING` | Branch and pull request (Ready or Draft), redacted patch and zip |

For a mixed repository, each stage runs once per part, and log lines and gates are
prefixed with the part's folder. A repository no adapter claims goes to the generic adapter:
a static site is packaged with nginx, an existing Dockerfile is kept and checked, and any other
language gets starter files plus `REPO2PROD_REPORT.md`.

### Quality gates

A run is **Ready** only when every gate passes. Gates that cannot run on a worker (for
example Docker without a daemon) are marked skipped, never silently passed. Five gates are the
same for every language:

| Gate | Check |
| --- | --- |
| Tests frozen, no skips | Generated tests unchanged since creation, every test asserts, nothing skipped |
| Behaviour preserved | Every recorded golden output is reproduced |
| Service boots | `GET /health` and a sample request succeed against the running service |
| No secrets in code | Secret rescan of the output is clean |
| Docker image builds | Runs when a Docker daemon is available |

Each adapter adds its own toolchain's checks:

| Language | Language gates |
| --- | --- |
| Python + Jupyter | Lint (ruff `E9`, `F`), formatting (ruff), pytest with coverage, type check (ty, when installed) |
| JavaScript / TypeScript | Syntax (`node --check`), type check (`tsc`, when configured), `node --test` with coverage, existing `npm test` |
| Go | Formatting (`gofmt`), `go vet`, `go build`, `go test` with coverage |
| Java | Compiles (`mvn compile`, or Gradle), JUnit 5 tests with JaCoCo coverage |
| Rust | Formatting (`cargo fmt`), `cargo build --all-targets`, `cargo test` (golden, API and the crate's own tests) |
| Ruby | Syntax (`ruby -c`), minitest (golden, API and existing tests), `rspec` when the repo has specs |
| PHP | Syntax (`php -l`), the generated golden and API tests, `phpunit` when the repo has it |
| C#, Kotlin, Scala, Swift, Elixir, Dart, C/C++ | The toolchain's build (`dotnet build`, Gradle or Maven, sbt, `swift build`, `mix compile`, `dart compile`, CMake or make) and the project's own tests |
| Static sites | Every local link and asset resolves; the site is served and loaded |
| Existing Dockerfile | Base images pinned to a version, final image runs as a non-root user |

### Job states

```mermaid
stateDiagram-v2
  [*] --> QUEUED
  QUEUED --> CLONING: a worker claims the job
  CLONING --> ANALYZING
  ANALYZING --> CHARACTERIZING
  CHARACTERIZING --> REFACTORING
  REFACTORING --> PACKAGING
  PACKAGING --> TESTING
  TESTING --> HEALING: a gate failed
  HEALING --> HEALING: next attempt, max 3
  TESTING --> DOCUMENTING: all gates passed
  HEALING --> DOCUMENTING: fixed, or attempts used up
  DOCUMENTING --> PUBLISHING
  PUBLISHING --> COMPLETED: Ready
  PUBLISHING --> NEEDS_REVIEW: Draft or Report
  COMPLETED --> [*]
  NEEDS_REVIEW --> [*]
```

| State | Meaning |
| --- | --- |
| `QUEUED` | Waiting for a free worker |
| `CLONING` to `PUBLISHING` | Active stages, shown live in the stepper |
| `COMPLETED` | Finished with outcome **Ready** |
| `NEEDS_REVIEW` | Finished with outcome **Draft** or **Report**: something is left for a human |
| `FAILED` | Could not finish from any active state: invalid or oversized repo, timeout, or an internal error |
| `CANCELLED` | Stopped by the user; any queued or active run can be cancelled |

Workers send a heartbeat while they run a job. A job whose worker disappears for two minutes
is marked failed by the reaper, so nothing stays "running" forever.

### Language support

| Language | Status | Generated service | Tests |
| --- | --- | --- | --- |
| Python + Jupyter | **Stable** | FastAPI, typed schemas | pytest + pytest-cov |
| JavaScript / TypeScript | **Beta** | `node:http`, no dependencies (Node 22.18+) | `node:test`, built-in coverage |
| Go | **Beta** | `net/http` in `cmd/service`, distroless image | `go test`, `-coverpkg` |
| Java | **Beta** | JDK `HttpServer` (Java 21) | JUnit 5 + JaCoCo, Maven |
| Rust | **Beta** | Standard-library HTTP service in `src/bin`, distroless image | Golden integration tests, `cargo test` |
| Ruby | **Beta** | `socket` + `json` service; Rails, Rack and Sinatra kept | minitest |
| PHP | **Beta** | JSON front controller, FrankenPHP image; Laravel, Symfony, WordPress kept | Dependency-free runner, `phpunit` |
| Mixed repositories | **Beta** | One adapter per top-level part, `docker-compose.yml` | Each part's own suite |
| C#, Kotlin, Scala, Swift, Elixir, Dart, C/C++ | **Build** | Existing server kept; Dockerfile, CI and `$PORT` wiring | The project's own suite |
| Static sites | **Any** | Unprivileged nginx on `$PORT` with `/health` | Link check, boot check |
| Repos with a Dockerfile | **Any** | Your Dockerfile, with CI that builds it | Dockerfile basics |
| Every other language | Report | Starter Dockerfile, CI and readiness report | Not generated |

Every adapter works in one of these modes, shown on the run page:

- **Library mode** wraps pure functions in a small service: `POST /run/<function>` with a
  JSON object of arguments returns `{"result": ...}`, and `GET /health` reports status.
- **Service mode** keeps an existing server as it is and makes it deployable: the port and
  secrets come from the environment, and the boot check calls the real app.
- **App mode** builds, tests and containerises a command-line program or library as it is,
  without a web service blueprint.
- **Static, container and report modes** come from the generic adapter described above.

Beta adapters pass the bundled demo repositories end to end; a language moves to stable once
its adapter passes its own benchmark of real repositories.

## Tech stack

| Layer | Technology |
| --- | --- |
| API | Python 3.12+, FastAPI, Pydantic v2, pydantic-settings |
| Data | SQLAlchemy 2.0, Alembic, Postgres (Neon) in production, SQLite locally |
| Queue | Postgres `SELECT ... FOR UPDATE SKIP LOCKED`, heartbeats, reaper |
| Live updates | Server-Sent Events with `Last-Event-ID` replay |
| Analysis | Python `ast`, radon, ruff, pytest + pytest-cov, uv, lizard (complexity for other languages) |
| Language toolchains | Node.js 22, Go 1.24, Java 21 + Maven + Gradle, Rust, Ruby, PHP + Composer, GCC + CMake, and optionally the .NET SDK, each used only by its adapter |
| Sandbox | Subprocess with rlimits and an unprivileged user, or Docker with `--network none` |
| LLM (optional) | Anthropic SDK: Claude Opus 5.5 for healing, Claude Haiku 5.5 for prose |
| GitHub | GitHub App (installation tokens) or a personal access token |
| Frontend | Vue 3, Vue Router, Vite, Tailwind CSS v4, Bricolage Grotesque + DM Mono |
| Testing | pytest, Vitest, Playwright on five device profiles |
| Hosting | Docker, Render free web service, Neon free Postgres, optional Cloudflare Pages |

## Project structure

```text
Repo2Prod/
├── backend/
│   ├── app/
│   │   ├── api/              # REST + SSE routes under /api/v1
│   │   ├── adapters/         # One adapter per language
│   │   │   ├── base.py       #   adapter interface, language census, registry
│   │   │   ├── common/       #   shared service kit: golden tests, boot check, routes, docs
│   │   │   ├── python/       #   analyzer, extractor, golden recorder, generator, env
│   │   │   ├── javascript/   #   JS/TS introspection, node:http service, node:test
│   │   │   ├── go/           #   go/ast introspection, net/http service, go test
│   │   │   ├── java/         #   reflection harness, HttpServer service, JUnit 5, Maven
│   │   │   ├── rust/         #   signature parser, example-binary recorder, std HTTP service
│   │   │   ├── ruby/         #   method introspection, minitest, socket + json service
│   │   │   ├── php/          #   reflection, test runner, JSON front controller, FrankenPHP
│   │   │   ├── universal/    #   build/test/boot/Dockerfile profiles: C#, Kotlin, Scala,
│   │   │   │                 #   Swift, Elixir, Dart, C/C++
│   │   │   ├── mixed.py      #   splits multi-language repos into parts
│   │   │   └── generic.py    #   static sites, existing Dockerfiles, starter files + report
│   │   ├── analyzers/        # Secret scanner with masking
│   │   ├── integrations/     # GitHub App / token client
│   │   ├── pipeline/         # State machine, workspace, publisher, optional LLM
│   │   ├── queue/            # Postgres job queue
│   │   ├── sandbox/          # local and docker sandboxes
│   │   ├── config.py         # All settings, from environment variables
│   │   ├── models.py         # users, jobs, job_events, scorecards, llm_usage
│   │   ├── worker.py         # Job worker (embedded or standalone)
│   │   └── main.py           # App factory, security headers, SPA serving
│   ├── migrations/           # Alembic migrations
│   ├── scripts/              # Demo repository generator
│   ├── tests/                # Unit, API and end-to-end pipeline tests
│   └── pyproject.toml        # Dependencies (uv) and ruff config
├── frontend/
│   ├── src/
│   │   ├── views/            # Home, Run, My runs, 404
│   │   ├── components/       # Stepper, log console, gates, scorecard, diff viewer, ...
│   │   └── lib/              # API client, SSE client, formatting helpers
│   ├── tests/                # Vitest unit tests and Playwright e2e tests
│   └── playwright.config.js  # Phone, tablet, laptop and desktop profiles
├── deploy/entrypoint.sh      # Container start: data folders, migrations, api or worker
├── docs/                     # README screenshots
├── Dockerfile                # Single image: built UI + API + worker
├── docker-compose.yml        # Postgres + API + separate worker
├── render.yaml               # Render Blueprint (free plan)
├── Makefile                  # Common tasks
└── .env.example              # Every setting, documented
```

## Architecture

```text
Browser (Vue SPA)                     One container
  |  POST /jobs (Idempotency-Key)       |  FastAPI   writes the job (QUEUED)
  | ----------------------------------> |     |
  |                                     |  Worker    claims it (SKIP LOCKED),
  |  GET /jobs/{id}/events (SSE)        |     |      runs stages in the sandbox,
  | <---------------------------------- |     |      appends ordered job_events
  |  resumes from Last-Event-ID         |  Postgres  jobs, job_events, scorecards
  |                                     |     |
  |  diff, patch, zip, badge            |  Publisher GitHub branch + pull request
```

- **One process, two roles.** With `EMBEDDED_WORKER=true` the API process also runs the
  worker loop, so the whole product fits one free web service. Set it to `false` and run
  `python -m app.worker` to scale workers separately (see `docker-compose.yml`).
- **Postgres does three jobs.** It stores data, acts as the queue, and keeps the event log.
  Each progress line is a row with a per-job sequence number, so the SSE stream can replay
  from any point and never shows a line twice.
- **Bounded by design.** Each run has a 15-minute time budget, a 5-minute step timeout,
  at most 3 healing attempts, and per-run LLM caps of $1.50 and 2M tokens.

## API reference

All routes live under `/api/v1`. Interactive docs are served at `/api/docs`.

<details>
<summary><strong>Show endpoints, schemas and events</strong></summary>

### Authentication

`POST /auth/guest` returns a bearer token (prefixed `r2p_`, stored only as a SHA-256 hash).
Send it as `Authorization: Bearer <token>` on every other call.

### Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Liveness check |
| `GET` | `/meta` | Version, supported languages, limits, enabled features |
| `POST` | `/auth/guest` | Create a guest session |
| `GET` | `/auth/me` | Current user, plan, runs used today and the daily limit |
| `POST` | `/jobs` | Start a run (requires an `Idempotency-Key` header) |
| `GET` | `/jobs` | List your runs |
| `GET` | `/jobs/{id}` | Run detail: status, outcome, gates, scorecard, report |
| `GET` | `/jobs/{id}/events` | Live progress as Server-Sent Events |
| `GET` | `/jobs/{id}/diff` | Unified diff of every change |
| `GET` | `/jobs/{id}/artifacts/patch` | Download the redacted patch |
| `GET` | `/jobs/{id}/artifacts/zip` | Download the hardened repository |
| `POST` | `/jobs/{id}/cancel` | Cancel a queued or active run |
| `POST` | `/jobs/{id}/rerun` | Start a fresh run of a finished one |
| `GET` | `/badge/{id}.svg` | Public status badge for a README |
| `POST` | `/webhooks/github` | GitHub App webhook (HMAC verified) |

### Create a run

```bash
TOKEN=$(curl -s -X POST localhost:8000/api/v1/auth/guest | jq -r .token)
curl -s -X POST localhost:8000/api/v1/jobs \
  -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{"repo_url": "https://github.com/you/hackathon-project"}'
```

| Field | Type | Description |
| --- | --- | --- |
| `repo_url` | string | Public `https://github.com/owner/repo` URL |
| `branch` | string, optional | Branch to harden; the default branch if omitted |
| `deploy_target` | `render` \| `cloudrun` \| `docker` | Deploy file to generate, default `render` |

### Run object

| Field | Description |
| --- | --- |
| `id`, `repo_full_name`, `branch`, `commit_sha` | What is being hardened |
| `status` | One of the [job states](#job-states) |
| `outcome` | `READY`, `DRAFT`, `REPORT`, or `null` while running |
| `language` | Detected language |
| `gates` | List of `{name, label, passed, skipped, summary, output}` |
| `scorecard` | Before and after metrics (see below) |
| `heal_attempts`, `pr_url`, `error_summary` | Repair count, pull request link, failure reason |
| `created_at`, `started_at`, `finished_at` | Timestamps |

Scorecard fields: `coverage_before/after`, `complexity_before/after`,
`maintainability_before/after`, `lint_errors_before/after`, `secrets_found`,
`hardcoded_paths_fixed`, `tests_generated`, `tests_passed`, `golden_tests_recorded`,
`golden_tests_passed`, `endpoints_generated`.

### Event stream

Each event carries `id` (the sequence number) and a JSON body
`{seq, kind, stage, level, message, data, created_at}`.

| `kind` | Meaning |
| --- | --- |
| `log` | A progress line (`level` is `info`, `warning` or `error`) |
| `stage` | The run entered a new stage |
| `gate` | A gate finished, with its result in `data` |
| `done` | The run reached a final state |

A final `event: end` closes the stream. Reconnect with `Last-Event-ID` to resume.

### Errors

| Status | Reason |
| --- | --- |
| `401` | Missing or invalid token, or a bad webhook signature |
| `404` | Run, diff or artifact not found |
| `409` | Cancel on a finished run, or rerun on an active one |
| `422` | Invalid repository URL or request body |
| `429` | Daily or concurrent run limit, too many requests, or too many new sessions |

</details>

## Getting started

**Prerequisites:** Python 3.12+, [uv](https://docs.astral.sh/uv/), Node.js 22+ and git. To
harden Go or Java repositories locally, also install Go 1.24+ or Java 21 with Maven.

```bash
git clone https://github.com/riteshsah235/Repo2Prod.git
cd Repo2Prod
make install          # backend (uv) and frontend (npm) dependencies
cp .env.example .env  # optional: every value has a working default
make api              # API + worker on http://localhost:8000 (docs at /api/docs)
make web              # UI on http://localhost:5173
```

Try it without GitHub by generating the demo repositories and allowing local paths:

```bash
make demo                          # prints the paths of eleven demo repos
ALLOW_LOCAL_REPOS=true make api    # then paste a printed path into the form
```

The demos cover a Python notebook project (`hackathon-sentiment`), a TypeScript library
(`shop-pricing-ts`), a Node server (`notes-api-node`), a Go package (`textkit-go`), plain Java
files (`geometry-java`), a Python + TypeScript repository (`mixed-stack`), a Rust crate
(`stats-rust`), Ruby functions (`pricing-ruby`), PHP functions (`geometry-php`), a static
website (`landing-site`) and a Haskell program that gets starter files and a readiness report
(`hello-haskell`).

For a production-like stack with Postgres and a separate worker, run
`docker compose up --build` and open `http://localhost:8000`.

### Make targets

| Command | Purpose |
| --- | --- |
| `make install` | Install backend and frontend dependencies |
| `make api` | Run the API with the embedded worker on `:8000` |
| `make web` | Run the Vite dev server on `:5173` (proxies `/api`) |
| `make demo` | Create local demo repositories |
| `make lint` / `make format` | Check or fix lint and formatting |
| `make test` | Lint, backend tests and frontend unit tests |
| `make e2e` | Playwright on phone, tablet, laptop and desktop |
| `make docker` | Build and run the single-container image |

## Testing

| Suite | Command | Covers |
| --- | --- | --- |
| Backend (78 tests) | `make test-backend` | Secret scanner, analyzer, extraction, golden recorder, queue and sandbox, API, adapter detection and generated files for every language, and full pipeline runs to Ready for Python, TypeScript, a Node server, Go, Java, Rust (library and server), Ruby, PHP (functions and a web page), Kotlin, CMake C++, plain C, a static site and two mixed repos, plus Draft for a missing toolchain and an unsafe Dockerfile, Report for Haskell, and an oversized repo |
| Frontend unit (9 tests) | `make test-frontend` | SSE parser, URL validation, status, duration, gate-grouping and run-mode helpers |
| End to end (65 tests) | `make e2e` | Real runs through the UI on iPhone SE, Pixel 7, iPad Mini, a 1280px laptop and a 1920px desktop: form validation, theme, live runs to "Every gate passed" for Python, TypeScript, Go, Java, Rust, Ruby, PHP, a static site and a mixed repo, diff and PR tabs, downloads, readiness report, 404, and a check that nothing overflows the screen |

`make e2e` expects the API on `:8000` (with `ALLOW_LOCAL_REPOS=true` and the demo repos) and
`npm run preview` on `:4173`. Set `CHROME_PATH` to use an installed Chrome. CI installs the
toolchains, runs all three suites on every push and pull request, and builds the production
image and checks that it starts and has every toolchain.

## Deployment

Everything runs on free tiers:

| Piece | Service | Setup |
| --- | --- | --- |
| API, worker and UI | Render free web service | Blueprint from `render.yaml` (Docker) |
| Database and queue | Neon free Postgres | Set `DATABASE_URL` |
| Frontend (optional) | Cloudflare Pages | Root `frontend`, build `npm run build`, output `dist`, set `VITE_API_BASE` to the API URL and add the Pages URL to `CORS_ORIGINS` |

Notes:

- Migrations run automatically when the container starts.
- Render's free plan sleeps after 15 minutes without traffic, so the first visit after a
  pause takes about a minute.
- Use Postgres in production. Render's free disk is wiped on every restart.
- The image carries the toolchains for every built-in adapter. The .NET SDK adds about
  700 MB, so it is opt-in: `docker build --build-arg WITH_DOTNET=true .`. Without it, C# repos
  still get a Dockerfile and CI and open as a draft that CI verifies.

### Configuration

Every setting is an environment variable; [`.env.example`](.env.example) lists them all with
comments.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | SQLite file | Postgres URL in production |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated allowed origins |
| `EMBEDDED_WORKER` | `true` | Run the worker inside the API process |
| `SANDBOX_BACKEND` | `local` | `local` or `docker` |
| `SANDBOX_RUN_AS_USER` | empty (`sandbox` in the image) | Unprivileged user for sandboxed commands |
| `FREE_DAILY_RUNS` / `FREE_CONCURRENT_JOBS` | `10` / `1` | Per-user limits |
| `MAX_REPO_MB` / `MAX_SOURCE_FILES` | `50` / `100` | Repository caps |
| `ANTHROPIC_API_KEY` | empty | Enables healing and README prose |
| `GITHUB_APP_ID` + `GITHUB_APP_PRIVATE_KEY` | empty | Open pull requests as a GitHub App |
| `GITHUB_TOKEN` | empty | Self-hosting alternative to the App |

Without GitHub credentials, runs still produce the diff, patch and zip.

## Security model

User code is untrusted, so it only ever runs inside a sandbox.

- **Docker backend:** `--network none`, all capabilities dropped, `no-new-privileges`, memory
  and process limits, optional gVisor (`SANDBOX_DOCKER_RUNTIME=runsc`).
- **Local backend:** scrubbed environment, its own process group killed on timeout, resource
  limits. In production it is refused unless commands drop to an unprivileged user
  (`SANDBOX_RUN_AS_USER`, set by the Dockerfile), so user code cannot read the server's
  environment, the database or other runs' artifacts.
- **Secrets:** found secrets are masked in every log line, prompt, patch and PR, moved to
  environment variables, and listed in the PR so they can be rotated.
- **Repositories:** only `https://github.com/owner/repo` URLs, shallow clones, symlinks
  removed, size and file caps.
- **Your code:** Repo2Prod pushes a branch and opens a pull request. It never pushes to your
  default branch. Workspaces are deleted after each run and artifacts after 30 days.
- **The API:** tokens stored as hashes, webhook signatures verified, security headers on
  every response, rate limits on sign-ups and job creation.

## Known limitations

- The local sandbox does not block network access. For public traffic at scale, use the
  Docker backend or a microVM provider.
- JavaScript / TypeScript, Go, Java, Rust, Ruby and PHP are in beta: library mode covers
  functions that take and return JSON-friendly values. Rust wraps library crates only
  (`src/lib.rs`), and generic functions and methods are listed instead of wrapped.
- C#, Kotlin, Scala, Swift, Elixir, Dart and C/C++ are built, tested and containerised, but
  their functions are not wrapped and no golden tests are recorded. A worker without the
  toolchain (the default image has no Swift, Elixir, Dart, sbt or .NET) opens a draft that
  CI verifies.
- Starter Dockerfiles for languages without an adapter are not run; check their entry point.
- Mixed repositories are split by top-level folder; a language nested deeper inside another
  part is treated as part of it.
- Code that reads files, calls the network or depends on global state is left in place and
  listed under "Left for a human" instead of being extracted.
- Golden tests are skipped for outputs that contain a path or secret that was intentionally
  rewritten.
- Type checking and Docker builds are skipped on workers without `ty` or a Docker daemon.

## Roadmap

- Move the beta adapters to stable with real-repository benchmarks
- Library mode (golden tests and a generated service) for C#, Kotlin and Swift
- MicroVM sandbox for public traffic
- Sign in with GitHub and one-click app install
- A benchmark of 50 real student repositories per language
- Re-run from PR comments, and an MCP server for coding agents

## Releases

| Version | Highlights |
| --- | --- |
| v0.3.0 | Every repo, any language: Rust, Ruby and PHP adapters (beta) with golden tests and generated services; build, test, boot and Dockerfile profiles for C#, Kotlin, Scala, Swift, Elixir, Dart and C/C++; static sites on nginx; existing Dockerfiles kept and checked; starter Dockerfiles and CI for twelve more languages; production image with the new toolchains and a CI job that builds it |
| v0.2.0 | Multi-language: shared service kit, JavaScript / TypeScript, Go and Java adapters (beta), mixed-repository support with one adapter per part, readiness reports with a starter Dockerfile, grouped gates and parts on the run page |
| v0.1.0 | First release: nine-stage pipeline, Python + Jupyter adapter, golden tests and quality gates, live web UI, single-container free deploy |

---

<div align="center">

&copy; 2026 Repo2Prod. All rights reserved.<br>
Designed &amp; developed by <a href="https://github.com/riteshsah235">@riteshsah235</a>

</div>

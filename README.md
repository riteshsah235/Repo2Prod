<div align="center">

# Repo2Prod

**Messy prototype in. Tested service out.**

Paste a GitHub URL. Repo2Prod turns a hackathon notebook, script or small library into a
tested, containerized HTTP service, and proves the refactor did not change what the code does.

![Version](https://img.shields.io/badge/version-0.9.1-d7361f)
![Python](https://img.shields.io/badge/python-3.12%2B-3776ab)
![Stack](https://img.shields.io/badge/stack-FastAPI%20%2B%20Vue%203-14110d)
![Languages](https://img.shields.io/badge/languages-every%20repo%2C%20any%20language-0a7a52)
![Hosting](https://img.shields.io/badge/hosting-%240%20free%20tier-0a7a52)
[![License](https://img.shields.io/badge/license-all%20rights%20reserved-lightgrey)](LICENSE)

**Live:** [repo2prod.onrender.com](https://repo2prod.onrender.com)

[Students](#start-here-if-you-are-a-student) · [How it works](#how-it-works) · [Languages](#language-support) · [Coding agents (MCP)](#use-it-from-a-coding-agent-mcp) · [Run locally](#getting-started) · [API](#api-reference) · [Deploy free](#deployment) · [Security](#security-model) · [Contributing](CONTRIBUTING.md)

<img src="docs/home-desktop.png" alt="Repo2Prod home page" width="760">

</div>

Most student and hackathon projects end as a notebook with cells run out of order, an API key
pasted into the code and a path that only exists on one laptop. Repo2Prod fixes that in one
click. It moves the logic into importable modules, moves secrets and paths into config, wraps
everything in an API with a Dockerfile, CI and a free deploy file, and only calls the result
ready when hard checks pass.

Every repository gets a useful result. Python and Jupyter, JavaScript / TypeScript, Go, Rust,
Ruby, PHP, Java, Kotlin, Elixir, Dart, C/C++ and mixed repositories are stable, measured on a
benchmark of real public repositories; C#, Swift and Scala are built, tested,
booted and containerised with their own toolchain. Static
sites are served by nginx, a repository with its own Dockerfile keeps it, repositories that mix
languages get one adapter per part, and any other language gets a starter Dockerfile, CI and a
readiness report instead of an error.

## Start here if you are a student

You have a project on GitHub that only runs on your laptop. Or a notebook that works only when
the cells are run in one order. Paste its public link into the live site. Repo2Prod gives it back
as a service: the logic in importable modules, keys and hardcoded paths moved into config, an HTTP
API with a health check, a Dockerfile, CI, tests recorded from your own code, and a diff you can
read line by line.

It is free. No account, no card. It never touches your default branch.

This section is what the live site does today. That includes the parts it cannot do yet.

**Live site:** [repo2prod.onrender.com](https://repo2prod.onrender.com)

### Use it in four steps

1. Open the link. It runs on Render's free plan. That plan sleeps after 15 minutes without
   traffic. The first visit wakes it and can take about a minute. A `503` during that minute means
   it is still starting, so reload.
2. Paste a public GitHub repository URL, like `https://github.com/you/hackathon-project`.
3. Press **Harden it** and watch. Nine stages stream their logs to the run page.
4. Read the result. You get a scorecard, the diff, and a patch and zip you can download.

### What you get back

| You get | What it is |
| --- | --- |
| A run page | Live logs per stage, the checks that passed or failed, and a plain-words reason for a failure |
| A diff | Every file the run changed, including the secrets it moved out of the code |
| A patch and a zip | Download them and apply the patch with `git apply` on your own clone |
| A scorecard | Before and after numbers from your language's own tools, not estimates |
| Golden tests | Tests recorded from your original functions, so a refactor that changes behaviour fails |

### What the live site does not do yet

- **It does not open a pull request.** The GitHub App is not set up on the live site. A run ends
  with a patch and a zip, and you apply them yourself. The run says so when it finishes.
- **There is no AI key on the live site.** AI repair of failing code needs an Anthropic key. The
  live site does not have one. Everything else runs without it: the analysis, the extraction, the
  tests and the checks. Those are deterministic, which means the same input gives the same result.
- **You cannot bring your own Anthropic key.** The key is a server setting (`ANTHROPIC_API_KEY`),
  not something a visitor can attach to a run. For AI repair, run the project on your own machine
  with your own key. See [Getting started](#getting-started).
- **Only public GitHub repositories.** Local paths are off on the live site.

### Limits you will hit on the live site

- **10 runs a day per browser.** The session is a guest session kept in that browser. Clearing
  site data starts a new session with a fresh allowance, and the earlier runs are no longer yours.
- **20 new sessions an hour from one network.** That is the sign-up limit per IP address. A class
  of 30 behind one campus Wi-Fi will see "Too many new sessions; try later". Wait for the hour to
  pass, or use a different network.
- **One run at a time, on one worker.** Your second run waits for the first to finish. On a busy
  day, expect a queue.
- **A run can take up to 25 minutes.** That is the hard job timeout on the live host. Most small
  repositories finish in a few minutes.
- **The host is small.** The free instance has about 512 MB of memory and a fraction of a CPU. A
  large dependency tree, or a Rust, Dart, JVM, .NET or Swift build, often ends as a **Draft** with
  an out-of-memory or timeout message instead of **Ready**.
- **The sandbox is the basic tier.** Render's free plan has no Linux namespaces, so a run gets an
  unprivileged user, Landlock filesystem rules and a seccomp filter, but no private network.
  Package installs reach the internet, and builds and tests use the host network. Do not submit a
  repository you do not trust. Do not put a live key in one.
- **Downloads last 30 days.** The patch and the zip are deleted after that.
- **Browser JavaScript is checked against a stand-in page.** Only functions with plain inputs and
  outputs are tested in a way that means anything.

### When the free tier is not enough

A big repository can fail on the live link for one reason only: the free instance is small. It has
about 512 MB of memory and a fraction of a CPU. A build that needs more ends as a Draft, or is
killed. That is the host, not your project.

Run it yourself instead. You get more memory, the full sandbox, and AI repair if you add a key.

**What you need installed:** Python 3.12 or newer, [uv](https://docs.astral.sh/uv/), Node.js 22 or
newer, and git.

**The commands, from this repository:**

```bash
git clone https://github.com/riteshsah235/Repo2Prod.git
cd Repo2Prod
make install            # backend and frontend dependencies
cp .env.example .env    # every value has a default; you edit this file next
make api                # API and worker on http://localhost:8000 (docs at /api/docs)
make web                # the UI on http://localhost:5173, in a second terminal
```

**Add your Anthropic key.** Open `.env` and set:

```bash
ANTHROPIC_API_KEY=sk-ant-...
```

Restart `make api` after that. `make install` already installs the optional `anthropic` package. If
you installed with a plain `uv sync` instead, add it with `cd backend && uv sync --extra llm`.

**What the key unlocks.** Two things, and no more:

- **AI repair.** When a check fails, a model reads the error and edits the code to fix it, up to
  `MAX_HEAL_ATTEMPTS` (3) times. The repair model is `claude-opus-5-5`; README prose uses
  `claude-haiku-5-5`. The checks still decide whether a run is Ready. The model never does.
- **Polished README prose** in the project it generates.

A run stops calling the model at `LLM_MAX_USD_PER_JOB` (1.50 USD) or `LLM_MAX_TOKENS_PER_JOB`
(2 million tokens). You can raise both in `.env`. The key is yours, so watch the bill.

**With Docker instead:**

```bash
docker build -t repo2prod .
docker run --rm -p 8000:8000 -v repo2prod-data:/data \
  -e ANTHROPIC_API_KEY=sk-ant-... repo2prod
```

`docker compose up --build` runs the same thing with Postgres and a separate worker.

**Memory.** The project does not enforce a total memory cap by default: `SANDBOX_TOTAL_MEMORY_MB`
is off. Each sandboxed process gets 4 GB of address space (`SANDBOX_MEMORY_MB`), which is not the
same as 4 GB of real memory. For big builds, give the machine at least 4 GB of free RAM. Set
`SANDBOX_TOTAL_MEMORY_MB` if you would rather the run die than the machine.

**The full sandbox.** On a Linux host with namespaces (a VM, not Render's free plan), set
`SANDBOX_ISOLATION=namespaces`. Package installs then reach only the registry allowlist, tests run
with no network at all, and the host's own files are hidden from the repository's code. That is the
setup this project is designed around.

### When a run ends as Draft or Report

- **Draft** means the pipeline ran and at least one check still fails. Open **Fix these first** at
  the top of the run page. It names the first error and what to change. A test the original code
  already failed is reported as such, not blamed on the refactor.
- **Report** means the language has no adapter yet. You still get a starter Dockerfile, a CI
  workflow and a readiness report that lists what a human needs to do.
- **The run stopped at once** with "This server's sandbox is not safe enough". That is the
  server's own setting, not your repository. Nothing was cloned.

### Words used here

| Word | What it means |
| --- | --- |
| Repository, repo | Your project on GitHub. |
| Diff | The list of lines the run changed, in the `-` and `+` form `git diff` prints. |
| Patch | A file with the diff in it, which `git apply` turns back into those changes. |
| Pull request | A request to merge a branch into your repository, which you review and merge. |
| Gate, check | One hard test a run has to pass, like "tests pass" or "no secrets in code". A model does not decide it. |
| Sandbox | The locked-down place where your code runs, so it cannot touch the server or other people's work. |
| Ready, Draft, Report | The three ways a run can end. Ready passed every check. Draft is close. Report means the language is not supported yet. |

### Your code and your data

The repository is cloned into a temporary workspace. It is processed in the sandbox and deleted
when the run ends. The diff, the logs and the scorecard are kept for 30 days. Your repository has
to be public for the live site to clone it. Repo2Prod masks the secrets it finds, but a repository
with a live key in it is still a bad idea. Rotate the key instead of trusting a mask.

### If something breaks

You will not always get a Ready run, and that is fine. If you get stuck, or a run does something
you cannot explain, say so. Nothing is too small. A question is as welcome as a bug report.

- **Ask, or report a bug:** open an issue with the [bug report form](.github/ISSUE_TEMPLATE/bug_report.yml),
  or reach Ritesh on GitHub at [@riteshsah235](https://github.com/riteshsah235). The run ID and the
  request ID are enough for most reports.
- **Ask for a feature:** use the [feature request form](.github/ISSUE_TEMPLATE/feature_request.yml).
- **Fix it yourself:** fork the repository, change the code, run the tests, open a pull request.
  [CONTRIBUTING.md](CONTRIBUTING.md) has the commands, the branch rules and what CI checks.

There is no email address or phone number here on purpose. GitHub is the way in.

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
| <img src="docs/failed-run-desktop.png" alt="A failed run explaining what went wrong and how to fix it" width="520"> | <img src="docs/failed-run-phone.png" alt="The same explanation on a phone" width="190"> |
| <img src="docs/runs-desktop.png" alt="My runs with the account panel and the coding-agent (MCP) setup" width="520"> | <img src="docs/runs-phone.png" alt="My runs on a phone" width="190"> |

Captured from a local run on the bundled Rust demo (`stats-rust`, a library crate with a
committed key); the last row is a run of a repository with no code, which explains what went
wrong and what to do, and the last row is My runs with the account panel and the one-line
coding-agent setup. Light and dark themes follow the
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
  `node:test` with built-in coverage, and `tsc` type-checks when the repo has a `tsconfig.json`.
  An existing server or framework app (Next.js, Nuxt, Express, ...) keeps its own start script;
  its build script runs before the smoke test and boot check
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
  are recorded, then the refactored code must reproduce them exactly, in every language. Each
  recording runs twice, in reverse order, so values that change between processes or depend
  on earlier calls never become flaky tests
- **Fair to your code**: when a check the project already had (its own tests, lint, `go vet`,
  `tsc`) fails, Repo2Prod runs it on an untouched copy too. A failure the original already had
  is reported, not blamed on the refactor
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
- Never silent: clone progress from git, and a "Still building and running the checks (2m 10s
  in this step)" line whenever a long step has been quiet, so a run never looks frozen
- Errors you can act on: a failed or Draft run opens with **What went wrong** (a plain title and
  numbered steps to fix it) and **Fix these first** (the failing checks, most fundamental first,
  each with its first error line and what to do), plus a **Copy error details** button for an
  issue or a chat
- No sign-up: a guest session is created on first use, and "My runs" lists your history
- **Sign in with GitHub** (optional): your runs follow your account across devices and the
  daily allowance goes from 10 to 30 runs. Only the public profile is read and the GitHub
  token is thrown away after sign-in
- A README badge per repository (`/badge/repo/owner/name.svg`) that always shows the latest run

### Works where you already are

- **Coding agents:** Repo2Prod is an MCP server. Claude Code, Cursor or any MCP client can
  start a run, wait for it, read what went wrong and fetch the patch (see
  [Use it from a coding agent](#use-it-from-a-coding-agent-mcp))
- **Pull request comments:** comment `/repo2prod rerun` on a pull request Repo2Prod opened and
  a fresh run starts; the bot replies with a link and the result opens as a new pull request.
  Only the repository's owners, members and collaborators can trigger it
- Responsive from a 320px phone to a 1920px desktop, with light and dark themes

### Engineering

- One container runs the API, the UI and the job worker, which fits a single free web service
- Every job runs in its own low-priority process: a huge multi-language repository can never
  freeze the website, and a job that runs out of memory takes only itself down
- File walks never enter `node_modules`, `vendor`, `target` and other dependency folders, and
  a clone that stalls or runs too long is stopped with a clear message
- Postgres is the database, the job queue and the event log. No Redis or Celery to run
- Idempotent job creation, per-user daily and concurrent limits, rate-limited sign-ups
- Pluggable language adapters behind one interface, sharing one service kit for golden
  tests, boot checks, secrets, Dockerfile, CI and docs
- Caches for uv, npm, Go modules, Maven, Gradle, Cargo, Bundler, Composer, NuGet and Hex:
  shared in development so repeat runs stay fast, per job in production so one repository
  cannot poison another's dependencies
- A sandbox launcher with namespaces, seccomp, Landlock, an egress allowlist and resource
  limits, plus a selftest that attacks it from the inside
- A benchmark of 102 pinned public repositories that decides when a language is stable

## How it works

```mermaid
flowchart LR
  A[Clone] --> B[Analyze] --> C[Record] --> D[Refactor] --> E[Package] --> F[Verify]
  F -- a gate failed --> G[Heal, max 3 tries] --> F
  F -- all gates pass --> H[Document] --> I[Publish]
```

| # | Stage | Job state | What happens |
| --- | --- | --- | --- |
| 1 | Clone | `CLONING` | Shallow clone (any size), symlinks removed, secret scan |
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
| Python + Jupyter | Lint (ruff `E9`, `F`, new findings only), formatting (ruff), pytest with coverage, type check (ty, when installed) |
| JavaScript / TypeScript | Syntax (`node --check`), type check (`tsc`, when configured), production build (`npm run build`, for apps that have one), `node --test` with coverage, existing `npm test` |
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
| `FAILED` | Could not finish from any active state: invalid repo, an optional size cap, timeout, or an internal error |
| `CANCELLED` | Stopped by the user; any queued or active run can be cancelled |

Workers send a heartbeat while they run a job. A job whose worker disappears for two minutes
is marked failed by the reaper, so nothing stays "running" forever.

### Language support

| Language | Status | Generated service | Tests |
| --- | --- | --- | --- |
| Python + Jupyter | **Stable** | FastAPI, typed schemas | pytest + pytest-cov |
| JavaScript / TypeScript | **Stable** | `node:http`, no dependencies (Node 22.18+, Node 24 in the image) | `node:test`, built-in coverage |
| Go | **Stable** | `net/http` in `cmd/service`, distroless image | `go test`, `-coverpkg` |
| Java | **Stable** | JDK `HttpServer` (Java 21; JDK 8, 11 and 17 for older builds) | JUnit 5 + JaCoCo, Maven |
| Rust | **Stable** | Standard-library HTTP service in `src/bin`, distroless image | Golden integration tests, `cargo test` |
| Ruby | **Stable** | `socket` + `json` service; Rails, Rack and Sinatra kept | minitest |
| PHP | **Stable** | JSON front controller, FrankenPHP image; Laravel, Symfony, WordPress kept | Dependency-free runner, `phpunit` |
| Mixed repositories | **Stable** | One adapter per top-level part, `docker-compose.yml` | Each part's own suite |
| Kotlin, Elixir, Dart, C/C++ | **Stable** | Existing server kept; Dockerfile, CI and `$PORT` wiring | The project's own suite |
| C#, Swift, Scala | **Build** | Existing server kept; Dockerfile, CI and `$PORT` wiring | The project's own suite |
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

### Benchmark

A language is **stable** when at least 80% of its repositories in the real-repo benchmark open
a ready pull request and none crash. The benchmark runs 102 pinned public repositories through
the full pipeline in the production sandbox (`python scripts/benchmark.py`, or the Benchmark
workflow on GitHub's runners, which also builds every Dockerfile); every repo, its
failing gates and the reason for each draft are in
[backend/benchmark/RESULTS.md](backend/benchmark/RESULTS.md).

| Language | Repos | Ready | Pass rate | Status |
| --- | --- | --- | --- | --- |
| Python + Jupyter | 16 | 14 | 88% | Stable |
| JavaScript / TypeScript | 12 | 11 | 92% | Stable |
| Go | 8 | 8 | 100% | Stable |
| Rust | 4 | 4 | 100% | Stable |
| Ruby | 5 | 5 | 100% | Stable |
| PHP | 13 | 12 | 92% | Stable |
| Java | 12 | 10 | 83% | Stable |
| Mixed repositories | 5 | 4 | 80% | Stable |
| Dart | 4 | 4 | 100% | Stable |
| C/C++ | 4 | 4 | 100% | Stable |
| Kotlin | 6 | 5 | 83% | Stable |
| Elixir | 4 | 4 | 100% | Stable |
| C# | 4 | 3 | 75% | Build |
| Swift | 3 | 2 | 67% | Build |
| Scala | 2 | 0 | 0% | Build |

No run crashed: every draft finished with a report that names the failing gate. In v0.9.0
Python, JavaScript / TypeScript, Go, Rust, Ruby, PHP, Dart, C/C++ and mixed repositories were
run in the **live site's own sandbox mode** (basic tier with `SANDBOX_BASIC_SOCKETS=true`, one
job at a time): Python 14/16, JavaScript / TypeScript 11/12, Go 8/8, Rust 4/4, Ruby 5/5, PHP
12/13, mixed 4/5, Dart 4/4, C/C++ 4/4. Java's figure comes from GitHub's runners (v0.8.6).
Kotlin, Elixir, C#, Swift and Scala were measured in v0.9.1 inside the production image on
GitHub's runners, in the same sandbox mode. The C# draft (Scrutor) crashes in .NET's new test
runner, the Swift draft (PathKit) has failing tests of its own, and both Scala repositories also
build for Scala.js and Scala Native, which needs clang.
The remaining drafts come mostly from the repositories themselves (a dead JetBrains Space
plugin repository, a JDK 9-only compiler setup, a template whose tests need its built
frontend).

**On a small host the language matters.** With Render's free-plan limits (about 300 MB for a
job), Python, JavaScript / TypeScript, Go, Ruby, PHP, C/C++ and small mixed repositories fit;
Rust and Dart builds and every JVM, .NET or Swift build need more memory and run on the
standalone worker ([docs/WORKER.md](docs/WORKER.md)).

## Tech stack

| Layer | Technology |
| --- | --- |
| API | Python 3.12+, FastAPI, Pydantic v2, pydantic-settings |
| Data | SQLAlchemy 2.0, Alembic, Postgres (Neon) in production, SQLite locally |
| Queue | Postgres `SELECT ... FOR UPDATE SKIP LOCKED`, heartbeats, reaper |
| Live updates | Server-Sent Events with `Last-Event-ID` replay |
| Analysis | Python `ast`, radon, ruff, pytest + pytest-cov, uv, lizard (complexity for other languages) |
| Language toolchains | Node.js 24, Go, JDK 21 (plus 8, 11 and 17) with Maven and Gradle, Rust with rustfmt, Ruby, PHP + Composer, GCC + CMake, .NET, Dart, Elixir/Erlang, sbt and Swift, each used only by its adapter |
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
│   │   ├── api/              # REST + SSE routes, MCP server and GitHub webhooks under /api/v1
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
│   │   ├── sandbox/          # Launcher (namespaces, seccomp, Landlock), egress proxy, selftest
│   │   ├── config.py         # All settings, from environment variables
│   │   ├── models.py         # users, jobs, job_events, scorecards, llm_usage
│   │   ├── worker.py         # Job worker (embedded or standalone)
│   │   └── main.py           # App factory, security headers, SPA serving
│   ├── benchmark/            # Pinned real repositories, results and notes
│   ├── migrations/           # Alembic migrations
│   ├── scripts/              # Demo repository generator and benchmark runner
│   ├── tests/                # Unit, API and end-to-end pipeline tests
│   └── pyproject.toml        # Dependencies (uv) and ruff config
├── frontend/
│   ├── src/
│   │   ├── views/            # Home, Run, My runs, 404
│   │   ├── components/       # Stepper, log console, gates, scorecard, diff viewer, ...
│   │   └── lib/              # API client, SSE client, formatting helpers
│   ├── tests/                # Vitest unit tests and Playwright e2e tests
│   └── playwright.config.js  # Phone, tablet, laptop and desktop profiles
├── deploy/
│   ├── entrypoint.sh         # Container start: data folders, migrations, api or worker
│   └── worker/               # Compose file for a standalone worker VM
├── docs/                     # Sandbox design, standalone worker, README screenshots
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
- **Bounded by design.** Each run has a time budget (60 minutes by default, 25 on Render's free
  plan), a per-step timeout, at most 3 healing attempts, and per-run LLM caps of $1.50 and 2M tokens.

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
| `GET` | `/auth/me` | Current user, GitHub login, runs used today and the daily limit |
| `POST` | `/auth/github/start` | URL to sign in with GitHub (when configured) |
| `GET` | `/auth/github/callback` | GitHub's OAuth redirect; links the account and returns to `/runs` |
| `POST` | `/jobs` | Start a run (requires an `Idempotency-Key` header) |
| `GET` | `/jobs` | List your runs |
| `GET` | `/jobs/{id}` | Run detail: status, outcome, gates, scorecard, report |
| `GET` | `/jobs/{id}/events` | Live progress as Server-Sent Events |
| `GET` | `/jobs/{id}/diff` | Unified diff of every change |
| `GET` | `/jobs/{id}/artifacts/patch` | Download the redacted patch |
| `GET` | `/jobs/{id}/artifacts/zip` | Download the hardened repository |
| `POST` | `/jobs/{id}/cancel` | Cancel a queued or active run |
| `POST` | `/jobs/{id}/rerun` | Start a fresh run of a finished one |
| `GET` | `/badge/{id}.svg` | Public status badge of one run |
| `GET` | `/badge/repo/{owner}/{repo}.svg` | Public badge that follows a repository's latest run |
| `POST` | `/mcp` | MCP server (Streamable HTTP, JSON-RPC) for coding agents |
| `POST` | `/webhooks/github` | GitHub App webhook (HMAC verified); handles `/repo2prod rerun` comments |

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
| `diagnosis` | For finished runs that need attention: `{failure: {title, steps}, checks: [{gate, label, summary, error, fix}]}` |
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
| `413` | Request body too large (1 MB, 26 MB for webhooks) |
| `422` | Invalid repository URL or request body |
| `429` | Daily or concurrent run limit, too many requests, or too many new sessions |
| `500` | A bug. The body has a `request_id` (also in the `X-Request-ID` header) to quote in a report |

</details>

## Use it from a coding agent (MCP)

Repo2Prod speaks the [Model Context Protocol](https://modelcontextprotocol.io) over Streamable
HTTP at `/api/v1/mcp`, with the same bearer token as the website. Open **My runs**, press
**Copy command**, and paste it into a terminal:

```bash
claude mcp add --transport http repo2prod https://repo2prod.onrender.com/api/v1/mcp \
  --header "Authorization: Bearer r2p_..."
```

Then ask your agent something like *"harden github.com/you/project with Repo2Prod and apply
the patch"*. Other MCP clients take the same URL and header.

| Tool | What it does |
| --- | --- |
| `repo2prod_start_run` | Start a run on a public GitHub repository (optional branch) |
| `repo2prod_get_run` | Status, outcome, gates, scorecard, pull request and the "what went wrong" diagnosis |
| `repo2prod_get_patch` | The unified diff of a finished run, ready for `git apply` |
| `repo2prod_list_runs` | Your recent runs |
| `repo2prod_languages` | Supported languages and their maturity |

Runs started by an agent count toward the same daily limit and show up in **My runs**.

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
| Backend (138 tests) | `make test-backend` | Secret scanner, analyzer, extraction, golden recorder, queue, sandbox isolation (selftest in both tiers, egress allowlist, memory, disk and output limits, seccomp), API, adapter detection and generated files for every language, and full pipeline runs to Ready for Python, TypeScript, a Node server, Go, Java, Rust (library and server), Ruby, PHP (functions and a web page), Kotlin, CMake C++, plain C, a static site and two mixed repos, plus Draft for a missing toolchain and an unsafe Dockerfile, Report for Haskell, an optional size cap, and Next.js app detection; resilience on big multi-language repos (pruned walks, clone stall and timeout, a job in its own process, out-of-memory handling, still-working lines, Node 24 under a small memory cap, old Gradle wrappers), diagnosis and security headers; Sign in with GitHub (linking, merging two browsers, forged state), `/repo2prod rerun` comments (maintainers only, wrong repository, limits), the MCP server (handshake, tools, a full run, other people's runs) and repository badges |
| Frontend unit (13 tests) | `make test-frontend` | SSE parser, URL validation, status, duration, gate-grouping and run-mode helpers, the diagnosis panel and the MCP command |
| End to end (65 tests) | `make e2e` | Real runs through the UI on iPhone SE, Pixel 7, iPad Mini, a 1280px laptop and a 1920px desktop: form validation, theme, live runs to "Every gate passed" for Python, TypeScript, Go, Java, Rust, Ruby, PHP, a static site and a mixed repo, diff and PR tabs, downloads, readiness report, the account and coding-agent panel, 404, and a check that nothing overflows the screen |

`make e2e` expects the API on `:8000` (with `ALLOW_LOCAL_REPOS=true` and the demo repos) and
`npm run preview` on `:4173`. The real-repo benchmark is separate and slower: `cd backend &&
python scripts/benchmark.py --jobs 3` (see [Benchmark](#benchmark)). Set `CHROME_PATH` to use
an installed Chrome. CI installs the toolchains, runs all three suites on every push and pull
request, and builds the production image, checks that it starts and has every toolchain, and
runs the sandbox selftest inside it. The [Security](.github/workflows/security.yml) workflow scans
for secrets and vulnerable dependencies, and the [Benchmark](.github/workflows/benchmark.yml)
workflow runs the real-repo benchmark on GitHub's runners (by hand, and weekly for the beta
languages).

## Deployment

Everything runs on free tiers:

| Piece | Service | Setup |
| --- | --- | --- |
| UI and API | Render free web service | Blueprint from `render.yaml` (Docker) |
| Job worker | A free VM (Oracle Cloud Always Free, arm64) | `deploy/worker/compose.yml`, see [docs/WORKER.md](docs/WORKER.md) |
| Database, queue and downloads | Neon free Postgres | Set `DATABASE_URL` on both |
| Frontend (optional) | Cloudflare Pages | Root `frontend`, build `npm run build`, output `dist`, set `VITE_API_BASE` to the API URL and add the Pages URL to `CORS_ORIGINS` |

Notes:

- Migrations run automatically when the container starts.
- Render's free plan has no Linux namespaces, so jobs there get only the basic sandbox: no
  private network, and no 127.0.0.1 unless `SANDBOX_BASIC_SOCKETS=true`. Without it, the
  generated tests of JavaScript, Go and other services (which start a local server) and every
  Gradle, sbt, Dart, Swift and Mix build fail, so those runs open as drafts. With it, builds and
  tests use the host network, as installs already do there; `render.yaml` turns it on. The standalone worker runs them with the full sandbox and about 20
  times the CPU. The API wakes it when a job is queued, so between jobs nothing polls the
  database and Neon can suspend. For a quick trial, `EMBEDDED_WORKER=true` with
  `SANDBOX_ALLOW_WEAK_ISOLATION=true` runs everything on Render.
- Downloads (patch and zip) are stored in Postgres, so they survive Render restarts and work
  when the worker runs elsewhere.
- Render's free plan sleeps after 15 minutes without traffic. Waking takes about a minute,
  and Render answers 503 if a visitor arrives before the server is up. To keep it awake, add
  a free uptime monitor (for example UptimeRobot or cron-job.org) that calls
  `https://<your-service>.onrender.com/api/v1/health` every 5 to 10 minutes. One always-on
  service fits in the free plan's 750 instance hours a month.
- Start-up is kept short for that wake-up: migrations run inside the server process, and
  hashed front-end assets are cached by browsers for a year, so repeat visits load only the
  page itself.
- Use Postgres in production. Render's free disk is wiped on every restart.
- The image carries the toolchains for every built-in adapter except Flutter:
  Node, Go, four JDKs with Maven and Gradle, Rust with rustfmt and clippy, Ruby with headers for
  native gems, PHP with Composer, C/C++, the .NET SDK, Dart, Elixir 1.20 with Erlang/OTP, sbt for
  Scala and Swift. The .NET SDK adds about 700 MB and Swift about 1 GB; build without them with
  `--build-arg WITH_DOTNET=false` or `--build-arg WITH_SWIFT=false`, and those repos then open
  as a draft that CI verifies.

### Configuration

Every setting is an environment variable; [`.env.example`](.env.example) lists them all with
comments.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | SQLite file | Postgres URL in production |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated allowed origins |
| `EMBEDDED_WORKER` | `true` | Run the worker inside the API process; `false` with a standalone worker |
| `WORKER_WAKE_URL` / `WORKER_WAKE_SECRET` | empty | API: wake a standalone worker when a job is queued |
| `WORKER_WAKE_PORT` / `WORKER_IDLE_POLL_SECONDS` | `0` / `1800` | Worker: listen for wake-up calls, and check the queue this often when idle |
| `SANDBOX_BACKEND` | `local` | `local` or `docker` |
| `SANDBOX_RUN_AS_USER` | empty (`sandbox` in the image) | Unprivileged user for sandboxed commands |
| `SANDBOX_ISOLATION` | `auto` | `auto`, `namespaces` (refuse to run without them) or `basic` |
| `SANDBOX_ALLOW_WEAK_ISOLATION` | `false` | Production: accept the basic tier when namespaces are unavailable |
| `SANDBOX_BASIC_SOCKETS` | `false` | Basic tier: let builds, tests and boot checks use the host network (127.0.0.1). Needed for JS/Go service tests and Gradle, sbt, Dart, Swift and Mix; installs there already have the network |
| `SANDBOX_MEMORY_MB` / `SANDBOX_TOTAL_MEMORY_MB` | `4096` / no cap | Address space per process (never below 2048: Node 24 reserves ~560 MB before it starts, Next.js builds need about 4 GB) and resident memory for the whole job, which is the real cap on small hosts |
| `SANDBOX_DISK_MB` / `SANDBOX_MAX_PROCESSES` | `10240` / `2048` | Disk quota and process limit (threads count) for the sandbox user |
| `SANDBOX_EGRESS_ALLOW` | built-in registries | Extra hosts installs may reach (comma-separated) |
| `FREE_DAILY_RUNS` / `FREE_CONCURRENT_JOBS` | `10` / `1` | Per-user limits |
| `JOB_ISOLATION` / `JOB_NICE` | `process` / `10` | Run each job in its own lower-priority process (`thread` is for tests only) |
| `JOB_TIMEOUT_SECONDS` / `STEP_TIMEOUT_SECONDS` | `3600` / `900` | Hard limit for a whole job and for one command |
| `CLONE_TIMEOUT_SECONDS` / `CLONE_STALL_SECONDS` | `900` / `180` | Stop a clone that runs this long, or that receives nothing for this long |
| `MAX_REPO_MB` / `MAX_SOURCE_FILES` | `0` / `0` (no limit) | Optional repository caps; large repos are bounded by the sandbox's disk, memory and time limits |
| `ANTHROPIC_API_KEY` | empty | Enables healing and README prose |
| `GITHUB_APP_ID` + `GITHUB_APP_PRIVATE_KEY` | empty | Open pull requests as a GitHub App |
| `GITHUB_TOKEN` | empty | Self-hosting alternative to the App |
| `COMPOSER_GITHUB_TOKEN` | empty | Lifts GitHub's 60 requests/hour limit for PHP package downloads. Repository code can read it during installs, so use a fine-grained token with no permissions |
| `GITHUB_CLIENT_ID` + `GITHUB_CLIENT_SECRET` | empty | Sign in with GitHub (the App's own OAuth client) |
| `PUBLIC_URL` | from the request | The site's address, for the sign-in callback and links in PR comments |
| `SIGNED_IN_DAILY_RUNS` | `30` | Daily runs for users signed in with GitHub |

Without GitHub credentials, runs still produce the diff, patch and zip.

### GitHub App

One GitHub App gives Repo2Prod pull requests, PR-comment re-runs and Sign in with GitHub:

1. [Create a GitHub App](https://github.com/settings/apps/new). Homepage: your site.
   Callback URL: `https://<your-site>/api/v1/auth/github/callback`. Webhook URL:
   `https://<your-site>/api/v1/webhooks/github` with a random secret.
2. Repository permissions: **Contents** read and write, **Pull requests** read and write,
   **Metadata** read. Subscribe to the **Issue comment** and **Pull request review comment**
   events.
3. Generate a private key and a client secret, then set `GITHUB_APP_ID`,
   `GITHUB_APP_PRIVATE_KEY`, `GITHUB_WEBHOOK_SECRET`, `GITHUB_CLIENT_ID`,
   `GITHUB_CLIENT_SECRET` and `PUBLIC_URL` on the API.
4. Install the App on the repositories you want pull requests on. Without it, runs still
   finish with a patch and a zip.

## Security model

User code is untrusted, so it only ever runs inside a sandbox. The full design, the selftest
and the Render free-tier limits are in [docs/SANDBOX.md](docs/SANDBOX.md).

- **Local backend (the default):** every command goes through a small launcher that picks the
  strongest isolation the host allows.
  - *Namespaces* (root with `CAP_SYS_ADMIN`, or user namespaces): own network, PID, mount,
    IPC and UTS namespaces. There is no network at all during tests and boot checks; installs
    reach only an allowlist of package registries through an egress proxy. Server secrets,
    the database, other jobs and the app source are hidden behind empty mounts.
  - *Basic* (a default Docker container, probably what Render's free plan gives): the same
    privilege drop, Landlock filesystem rules and seccomp filter, with outbound sockets
    blocked by seccomp outside installs. Production refuses this tier unless
    `SANDBOX_ALLOW_WEAK_ISOLATION=true`, because installs are not limited to the allowlist
    there.
  - Always: an unprivileged user (`SANDBOX_RUN_AS_USER`), `no_new_privs`, a seccomp filter
    against kernel attack surface (`ptrace`, `mount`, `bpf`, new namespaces and more), memory,
    process, file-size and output limits, a disk quota, a wall-clock timeout and a kill of the
    whole process group, including daemons left behind. In production each job gets its own
    package caches, so one repository cannot poison another's dependencies, and the job's git
    metadata lives outside the workspace, where repository code cannot plant a git hook.
- **Check it yourself:** `python -m app.sandbox.selftest` attacks the sandbox from the inside
  (network, secrets, server files, privilege, limits) and prints a pass or fail per check. CI
  runs it inside the production image.
- **Docker backend:** `--network none`, all capabilities dropped, `no-new-privileges`, memory
  and process limits, optional gVisor (`SANDBOX_DOCKER_RUNTIME=runsc`).
- **Secrets:** found secrets are masked in every log line, prompt, patch and PR, moved to
  environment variables, and listed in the PR so they can be rotated. Values in test files and
  fixtures are listed too but left in place, because the tests compare against them.
- **Repositories:** only `https://github.com/owner/repo` URLs, shallow clones, symlinks
  removed. Any size is accepted; the sandbox's disk, memory and time limits bound the work.
- **Your code:** Repo2Prod pushes a branch and opens a pull request. It never pushes to your
  default branch. Workspaces are deleted after each run and artifacts after 30 days.
- **The API:** tokens stored as hashes, webhook signatures verified, rate limits on sign-ups
  and job creation, request bodies capped, and on every response a strict
  Content-Security-Policy (no inline scripts), HSTS in production, `X-Frame-Options`,
  `Permissions-Policy` and `no-store` caching for API data.
- **Parsing untrusted output:** test reports written by repository code are parsed with
  `defusedxml`, so a crafted report cannot expand entities or read files.
- **Supply chain:** the [Security workflow](.github/workflows/security.yml) runs gitleaks over
  the full git history, bandit on the backend, pip-audit on the locked Python dependencies and
  npm audit on the frontend, on every push and weekly, so a newly published advisory fails
  the check. All four were clean for v0.6.0.

## Troubleshooting

A failed or Draft run explains itself at the top of the run page. The most common cases:

| You see | Why | What to do |
| --- | --- | --- |
| Repository not found or private | Typo, or a private repository without the GitHub App | Open the URL in a private window; install the App for private repositories |
| Branch not found | The branch name does not exist | Leave the branch empty for the default branch |
| The clone was too slow | GitHub was slow, or the history has many large files | Run again; try a branch with fewer large files |
| Out of memory | A build or install needed more memory than the server has | Use the standalone worker ([docs/WORKER.md](docs/WORKER.md)) or raise `SANDBOX_TOTAL_MEMORY_MB` |
| "Failed to reserve virtual memory for CodeRange" (before v0.6.0) | The per-process cap was below what Node 24 reserves at startup | Upgrade; v0.6.0 never sets it below 2048 MB |
| Draft with failing checks | The code builds but a check fails | Follow **Fix these first**: the first error line and the fix for each check |
| A `500` with a reference | A bug in Repo2Prod | Open an issue with the reference (the `X-Request-ID`) and the run ID |

Self-hosting: `python -m app.sandbox.selftest` checks the sandbox, and the API logs every
server error with its request ID.

## Known limitations

- In the basic tier (hosts without namespaces), package installs can reach any HTTPS
  host. Namespaces, gVisor or a microVM close that gap for public traffic at scale.
- A job on Render's free plan has about 300 MB of memory and a tenth of a CPU, so large
  dependency trees (big Gradle or Composer projects) can time out or hit the memory limit.
- PHP packages download from GitHub's API, which allows 60 requests an hour without a token;
  set `COMPOSER_GITHUB_TOKEN` (a no-permission token) for projects with many Composer
  dependencies.
- Browser JavaScript runs against a stand-in page: DOM calls return empty placeholders and
  event handlers never fire, so only functions with plain inputs and outputs are checked
  meaningfully; the page itself is not rendered.
- Library mode covers functions that take and return JSON-friendly values. Rust wraps library
  crates only
  (`src/lib.rs`), and generic functions and methods are listed instead of wrapped.
- C#, Kotlin, Scala, Swift, Elixir, Dart and C/C++ are built, tested and containerised, but
  their functions are not wrapped and no golden tests are recorded. A worker without the
  toolchain (the default image has no Flutter) opens a draft that CI verifies.
- On Render's free plan a job has about 300 MB: Rust and Dart builds and JVM, .NET and Swift
  builds stop at the memory limit there; run them on the standalone worker.
- Starter Dockerfiles for languages without an adapter are not run; check their entry point.
- Mixed repositories are split by top-level folder; a language nested deeper inside another
  part is treated as part of it.
- Code that reads files, calls the network or depends on global state is left in place and
  listed under "Left for a human" instead of being extracted.
- Golden tests are skipped for outputs that contain a path or secret that was intentionally
  rewritten.
- Type checking and Docker builds are skipped on workers without `ty` or a Docker daemon.

## Roadmap

- C# and Swift to stable (Scrutor's test-runner crash, more Swift repositories); clang for Scala Native
- Library mode (golden tests and a generated service) for C#, Kotlin and Swift
- MicroVM sandbox for public traffic
- One-click App install from the run page
- A benchmark of real student and hackathon repositories per language
- Act on PR review comments (re-run only the parts a reviewer commented on)

## Releases

Every version is published on the [Releases page](https://github.com/riteshsah235/Repo2Prod/releases)
by the [Release workflow](.github/workflows/release.yml) when the version number changes on main.

| Version | Highlights |
| --- | --- |
| v0.9.1 | **Kotlin and Elixir are stable** (5/6 and 4/4, measured inside the production image on GitHub's runners). C# goes from 0 to 3 of 4 and Swift from 0 to 2 of 3: MSBuild's extra nodes and Swift 6.4's new build system both write to `/tmp` whatever `$TMPDIR` says, which the sandbox refuses, so .NET restores hung and every Swift link failed; builds now run one MSBuild node and Swift's native build system. The image carries the .NET 11 SDK plus .NET 10 for repos that pin it; C# runs pick the real app over benchmark and sample projects, read target frameworks from `Directory.Build.props`, publish one framework of multi-targeted projects, support .NET's Microsoft.Testing.Platform runner, and no longer fail restore on newly published NuGet advisories (Dependabot reports them). The secret scan skips .NET build output |
| v0.9.0 | Stable on the live site, not only on test machines: every language was re-run inside the live site's own sandbox mode, which showed what the runner benchmark hid. New `SANDBOX_BASIC_SOCKETS` setting for hosts without namespaces (Render), without which JavaScript and Go service tests, Gradle, sbt, Dart, Swift and Mix cannot use 127.0.0.1. **Mixed repositories, Dart and C/C++ are stable** (4/5, 4/4, 4/4); Python 14/16, JavaScript 11/12, Go 8/8, Rust 4/4, Ruby 5/5, PHP 12/13 in that mode. Swift joins the image; rustfmt, clippy and Ruby headers fix every Rust format gate and native gems; React apps with JSX in `.js`, webpack 4 builds on Node 24, Python extras (`pydantic[email]`) and projects that need a newer Python (3.14) now work; failures that print nothing say how they ended; non-UTF-8 output no longer crashes a run; small hosts build one crate or test file at a time. The benchmark grows to 102 repositories with C#, Scala, Swift, Elixir, Dart and C/C++, and can run inside the production image. All-rights-reserved licence |
| v0.8.6 | Java multi-module Maven projects (gson-style: a parent pom with modules) now get a working Dockerfile: every module is installed so siblings resolve each other, and all module jars plus their runtime dependencies go on one classpath, instead of copying a root `target/classes` that does not exist. **Java is stable**: 10 of 12 real repositories ready on GitHub's runners (gson now passes); the other two are javapoet, whose Error Prone setup needs the JDK 9 compiler, and 4 network tests in jsoup |
| v0.8.5 | Faster wake-up on Render's free plan: migrations run inside the server process instead of a second Python start-up, front-end assets carry year-long immutable caching and pages revalidate, and the README explains the 503 Render shows while a sleeping service wakes and how to keep it awake with a free uptime monitor. The Release workflow now reports why a release fails instead of stopping silently |
| v0.8.4 | Fewer false Drafts on the live site: on hosts whose sandbox blocks network sockets (Render's free plan), the boot check is now reported as "not checked" instead of failing every web service; Elixir moves to 1.20, which still builds when the sandbox blocks loopback sockets (Debian's 1.18 refused to). CI now runs a C#, Dart, Elixir and Scala project through the production image with Render's sandbox settings |
| v0.8.3 | No more "toolchain not found" for C#, Dart, Elixir and Scala: the image now carries the .NET SDK, Dart, Elixir with Erlang/OTP and sbt, so those repos are built, tested and booted on the live site. Sandbox fixes found on the way: NuGet's first-run mutex, .NET's W^X file mapping hitting the file-size limit, sbt's home folder and Unix socket path, Dart's output folder and Elixir projects without dependencies. Older .NET targets (net6.0, net8.0) run on the newest runtime. CI builds and tests a repo of each of these languages inside the production image |
| v0.8.2 | Fix: a step that ran out of time, memory or disk could crash the run with `PermissionError` on hosts that drop the kill capability (Render). Repo2Prod now stops the step as the sandbox user and reports the limit that was hit |
| v0.8.1 | Browser JavaScript gets tested instead of skipped: a `script.js` that touches `document` or `window` used to fail to load in Node and was skipped; now it loads with a stand-in page (as a module, or as a classic `<script>` whose top-level functions are collected), so its plain logic gets golden tests and API routes. More parameter names (total, price, percent, people, ...) get sample inputs |
| v0.8.0 | More languages that just work: **PHP is stable** (12 of 13 real repositories ready on GitHub's runners); Java now builds old projects on JDK 8, 11 and 17 when the newest JDK refuses them, installs multi-module Maven builds and doesn't blame the refactor for tests the original already failed (9 of 12 ready, up from 4 of 6); Kotlin Multiplatform builds use the JVM target (3 of 4 ready, up from 0 of 2); Composer falls back to source installs and to newer PHP lock files; secrets in config files become `${NAME}` placeholders instead of code; internal errors carry a reference; the benchmark grows to 76 repositories and runs on GitHub's runners with results as annotations |
| v0.7.0 | Repo2Prod where you already work: an **MCP server** so Claude Code, Cursor and other coding agents can start runs, read the diagnosis and fetch the patch; **`/repo2prod rerun`** comments on its pull requests (maintainers only); **Sign in with GitHub**, so runs follow you across devices and the daily allowance rises to 30; a README badge per repository that always shows the latest run; an account and agent-setup panel on My runs; "Run again" now wakes a standalone worker straight away |
| v0.6.0 | Big multi-language repositories no longer stall or freeze the website: each job runs in its own low-priority process, file walks skip dependency folders (analysis about 6x faster on a 50,000-file Python + JS + Go repository), clones stream progress and stop with a clear message when they stall, and quiet steps post "still working" lines; Node 24 installs no longer crash on small hosts ("Failed to reserve virtual memory for CodeRange"); a **What went wrong / Fix these first** panel with copyable error details and request IDs on server errors; Content-Security-Policy, HSTS and body-size limits; untrusted XML parsed with defusedxml; a security workflow (gitleaks, bandit, pip-audit, npm audit) that also runs weekly |
| v0.5.0 | Full sandbox in production: a standalone worker for a free arm64 VM (Oracle Cloud) with namespaces and real CPU, woken by the API so Neon can sleep; downloads stored in Postgres; CI builds and self-tests the image on x86-64 and arm64; no repository size or file-count limit (a 357-file Python + Next.js repository runs Ready in 4 minutes); Next.js and other framework apps are built and started with their own scripts; fewer false secret findings |
| v0.4.0 | Safe for strangers' code and stable languages: sandbox launcher with namespaces, seccomp, Landlock, an egress allowlist proxy, hidden server secrets, per-job caches, memory, disk, process and output limits, and a selftest that CI runs in the production image; Render free-tier sizing; a 57-repository real-world benchmark, with Python, JavaScript / TypeScript, Go, Rust and Ruby promoted to stable; golden tests recorded twice to drop flaky values; failures the original code already had are reported instead of blamed on the refactor |
| v0.3.0 | Every repo, any language: Rust, Ruby and PHP adapters (beta) with golden tests and generated services; build, test, boot and Dockerfile profiles for C#, Kotlin, Scala, Swift, Elixir, Dart and C/C++; static sites on nginx; existing Dockerfiles kept and checked; starter Dockerfiles and CI for twelve more languages; production image with the new toolchains and a CI job that builds it |
| v0.2.0 | Multi-language: shared service kit, JavaScript / TypeScript, Go and Java adapters (beta), mixed-repository support with one adapter per part, readiness reports with a starter Dockerfile, grouped gates and parts on the run page |
| v0.1.0 | First release: nine-stage pipeline, Python + Jupyter adapter, golden tests and quality gates, live web UI, single-container free deploy |

---

<div align="center">

&copy; 2026 Repo2Prod. All rights reserved.<br>
Designed &amp; developed by <a href="https://github.com/riteshsah235">@riteshsah235</a>

</div>

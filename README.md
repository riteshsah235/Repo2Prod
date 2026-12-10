# Repo2Prod

Turn any messy prototype into a tested, production-ready service in one click. Paste a GitHub URL and Repo2Prod extracts the logic, moves secrets and hardcoded paths into config, wraps it in a FastAPI service with a Dockerfile, CI and a free deploy file, and opens a pull request only when its tests prove the code still does what it did before.

Python and Jupyter are supported today, with more languages coming.

## How it works

```mermaid
flowchart LR
  A[Clone] --> B[Analyze] --> C[Record] --> D[Refactor] --> E[Package] --> F[Verify]
  F -- gate failed --> G[Heal, max 3] --> F
  F -- all gates pass --> H[Document] --> I[Publish]
``` 

| Stage | What happens |
| --- | --- |
| Clone | Shallow clone, size and file caps, symlinks removed, secret scan |
| Analyze | AST analysis of `.py` and `.ipynb`: imports, entry points, hardcoded paths, complexity |
| Record | Runs the **original** functions in the sandbox and records their outputs (golden tests) |
| Refactor | Extracts side-effect-free code into `src/core.py`, rewrites paths and secrets to `settings` |
| Package | FastAPI app, schemas, tests, Dockerfile, `render.yaml`, CI, Dependabot, `AGENTS.md` |
| Verify | Hard gates: ruff lint and format, frozen honest tests, pytest with coverage, golden behaviour, boot check, secret rescan, type check, Docker build |
| Heal | Bounded repair loop. Tests are frozen: it may only edit source files |
| Document | README with a Mermaid diagram, quickstart and curl examples |
| Publish | A Ready PR when every gate passes, a Draft PR otherwise, plus a patch and a zip |

Deterministic tools do the work. The LLM is optional (`ANTHROPIC_API_KEY`), is only used for healing and README prose, and never decides whether a result is ready: gates do. Repos in languages without an adapter get a readiness report instead of an error.

## Architecture

```
frontend/   Vue 3 + Vite + Tailwind v4 SPA (Cloudflare Pages, or served by the API)
backend/
  app/api/          REST + SSE endpoints under /api/v1
  app/pipeline/     state machine, workspace, publisher, optional LLM
  app/adapters/     one adapter per language (python/, generic readiness report)
  app/queue/        Postgres job queue (FOR UPDATE SKIP LOCKED), heartbeats, reaper
  app/sandbox/      local (rlimits, unprivileged user) and docker (--network none) backends
  app/analyzers/    secret scanner
  migrations/       Alembic
deploy/     container entrypoint
```

- **One container**: the API serves the built UI and runs the worker in-process (`EMBEDDED_WORKER=true`), so the whole product fits one free Render web service. Set it to `false` and run `python -m app.worker` to scale workers separately.
- **No Redis**: Postgres is the database, the job queue and the event log. Progress is stored as ordered `job_events` and streamed over SSE with `Last-Event-ID`, so a reconnecting browser never misses or repeats a line.
- **Guests first**: `POST /api/v1/auth/guest` returns a bearer token (stored hashed). Per-user daily and concurrent run limits, rate-limited signups and idempotency keys.

## Run locally

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22, git.

```bash
make install          # backend (uv) + frontend (npm)
cp .env.example .env  # optional, every value has a default
make api              # http://localhost:8000/api/docs
make web              # http://localhost:5173
```

To try it without GitHub, create the demo repos and allow local paths:

```bash
make demo                               # prints /tmp/demo-repos/hackathon-sentiment ...
ALLOW_LOCAL_REPOS=true make api         # then paste the printed path into the form
```

Production-like stack with Postgres and a separate worker: `docker compose up --build`, then open http://localhost:8000.

## Tests

```bash
make test     # ruff + backend pytest (unit, API, full pipeline e2e) + frontend vitest
make e2e      # Playwright on iPhone SE, Pixel 7, iPad Mini, 1280px laptop, 1920px desktop
```

The Playwright suite runs a real job end to end through the UI at every viewport, checks the diff and PR tabs and downloads, and fails if any element overflows the screen horizontally. It expects the API on `:8000` (with `ALLOW_LOCAL_REPOS=true` and the demo repos) and `npm run preview` on `:4173`. Set `CHROME_PATH` to use an installed Chrome instead of a downloaded browser.

## Deploy for free

| Piece | Service |
| --- | --- |
| API + worker + UI | Render free web service from `render.yaml` (Docker) |
| Database and queue | Neon free Postgres: set `DATABASE_URL` |
| Frontend (optional, separate) | Cloudflare Pages: root `frontend`, build `npm run build`, output `dist`, env `VITE_API_BASE=https://<your-render-app>.onrender.com`; add the Pages URL to `CORS_ORIGINS` |

Migrations run automatically on container start. Render's free plan sleeps when idle, so the first request after a pause takes a little longer.

## Security model

User code is untrusted. It only ever runs inside a sandbox:

- **docker** backend: `--network none`, all capabilities dropped, `no-new-privileges`, memory and PID limits, optional gVisor (`SANDBOX_DOCKER_RUNTIME=runsc`).
- **local** backend: scrubbed environment, its own process group killed on timeout, rlimits. In production it is **refused** unless commands drop to an unprivileged user (`SANDBOX_RUN_AS_USER`, set by the Dockerfile) so user code cannot read the server's environment or other jobs' artifacts. Network is not blocked in this mode, so for public traffic at scale prefer the docker backend or a microVM provider.

Secrets found in a repo are masked in every log, prompt, patch and PR, moved to environment variables, and listed in the PR so they can be rotated. Repo2Prod pushes a branch and opens a PR; it never pushes to your default branch.

## Configuration

Everything is an environment variable; see [`.env.example`](.env.example) for the full list with comments. The important ones: `DATABASE_URL`, `CORS_ORIGINS`, `SANDBOX_BACKEND`, `ANTHROPIC_API_KEY`, and either `GITHUB_APP_ID` + `GITHUB_APP_PRIVATE_KEY` or `GITHUB_TOKEN` for opening pull requests. Without GitHub credentials you still get the patch and the zip.

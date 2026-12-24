# Contributing to Repo2Prod

Thanks for wanting to help. This page covers how to run the project, what CI checks, and how to
send a change that can be merged without a round of questions.

Repo2Prod is a personal project of [@riteshsah235](https://github.com/riteshsah235). The licence
is all rights reserved, so it is not open source: you can read and fork it, and by opening a pull
request you agree that your contribution can be shipped under that licence.

## Stuck? Ask

You do not have to know what is wrong before you write. If a run does something you cannot
explain, or you want to change something but do not know where it lives, ask first.

- **A bug, or a question:** open an issue with the [bug report form](.github/ISSUE_TEMPLATE/bug_report.yml),
  or reach Ritesh on GitHub at [@riteshsah235](https://github.com/riteshsah235). A run ID and a
  request ID are enough for most reports.
- **An idea:** use the [feature request form](.github/ISSUE_TEMPLATE/feature_request.yml).
- **A fix:** fork the repository, change it, run the tests below, and open a pull request.

GitHub is the only place to reach him on purpose: there is no email address or phone number here.

## What helps most

- A repository that fails, or ends as Draft for a reason the run page does not explain.
- A message that confused you, quoted exactly as it appears.
- A screen that breaks on your phone, with a screenshot.
- A language with no adapter yet, or one that used to work and stopped.
- Documentation that was wrong or missing.

Open an issue before you write a large change, so two people do not build the same thing. Small
fixes can go straight to a pull request.

## Run it locally

Prerequisites: Python 3.12+, [uv](https://docs.astral.sh/uv/), Node.js 22+ and git. To work on
the Go, Java, Rust, PHP or Ruby adapters, install that toolchain too.

```bash
git clone https://github.com/<your-username>/Repo2Prod.git
cd Repo2Prod
git remote add upstream https://github.com/riteshsah235/Repo2Prod.git
make install                  # backend (uv sync --group dev --all-extras) and frontend (npm ci)
cp .env.example .env          # optional: every value has a working default
make api                      # API and worker on http://localhost:8000, docs at /api/docs
make web                      # UI on http://localhost:5173
```

Two settings change what you can do locally:

- `ALLOW_LOCAL_REPOS=true` lets you paste a local path instead of a GitHub URL. `make demo`
  writes eleven demo repositories and prints their paths.
- `SANDBOX_ALLOW_WEAK_ISOLATION=true` is for a machine without Linux namespaces. Do not copy it
  into anything that runs other people's code.

Nothing needs a paid account. `docker compose up --build` runs the production-like stack with
Postgres and a separate worker.

## Before you open a pull request

```bash
make lint           # ruff check and format check, backend
make test-backend   # pytest
make test-frontend  # vitest
make test           # lint plus both suites, the fast gate
```

`make e2e` runs Playwright on five screen sizes. It needs the API on `:8000` started with
`ALLOW_LOCAL_REPOS=true` and the demo repositories created, plus `npm run preview` on `:4173`:

```bash
make demo
ALLOW_LOCAL_REPOS=true make api                   # terminal 1
cd frontend && npm run build && npm run preview   # terminal 2
make e2e
```

CI runs the same suites on every push and pull request, plus a build of the production image, a
check that the image carries every toolchain, the sandbox self-test in three isolation modes, and
the security workflow (gitleaks over the full history, bandit, pip-audit, npm audit). A pull
request that fails any of these is not merged.

Style: `ruff` with a 100 character line limit on the backend; Vue 3 with `script setup` and
Tailwind classes on the frontend. No new runtime dependency without a reason in the pull request.

## Branch and commit

```bash
git checkout -b fix/clone-timeout-message
git commit -m "Explain the clone timeout instead of failing silently"
```

- One change per pull request. A bug fix plus a module rename is two pull requests.
- Write commit subjects in the imperative: "Add", "Fix", "Remove". The body says why.
- Rebase on `upstream/main` before you open the pull request.
- Keep the tests with the change they cover.

## What must never be in a pull request

- An API key, token, password, private key or `.env` file, in a file, a test fixture, a log or a
  commit message. The security workflow scans the full history and will fail.
- A change that weakens a sandbox default, adds a `noqa` around a security rule, or disables a
  test to make CI pass. Open an issue instead and say what you hit.

If you commit a real key by mistake, revoke it first, then say so in the pull request.

## Adding a language

1. `backend/app/adapters/<language>/` with an adapter that subclasses the shared base and returns
   the generated files.
2. Register it in `backend/app/adapters/base.py` so it appears in `/api/v1/meta` and the language
   list.
3. Add a sample repository to `backend/tests/sample_repos.py` and a case to
   `backend/tests/test_languages.py`, so its generated files are checked.
4. If the language needs a toolchain, add it to the `Dockerfile` and to the image checks in
   `.github/workflows/ci.yml`, then add real repositories to `backend/benchmark/repos.txt`.
5. Update the language table in `README.md` and the `languages` list in
   `frontend/src/views/HomeView.vue`.

An adapter that has not been measured on real repositories stays `beta` in the README.

## Reporting a bug well

The bug form asks for:

- What you pasted, what you expected, and what happened instead.
- The run ID from the run page URL, `/runs/<id>`.
- The request ID (`X-Request-ID`) from a server error, if there was one.
- Whether it happened on the live site or on your own machine, and on which browser or phone.

Do not paste a private repository URL, a token, or the contents of a `.env` file.

## Security problems

Do not open a public issue with the details. Use the repository's **Security** tab and its
"Report a vulnerability" form when it is available. If it is not, open an issue that says only
that you have a security report and how to reach you, with no details, and a maintainer will
follow up.

## Review

A maintainer reads every pull request. Expect questions about tests, and about the sandbox if
your change touches how repository code runs. Merges are squash merges, so the pull request title
becomes the commit subject.

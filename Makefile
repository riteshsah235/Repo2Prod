# Common tasks. Run `make help` for the list.
.PHONY: help install api web test test-backend test-frontend e2e lint format build docker demo

help:
	@grep -E '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

install: ## Install backend and frontend dependencies
	cd backend && uv sync --group dev --all-extras
	cd frontend && npm ci

api: ## Run the API with the embedded worker on :8000
	cd backend && uv run uvicorn app.main:app --reload --port 8000

web: ## Run the Vite dev server on :5173 (proxies /api to :8000)
	cd frontend && npm run dev

demo: ## Create local demo repos (start the API with ALLOW_LOCAL_REPOS=true to use them)
	cd backend && uv run python scripts/make_demo_repos.py

lint: ## Lint and format-check everything
	cd backend && uv run ruff check app tests migrations scripts && uv run ruff format --check app tests migrations scripts

format: ## Auto-format the backend
	cd backend && uv run ruff check --fix app tests migrations scripts && uv run ruff format app tests migrations scripts

test-backend: ## Backend unit, API and end-to-end pipeline tests
	cd backend && uv run pytest

test-frontend: ## Frontend unit tests
	cd frontend && npm test

test: lint test-backend test-frontend ## All fast checks

e2e: ## Playwright on phone, tablet, laptop and desktop (API on :8000 and preview on :4173 must be running)
	cd frontend && npm run build && npx playwright test

build: ## Production frontend build
	cd frontend && npm run build

docker: ## Build and run the single-container image on :8000
	docker build -t repo2prod . && docker run --rm -p 8000:8000 -v repo2prod-data:/data repo2prod

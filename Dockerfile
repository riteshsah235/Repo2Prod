# One image for the whole app: the Vue build is served by FastAPI, and the job worker runs
# inside the API process (EMBEDDED_WORKER=true), so it fits a single free Render service.

# ---- 1. Build the frontend -------------------------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- 2. Python runtime -----------------------------------------------------------------
FROM python:3.13-slim AS runtime
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /uvx /usr/local/bin/

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --create-home --home-dir /var/lib/sandbox --shell /usr/sbin/nologin sandbox

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --extra postgres --extra github-app --extra llm

COPY backend/ ./
COPY --from=web /web/dist /app/static
COPY deploy/entrypoint.sh /usr/local/bin/entrypoint.sh

# The server runs as root only so that it can drop every sandboxed command to the
# unprivileged "sandbox" user (see app/sandbox/local.py). User code never runs as root.
ENV ENVIRONMENT=production \
    STATIC_DIR=/app/static \
    DATA_DIR=/data \
    DATABASE_URL=sqlite:////data/db/repo2prod.db \
    SANDBOX_BACKEND=local \
    SANDBOX_RUN_AS_USER=sandbox \
    EMBEDDED_WORKER=true \
    PORT=8000

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/v1/health',timeout=4)"
ENTRYPOINT ["entrypoint.sh"]
CMD ["api"]

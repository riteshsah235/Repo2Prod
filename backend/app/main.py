"""FastAPI application factory."""

from __future__ import annotations

import logging
import os
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import auth, jobs, mcp, meta, webhooks
from app.config import Settings, get_settings
from app.db import init_db, run_migrations

logger = logging.getLogger("repo2prod")
BODY_LIMIT = 1024 * 1024
WEBHOOK_BODY_LIMIT = 26 * 1024 * 1024
REQUEST_ID = re.compile(r"[A-Za-z0-9-]{8,64}")
# The SPA needs no inline scripts and talks only to its own origin. Inline styles stay
# allowed (Vue style bindings); images may come from GitHub avatars and badges over HTTPS.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https:; font-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"


def create_app(settings: Settings | None = None, *, start_worker: bool | None = None) -> FastAPI:
    settings = settings or get_settings()
    run_worker = settings.embedded_worker if start_worker is None else start_worker

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        if os.environ.get("MIGRATE_ON_START") == "1":
            run_migrations()
        init_db()
        worker = None
        if run_worker:
            from app.worker import Worker

            worker = Worker(settings)
            worker.start_background()
            logger.info("embedded worker %s started", worker.worker_id)
        yield
        if worker is not None:
            worker.stop()

    app = FastAPI(
        title="Repo2Prod API",
        version=__version__,
        description="Turn any messy prototype into a tested, production-ready service.",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "Last-Event-ID"],
        max_age=600,
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        # Refuse oversized bodies before reading them (GitHub webhooks can be up to 25 MB).
        limit = (
            WEBHOOK_BODY_LIMIT if request.url.path.startswith("/api/v1/webhooks") else BODY_LIMIT
        )
        length = request.headers.get("content-length")
        if length is not None and (not length.isdigit() or int(length) > limit):
            return JSONResponse(status_code=413, content={"detail": "Request body too large"})
        request_id = request.headers.get("x-request-id", "")
        if not REQUEST_ID.fullmatch(request_id):
            request_id = uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        response = await call_next(request)
        headers = response.headers
        headers.setdefault("X-Request-ID", request_id)
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if not request.url.path.startswith("/api/docs"):  # Swagger UI loads from a CDN
            headers.setdefault("Content-Security-Policy", CSP)
        if settings.environment == "production":
            headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if request.url.path.startswith("/api/"):
            headers.setdefault("Cache-Control", "no-store")
        elif request.url.path.startswith("/assets/"):
            # Vite puts a content hash in every asset name, so a cached copy never goes stale.
            headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
        elif "text/html" in headers.get("content-type", ""):
            headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "") or uuid.uuid4().hex[:16]
        logger.exception("unhandled error (request %s)", request_id, exc_info=exc)
        return JSONResponse(
            status_code=500,
            content={
                "detail": "Internal server error. Please try again; if it keeps happening, "
                f"report reference {request_id}.",
                "request_id": request_id,
            },
            headers={"X-Request-ID": request_id},
        )

    for router in (meta.router, auth.router, jobs.router, webhooks.router, mcp.router):
        app.include_router(router, prefix="/api/v1")

    static = settings.static_dir
    if static and Path(static).is_dir():
        index = Path(static) / "index.html"
        app.mount("/assets", StaticFiles(directory=Path(static) / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            candidate = (Path(static) / path).resolve()
            if path and candidate.is_file() and Path(static).resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(index)

    return app


app = create_app()

"""Job worker: claims queued jobs from the database and runs them.

Runs embedded in the API process (one free container) or standalone:
    python -m app.worker

A standalone worker can listen for wake-up calls from the API (WORKER_WAKE_PORT). Between
jobs it then sleeps instead of polling the database every second, which lets a serverless
Postgres such as Neon suspend while nobody is using the site.
"""

from __future__ import annotations

import hmac
import logging
import os
import shutil
import signal
import socket
import threading
import time
import uuid
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from sqlalchemy import delete, select

from app.config import Settings, get_settings
from app.db import init_db, session_scope
from app.models import Job, utcnow
from app.pipeline.runner import run_job
from app.queue import DatabaseQueue

logger = logging.getLogger("repo2prod.worker")
STALE_AFTER_SECONDS = 120
BUSY_WINDOW_SECONDS = 120  # keep polling quickly this long after the last job or wake-up


class Worker:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.queue = DatabaseQueue(is_sqlite=self.settings.is_sqlite)
        self.worker_id = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._last_maintenance = 0.0
        self._last_active = time.monotonic()
        self._wake = threading.Event()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def maintenance(self) -> None:
        reaped = self.queue.reap_stale(STALE_AFTER_SECONDS)
        if reaped:
            logger.warning("marked %d abandoned jobs as failed", len(reaped))
        cutoff = utcnow() - timedelta(days=self.settings.artifact_retention_days)
        with session_scope() as session:
            old = session.scalars(select(Job.id).where(Job.finished_at < cutoff)).all()
            for job_id in old:  # artifacts saved on disk before v0.5.0
                shutil.rmtree(self.settings.artifacts_dir / job_id, ignore_errors=True)
            if old:
                session.execute(delete(Job).where(Job.id.in_(old)))

    def run_once(self) -> bool:
        """Claim and run one job synchronously. Returns False when the queue is empty."""
        job_id = self.queue.claim(self.worker_id)
        if job_id is None:
            return False
        logger.info("running job %s", job_id)
        run_job(job_id, self.worker_id, self.settings)
        return True

    def wake(self) -> None:
        self._last_active = time.monotonic()
        self._wake.set()

    def _idle_wait(self) -> None:
        settings = self.settings
        busy = time.monotonic() - self._last_active < BUSY_WINDOW_SECONDS
        if not settings.worker_wake_port or busy:
            self._stop.wait(settings.worker_poll_seconds)
            return
        self._wake.wait(settings.worker_idle_poll_seconds)
        self._wake.clear()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if time.monotonic() - self._last_maintenance > 60:
                    self._last_maintenance = time.monotonic()
                    self.maintenance()
                if self.run_once():
                    self._last_active = time.monotonic()
                else:
                    self._idle_wait()
            except Exception:
                logger.exception("worker loop error")
                self._stop.wait(5)

    def serve_wake(self) -> ThreadingHTTPServer | None:
        """POST /wake with header X-Repo2Prod-Wake: <WORKER_WAKE_SECRET> wakes the worker."""
        port, secret = self.settings.worker_wake_port, self.settings.worker_wake_secret
        if not port:
            return None
        if not secret:
            raise RuntimeError("WORKER_WAKE_PORT needs WORKER_WAKE_SECRET")
        worker = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                given = self.headers.get("X-Repo2Prod-Wake", "")
                ok = self.path == "/wake" and hmac.compare_digest(given, secret)
                if ok:
                    worker.wake()
                self.send_response(204 if ok else 403)
                self.end_headers()

            def do_GET(self) -> None:
                self.send_response(200 if self.path == "/health" else 404)
                self.end_headers()

            def log_message(self, *args) -> None:
                return

        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)  # noqa: S104 - the wake port
        threading.Thread(target=server.serve_forever, name="r2p-wake", daemon=True).start()
        logger.info("listening for wake-up calls on port %d", port)
        return server

    def start_background(self) -> None:
        for i in range(max(1, self.settings.worker_concurrency)):
            thread = threading.Thread(target=self._loop, name=f"r2p-worker-{i}", daemon=True)
            thread.start()
            self._threads.append(thread)

    def join(self, timeout: float | None = None) -> None:
        for thread in self._threads:
            thread.join(timeout)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    init_db()
    worker = Worker()
    server = worker.serve_wake()

    signal.signal(signal.SIGTERM, lambda *_: worker.stop())
    signal.signal(signal.SIGINT, lambda *_: worker.stop())
    worker.start_background()
    logger.info("worker %s started", worker.worker_id)
    while not worker._stop.is_set():
        time.sleep(0.5)
    if server is not None:
        server.shutdown()
    worker.join(timeout=30)


if __name__ == "__main__":
    main()

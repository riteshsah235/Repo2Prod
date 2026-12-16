"""Job worker: claims queued jobs from the database and runs them.

Runs embedded in the API process (one free container) or standalone:
    python -m app.worker

A standalone worker can listen for wake-up calls from the API (WORKER_WAKE_PORT). Between
jobs it then sleeps instead of polling the database every second, which lets a serverless
Postgres such as Neon suspend while nobody is using the site.
"""

from __future__ import annotations

import contextlib
import hmac
import logging
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from sqlalchemy import delete, select

from app.config import Settings, get_settings
from app.db import init_db, session_scope
from app.events import emit
from app.models import ACTIVE_STATUSES, Job, JobStatus, utcnow
from app.pipeline.runner import run_job
from app.queue import DatabaseQueue

logger = logging.getLogger("repo2prod.worker")
STALE_AFTER_SECONDS = 120
# The last line of a Python traceback: "KeyError: 'x'", "sqlite3.OperationalError: ..."
CRASH_LINE = re.compile(r"^[A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt)\b(?::|$)")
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
        if self.settings.job_isolation == "thread":
            run_job(job_id, self.worker_id, self.settings)
        else:
            self._run_in_child(job_id)
        return True

    def _run_in_child(self, job_id: str) -> None:
        """Run the job in its own process and make sure it always ends in a final state."""
        settings = self.settings
        backend_root = Path(__file__).resolve().parents[1]
        proc = subprocess.Popen(
            [sys.executable, "-m", "app.pipeline.child", job_id, self.worker_id],
            cwd=backend_root,
            env={**os.environ, "PYTHONPATH": str(backend_root)},
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        # The child's log lines go to this server's log; the tail explains a crash.
        tail: deque[str] = deque(maxlen=60)

        def relay() -> None:
            assert proc.stderr is not None
            for raw in proc.stderr:
                line = raw.decode(errors="replace").rstrip()
                tail.append(line)
                logger.info("[job %s] %s", job_id[:8], line)

        reader = threading.Thread(target=relay, name=f"r2p-job-log-{job_id[:8]}", daemon=True)
        reader.start()
        # The runner checks the budget between stages; this is the hard stop for a stage
        # that never returns.
        deadline = time.monotonic() + settings.job_timeout_seconds + 300
        reason = None
        while True:
            try:
                proc.wait(timeout=2)
                break
            except subprocess.TimeoutExpired:
                pass
            if self._stop.is_set():
                reason = "The server restarted while the job was running. Please run it again."
            elif time.monotonic() > deadline:
                minutes = settings.job_timeout_seconds // 60
                reason = (
                    f"The job ran longer than the {minutes}-minute limit and was stopped. "
                    "Large monorepos can take long: try a branch or a smaller repository."
                )
            if reason:
                _terminate(proc)
                break
        reader.join(timeout=5)
        self._finalize_child(job_id, proc.returncode, reason, list(tail))

    def _finalize_child(
        self,
        job_id: str,
        returncode: int | None,
        reason: str | None,
        tail: list[str] | None = None,
    ) -> None:
        with session_scope() as session:
            job = session.get(Job, job_id)
            if job is None or job.status not in ACTIVE_STATUSES:
                return  # the job recorded its own result
            if reason is None:
                if returncode in (-signal.SIGKILL, 137):
                    reason = (
                        "The job ran out of memory and was stopped (the website itself is fine). "
                        "Very large repositories need a worker with more memory: "
                        "see docs/WORKER.md."
                    )
                else:
                    crash = next(
                        (ln.strip() for ln in reversed(tail or []) if CRASH_LINE.match(ln)), ""
                    )
                    detail = f": {crash[:200]}" if crash else ""
                    reason = (
                        f"The job process stopped unexpectedly (exit code {returncode}{detail}). "
                        "Please run it again; if it keeps happening, "
                        "open an issue with this job ID."
                    )
            stage = job.status.value
            job.status = JobStatus.FAILED
            job.error_summary = reason
            job.finished_at = utcnow()
        logger.warning("job %s ended without a result: %s", job_id, reason)
        emit(
            job_id,
            "FAILED",
            reason,
            kind="done",
            level="error",
            data={"status": "FAILED", "outcome": None, "stage": stage},
        )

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


def _terminate(proc: subprocess.Popen) -> None:
    """SIGTERM the job's process group, then SIGKILL whatever is left after 15 seconds."""
    for sig, wait in ((signal.SIGTERM, 15), (signal.SIGKILL, 5)):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, sig)
        try:
            proc.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue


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

"""Job worker: claims queued jobs from the database and runs them.

Runs embedded in the API process (one free container) or standalone:
    python -m app.worker
"""

from __future__ import annotations

import logging
import os
import shutil
import signal
import socket
import threading
import time
import uuid
from datetime import timedelta

from sqlalchemy import delete, select

from app.config import Settings, get_settings
from app.db import init_db, session_scope
from app.models import Job, utcnow
from app.pipeline.runner import run_job
from app.queue import DatabaseQueue

logger = logging.getLogger("repo2prod.worker")
STALE_AFTER_SECONDS = 120


class Worker:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.queue = DatabaseQueue(is_sqlite=self.settings.is_sqlite)
        self.worker_id = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._last_maintenance = 0.0

    def stop(self) -> None:
        self._stop.set()

    def maintenance(self) -> None:
        reaped = self.queue.reap_stale(STALE_AFTER_SECONDS)
        if reaped:
            logger.warning("marked %d abandoned jobs as failed", len(reaped))
        cutoff = utcnow() - timedelta(days=self.settings.artifact_retention_days)
        with session_scope() as session:
            old = session.scalars(select(Job.id).where(Job.finished_at < cutoff)).all()
            for job_id in old:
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

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if time.monotonic() - self._last_maintenance > 60:
                    self._last_maintenance = time.monotonic()
                    self.maintenance()
                if not self.run_once():
                    self._stop.wait(self.settings.worker_poll_seconds)
            except Exception:
                logger.exception("worker loop error")
                self._stop.wait(5)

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
    signal.signal(signal.SIGTERM, lambda *_: worker.stop())
    signal.signal(signal.SIGINT, lambda *_: worker.stop())
    worker.start_background()
    logger.info("worker %s started", worker.worker_id)
    while not worker._stop.is_set():
        time.sleep(0.5)
    worker.join(timeout=30)


if __name__ == "__main__":
    main()

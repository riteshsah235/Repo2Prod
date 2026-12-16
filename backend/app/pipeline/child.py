"""Run one job in its own process: ``python -m app.pipeline.child <job_id> <worker_id>``.

The worker starts this for every job (JOB_ISOLATION=process). The job's CPU-heavy Python
work (walking and scanning big repositories) then never competes with the API for the
interpreter lock, and running out of memory kills this process, not the website.
"""

from __future__ import annotations

import contextlib
import logging
import os
import signal
import sys

from app.config import get_settings
from app.pipeline.runner import run_job


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m app.pipeline.child <job_id> <worker_id>", file=sys.stderr)
        return 2
    job_id, worker_id = argv
    settings = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if settings.job_nice > 0:
        with contextlib.suppress(OSError):
            os.nice(settings.job_nice)
    # SIGTERM from the worker (shutdown or hard timeout) unwinds through the runner's
    # finally block, so the workspace is still cleaned up.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    run_job(job_id, worker_id, settings)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

"""Tell a standalone worker that a job is waiting (see WORKER_WAKE_URL in app/config.py)."""

from __future__ import annotations

import logging
import urllib.request

from app.config import get_settings

logger = logging.getLogger("repo2prod.wake")


def wake_worker() -> None:
    settings = get_settings()
    if not settings.worker_wake_url:
        return
    request = urllib.request.Request(  # noqa: S310 - the operator's own worker URL
        settings.worker_wake_url,
        method="POST",
        headers={"X-Repo2Prod-Wake": settings.worker_wake_secret or ""},
    )
    try:
        with urllib.request.urlopen(request, timeout=5):  # noqa: S310
            pass
    except Exception as exc:  # the worker's slow poll still picks the job up
        logger.warning("could not wake the worker: %s", exc)

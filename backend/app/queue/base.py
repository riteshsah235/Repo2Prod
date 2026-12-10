from __future__ import annotations

from typing import Protocol


class JobQueue(Protocol):
    def claim(self, worker_id: str) -> str | None:
        """Atomically claim the oldest queued job and return its id."""

    def heartbeat(self, job_id: str, worker_id: str) -> None:
        """Extend the claim so the reaper does not consider the job abandoned."""

    def reap_stale(self, stale_after_seconds: int) -> list[str]:
        """Fail jobs whose worker stopped sending heartbeats; return their ids."""

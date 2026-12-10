"""Job queue behind a small interface so Celery/Redis can replace it when scale needs it."""

from app.queue.base import JobQueue
from app.queue.db_queue import DatabaseQueue

__all__ = ["DatabaseQueue", "JobQueue"]

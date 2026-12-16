"""Ordered, replayable job events. The worker writes rows; the API streams them over SSE."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import func, select

from app.db import session_scope
from app.models import Job, JobEvent

MAX_MESSAGE_CHARS = 4000
# When each job last wrote an event in this process (monotonic seconds). The runner uses it
# to post a "still working" line when a long step has been quiet, so a run never looks frozen.
_last_emit: dict[str, float] = {}


def seconds_since_last_event(job_id: str) -> float:
    last = _last_emit.get(job_id)
    return float("inf") if last is None else time.monotonic() - last


def emit(
    job_id: str,
    stage: str,
    message: str,
    *,
    kind: str = "log",
    level: str = "info",
    data: dict[str, Any] | None = None,
) -> int:
    """Append one event and return its sequence number."""
    if len(message) > MAX_MESSAGE_CHARS:
        message = message[: MAX_MESSAGE_CHARS - 20] + "\n… (truncated)"
    _last_emit[job_id] = time.monotonic()
    with session_scope() as session:
        last = session.scalar(select(func.max(JobEvent.seq)).where(JobEvent.job_id == job_id))
        seq = (last or 0) + 1
        session.add(
            JobEvent(
                job_id=job_id,
                seq=seq,
                kind=kind,
                stage=stage,
                level=level,
                message=message,
                data=data,
            )
        )
    return seq


def emit_in_session(
    session,
    job_id: str,
    stage: str,
    message: str,
    *,
    kind: str = "log",
    level: str = "info",
    data: dict[str, Any] | None = None,
) -> None:
    """Append an event inside the caller's transaction (API side)."""
    last = session.scalar(select(func.max(JobEvent.seq)).where(JobEvent.job_id == job_id))
    session.add(
        JobEvent(
            job_id=job_id,
            seq=(last or 0) + 1,
            kind=kind,
            stage=stage,
            level=level,
            message=message,
            data=data,
        )
    )
    session.flush()


def serialize(event: JobEvent) -> dict[str, Any]:
    return {
        "seq": event.seq,
        "kind": event.kind,
        "stage": event.stage,
        "level": event.level,
        "message": event.message,
        "data": event.data,
        "at": event.created_at.isoformat() if event.created_at else None,
    }


def fetch_after(job_id: str, after_seq: int, limit: int = 500) -> tuple[list[dict], str | None]:
    """Return events with seq > after_seq and the job's current status."""
    with session_scope() as session:
        rows = session.scalars(
            select(JobEvent)
            .where(JobEvent.job_id == job_id, JobEvent.seq > after_seq)
            .order_by(JobEvent.seq)
            .limit(limit)
        ).all()
        status = session.scalar(select(Job.status).where(Job.id == job_id))
        return [serialize(r) for r in rows], (status.value if status else None)


def format_sse(event: dict[str, Any]) -> str:
    payload = json.dumps(event, separators=(",", ":"))
    return f"id: {event['seq']}\nevent: {event['kind']}\ndata: {payload}\n\n"


async def stream(
    job_id: str, last_event_id: int, *, poll_seconds: float = 0.5, heartbeat_seconds: float = 15
) -> AsyncIterator[str]:
    """Yield SSE frames, replaying everything after last_event_id, until the job ends."""
    cursor = last_event_id
    idle = 0.0
    yield "retry: 2000\n\n"
    while True:
        events, status = await asyncio.to_thread(fetch_after, job_id, cursor)
        for event in events:
            cursor = event["seq"]
            yield format_sse(event)
        if events:
            idle = 0.0
        terminal = status in {"COMPLETED", "NEEDS_REVIEW", "FAILED", "CANCELLED", None}
        if terminal and not events:
            yield f"event: end\ndata: {json.dumps({'status': status})}\n\n"
            return
        await asyncio.sleep(poll_seconds)
        idle += poll_seconds
        if idle >= heartbeat_seconds:
            idle = 0.0
            yield ": keep-alive\n\n"

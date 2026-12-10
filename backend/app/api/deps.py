from __future__ import annotations

from fastapi import Request

from app.config import get_settings
from app.security import SlidingWindowLimiter

guest_limiter = SlidingWindowLimiter(
    limit=get_settings().guest_signups_per_hour, window_seconds=3600
)
create_limiter = SlidingWindowLimiter(limit=20, window_seconds=60)


def client_ip(request: Request) -> str:
    # Render and Cloudflare put the real client first in X-Forwarded-For.
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"

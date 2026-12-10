"""GitHub App webhooks. Every delivery is signature-checked before it is parsed."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Header, HTTPException, Request, status

from app.config import get_settings
from app.security import verify_github_signature

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
logger = logging.getLogger(__name__)
HANDLED = {
    "ping",
    "installation",
    "installation_repositories",
    "issue_comment",
    "pull_request_review_comment",
}


@router.post("/github")
async def github_webhook(
    request: Request,
    x_github_event: str = Header(default=""),
    x_hub_signature_256: str | None = Header(default=None),
) -> dict:
    secret = get_settings().github_webhook_secret
    if secret is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Webhooks are not configured")
    body = await request.body()
    if not verify_github_signature(secret.get_secret_value(), body, x_hub_signature_256):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad signature")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid JSON") from exc
    if x_github_event not in HANDLED:
        return {"acknowledged": True, "handled": False}
    # Installation events need no action: tokens are minted per job, never stored.
    # PR comment re-runs (beta) will enqueue a job for the affected node here.
    logger.info("github event %s action=%s", x_github_event, payload.get("action"))
    return {"acknowledged": True, "handled": True}

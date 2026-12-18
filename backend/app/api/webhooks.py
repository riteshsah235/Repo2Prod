"""GitHub App webhooks. Every delivery is signature-checked before it is parsed.

Pull request comments drive re-runs: a maintainer comments `/repo2prod rerun` on a pull request
that Repo2Prod opened, and a new run of the same repository is queued for the user who
started the original one. Anyone else's comment is ignored, so strangers cannot spend
somebody's runs.
"""

from __future__ import annotations

import json
import logging
import re

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, status

from app.config import get_settings
from app.db import session_scope
from app.integrations.github import GitHubClient
from app.models import Job
from app.security import verify_github_signature
from app.worker_wake import wake_worker

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
logger = logging.getLogger(__name__)
HANDLED = {
    "ping",
    "installation",
    "installation_repositories",
    "issue_comment",
    "pull_request_review_comment",
}
COMMAND = re.compile(
    r"^\s*[/@]repo2prod\s+(rerun|re-run|retry|help)\b", re.IGNORECASE | re.MULTILINE
)
JOB_MARKER = re.compile(r"<!-- repo2prod:job=([0-9a-f-]{36}) -->")
MAINTAINERS = {"OWNER", "MEMBER", "COLLABORATOR"}
HELP = (
    "**Repo2Prod commands** (maintainers only)\n\n"
    "- `/repo2prod rerun`: run Repo2Prod on this repository again; the result opens as a new "
    "pull request\n"
    "- `/repo2prod help`: show this message"
)


def _reply(full_name: str, number: int, body: str) -> None:
    """Best effort: a refused comment must never fail the webhook delivery."""
    github = GitHubClient(get_settings())
    try:
        token = github.token_for(full_name) if github.configured else None
        if token:
            github.comment(token, full_name, number, body + "\n\n<sub>Repo2Prod</sub>")
    except Exception as exc:
        logger.warning("could not comment on %s#%s: %s", full_name, number, exc)


def handle_comment(payload: dict, request: Request, background: BackgroundTasks) -> dict:
    """Return what was done, for the delivery log and the tests."""
    if payload.get("action") != "created":
        return {"command": None}
    comment = payload.get("comment") or {}
    pull = payload.get("pull_request") or payload.get("issue") or {}
    if "pull_request" not in payload and not pull.get("pull_request"):
        return {"command": None}  # a plain issue, not a pull request
    match = COMMAND.search(comment.get("body") or "")
    marker = JOB_MARKER.search(pull.get("body") or "")
    if not match or not marker:
        return {"command": None}
    full_name = (payload.get("repository") or {}).get("full_name", "")
    number = int(pull.get("number") or 0)
    login = (comment.get("user") or {}).get("login", "someone")
    if comment.get("author_association") not in MAINTAINERS:
        return {"command": "ignored", "reason": "not a maintainer"}
    if match.group(1).lower() == "help":
        background.add_task(_reply, full_name, number, HELP)
        return {"command": "help"}

    from app.api.jobs import rerun_job  # late import: jobs imports this package's siblings

    with session_scope() as db:
        old = db.get(Job, marker.group(1))
        if old is None or old.repo_full_name.lower() != full_name.lower():
            return {"command": "ignored", "reason": "unknown run"}
        try:
            job = rerun_job(db, old, f"Re-run requested by @{login} on pull request #{number}.")
        except HTTPException as exc:
            background.add_task(
                _reply, full_name, number, f"Could not start a re-run: {exc.detail}"
            )
            return {"command": "rerun", "error": exc.detail}
        job_id = job.id
    from app.api.auth import public_base

    background.add_task(wake_worker)
    background.add_task(
        _reply,
        full_name,
        number,
        f"Re-run started for @{login}. Follow it at {public_base(request)}/runs/{job_id}; "
        "the result opens as a new pull request.",
    )
    return {"command": "rerun", "job_id": job_id}


@router.post("/github")
async def github_webhook(
    request: Request,
    background: BackgroundTasks,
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
    logger.info("github event %s action=%s", x_github_event, payload.get("action"))
    # Installation events need no action: tokens are minted per job, never stored.
    if x_github_event in {"issue_comment", "pull_request_review_comment"}:
        result = handle_comment(payload, request, background)
        return {"acknowledged": True, "handled": True, **result}
    return {"acknowledged": True, "handled": True}

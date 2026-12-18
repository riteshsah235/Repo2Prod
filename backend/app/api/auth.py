"""Guest sessions (no sign-up needed to try it) and Sign in with GitHub.

Signing in attaches a GitHub account to the browser's guest user, so its runs stay. If that
GitHub account already has a Repo2Prod user (another browser), the guest's runs move to it and
this browser's token takes over that user: the other browser then starts a fresh guest session.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from datetime import timedelta
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import client_ip, guest_limiter
from app.config import get_settings
from app.db import get_db
from app.models import Job, User, utcnow
from app.schemas import GuestSession, Me
from app.security import current_user, hash_token, new_token

router = APIRouter(prefix="/auth", tags=["auth"])
logger = logging.getLogger(__name__)
STATE_TTL_SECONDS = 600


@router.post("/guest", response_model=GuestSession, status_code=status.HTTP_201_CREATED)
def create_guest(request: Request, db: Session = Depends(get_db, scope="function")) -> GuestSession:
    if not guest_limiter.allow(client_ip(request)):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many new sessions; try later")
    token = new_token()
    user = User(token_hash=hash_token(token), plan="free")
    db.add(user)
    db.flush()
    return GuestSession(token=token, user_id=user.id, plan=user.plan)


def runs_today(db: Session, user_id: str) -> int:
    since = utcnow() - timedelta(days=1)
    return (
        db.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.user_id == user_id, Job.created_at >= since)
        )
        or 0
    )


def daily_limit(user: User) -> int:
    """Signed-in (GitHub) users get a bigger free allowance than anonymous guests."""
    settings = get_settings()
    if user.plan != "free":
        return 10_000
    return settings.signed_in_daily_runs if user.github_id else settings.free_daily_runs


@router.get("/me", response_model=Me)
def me(user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")) -> Me:
    return Me(
        user_id=user.id,
        plan=user.plan,
        github_login=user.github_login,
        runs_today=runs_today(db, user.id),
        daily_limit=daily_limit(user),
        github_signin=get_settings().github_signin,
    )


def public_base(request: Request) -> str:
    """The site's own origin, for links GitHub sends people back to."""
    configured = get_settings().public_url.rstrip("/")
    return configured or str(request.base_url).rstrip("/")


def _sign(data: bytes) -> str:
    secret = get_settings().github_client_secret
    assert secret is not None
    return hmac.new(secret.get_secret_value().encode(), data, hashlib.sha256).hexdigest()


def make_state(user_id: str) -> str:
    """Signed, expiring state: ties the GitHub callback to the guest who asked to sign in,
    and stops another site from attaching its own GitHub account to this browser (CSRF)."""
    payload = json.dumps(
        {"u": user_id, "e": int(time.time()) + STATE_TTL_SECONDS, "n": secrets.token_hex(8)}
    ).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=") + "." + _sign(payload)


def read_state(state: str) -> str | None:
    try:
        raw, signature = state.rsplit(".", 1)
        payload = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except ValueError:
        return None
    if not hmac.compare_digest(_sign(payload), signature):
        return None
    data = json.loads(payload)
    return data["u"] if data.get("e", 0) >= time.time() else None


def github_identity(code: str, redirect_uri: str) -> tuple[int, str]:
    """Exchange the OAuth code for a user token, read who it belongs to, then forget it.
    The token is never stored: Repo2Prod only needs the account id and login."""
    s = get_settings()
    assert s.github_client_secret is not None
    with httpx.Client(timeout=15, headers={"Accept": "application/json"}) as http:
        resp = http.post(
            f"{s.github_web_url}/login/oauth/access_token",
            data={
                "client_id": s.github_client_id,
                "client_secret": s.github_client_secret.get_secret_value(),
                "code": code,
                "redirect_uri": redirect_uri,
            },
        )
        token = resp.json().get("access_token") if resp.status_code == 200 else None
        if not token:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "GitHub did not accept the sign-in")
        me = http.get(f"{s.github_api_url}/user", headers={"Authorization": f"Bearer {token}"})
        me.raise_for_status()
        return int(me.json()["id"]), str(me.json()["login"])


@router.post("/github/start")
def github_start(request: Request, user: User = Depends(current_user)) -> dict[str, str]:
    s = get_settings()
    if not s.github_signin:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "GitHub sign-in is not configured")
    query = urlencode(
        {
            "client_id": s.github_client_id,
            "redirect_uri": public_base(request) + "/api/v1/auth/github/callback",
            "state": make_state(user.id),
            "allow_signup": "true",
        }
    )
    return {"url": f"{s.github_web_url}/login/oauth/authorize?{query}"}


@router.get("/github/callback", include_in_schema=False)
def github_callback(
    request: Request,
    code: str = Query(default="", max_length=200),
    state: str = Query(default="", max_length=500),
    db: Session = Depends(get_db, scope="function"),
) -> RedirectResponse:
    base = public_base(request)
    if not get_settings().github_signin:
        return RedirectResponse(f"{base}/runs?signin=unavailable", status_code=303)
    user_id = read_state(state) if state else None
    guest = db.get(User, user_id) if user_id else None
    if guest is None or not code:
        return RedirectResponse(f"{base}/runs?signin=expired", status_code=303)
    try:
        github_id, login = github_identity(code, base + "/api/v1/auth/github/callback")
    except (HTTPException, httpx.HTTPError, KeyError, ValueError) as exc:
        logger.warning("GitHub sign-in failed: %s", exc)
        return RedirectResponse(f"{base}/runs?signin=failed", status_code=303)
    owner = db.scalar(select(User).where(User.github_id == github_id))
    if owner is not None and owner.id != guest.id:
        # The account already exists: bring this browser's runs along and hand it the token.
        db.execute(update(Job).where(Job.user_id == guest.id).values(user_id=owner.id))
        token_hash = guest.token_hash
        db.delete(guest)
        db.flush()
        owner.token_hash = token_hash
        guest = owner
    guest.github_id = github_id
    guest.github_login = login
    return RedirectResponse(f"{base}/runs?signin=ok", status_code=303)

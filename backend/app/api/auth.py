"""Guest sessions (no sign-up needed to try it). GitHub sign-in can attach to the same user."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import client_ip, guest_limiter
from app.config import get_settings
from app.db import get_db
from app.models import Job, User, utcnow
from app.schemas import GuestSession, Me
from app.security import current_user, hash_token, new_token

router = APIRouter(prefix="/auth", tags=["auth"])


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


@router.get("/me", response_model=Me)
def me(user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")) -> Me:
    return Me(
        user_id=user.id,
        plan=user.plan,
        github_login=user.github_login,
        runs_today=runs_today(db, user.id),
        daily_limit=get_settings().free_daily_runs,
    )

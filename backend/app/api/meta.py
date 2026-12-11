"""Public metadata: health, supported languages, limits, a shareable scorecard badge."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import __version__
from app.adapters.base import supported_languages
from app.config import get_settings
from app.db import get_db
from app.integrations.github import GitHubClient
from app.models import Job
from app.sandbox import sandbox_status
from app.schemas import Meta

router = APIRouter(tags=["meta"])


@router.get("/health")
def health(db: Session = Depends(get_db, scope="function")) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "version": __version__}


@router.get("/meta", response_model=Meta)
def meta() -> Meta:
    s = get_settings()
    # With a standalone worker, jobs never run here; the worker's self-test reports its sandbox.
    separate = {"worker": "separate", "ready": None}
    sandbox = sandbox_status(s) if s.embedded_worker else separate
    return Meta(
        version=__version__,
        languages=supported_languages(),
        limits={
            "max_repo_mb": s.max_repo_mb,
            "max_source_files": s.max_source_files,
            "job_timeout_seconds": s.job_timeout_seconds,
            "max_heal_attempts": s.max_heal_attempts,
            "free_daily_runs": s.free_daily_runs,
        },
        features={
            "llm": s.llm_enabled,
            "github": GitHubClient(s).configured,
            "sandbox": s.sandbox_backend,
            "sandbox_ready": sandbox["ready"],
            "local_repos": s.allow_local_repos,
        },
        sandbox={k: v for k, v in sandbox.items() if k != "reason" or v},
    )


BADGE = """<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="20" role="img" aria-label="repo2prod: {label}">
<rect width="{w}" height="20" rx="3" fill="#14110d"/><rect x="70" width="{rw}" height="20" rx="3" fill="{color}"/>
<g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11">
<text x="8" y="14">repo2prod</text><text x="78" y="14">{label}</text></g></svg>"""


@router.get("/badge/{job_id}.svg", include_in_schema=False)
def badge(job_id: str, db: Session = Depends(get_db, scope="function")) -> Response:
    job = db.get(Job, job_id)
    if job is None or job.outcome is None:
        label, color = "unknown", "#6b6359"
    elif job.outcome.value == "READY":
        cov = job.scorecard.coverage_after if job.scorecard else None
        label, color = ("verified" + (f" · {cov:.0f}% cov" if cov is not None else "")), "#0b8a5e"
    else:
        label, color = "needs review", "#b98400"
    rw = 16 + 7 * len(label)
    svg = BADGE.format(w=70 + rw, rw=rw, label=label, color=color)
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "max-age=300"})

"""Run small C#, Dart, Elixir and Scala projects through the real pipeline, as production does.

    python scripts/language_smoke.py [csharp-web csharp-lib dart elixir scala]

CI runs this inside the production image, where commands drop to the unprivileged sandbox
user, to prove that each bundled toolchain builds, tests and boots a project end to end.
Exits non-zero, printing each failing gate's output, when any project is not READY.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from tests import sample_repos  # noqa: E402

PROJECTS = {
    "csharp-web": sample_repos.make_csharp_repo,
    "csharp-lib": sample_repos.make_csharp_lib_repo,
    "dart": sample_repos.make_dart_repo,
    "elixir": sample_repos.make_elixir_repo,
    "scala": sample_repos.make_scala_repo,
}


def main() -> int:
    names = sys.argv[1:] or list(PROJECTS)
    # World-traversable folders: the sandbox user must reach the clone and the workspaces.
    root = Path(tempfile.mkdtemp(prefix="r2p-smoke-"))
    root.chmod(0o755)
    os.environ.update(
        DATA_DIR=str(root / "data"),
        DATABASE_URL=f"sqlite:///{root}/smoke.db",
        ALLOW_LOCAL_REPOS="true",
        EMBEDDED_WORKER="false",
        JOB_ISOLATION="thread",
    )
    os.environ.setdefault("ENVIRONMENT", "test")
    from app.config import get_settings
    from app.db import init_db, session_scope
    from app.models import Job, JobOutcome, User
    from app.worker import Worker

    settings = get_settings()
    init_db()
    failed = []
    for n, name in enumerate(names):
        repo = PROJECTS[name](root / "repos" / name)
        for path in [root / "repos", *repo.rglob("*")]:
            path.chmod(0o755 if path.is_dir() else 0o644)
        with session_scope() as s:
            user = User(token_hash=f"{n:064d}")
            s.add(user)
            s.flush()
            job = Job(user_id=user.id, repo_url=str(repo), repo_full_name=f"smoke/{name}")
            s.add(job)
            s.flush()
            job_id = job.id
        Worker(settings).run_once()
        with session_scope() as s:
            job = s.get(Job, job_id)
            print(f"{name:12} {job.status.value:14} {job.outcome.value if job.outcome else '-'}")
            if job.outcome != JobOutcome.READY:
                failed.append(name)
                if job.error_summary:
                    print(f"  error: {job.error_summary}")
                for gate in job.gates or []:
                    if not gate["passed"]:
                        print(f"  [{gate['name']}] {gate['summary']}")
                        print(gate.get("output", "")[-2000:])
    if failed:
        print(f"Not ready: {', '.join(failed)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

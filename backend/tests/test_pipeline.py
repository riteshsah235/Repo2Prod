"""End-to-end: a real job through the worker, sandbox and gates (local sandbox)."""

import zipfile

from app.db import session_scope
from app.models import Job, JobOutcome, JobStatus, User
from app.pipeline.publisher import artifacts_dir
from app.worker import Worker
from tests.sample_repos import FAKE_OPENAI_KEY, make_js_repo, make_messy_repo


def _run(repo, settings) -> Job:
    with session_scope() as s:
        user = User(token_hash="t" * 64)
        s.add(user)
        s.flush()
        job = Job(user_id=user.id, repo_url=str(repo), repo_full_name=f"local/{repo.name}")
        s.add(job)
        s.flush()
        job_id = job.id
    assert Worker(settings).run_once()
    with session_scope() as s:
        job = s.get(Job, job_id)
        _ = job.scorecard, job.events
        s.expunge_all()
        return job


def test_messy_python_repo_becomes_a_verified_service(tmp_path, isolated_settings):
    job = _run(make_messy_repo(tmp_path / "messy"), isolated_settings)
    assert job.status == JobStatus.COMPLETED, job.error_summary
    assert job.outcome == JobOutcome.READY
    gates = {g["name"]: g for g in job.gates}
    assert gates["pytest"]["passed"] and gates["golden"]["passed"] and gates["boot"]["passed"]
    assert gates["secrets"]["passed"]
    sc = job.scorecard
    assert sc.golden_tests_recorded >= 10 and sc.golden_tests_passed == sc.golden_tests_recorded
    assert sc.coverage_after and sc.coverage_after > 80
    assert sc.secrets_found == 1 and sc.hardcoded_paths_fixed == 1

    out = artifacts_dir(isolated_settings, job.id)
    patch = (out / "changes.patch").read_text()
    assert FAKE_OPENAI_KEY not in patch
    names = set(zipfile.ZipFile(out / "repo.zip").namelist())
    for expected in (
        "src/app.py",
        "src/config.py",
        "api/main.py",
        "tests/test_golden.py",
        "Dockerfile",
        "render.yaml",
        ".github/workflows/ci.yml",
        "AGENTS.md",
        ".env.example",
        "requirements.txt",
    ):
        assert expected in names
    assert not any(n.startswith(".r2p/") for n in names)
    stages = [e.stage for e in job.events if e.kind == "stage"]
    assert stages[:3] == ["CLONING", "ANALYZING", "CHARACTERIZING"]
    assert "Rotate these keys now" in job.report["pr_body"]


def test_unsupported_language_gets_a_readiness_report(tmp_path, isolated_settings):
    job = _run(make_js_repo(tmp_path / "jsapp"), isolated_settings)
    assert job.status == JobStatus.NEEDS_REVIEW
    assert job.outcome == JobOutcome.REPORT
    assert job.language == "JavaScript"


def test_oversized_repo_fails_with_a_clear_message(tmp_path, isolated_settings, monkeypatch):
    repo = make_messy_repo(tmp_path / "big", git=False)
    for i in range(5):
        (repo / f"m{i}.py").write_text("x = 1\n")
    from tests.sample_repos import _commit

    _commit(repo)
    isolated_settings.max_source_files = 3
    job = _run(repo, isolated_settings)
    assert job.status == JobStatus.FAILED
    assert "limit is 3" in job.error_summary

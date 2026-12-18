"""End-to-end: a real job through the worker, sandbox and gates (local sandbox)."""

import io
import zipfile

from app.db import session_scope
from app.models import Job, JobOutcome, JobStatus, User
from app.pipeline.publisher import load_artifact
from app.worker import Worker
from tests.sample_repos import (
    FAKE_OPENAI_KEY,
    FAKE_STRIPE_KEY,
    make_browser_repo,
    make_go_repo,
    make_java_repo,
    make_messy_repo,
    make_mixed_repo,
    make_node_service_repo,
    make_ts_repo,
)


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

    patch = load_artifact(job.id, "changes.patch").decode()
    assert FAKE_OPENAI_KEY not in patch
    names = set(zipfile.ZipFile(io.BytesIO(load_artifact(job.id, "repo.zip"))).namelist())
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


def _files(settings, job) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(load_artifact(job.id, "repo.zip"))) as zf:
        return {n: zf.read(n).decode(errors="replace") for n in zf.namelist()}


def _assert_ready(job, *gates: str) -> dict:
    failing = [g for g in job.gates or [] if not g["passed"]]
    assert job.status == JobStatus.COMPLETED, (job.error_summary, failing)
    assert job.outcome == JobOutcome.READY
    by_name = {g["name"]: g for g in job.gates}
    for name in gates:
        assert by_name[name]["passed"] and not by_name[name]["skipped"], by_name[name]
    return by_name


def _assert_clean_tree(files: dict[str, str]) -> None:
    junk = (".r2p/", "node_modules/", "target/", ".config/", ".cache/", ".m2/")
    assert not [n for n in files if n.startswith(junk) or "/.r2p/" in n]


def test_typescript_library_becomes_a_verified_service(tmp_path, isolated_settings):
    job = _run(make_ts_repo(tmp_path / "shop"), isolated_settings)
    _assert_ready(job, "tests", "golden", "boot", "secrets", "syntax")
    assert job.language == "JavaScript / TypeScript"
    sc = job.scorecard
    assert sc.endpoints_generated == 5 and sc.golden_tests_recorded >= 8
    assert sc.golden_tests_passed == sc.golden_tests_recorded and sc.coverage_after > 70
    files = _files(isolated_settings, job)
    _assert_clean_tree(files)
    assert "'/run/applyDiscount'" in files["service/server.mjs"]
    assert "registerHooks" in files["service/register.mjs"]  # extensionless TS imports
    assert "process.env.STRIPE_SECRET_KEY" in files["src/config.ts"]
    assert FAKE_STRIPE_KEY not in "".join(files.values())
    assert "node --import ./service/register.mjs --test" in files["package.json"]
    assert {"Dockerfile", "render.yaml", ".github/workflows/ci.yml", "AGENTS.md"} <= set(files)
    excluded = {e["name"]: e["reason"] for e in job.report["excluded"]}
    assert "async" in excluded["src/pricing.ts:fetchRates"]


def test_existing_node_server_is_hardened_in_place(tmp_path, isolated_settings):
    job = _run(make_node_service_repo(tmp_path / "notes"), isolated_settings)
    _assert_ready(job, "tests", "golden", "boot")
    assert job.report["mode"] == "service" and job.report["endpoints"] == []
    files = _files(isolated_settings, job)
    assert ".listen(process.env.PORT || 3000" in files["index.js"]
    assert "process.env.OPENAI_API_KEY" in files["index.js"]
    assert "summarize" in files["repo2prod/golden.check.mjs"]
    assert '"node", "index.js"' in files["Dockerfile"].replace("[", "").replace("]", "")


def test_browser_scripts_are_tested_with_a_stand_in_page(tmp_path, isolated_settings):
    job = _run(make_browser_repo(tmp_path / "tips"), isolated_settings)
    text = "\n".join(e.message for e in job.events)
    assert "fails to load" not in text
    assert "script.js is browser code" in text and "ui.mjs is browser code" in text
    files = _files(isolated_settings, job)
    golden = files["repo2prod/golden.check.mjs"]
    assert "loadBrowser(new URL('../script.js', import.meta.url).href, 'script')" in golden
    assert "loadBrowser(new URL('../ui.mjs', import.meta.url).href, 'page')" in golden
    assert "tipAmount" in golden and "formatPrice" in golden and "splitBill" in golden
    assert "service/browser.mjs" in files
    sc = job.scorecard
    assert sc.golden_tests_recorded >= 3 and sc.golden_tests_passed == sc.golden_tests_recorded


def test_go_module_becomes_a_verified_service(tmp_path, isolated_settings):
    job = _run(make_go_repo(tmp_path / "textkit"), isolated_settings)
    _assert_ready(job, "format", "vet", "build", "tests", "golden", "boot")
    files = _files(isolated_settings, job)
    _assert_clean_tree(files)
    assert 'route(mux, "/run/WordCount"' in files["cmd/service/main.go"]
    assert "func TestRepo2ProdGolden" in files["textkit/repo2prod_golden_test.go"]
    assert 'var apiKey = os.Getenv("OPENAI_API_KEY")' in files["textkit/client.go"]
    # Authorized() changes once the key leaves the code, so it must not be a golden case.
    assert "Authorized" not in files["textkit/repo2prod_golden_test.go"]
    assert any("Authorized()" in note for note in job.report["notes"])
    assert "distroless" in files["Dockerfile"]


def test_plain_java_moves_to_maven_and_becomes_a_service(tmp_path, isolated_settings):
    job = _run(make_java_repo(tmp_path / "geometry"), isolated_settings)
    _assert_ready(job, "build", "tests", "golden", "boot")
    files = _files(isolated_settings, job)
    _assert_clean_tree(files)
    assert "src/main/java/com/example/geometry/Geometry.java" in files
    assert (
        "Geometry.java" not in files
        and "<artifactId>junit-jupiter</artifactId>" in files["pom.xml"]
    )
    assert 'ROUTES.put("/run/area"' in files["src/main/java/service/ApiServer.java"]
    assert "void StringTools_shout_1()" in files["src/test/java/service/Repo2ProdGoldenTest.java"]
    excluded = {e["name"]: e["reason"] for e in job.report["excluded"]}
    assert "overloaded" in excluded["com.example.geometry.StringTools:pad"]
    assert job.scorecard.coverage_after and job.scorecard.coverage_after > 50


def test_mixed_repo_gets_one_adapter_per_part(tmp_path, isolated_settings):
    job = _run(make_mixed_repo(tmp_path / "stack"), isolated_settings)
    _assert_ready(job, "api/pytest", "api/golden", "web/tests", "web/golden", "web/boot")
    assert job.language == "Mixed: Python + JS/TS"
    parts = {p["part"]: p for p in job.report["parts"]}
    assert parts["api"]["language"] == "Python + Jupyter" and parts["web"]["endpoints"] == 2
    files = _files(isolated_settings, job)
    assert {"api/api/main.py", "web/service/server.mjs", "docker-compose.yml"} <= set(files)
    assert {".github/workflows/ci-api.yml", ".github/workflows/ci-web.yml"} <= set(files)
    assert "working-directory: web" in files[".github/workflows/ci-web.yml"]
    assert not any(n.startswith(("api/.github/", "web/.github/")) for n in files)
    assert "rootDir: api" in files["render.yaml"] and "## Services" in files["README.md"]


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


def test_boot_is_skipped_not_failed_when_the_sandbox_blocks_sockets(
    tmp_path, isolated_settings, monkeypatch
):
    """Render's free plan has no network namespace: nothing can listen, so say so."""
    from app.sandbox.local import LocalSandbox

    monkeypatch.setattr(LocalSandbox, "has_loopback", property(lambda self: False))
    job = _run(make_node_service_repo(tmp_path / "notes"), isolated_settings)
    gates = {g["name"]: g for g in job.gates}
    assert gates["boot"]["skipped"] and "blocks network sockets" in gates["boot"]["summary"]
    assert job.outcome == JobOutcome.READY

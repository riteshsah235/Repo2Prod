"""Big and multi-language repositories must never stall a job or freeze the website."""

from __future__ import annotations

import os
import stat
import time

import pytest

from app.adapters.base import language_census, select_adapter
from app.db import session_scope
from app.events import _last_emit
from app.models import Job, JobEvent, JobStatus, User
from app.pipeline import workspace as ws
from app.pipeline.context import PipelineError
from app.pipeline.files import iter_files, list_files
from app.pipeline.runner import JobRunner
from app.worker import Worker
from tests.sample_repos import _commit, make_messy_repo, make_mixed_repo


def _vendor_tree(root, folder: str, packages: int = 30, files: int = 30) -> None:
    for i in range(packages):
        d = root / folder / f"pkg{i}" / "lib"
        d.mkdir(parents=True, exist_ok=True)
        for j in range(files):
            (d / f"f{j}.js").write_text("module.exports = 1\n")


def test_walk_prunes_skipped_folders_and_ignores_symlinks(tmp_path):
    tmp_path = tmp_path / "tree"
    (tmp_path / "src" / "a").mkdir(parents=True)
    (tmp_path / "src" / "a" / "x.py").write_text("x = 1\n")
    (tmp_path / "src" / "b.py").write_text("b = 1\n")
    (tmp_path / ".hidden").mkdir()
    (tmp_path / ".hidden" / "h.py").write_text("")
    _vendor_tree(tmp_path, "node_modules", 3, 3)
    (tmp_path / "link.py").symlink_to(tmp_path / "src" / "b.py")
    (tmp_path / "linkdir").symlink_to(tmp_path / "src")

    rels = [rel for rel, _ in list_files(tmp_path, skip_dirs={"node_modules"})]
    assert rels == [".hidden/h.py", "src/a/x.py", "src/b.py"]
    rels = [rel for rel, _ in iter_files(tmp_path, skip_hidden_dirs=True, skip_dirs={"src"})]
    assert all(r.startswith("node_modules/") for r in rels) and len(rels) == 9

    assert ws.remove_symlinks(tmp_path) == 2
    assert not (tmp_path / "link.py").exists() and (tmp_path / "src" / "b.py").exists()


def test_multi_language_repo_with_vendored_dependencies_is_analysed_quickly(tmp_path):
    repo = make_mixed_repo(tmp_path / "mixed")
    _vendor_tree(repo / "web", "node_modules", packages=200, files=50)  # 10,000 files
    started = time.monotonic()
    census = language_census(repo)
    _adapter, name = select_adapter(repo)
    caps = ws.enforce_caps(repo, ws.Settings())
    elapsed = time.monotonic() - started
    assert census["JavaScript"] == 0  # vendored code is not the project's code
    assert name.startswith("Mixed")
    assert caps["source_files"] < 20
    assert elapsed < 5, f"analysis walked vendored folders ({elapsed:.1f}s)"


def _fake_git(tmp_path, monkeypatch, script: str) -> None:
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    git = bin_dir / "git"
    git.write_text("#!/bin/sh\n" + script)
    git.chmod(git.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")


def test_clone_that_goes_silent_is_stopped_with_a_clear_message(tmp_path, monkeypatch):
    _fake_git(tmp_path, monkeypatch, "echo 'Cloning into x...' >&2\nsleep 60\n")
    ref = ws.RepoRef("https://github.com/o/r.git", "o/r")
    started = time.monotonic()
    with pytest.raises(PipelineError, match="stalled"):
        ws.clone(ref, tmp_path / "dest", branch=None, token=None, timeout=30, stall_timeout=1)
    assert time.monotonic() - started < 15


def test_clone_that_runs_too_long_is_stopped(tmp_path, monkeypatch):
    _fake_git(
        tmp_path,
        monkeypatch,
        'i=0\nwhile [ $i -lt 100 ]; do echo "Receiving objects:  $i% (1/100)" >&2; '
        "i=$((i+1)); sleep 0.2; done\n",
    )
    ref = ws.RepoRef("https://github.com/o/r.git", "o/r")
    seen: list[str] = []
    with pytest.raises(PipelineError, match="longer than 2 seconds"):
        ws.clone(
            ref,
            tmp_path / "dest",
            branch=None,
            token=None,
            timeout=2,
            stall_timeout=60,
            on_progress=seen.append,
        )
    assert seen and seen[0].startswith("Receiving objects")


def test_clone_of_a_missing_branch_says_so(tmp_path):
    repo = make_messy_repo(tmp_path / "repo")
    ref = ws.RepoRef(str(repo), "local/repo", is_local=True)
    with pytest.raises(PipelineError, match="branch 'no-such-branch' does not exist"):
        ws.clone(ref, tmp_path / "dest", branch="no-such-branch", token=None)


def _queued_job(repo) -> str:
    with session_scope() as s:
        user = User(token_hash="r" * 64)
        s.add(user)
        s.flush()
        job = Job(user_id=user.id, repo_url=str(repo), repo_full_name=f"local/{repo.name}")
        s.add(job)
        s.flush()
        return job.id


def test_job_runs_in_its_own_process(tmp_path, isolated_settings, monkeypatch):
    repo = make_messy_repo(tmp_path / "proc")
    monkeypatch.setenv("JOB_ISOLATION", "process")
    isolated_settings.job_isolation = "process"
    job_id = _queued_job(repo)
    assert Worker(isolated_settings).run_once()
    with session_scope() as s:
        job = s.get(Job, job_id)
        assert job.status in {JobStatus.COMPLETED, JobStatus.NEEDS_REVIEW}, job.error_summary


def test_a_job_process_killed_for_memory_fails_with_an_explanation(tmp_path, isolated_settings):
    repo = tmp_path / "r"
    repo.mkdir()
    (repo / "a.py").write_text("a = 1\n")
    _commit(repo)
    job_id = _queued_job(repo)
    worker = Worker(isolated_settings)
    assert worker.queue.claim(worker.worker_id) == job_id
    worker._finalize_child(job_id, -9, None)
    with session_scope() as s:
        job = s.get(Job, job_id)
        assert job.status == JobStatus.FAILED
        assert "ran out of memory" in job.error_summary
        last = max(job.events, key=lambda e: e.seq)
        assert last.kind == "done" and last.level == "error"


def test_quiet_steps_post_a_still_working_line(tmp_path, isolated_settings):
    repo = tmp_path / "q"
    repo.mkdir()
    job_id = _queued_job(repo)
    runner = JobRunner(job_id, "w", isolated_settings)
    runner._current_stage = JobStatus.ANALYZING
    runner._stage_started = time.monotonic() - 95
    _last_emit[job_id] = time.monotonic() - 120
    runner._still_working()
    with session_scope() as s:
        messages = [e.message for e in s.query(JobEvent).filter_by(job_id=job_id)]
    assert messages == ["Still analyzing the code (1m 35s in this step)"]
    runner._still_working()  # an event was just posted: stay quiet
    with session_scope() as s:
        assert s.query(JobEvent).filter_by(job_id=job_id).count() == 1


def test_failed_runs_and_failing_checks_come_with_a_fix():
    from app.pipeline.diagnose import diagnose, first_error_line

    d = diagnose("FAILED", "Could not clone the repository: the branch 'x' does not exist", None)
    assert d["failure"]["title"] == "Branch not found"
    d = diagnose("FAILED", "The job ran out of memory and was stopped", None)
    assert d["failure"]["title"] == "Out of memory"

    gates = [
        {"name": "web/docker", "label": "Docker", "passed": False, "output": "x"},
        {"name": "web/build", "label": "Builds", "passed": False, "output": "ok\nerror: E0425"},
        {"name": "web/lint", "label": "Lint", "passed": True, "output": ""},
        {"name": "web/types", "label": "Types", "passed": False, "skipped": True},
    ]
    checks = diagnose("NEEDS_REVIEW", None, gates)["checks"]
    assert [c["gate"] for c in checks] == ["web/build", "web/docker"]
    assert checks[0]["error"] == "error: E0425" and "compile" in checks[0]["fix"]
    assert diagnose("COMPLETED", None, [gates[2]]) is None
    assert first_error_line("all good\nnothing here") is None


def test_api_returns_the_diagnosis_and_security_headers(client, auth, tmp_path):
    from app.models import Job as JobModel

    r = client.get("/api/v1/health")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-request-id"] and r.headers["cache-control"] == "no-store"
    big = client.post(
        "/api/v1/jobs",
        headers={**auth, "Idempotency-Key": "k" * 16, "Content-Length": str(5 * 1024 * 1024)},
        content=b"{}",
    )
    assert big.status_code == 413

    with session_scope() as s:
        user_id = s.query(User).one().id
        job = JobModel(
            user_id=user_id,
            repo_url="https://github.com/o/r.git",
            repo_full_name="o/r",
            status=JobStatus.FAILED,
            error_summary="Cloning stalled: git received nothing for 3 minutes.",
        )
        s.add(job)
        s.flush()
        job_id = job.id
    body = client.get(f"/api/v1/jobs/{job_id}", headers=auth).json()
    assert body["diagnosis"]["failure"]["title"] == "The clone was too slow"


def test_small_memory_settings_still_let_node_start(tmp_path, isolated_settings, monkeypatch):
    """Node 24 reserves ~560 MB of address space at startup; a 300 MB per-process cap made
    every npm install fail with "Failed to reserve virtual memory for CodeRange"."""
    import shutil as _shutil

    from app.sandbox.local import LocalSandbox

    isolated_settings.sandbox_memory_mb = 300
    isolated_settings.sandbox_total_memory_mb = 300
    box = LocalSandbox(isolated_settings)
    out = box.run(
        [
            "python3",
            "-c",
            "import os, resource; print(resource.getrlimit(resource.RLIMIT_DATA)[0] // 2**20,"
            " os.environ.get('NODE_OPTIONS'))",
        ],
        cwd=tmp_path,
        timeout=20,
    )
    assert out.ok, out.stderr
    limit, node_options = out.stdout.split()
    assert int(limit) >= 2048
    assert node_options == "--max-old-space-size=180"
    node = _shutil.which("node")
    if node:
        res = box.run([node, "-e", "console.log('node ok')"], cwd=tmp_path, timeout=30)
        assert res.ok and "node ok" in res.stdout, res.stderr


def test_out_of_memory_output_gets_a_plain_explanation():
    from app.pipeline.diagnose import explain_gates, summarize_tool_error

    v8 = "#\n# Fatal process out of memory: Failed to reserve virtual memory for CodeRange\n#\n"
    assert summarize_tool_error(v8).startswith("out of memory")
    assert summarize_tool_error("#\n\nnpm ERR! code E404\n") == "npm ERR! code E404"
    gate = {"name": "web/tests", "label": "Tests", "passed": False, "output": v8}
    assert "ran out of memory" in explain_gates([gate])[0]["fix"]


def test_old_gradle_wrappers_get_a_jdk_they_can_run_on(tmp_path):
    from app.adapters.common.jdk import gradle_wrapper_version, jdk_env_for_gradle

    props = tmp_path / "gradle" / "wrapper"
    props.mkdir(parents=True)
    (props / "gradle-wrapper.properties").write_text(
        "distributionUrl=https\\://services.gradle.org/distributions/gradle-7.6-bin.zip\n"
    )
    assert gradle_wrapper_version(tmp_path) == (7, 6)
    jdks = {17: tmp_path / "jdk17", 21: tmp_path / "jdk21"}
    env = jdk_env_for_gradle(tmp_path, jdks)
    assert env["JAVA_HOME"] == str(tmp_path / "jdk17")
    assert env["PATH"].startswith(str(tmp_path / "jdk17" / "bin"))
    assert jdk_env_for_gradle(tmp_path, {21: tmp_path / "jdk21"}) == {}  # nothing older
    (props / "gradle-wrapper.properties").write_text("distributionUrl=gradle-8.14.3-bin.zip\n")
    assert jdk_env_for_gradle(tmp_path, jdks) == {}  # the newest JDK is supported


def test_a_crashed_job_process_reports_the_exception(tmp_path, isolated_settings):
    repo = tmp_path / "c"
    repo.mkdir()
    job_id = _queued_job(repo)
    worker = Worker(isolated_settings)
    assert worker.queue.claim(worker.worker_id) == job_id
    tail = ["Traceback (most recent call last):", '  File "x.py"', "KeyError: 'gates'"]
    worker._finalize_child(job_id, 1, None, tail)
    with session_scope() as s:
        job = s.get(Job, job_id)
        assert "exit code 1: KeyError: 'gates'" in job.error_summary


def test_gradle_finds_every_installed_jdk_for_toolchains(tmp_path):
    """A build that asks for `jvmToolchain(8)` must find the worker's JDK 8."""
    from app.adapters.common.jdk import write_gradle_toolchains

    home = tmp_path / "gradle"
    home.mkdir()
    (home / "gradle.properties").write_text("org.gradle.caching=true\n")
    jdks = {21: tmp_path / "jdk21", 8: tmp_path / "jdk8"}
    write_gradle_toolchains(home, jdks)
    write_gradle_toolchains(home, jdks)  # idempotent
    lines = (home / "gradle.properties").read_text().splitlines()
    assert lines == [
        "org.gradle.caching=true",
        f"org.gradle.java.installations.paths={tmp_path / 'jdk8'},{tmp_path / 'jdk21'}",
    ]


def test_maven_builds_that_need_an_older_jdk_are_recognised():
    from app.adapters.java.adapter import JDK_MISMATCH

    for line in (
        "class file has wrong version 65.0, should be 53.0",
        "error: Source option 6 is no longer supported. Use 8 or later.",
        "Fatal error compiling: error: release version 5 not supported",
        "java.lang.IllegalAccessError: class lombok.javac.apt.LombokProcessor",
    ):
        assert JDK_MISMATCH.search(line), line
    assert not JDK_MISMATCH.search("[ERROR] cannot find symbol: method foo()")


def test_multi_module_maven_image_puts_every_module_on_the_classpath(tmp_path):
    from types import SimpleNamespace

    from app.adapters.java.adapter import JavaAdapter

    (tmp_path / "pom.xml").write_text("<project><modules><module>core</module></modules></project>")
    adapter = JavaAdapter.__new__(JavaAdapter)
    adapter.pinned_jdk, adapter.build, adapter.spring = None, "maven", False
    adapter.mode, adapter.main_class = "app", "com.example.Main"
    dockerfile = adapter.deploy_files(SimpleNamespace(out_dir=tmp_path, repo_dir=tmp_path))[
        "Dockerfile"
    ]
    assert "mvn -B -q install" in dockerfile  # siblings resolve each other
    assert "COPY --from=build /out/lib /app/lib" in dockerfile
    assert '"/app/lib/*", "com.example.Main"' in dockerfile
    assert "target/classes" not in dockerfile  # a root pom has no classes of its own


def test_crashes_carry_a_reference_without_values():
    from app.pipeline.runner import crash_reference

    def boom(secret):
        return {"a": 1}[secret]

    try:
        boom("sk-do-not-leak")
    except KeyError as exc:
        ref = crash_reference(exc)
    assert ref.startswith("KeyError")
    assert "sk-do-not-leak" not in ref


def test_kill_falls_back_to_the_sandbox_user_without_cap_kill(monkeypatch):
    """Render drops CAP_KILL: root may not signal the sandbox user's processes."""
    import signal as _signal
    import subprocess as _subprocess

    from app.sandbox import local

    calls = []

    def denied(pid, sig):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(local.os, "killpg", denied)
    sandbox = local.LocalSandbox.__new__(local.LocalSandbox)
    monkeypatch.setattr(sandbox, "_signal_as_sandbox_user", calls.append, raising=False)
    proc = _subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        sandbox._kill_tree(proc)
        assert calls == [str(-proc.pid)]
        assert proc.wait(timeout=5) == -_signal.SIGKILL  # proc.kill() still stops our own child
    finally:
        if proc.poll() is None:
            proc.kill()


def test_kill_snippet_kills_a_process_group():
    import subprocess as _subprocess
    import sys as _sys

    from app.sandbox.local import KILL_SNIPPET

    proc = _subprocess.Popen(["sleep", "30"], start_new_session=True)
    _subprocess.run([_sys.executable, "-I", "-S", "-c", KILL_SNIPPET, str(-proc.pid)], check=True)
    assert proc.wait(timeout=5) == -9


def test_old_webpack_builds_get_the_legacy_openssl_provider():
    from app.adapters.javascript.adapter import JSX, needs_legacy_openssl

    assert needs_legacy_openssl({"dependencies": {"react-scripts": "3.0.1"}})
    assert not needs_legacy_openssl({"dependencies": {"react-scripts": "^5.0.1"}})
    assert JSX.search("ReactDOM.render(<App />, root)")
    assert not JSX.search("if (a < b) return a")


def test_declared_python_requirements_keep_extras_and_read_pyproject(tmp_path):
    from app.adapters.python.analyzer import declared_requirements, requirement_key
    from app.adapters.python.environment import requires_python

    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\nrequires-python = ">=3.14"\n'
        'dependencies = ["pydantic[email]>=2", "pwdlib[argon2, bcrypt]", "requests ; os_name"]\n'
    )
    assert declared_requirements(tmp_path) == [
        "pydantic[email]",
        "pwdlib[argon2,bcrypt]",
        "requests",
    ]
    assert requirement_key("Typing_Extensions[x]") == "typing-extensions"
    assert requires_python(tmp_path) == ">=3.14"


def test_a_silent_failure_says_how_it_ended():
    from app.sandbox.base import CommandResult

    assert "SIGKILL" in CommandResult(["x"], 137, "", "").tail()
    assert "time limit" in CommandResult(["x"], 1, "", "", timed_out=True, duration_s=300).tail()
    assert CommandResult(["x"], 0, "", "").tail() == ""

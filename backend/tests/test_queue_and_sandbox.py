import os
import shutil
import sys
import tempfile
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from app.db import session_scope
from app.models import Job, JobStatus, User, utcnow
from app.queue import DatabaseQueue
from app.sandbox.base import NetworkPolicy
from app.sandbox.docker import DockerSandbox
from app.sandbox.local import LocalSandbox


def _jobs(n: int) -> list[str]:
    with session_scope() as s:
        user = User(token_hash="h" * 64)
        s.add(user)
        s.flush()
        jobs = [Job(user_id=user.id, repo_url="u", repo_full_name="o/r") for _ in range(n)]
        s.add_all(jobs)
        s.flush()
        return [j.id for j in jobs]


def test_concurrent_workers_never_claim_the_same_job():
    ids = _jobs(10)
    queue = DatabaseQueue(is_sqlite=True)
    claimed: list[str] = []
    lock = threading.Lock()

    def work(worker: str) -> None:
        while (job_id := queue.claim(worker)) is not None:
            with lock:
                claimed.append(job_id)

    threads = [threading.Thread(target=work, args=(f"w{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(claimed) == sorted(ids)


def test_reaper_fails_jobs_without_heartbeat():
    (job_id,) = _jobs(1)
    with session_scope() as s:
        job = s.get(Job, job_id)
        job.status = JobStatus.TESTING
        job.heartbeat_at = utcnow() - timedelta(minutes=10)
    assert DatabaseQueue(is_sqlite=True).reap_stale(60) == [job_id]
    with session_scope() as s:
        assert s.get(Job, job_id).status == JobStatus.FAILED


def test_local_sandbox_scrubs_env_and_kills_on_timeout(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SUPER_SECRET", "do-not-leak")
    box = LocalSandbox()
    out = box.run(
        ["python3", "-c", "import os; print(os.environ.get('SUPER_SECRET'))"],
        cwd=tmp_path,
        timeout=10,
    )
    assert out.ok and out.stdout.strip() == "None"
    slow = box.run(["python3", "-c", "import time; time.sleep(30)"], cwd=tmp_path, timeout=1)
    assert slow.timed_out and not slow.ok


def test_docker_sandbox_flags_lock_the_container_down(tmp_path: Path):
    _, cmd = DockerSandbox("img", runtime="runsc").build_command(
        ["pytest"], cwd=tmp_path, network=NetworkPolicy.NONE, env=None
    )
    joined = " ".join(cmd)
    for flag in (
        "--network none",
        "--cap-drop ALL",
        "no-new-privileges",
        "--runtime runsc",
        "--pids-limit",
        "--memory 4g",
        "--user 1000:1000",
    ):
        assert flag in joined
    _, install = DockerSandbox("img").build_command(
        ["uv"], cwd=tmp_path, network=NetworkPolicy.INSTALL, env=None
    )
    assert "--network bridge" in " ".join(install)


def test_production_refuses_unisolated_local_sandbox(isolated_settings):
    from app.sandbox import sandbox_status

    isolated_settings.environment = "production"
    isolated_settings.sandbox_run_as_user = ""
    status = sandbox_status(isolated_settings)
    assert not status["ready"] and "SANDBOX_RUN_AS_USER" in status["reason"]
    isolated_settings.sandbox_allow_unsafe_local = True
    assert sandbox_status(isolated_settings)["ready"]
    isolated_settings.sandbox_backend = "docker"
    isolated_settings.sandbox_allow_unsafe_local = False
    assert sandbox_status(isolated_settings)["ready"]


@pytest.mark.skipif(
    os.geteuid() != 0 or not shutil.which("useradd"), reason="needs root to switch users"
)
def test_run_as_user_cannot_read_server_environment():
    import pwd
    import subprocess

    tmp_path = Path(tempfile.mkdtemp(prefix="r2p-sbx-", dir="/tmp"))
    tmp_path.chmod(0o711)
    python = shutil.which("python3", path="/usr/local/bin:/usr/bin") or sys.executable

    try:
        pwd.getpwnam("r2p-sandbox-test")
    except KeyError:
        subprocess.run(["useradd", "--system", "--no-create-home", "r2p-sandbox-test"], check=True)
    (tmp_path / "probe.py").write_text(
        "import os\n"
        "print(os.getuid())\n"
        "try:\n"
        f"    open('/proc/{os.getpid()}/environ').read()\n"
        "    print('LEAK')\n"
        "except (PermissionError, FileNotFoundError):\n"
        "    print('DENIED')\n"
        "open('out.txt', 'w').write('ok')\n"
    )
    sandbox = LocalSandbox(run_as_user="r2p-sandbox-test")
    result = sandbox.run([python, "probe.py"], cwd=tmp_path, timeout=30)
    assert result.ok, result.stderr
    uid, verdict = result.stdout.split()
    assert int(uid) == pwd.getpwnam("r2p-sandbox-test").pw_uid
    assert verdict == "DENIED"
    assert (tmp_path / "out.txt").read_text() == "ok"
    shutil.rmtree(tmp_path)


def test_standalone_worker_sleeps_until_the_api_wakes_it(isolated_settings, monkeypatch):
    """A worker on another machine waits for a wake-up call instead of polling the database,
    so a serverless Postgres can suspend while the site is idle."""
    import socket
    import urllib.error
    import urllib.request

    from app import config
    from app.worker import Worker
    from app.worker_wake import wake_worker

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    settings = isolated_settings.model_copy(
        update={"worker_wake_port": port, "worker_wake_secret": "s3cret-wake"}
    )
    worker = Worker(settings)
    server = worker.serve_wake()
    try:
        url = f"http://127.0.0.1:{port}/wake"
        bad = urllib.request.Request(url, method="POST", headers={"X-Repo2Prod-Wake": "nope"})
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(bad, timeout=5)  # noqa: S310
        assert refused.value.code == 403 and not worker._wake.is_set()
        monkeypatch.setenv("WORKER_WAKE_URL", url)
        monkeypatch.setenv("WORKER_WAKE_SECRET", "s3cret-wake")
        config.get_settings.cache_clear()
        wake_worker()
        assert worker._wake.is_set()
    finally:
        server.shutdown()
        config.get_settings.cache_clear()

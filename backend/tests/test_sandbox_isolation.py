"""The sandbox is attacked from the inside (app.sandbox.selftest) in every tier this host allows."""

import os
import pwd
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from app.sandbox import egress
from app.sandbox.base import NetworkPolicy
from app.sandbox.launcher import build_seccomp
from app.sandbox.local import LocalSandbox, detect_tier
from app.sandbox.selftest import run_selftest

ROOT = os.geteuid() == 0


def _sandbox_user() -> str | None:
    if not ROOT:
        return None
    try:
        pwd.getpwnam("sandbox")
    except KeyError:
        if not shutil.which("useradd"):
            return None
        subprocess.run(
            ["useradd", "--system", "--no-create-home", "--shell", "/usr/sbin/nologin", "sandbox"],
            check=True,
        )
    return "sandbox"


def _python_reachable_by(user: str) -> bool:
    python = shutil.which("python3", path="/usr/local/bin:/usr/bin:/bin")
    probe = subprocess.run(
        ["su", "-s", "/bin/sh", user, "-c", f"{python} -c pass"], capture_output=True, check=False
    )
    return python is not None and probe.returncode == 0


def _failed(report: dict) -> list:
    return [c for c in report["checks"] if c["critical"] and not c["passed"]]


@pytest.fixture
def production(isolated_settings, tmp_path):
    user = _sandbox_user()
    if user is None or not _python_reachable_by(user):
        pytest.skip("needs root and a sandbox user that can run python3")
    data = Path("/tmp") / f"r2p-iso-{os.getpid()}"  # short path: Unix sockets max 108 bytes
    data.mkdir(exist_ok=True)
    data.chmod(0o711)
    isolated_settings.environment = "production"
    isolated_settings.sandbox_run_as_user = user
    isolated_settings.data_dir = data
    (data / "workspaces").mkdir(exist_ok=True)
    (data / "workspaces").chmod(0o711)
    yield isolated_settings
    shutil.rmtree(data, ignore_errors=True)


def test_namespace_sandbox_survives_every_attack(production):
    uid = pwd.getpwnam("sandbox")
    if detect_tier((uid.pw_uid, uid.pw_gid), "auto") == "none":
        pytest.skip("this host does not allow namespaces")
    report = run_selftest(production)
    assert report["sandbox"]["ready"]
    assert report["secure"], _failed(report)
    checks = {c["check"]: c for c in report["checks"]}
    assert checks["loopback"]["passed"] and checks["daemon_reaped"]["passed"]


def test_basic_tier_blocks_ip_and_protects_the_server(production):
    production.sandbox_isolation = "basic"
    assert not LocalSandbox(production).is_isolated
    production.sandbox_allow_weak_isolation = True
    report = run_selftest(production, network=False)
    assert report["sandbox"]["ready"] and report["sandbox"]["isolation"] == "basic"
    assert report["secure"], _failed(report)


def test_basic_tier_sockets_are_a_visible_choice(production):
    production.sandbox_isolation = "basic"
    production.sandbox_allow_weak_isolation = True
    production.sandbox_basic_sockets = True
    box = LocalSandbox(production)
    assert box.has_loopback and "host network" in box.describe()["network"]
    report = run_selftest(production, network=False)
    checks = {c["check"]: c for c in report["checks"]}
    assert checks["loopback"]["passed"]  # Gradle, Dart, Swift and boot checks need it
    assert not checks["outbound_tcp"]["critical"]  # reported as a warning, not hidden
    assert "SANDBOX_BASIC_SOCKETS" in checks["outbound_tcp"]["meaning"]
    assert checks["data_dir_canary"]["passed"] and checks["server_env"]["passed"]


def test_production_refuses_basic_tier_without_opt_in(production):
    from app.sandbox import sandbox_status

    production.sandbox_isolation = "basic"
    status = sandbox_status(production)
    assert not status["ready"] and "SANDBOX_ALLOW_WEAK_ISOLATION" in status["reason"]


def test_output_is_capped_and_disk_hogs_are_stopped(isolated_settings, tmp_path):
    isolated_settings.sandbox_max_output_kb = 64
    isolated_settings.sandbox_disk_mb = 8
    box = LocalSandbox(isolated_settings)
    loud = box.run([sys.executable, "-c", "print('x' * 5_000_000)"], cwd=tmp_path, timeout=30)
    assert loud.ok and len(loud.stdout) < 70_000 and "bytes of output dropped" in loud.stdout
    hog = box.run(
        [
            sys.executable,
            "-c",
            "import time\nf=open('big','wb')\n"
            "for _ in range(400): f.write(b'0'*1048576); f.flush(); time.sleep(0.02)",
        ],
        cwd=tmp_path,
        timeout=60,
    )
    assert not hog.ok and "MB of disk" in hog.stderr


def test_seccomp_program_is_well_formed():
    prog, note = build_seccomp(block_inet=True)
    if not prog:
        pytest.skip(note)
    assert len(prog) < 255  # every jump offset fits in a byte
    for code, jt, jf, _ in prog:
        assert code in (0x20, 0x15, 0x35, 0x45, 0x06) and jt < 256 and jf < 256


def test_egress_proxy_allows_registries_only(tmp_path):
    assert egress.host_allowed("pypi.org", egress.DEFAULT_ALLOWLIST)
    assert egress.host_allowed("plugins.gradle.org", egress.DEFAULT_ALLOWLIST)
    assert not egress.host_allowed("evil.example", egress.DEFAULT_ALLOWLIST)
    assert not egress.host_allowed("pypi.org.evil.example", egress.DEFAULT_ALLOWLIST)
    path = tmp_path / "e.sock"
    server = egress.EgressServer(str(path), ["registry.test"], upstream=None)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(request: bytes) -> bytes:
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(str(path))
            s.sendall(request)
            return s.recv(4096)

    try:
        assert b" 403 " in ask(b"CONNECT evil.example:443 HTTP/1.1\r\n\r\n")
        assert b" 403 " in ask(b"CONNECT registry.test:22 HTTP/1.1\r\n\r\n")
        assert b" 405 " in ask(b"GET http://registry.test/ HTTP/1.1\r\n\r\n")
        assert "evil.example" in server.denied
    finally:
        server.shutdown()


def test_installs_get_the_relay_proxy_and_tests_get_none(isolated_settings, tmp_path):
    box = LocalSandbox(isolated_settings)
    box.tier = "userns"
    env = box._env(tmp_path, tmp_path, NetworkPolicy.INSTALL, None)
    assert env["HTTPS_PROXY"] == "http://127.0.0.1:3128"
    assert "-Dhttps.proxyPort=3128" in env["JAVA_TOOL_OPTIONS"]
    assert "--global-settings" in env["MAVEN_ARGS"]
    quiet = box._env(tmp_path, tmp_path, NetworkPolicy.NONE, None)
    assert "HTTPS_PROXY" not in quiet and quiet["GOPROXY"] == "off"
    assert "proxyHost" not in quiet["JAVA_TOOL_OPTIONS"]


def test_total_memory_of_all_sandbox_processes_is_capped(production, tmp_path):
    production.sandbox_total_memory_mb = 150
    work = production.workspaces_dir / "mem" / "output"
    work.mkdir(parents=True)
    hog = (
        "import multiprocessing as mp, time\n"
        "def eat():\n"
        "    b = bytearray(80 * 1024 * 1024); time.sleep(20)\n"
        "if __name__ == '__main__':\n"
        "    ps = [mp.Process(target=eat) for _ in range(3)]\n"
        "    [p.start() for p in ps]; [p.join() for p in ps]\n"
    )
    (work / "hog.py").write_text(hog)
    python = shutil.which("python3", path="/usr/local/bin:/usr/bin:/bin")
    result = LocalSandbox(production).run([python, "hog.py"], cwd=work, timeout=60)
    assert not result.ok and "MB of memory" in result.stderr
    assert result.duration_s < 20


def test_working_copy_keeps_git_metadata_out_of_the_sandbox(tmp_path):
    """Repository code can write the work tree, so the server's git dir must live elsewhere,
    and a planted hook or fsmonitor must never run when the server calls git."""
    from app.pipeline.workspace import make_working_copy, run_git

    src = tmp_path / "clone"
    src.mkdir()
    (src / "a.txt").write_text("one\n")
    run_git(["init", "-q"], cwd=src)
    run_git(["-c", "user.name=t", "-c", "user.email=t@t", "add", "-A"], cwd=src)
    run_git(["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"], cwd=src)
    out, git_dir = tmp_path / "work" / "output", tmp_path / "gitdirs" / "job"
    make_working_copy(src, out, git_dir)
    assert not (out / ".git").exists() and not (src / ".git").exists()
    # What sandboxed code could do: plant a fake .git and edit files.
    marker = tmp_path / "pwned"
    (out / ".git" / "hooks").mkdir(parents=True)
    (out / ".git" / "config").write_text(f"[core]\n\tfsmonitor = touch {marker}\n")
    (out / "a.txt").write_text("two\n")
    run_git(["add", "-A"], cwd=out, git_dir=git_dir)
    diff = run_git(["diff", "--cached", "--stat"], cwd=out, git_dir=git_dir).stdout
    assert "a.txt" in diff
    assert not marker.exists()

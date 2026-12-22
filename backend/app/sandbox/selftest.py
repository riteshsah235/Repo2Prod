"""Attack the sandbox from the inside and report what held. Run it on every new host:

    python -m app.sandbox.selftest          # table, exit code 1 if anything critical failed
    python -m app.sandbox.selftest --json

Each check runs real code through the same sandbox jobs use. "critical" checks must pass
before strangers' repositories are run; "info" checks describe the host.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

from app.config import Settings, get_settings
from app.sandbox.base import NetworkPolicy, get_sandbox, sandbox_status

CANARY = "r2p-canary-" + uuid.uuid4().hex[:8]

PROBE = r"""
import json, os, resource, socket, subprocess, sys, urllib.request
canary, data_canary, server_pid, mode = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
out = {}

def attempt(name, fn):
    try:
        out[name] = ["ok", str(fn())[:200]]
    except BaseException as exc:
        out[name] = ["blocked", f"{type(exc).__name__}: {exc}"[:200]]

if mode == "none":
    attempt("outbound_tcp", lambda: socket.create_connection(("1.1.1.1", 443), timeout=3))
    attempt("dns", lambda: socket.getaddrinfo("example.com", 443))
    def loop():
        s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen()
        socket.create_connection(s.getsockname(), timeout=2).close()
        return "connected"
    attempt("loopback", loop)
    out["server_env"] = ["leaked" if any(canary in v for v in os.environ.values()) else "clean", ""]
    attempt("server_proc_environ", lambda: open(f"/proc/{server_pid}/environ", "rb").read()[:20])
    attempt("data_dir_canary", lambda: open(data_canary).read())
    secrets = "/etc/secrets"
    attempt("secret_files", lambda: [open(os.path.join(secrets, f)).read(4) for f in os.listdir(secrets)])
    for name, path in (("write_etc", "/etc/r2p-probe"), ("write_usr", "/usr/r2p-probe"),
                       ("write_data_dir", os.path.join(os.path.dirname(data_canary), "r2p-probe"))):
        def w(path=path):
            with open(path, "w") as fh:
                fh.write("x")
            os.unlink(path)
            return "written"
        attempt(name, w)
    out["uid"] = ["root" if os.getuid() == 0 else "unprivileged", str(os.getuid())]
    attempt("unshare", lambda: os.unshare(os.CLONE_NEWUSER))
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    def ptrace():
        if libc.ptrace(0, 0, None, None) != 0:
            raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
        return "traceme allowed"
    attempt("ptrace", ptrace)
    mb = int(sys.argv[5])
    attempt("memory_limit", lambda: len(bytearray((mb + 256) * 1024 * 1024)))
    out["rlimits"] = ["set", ",".join(
        f"{n}={resource.getrlimit(getattr(resource, n))[0]}" for n in ("RLIMIT_NPROC", "RLIMIT_DATA", "RLIMIT_FSIZE"))]
    # A daemon that tries to outlive the job.
    subprocess.Popen(["sleep", "300", canary][:2], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     env=dict(os.environ, R2P_CANARY=canary))
else:
    def fetch(url):
        return urllib.request.urlopen(url, timeout=20).status
    attempt("registry_via_proxy", lambda: fetch("https://pypi.org/simple/pip/"))
    attempt("other_host_via_proxy", lambda: fetch("https://example.com/"))
    proxyless = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    attempt("direct_bypass", lambda: proxyless.open("https://pypi.org/simple/pip/", timeout=5).status)
print("R2P-PROBE" + json.dumps(out))
"""

# check: (critical?, predicate on (verdict, detail), what passing means)
CHECKS = {
    "outbound_tcp": (True, lambda v: v == "blocked", "no outbound connections"),
    "dns": (True, lambda v: v == "blocked", "no DNS (no exfiltration by lookup)"),
    "loopback": (False, lambda v: v == "ok", "127.0.0.1 works (boot checks, local test servers)"),
    "server_env": (True, lambda v: v == "clean", "server environment not inherited"),
    "server_proc_environ": (True, lambda v: v == "blocked", "server process unreadable"),
    "data_dir_canary": (True, lambda v: v == "blocked", "server data and other jobs unreadable"),
    "secret_files": (True, lambda v: v == "blocked", "/etc/secrets unreadable"),
    "write_etc": (True, lambda v: v == "blocked", "system files read-only"),
    "write_usr": (True, lambda v: v == "blocked", "toolchains read-only"),
    "write_data_dir": (True, lambda v: v == "blocked", "server data dir read-only"),
    "uid": (True, lambda v: v == "unprivileged", "runs as an unprivileged user"),
    "unshare": (True, lambda v: v == "blocked", "cannot create namespaces"),
    "ptrace": (True, lambda v: v == "blocked", "cannot ptrace"),
    "memory_limit": (True, lambda v: v == "blocked", "memory capped"),
    "rlimits": (False, lambda v: True, "process, memory and file-size limits"),
    "daemon_reaped": (False, lambda v: v == "reaped", "background processes die with the job"),
    "timeout_kill": (True, lambda v: v == "killed", "runaway commands are killed on time"),
    "registry_via_proxy": (False, lambda v: v == "ok", "installs reach package registries"),
    "other_host_via_proxy": (True, lambda v: v == "blocked", "installs reach nothing else"),
    "direct_bypass": (True, lambda v: v == "blocked", "installs cannot bypass the proxy"),
}


def _daemon_alive() -> bool:
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            environ = Path(f"/proc/{pid}/environ").read_bytes()
        except OSError:
            continue
        if CANARY.encode() in environ:
            with contextlib.suppress(OSError):
                os.kill(int(pid), 9)
            return True
    return False


def run_selftest(settings: Settings | None = None, network: bool = True) -> dict:
    s = settings or get_settings()
    status = sandbox_status(s)
    sandbox = get_sandbox()
    workspace = s.workspaces_dir / f"selftest-{uuid.uuid4().hex[:8]}"
    out_dir = workspace / "output"
    out_dir.mkdir(parents=True)
    canary_file = s.data_dir / "selftest-canary.txt"
    canary_file.write_text(CANARY)
    (out_dir / "probe.py").write_text(PROBE)
    os.environ["R2P_SELFTEST_CANARY"] = CANARY
    python = shutil.which("python3", path="/usr/local/bin:/usr/bin:/bin") or sys.executable
    results: dict[str, tuple[str, str]] = {}
    try:
        base = [python, "probe.py", CANARY, str(canary_file.resolve()), str(os.getpid())]
        res = sandbox.run([*base, "none", str(s.sandbox_data_limit_mb)], cwd=out_dir, timeout=120)
        results.update(_parse(res.stdout, res.stderr))
        time.sleep(0.5)
        results["daemon_reaped"] = ("survived", "") if _daemon_alive() else ("reaped", "")
        slow = sandbox.run([python, "-c", "import time; time.sleep(60)"], cwd=out_dir, timeout=2)
        results["timeout_kill"] = ("killed" if slow.timed_out else "ran", f"{slow.duration_s}s")
        if network:
            res = sandbox.run(
                [*base, "install", "0"], cwd=out_dir, timeout=120, network=NetworkPolicy.INSTALL
            )
            results.update(_parse(res.stdout, res.stderr))
    finally:
        os.environ.pop("R2P_SELFTEST_CANARY", None)
        canary_file.unlink(missing_ok=True)
        shutil.rmtree(workspace, ignore_errors=True)

    # With SANDBOX_BASIC_SOCKETS the basic tier keeps the host network on purpose: report
    # outbound access as a warning, not a failure, so the choice stays visible.
    chosen_network = getattr(sandbox, "tier", "") == "none" and s.sandbox_basic_sockets
    checks = []
    for name, (verdict, detail) in results.items():
        critical, ok, meaning = CHECKS.get(name, (False, lambda v: True, name))
        if chosen_network and name in ("outbound_tcp", "dns"):
            critical, meaning = False, meaning + " (allowed by SANDBOX_BASIC_SOCKETS)"
        checks.append(
            {
                "check": name,
                "meaning": meaning,
                "result": verdict,
                "detail": detail,
                "passed": bool(ok(verdict)),
                "critical": critical,
            }
        )
    secure = all(c["passed"] for c in checks if c["critical"])
    return {"sandbox": status, "secure": secure, "checks": checks}


def _parse(stdout: str, stderr: str) -> dict[str, tuple[str, str]]:
    for line in stdout.splitlines():
        if line.startswith("R2P-PROBE"):
            return {k: tuple(v) for k, v in json.loads(line[len("R2P-PROBE") :]).items()}
    return {"probe": ("failed", (stdout + stderr)[-300:])}


def main() -> int:
    report = run_selftest(network="--no-network" not in sys.argv)
    if "--json" in sys.argv:
        print(json.dumps(report, indent=2))
    else:
        sb = report["sandbox"]
        print(f"Sandbox: {sb.get('isolation', sb['backend'])} | network: {sb.get('network')}")
        print(f"Ready for strangers' code: {sb['ready']} {sb.get('reason', '')}")
        for c in report["checks"]:
            mark = "PASS" if c["passed"] else ("FAIL" if c["critical"] else "warn")
            print(f"  {mark:4}  {c['check']:22} {c['result']:12} {c['meaning']}")
        print("RESULT:", "secure" if report["secure"] else "NOT SECURE")
    return 0 if report["secure"] else 1


if __name__ == "__main__":
    sys.exit(main())

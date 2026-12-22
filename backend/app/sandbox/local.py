"""Local sandbox: every command goes through launcher.py, which isolates it as far as the host
allows (see that file for the tiers). This module picks the tier once, builds the job's view of
the system (what is hidden, what is writable) and enforces wall-clock, disk and output limits
from the outside.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import logging
import os
import pwd
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path

from app.config import Settings, get_settings
from app.sandbox.base import CommandResult, NetworkPolicy
from app.sandbox.egress import DEFAULT_ALLOWLIST, ensure_egress

logger = logging.getLogger(__name__)

LAUNCHER = Path(__file__).with_name("launcher.py")
RELAY_PORT = 3128
SETUP_ID = 61_000  # uid/gid that owns namespace setup inside a user namespace (no host rights)
TIERS = ("rootns", "userns", "none")

_PASSTHROUGH_ENV = (
    "PATH",
    "LANG",
    "LC_ALL",
    "TZ",
    "SSL_CERT_FILE",
    "REQUESTS_CA_BUNDLE",
    "NODE_EXTRA_CA_CERTS",
    "UV_SYSTEM_CERTS",
    "UV_NATIVE_TLS",
    "UV_PYTHON",
    "GOPROXY",
    "GOSUMDB",
    "npm_config_registry",
    "JAVA_HOME",
    "RUSTUP_HOME",
    "DOTNET_CLI_TELEMETRY_OPTOUT",
    "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT",
)
_PROXY_ENV = ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy")
# Paths that never belong to a job. Under namespaces they are covered by empty tmpfs mounts;
# Landlock keeps them unreadable in every tier.
_ALWAYS_HIDDEN = ("/etc/secrets", "/run/secrets", "/var/run/secrets", "/proc/kcore")
_PRODUCTION_HIDDEN = ("/root", "/home", "/mnt", "/media", "/srv")


def _app_source_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _java_options(relay: str | None, tmpdir: str) -> str:
    """The server's JVM options minus its proxy settings, plus the sandbox relay for installs.
    The JVM ignores TMPDIR, so its temp directory is set explicitly."""
    opts = [
        o
        for o in os.environ.get("JAVA_TOOL_OPTIONS", "").split()
        if not o.startswith(("-Dhttp.proxy", "-Dhttps.proxy", "-Dhttp.nonProxy", "-Djava.io.tmp"))
    ]
    opts.append(f"-Djava.io.tmpdir={tmpdir}")
    if relay:
        host, port = relay.rsplit(":", 1)
        opts += [
            f"-Dhttps.proxyHost={host}",
            f"-Dhttps.proxyPort={port}",
            f"-Dhttp.proxyHost={host}",
            f"-Dhttp.proxyPort={port}",
            "-Dhttp.nonProxyHosts=localhost|127.0.0.1",
        ]
    return " ".join(opts)


JVM_BANNER = re.compile(
    r"^Picked up (?:JAVA_TOOL_OPTIONS|_JAVA_OPTIONS|JDK_JAVA_OPTIONS):.*\n?", re.M
)


def _drop_jvm_banner(text: str) -> str:
    """Every JVM repeats the options the sandbox injected; they hide the real error."""
    return JVM_BANNER.sub("", text) if "Picked up" in text else text


MAVEN_PROXY_SETTINGS = """<settings><proxies>
<proxy><id>r2p-https</id><active>true</active><protocol>https</protocol><host>{0}</host><port>{1}</port><nonProxyHosts>localhost|127.0.0.1</nonProxyHosts></proxy>
<proxy><id>r2p-http</id><active>true</active><protocol>http</protocol><host>{0}</host><port>{1}</port><nonProxyHosts>localhost|127.0.0.1</nonProxyHosts></proxy>
</proxies></settings>
"""


class _Tail:
    """Keeps the last ``limit`` bytes of a stream without buffering the rest."""

    def __init__(self, stream, limit: int) -> None:
        self.chunks: deque[bytes] = deque()
        self.size = 0
        self.dropped = 0
        self.limit = limit
        self.thread = threading.Thread(target=self._read, args=(stream,), daemon=True)
        self.thread.start()

    def _read(self, stream) -> None:
        for chunk in iter(lambda: stream.read1(65536), b""):
            self.chunks.append(chunk)
            self.size += len(chunk)
            while self.size - len(self.chunks[0]) >= self.limit:
                old = self.chunks.popleft()
                self.size -= len(old)
                self.dropped += len(old)
        stream.close()

    def text(self) -> str:
        self.thread.join(timeout=5)
        data = b"".join(self.chunks)[-self.limit :]
        prefix = f"[... {self.dropped} bytes of output dropped ...]\n" if self.dropped else ""
        return prefix + data.decode(errors="replace")


def _tree_size(root: Path, budget: int) -> int:
    total = 0
    stack = [str(root)]
    while stack and total <= budget:
        with contextlib.suppress(OSError):
            for entry in os.scandir(stack.pop()):
                with contextlib.suppress(OSError):
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                    else:
                        total += entry.stat(follow_symlinks=False).st_blocks * 512
    return total


def _resident_bytes(uid: int) -> int:
    """Resident memory of every process owned by ``uid`` (the sandbox user)."""
    total = 0
    page = os.sysconf("SC_PAGE_SIZE")
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        with contextlib.suppress(OSError, ValueError, IndexError):
            if os.stat(f"/proc/{pid}").st_uid == uid:
                with open(f"/proc/{pid}/statm") as fh:
                    total += int(fh.read().split()[1]) * page
    return total


def _chown_tree(root: Path, uid: int, gid: int) -> None:
    for dirpath, dirnames, filenames in os.walk(root):
        with contextlib.suppress(OSError):
            if os.lstat(dirpath).st_uid != uid:
                os.chown(dirpath, uid, gid, follow_symlinks=False)
        for name in dirnames + filenames:
            path = os.path.join(dirpath, name)
            with contextlib.suppress(OSError):
                if os.lstat(path).st_uid != uid:
                    os.chown(path, uid, gid, follow_symlinks=False)


def _short_path(path: Path) -> str:
    """A short alias for a long job folder, for tools that put Unix sockets under it."""
    if len(str(path)) <= 40:
        return str(path)
    link = (
        Path(tempfile.gettempdir()) / f"r2p-{hashlib.sha256(str(path).encode()).hexdigest()[:12]}"
    )
    with contextlib.suppress(OSError):
        if os.readlink(link) != str(path):
            link.unlink()
    with contextlib.suppress(OSError):
        link.symlink_to(path, target_is_directory=True)
    return str(link) if link.is_symlink() else str(path)


# Run as the sandbox user: argv[1] is "-1" (every process it owns) or "-PGID" (one group).
KILL_SNIPPET = (
    "import os, signal, sys\n"
    "t = int(sys.argv[1])\n"
    "try:\n"
    "    os.kill(t, signal.SIGKILL) if t == -1 else os.killpg(-t, signal.SIGKILL)\n"
    "except OSError:\n"
    "    pass\n"
)


@functools.cache
def detect_tier(run_as: tuple[int, int] | None, requested: str) -> str:
    """The strongest launcher mode that works on this host, found by running ``true``."""
    if requested == "basic" or os.geteuid() != 0 or run_as is None:
        return "none"
    probe = Path(tempfile.mkdtemp(prefix="r2p-probe-"))
    try:
        os.chown(probe, *run_as)
        for mode in ("rootns", "userns"):
            spec = {
                "mode": mode,
                "uid": run_as[0],
                "gid": run_as[1],
                "setup_id": SETUP_ID,
                "cwd": str(probe),
                "command": ["true"],
                "net": "none",
                "writable": [str(probe)],
                "tmp": str(probe),
                "hide": [],
                "limits": {},
            }
            env = {"PATH": "/usr/bin:/bin", "R2P_SANDBOX_SPEC": json.dumps(spec)}
            with contextlib.suppress(Exception):
                proc = subprocess.run(
                    [sys.executable, "-I", "-S", str(LAUNCHER)],
                    env=env,
                    capture_output=True,
                    timeout=20,
                    check=False,
                )
                if proc.returncode == 0:
                    return mode
                logger.info("sandbox tier %s unavailable: %s", mode, proc.stderr.decode()[-300:])
        return "none"
    finally:
        shutil.rmtree(probe, ignore_errors=True)


class LocalSandbox:
    name = "local"

    def __init__(self, settings: Settings | None = None, run_as_user: str | None = None) -> None:
        self.settings = settings or get_settings()
        user = self.settings.sandbox_run_as_user if run_as_user is None else run_as_user
        self.run_as: pwd.struct_passwd | None = None
        if user and os.geteuid() == 0:
            self.run_as = pwd.getpwnam(user)
        ids = (self.run_as.pw_uid, self.run_as.pw_gid) if self.run_as else None
        self.tier = detect_tier(ids, self.settings.sandbox_isolation)

    # -------------------------------------------------------------------- description
    @property
    def is_isolated(self) -> bool:
        return self.tier in ("rootns", "userns") and self.run_as is not None

    @property
    def has_loopback(self) -> bool:
        """Whether tests and boot checks can use 127.0.0.1 under NetworkPolicy.NONE."""
        return self.tier != "none" or not self._block_inet

    @property
    def _block_inet(self) -> bool:
        # Without a private network namespace the only airtight network is none at all, which
        # also takes away 127.0.0.1. SANDBOX_BASIC_SOCKETS=true keeps the host network for
        # builds and tests, as installs already have it. Local development always keeps it.
        return (
            self.tier == "none"
            and self.settings.environment == "production"
            and not self.settings.sandbox_basic_sockets
        )

    def describe(self) -> dict:
        from app.sandbox.launcher import landlock_abi

        s = self.settings
        if self.tier in ("rootns", "userns"):
            network = "private loopback only; installs reach package registries via allowlist"
        elif self._block_inet:
            network = "IP sockets blocked (no private network namespace on this host)"
        else:
            network = (
                "host network (basic tier: no private network namespace on this host)"
                if self.settings.environment == "production"
                else "host network (trusted local development only)"
            )
        abi = landlock_abi()
        return {
            "backend": "local",
            "isolation": {"rootns": "namespaces", "userns": "user namespaces"}.get(
                self.tier, "basic"
            ),
            "network": network,
            "filesystem": (
                "private view: server data, secrets and other jobs hidden"
                if self.tier != "none"
                else f"Landlock ABI {abi}: writes only in the job workspace"
                if abi
                else "file permissions only"
            ),
            "user": self.run_as.pw_name if self.run_as else "same as server",
            "landlock_abi": abi,
            "seccomp": True,
            "limits": {
                "memory_mb": s.sandbox_memory_mb,
                "processes": s.sandbox_max_processes,
                "disk_mb": s.sandbox_disk_mb,
                "step_timeout_s": s.step_timeout_seconds,
                "job_timeout_s": s.job_timeout_seconds,
            },
        }

    def _reap_strays(self) -> None:
        """Without a PID namespace, daemons can outlive their command. With one worker, every
        process still owned by the sandbox user is a leftover, so kill them all."""
        if self.tier != "none" or self.run_as is None or self.settings.worker_concurrency != 1:
            return
        denied = False
        for pid in os.listdir("/proc"):
            if pid.isdigit():
                try:
                    if os.stat(f"/proc/{pid}").st_uid == self.run_as.pw_uid:
                        os.kill(int(pid), signal.SIGKILL)
                except PermissionError:
                    denied = True
                except OSError:
                    pass
        if denied:
            # kill(-1) from the sandbox user reaches every process it owns, and nothing else.
            self._signal_as_sandbox_user("-1")

    def _signal_as_sandbox_user(self, target: str) -> None:
        """Send SIGKILL as the sandbox user. Hosts that drop CAP_KILL (Render, some managed
        container platforms) let root change user but not signal another user's processes."""
        if self.run_as is None:
            return
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                [sys.executable, "-I", "-S", "-c", KILL_SNIPPET, target],
                user=self.run_as.pw_uid,
                group=self.run_as.pw_gid,
                extra_groups=[],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=15,
                check=False,
            )

    def _kill_tree(self, proc: subprocess.Popen) -> None:
        """Kill a command's whole process group, even where root may not signal it."""
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            return
        except PermissionError:
            self._signal_as_sandbox_user(str(-proc.pid))
            with contextlib.suppress(OSError):
                proc.kill()

    # -------------------------------------------------------------------------- run
    def _job_root(self, cwd: Path) -> Path:
        workspaces = self.settings.workspaces_dir.resolve()
        cwd = cwd.resolve()
        with contextlib.suppress(ValueError):
            rel = cwd.relative_to(workspaces)
            if rel.parts:
                return workspaces / rel.parts[0]
        return cwd

    def _hidden(self) -> list[str]:
        s = self.settings
        hidden = [str(s.data_dir.resolve()), str(_app_source_dir()), *_ALWAYS_HIDDEN]
        hidden += [str(Path(".env").resolve()), str(Path("backend/.env").resolve())]
        if s.environment == "production":
            # Home directories hold credentials, but a toolchain installed under one (uv in
            # ~/.local/bin on a developer machine) must stay reachable.
            tools = [os.path.realpath(p) for p in os.environ.get("PATH", "").split(":") if p]
            for key in (
                "JAVA_HOME",
                "RUSTUP_HOME",
                "CARGO_HOME",
                "SSL_CERT_FILE",
                "NODE_EXTRA_CA_CERTS",
            ):
                if value := os.environ.get(key):
                    tools.append(os.path.realpath(value))
            hidden += [
                h for h in _PRODUCTION_HIDDEN if not any(t.startswith(h + "/") for t in tools)
            ]
        if s.github_app_private_key_path:
            hidden.append(str(Path(s.github_app_private_key_path).resolve()))
        return [h for h in dict.fromkeys(hidden) if os.path.lexists(h)]

    def _env(self, cwd: Path, tmp: Path, network: NetworkPolicy, extra: dict | None) -> dict:
        env = {k: v for k in _PASSTHROUGH_ENV if (v := os.environ.get(k)) is not None}
        relay = None
        if network is NetworkPolicy.INSTALL:
            if self.tier in ("rootns", "userns"):
                relay = f"127.0.0.1:{RELAY_PORT}"
                for key in _PROXY_ENV:
                    env[key] = f"http://{relay}"
                env["npm_config_proxy"] = env["npm_config_https_proxy"] = f"http://{relay}"
            else:
                env.update({k: v for k in _PROXY_ENV if (v := os.environ.get(k))})
                if proxy := os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy"):
                    relay = proxy.split("://", 1)[-1].rsplit("@", 1)[-1].rstrip("/")
            env["NO_PROXY"] = env["no_proxy"] = "127.0.0.1,localhost"
        else:
            env["GOPROXY"] = "off"
            if self.tier == "none":  # best effort: well-behaved clients fail fast
                for key in _PROXY_ENV:
                    env[key] = "http://127.0.0.1:9"
        inside_tmp = "/tmp" if self.tier != "none" else str(tmp)  # noqa: S108 - private per job
        env["JAVA_TOOL_OPTIONS"] = _java_options(relay, inside_tmp)
        if relay:
            # Maven's HTTP transport ignores the JVM proxy properties; it reads settings.xml.
            host, port = relay.rsplit(":", 1)
            (tmp / "r2p-maven-settings.xml").write_text(MAVEN_PROXY_SETTINGS.format(host, port))
            env["MAVEN_ARGS"] = f"--global-settings {inside_tmp}/r2p-maven-settings.xml"
        env.update(
            {
                "HOME": str(cwd),
                "TMPDIR": inside_tmp,
                # Unix sockets (sbt, Gradle, language servers) need a path under 108 bytes.
                "XDG_RUNTIME_DIR": inside_tmp if self.tier != "none" else _short_path(tmp),
                "PYTHONDONTWRITEBYTECODE": "1",
                "BROWSER": "none",  # dev servers (Create React App) must not try to open one
                "PYTHONHASHSEED": "0",
            }
        )
        budget = self.settings.sandbox_total_memory_mb
        if budget:
            # Let V8 collect garbage before the job's memory cap kills it.
            env["NODE_OPTIONS"] = f"--max-old-space-size={max(96, budget * 3 // 5)}"
            if budget < 1024:
                # Parallel compilers multiply memory: one job at a time on small hosts.
                env.update(CARGO_BUILD_JOBS="1", MAKEFLAGS="-j1", CMAKE_BUILD_PARALLEL_LEVEL="1")
        if extra:
            extra = dict(extra)
            if "NODE_OPTIONS" in extra and "NODE_OPTIONS" in env:  # keep the memory setting
                extra["NODE_OPTIONS"] = f"{env['NODE_OPTIONS']} {extra['NODE_OPTIONS']}"
            env.update(extra)
        return env

    def run(
        self,
        command: list[str],
        *,
        cwd: Path,
        timeout: int,
        network: NetworkPolicy = NetworkPolicy.NONE,
        env: dict[str, str] | None = None,
        report: bool = False,
    ) -> CommandResult:
        s = self.settings
        cwd = cwd.resolve()
        job_root = self._job_root(cwd)
        own_tmp = job_root == cwd  # not inside a job workspace: use a throwaway tmp
        tmp = (
            Path(tempfile.mkdtemp(prefix="r2p-tmp-", dir=s.data_dir.resolve()))
            if own_tmp
            else job_root / "tmp"
        )
        tmp.mkdir(parents=True, exist_ok=True)
        writable = [str(job_root)]
        if s.shared_cache:
            s.cache_dir.mkdir(parents=True, exist_ok=True)
            writable.append(str(s.cache_dir.resolve()))
        if self.run_as is not None:
            ids = (self.run_as.pw_uid, self.run_as.pw_gid)
            for path in {*writable, str(tmp)}:
                _chown_tree(Path(path), *ids)
        child_env = self._env(cwd, tmp, network, env)
        egress_dir = None
        if network is NetworkPolicy.INSTALL and self.tier != "none":
            egress_dir = ensure_egress(
                s.data_dir.resolve() / "run", [*DEFAULT_ALLOWLIST, *s.sandbox_egress_allow]
            )
        mb = 1024 * 1024
        spec = {
            "mode": self.tier,
            "uid": self.run_as.pw_uid if self.run_as else None,
            "gid": self.run_as.pw_gid if self.run_as else None,
            "setup_id": SETUP_ID,
            "cwd": str(cwd),
            "command": command,
            "net": network.value,
            "egress_dir": str(egress_dir) if egress_dir else None,
            "relay_port": RELAY_PORT,
            "writable": writable,
            "tmp": str(tmp),
            "hide": self._hidden(),
            "block_inet": self._block_inet and network is NetworkPolicy.NONE,
            "limits": {
                # RLIMIT_DATA caps memory that is actually writable. RLIMIT_AS would also count
                # the large PROT_NONE reservations V8, the JVM and Go make up front.
                "RLIMIT_DATA": s.sandbox_data_limit_mb * mb,
                "RLIMIT_FSIZE": s.sandbox_max_file_mb * mb,
                "RLIMIT_CORE": 0,
                "RLIMIT_NPROC": s.sandbox_max_processes,
                "RLIMIT_NOFILE": 8192,
            },
            "report": report,
        }
        child_env["R2P_SANDBOX_SPEC"] = json.dumps(spec)

        start = time.monotonic()
        proc = subprocess.Popen(
            [sys.executable, "-I", "-S", str(LAUNCHER)],
            cwd=cwd,
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        limit = s.sandbox_max_output_kb * 1024
        out, err = _Tail(proc.stdout, limit), _Tail(proc.stderr, limit)
        deadline = start + timeout
        disk_budget = s.sandbox_disk_mb * mb
        memory_budget = s.sandbox_total_memory_mb * mb if self.run_as else 0
        killed_for = ""
        next_disk_check = start + 2
        while proc.poll() is None:
            now = time.monotonic()
            if now >= deadline:
                killed_for = "timeout"
            elif memory_budget and _resident_bytes(self.run_as.pw_uid) > memory_budget:
                killed_for = "memory"
            elif now >= next_disk_check:
                next_disk_check = now + 5
                if _tree_size(job_root, disk_budget) > disk_budget:
                    killed_for = "disk"
            if killed_for:
                self._kill_tree(proc)
                # A launcher that cannot be signalled exits on its own once its sandboxed
                # children are gone, so do not wait for it forever.
                with contextlib.suppress(subprocess.TimeoutExpired):
                    proc.wait(timeout=60)
                break
            time.sleep(0.05 if now - start < 2 else 0.5 if memory_budget else 0.2)
        stderr = err.text()
        self._reap_strays()
        if killed_for == "disk":
            stderr += f"\n[sandbox] stopped: the job used more than {s.sandbox_disk_mb} MB of disk"
        elif killed_for == "memory":
            stderr += (
                f"\n[sandbox] stopped: the job used more than {s.sandbox_total_memory_mb} MB "
                "of memory"
            )
        if own_tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        return CommandResult(
            command=command,
            returncode=-9 if killed_for else proc.returncode,
            stdout=_drop_jvm_banner(out.text()),
            stderr=_drop_jvm_banner(stderr),
            timed_out=killed_for == "timeout",
            duration_s=round(time.monotonic() - start, 2),
        )

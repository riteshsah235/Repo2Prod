"""Subprocess sandbox for trusted local development.

A virtualenv is not a security boundary: this backend only scrubs the environment, confines
the working directory, kills the whole process group on timeout and applies rlimits.
Use the docker backend (ideally with gVisor) for any repository you did not write.

When SANDBOX_RUN_AS_USER is set and the server runs as root (the bundled Dockerfile), every
command runs as that unprivileged user instead. The child then cannot read the server's
/proc/<pid>/environ (database URL, GitHub key) or the artifacts of other jobs.
"""

from __future__ import annotations

import contextlib
import os
import pwd
import resource
import signal
import subprocess
import time
from pathlib import Path

from app.sandbox.base import CommandResult, NetworkPolicy

_PASSTHROUGH_ENV = (
    "PATH",
    "LANG",
    "LC_ALL",
    "TZ",
    "SSL_CERT_FILE",
    "REQUESTS_CA_BUNDLE",
    "UV_CACHE_DIR",
    "UV_SYSTEM_CERTS",
    "UV_NATIVE_TLS",
    "UV_PYTHON",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
    "https_proxy",
    "http_proxy",
    "no_proxy",
    "GOPROXY",
    "GOSUMDB",
    "npm_config_registry",
    "JAVA_HOME",
    "RUSTUP_HOME",
    "DOTNET_CLI_TELEMETRY_OPTOUT",
    "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT",
)
_NETWORK_ENV = {"HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"}
# Toolchain caches live outside the workspace and are shared between jobs.
_CACHE_ENV = (
    "UV_CACHE_DIR",
    "GOMODCACHE",
    "GOCACHE",
    "GOPATH",
    "npm_config_cache",
    "R2P_MAVEN_REPO",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "GRADLE_USER_HOME",
    "CARGO_HOME",
    "BUNDLE_PATH",
    "GEM_HOME",
    "COMPOSER_HOME",
    "NUGET_PACKAGES",
    "MIX_HOME",
    "HEX_HOME",
)
# JVM proxy settings ride on JAVA_TOOL_OPTIONS; only installs may use them.
_INSTALL_ONLY_ENV = ("JAVA_TOOL_OPTIONS",)
MAX_OUTPUT_BYTES = 1_000_000


def _limits() -> None:  # runs in the child before exec
    os.setsid()
    two_gb = 2 * 1024**3
    for limit, value in (
        # RLIMIT_DATA caps memory that is actually writable. RLIMIT_AS would also count the
        # large PROT_NONE reservations V8 (Node.js), the JVM and Go make up front.
        (resource.RLIMIT_DATA, 2 * two_gb),
        (resource.RLIMIT_FSIZE, two_gb),
        (resource.RLIMIT_CORE, 0),
    ):
        with contextlib.suppress(ValueError, OSError):
            resource.setrlimit(limit, (value, value))


def _chown_tree(root: Path, uid: int, gid: int) -> None:
    os.chown(root, uid, gid)
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            with contextlib.suppress(FileNotFoundError):
                os.chown(os.path.join(dirpath, name), uid, gid, follow_symlinks=False)


class LocalSandbox:
    name = "local"
    is_isolated = False

    def __init__(self, run_as_user: str = "") -> None:
        self.run_as: pwd.struct_passwd | None = None
        if run_as_user and os.geteuid() == 0:
            self.run_as = pwd.getpwnam(run_as_user)

    def run(
        self,
        command: list[str],
        *,
        cwd: Path,
        timeout: int,
        network: NetworkPolicy = NetworkPolicy.NONE,
        env: dict[str, str] | None = None,
    ) -> CommandResult:
        child_env = {k: v for k in _PASSTHROUGH_ENV if (v := os.environ.get(k)) is not None}
        if network is NetworkPolicy.NONE:
            # Best effort only: point proxies at a closed port so well-behaved clients fail fast.
            for key in _NETWORK_ENV:
                child_env[key] = "http://127.0.0.1:9"
            child_env["GOPROXY"] = "off"
        else:
            child_env.update({k: v for k in _INSTALL_ONLY_ENV if (v := os.environ.get(k))})
        child_env.update({"HOME": str(cwd), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"})
        if env:
            child_env.update(env)

        identity: dict = {}
        if self.run_as is not None:
            _chown_tree(cwd, self.run_as.pw_uid, self.run_as.pw_gid)
            for key in _CACHE_ENV:
                cache = child_env.get(key)
                if (
                    cache
                    and Path(cache).is_dir()
                    and Path(cache).stat().st_uid != self.run_as.pw_uid
                ):
                    _chown_tree(Path(cache), self.run_as.pw_uid, self.run_as.pw_gid)
            identity = {"user": self.run_as.pw_uid, "group": self.run_as.pw_gid, "extra_groups": []}

        start = time.monotonic()
        proc = subprocess.Popen(
            command,
            cwd=cwd,
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            preexec_fn=_limits,
            **identity,
        )
        try:
            out, err = proc.communicate(timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            out, err = proc.communicate()
            timed_out = True
        return CommandResult(
            command=command,
            returncode=proc.returncode if not timed_out else -9,
            stdout=out[-MAX_OUTPUT_BYTES:].decode(errors="replace"),
            stderr=err[-MAX_OUTPUT_BYTES:].decode(errors="replace"),
            timed_out=timed_out,
            duration_s=round(time.monotonic() - start, 2),
        )

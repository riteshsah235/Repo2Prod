from __future__ import annotations

import enum
import signal
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class NetworkPolicy(enum.StrEnum):
    NONE = "none"  # tests, golden runs and boot checks
    INSTALL = "install"  # package index only (enforced by the docker backend)


@dataclass(slots=True)
class CommandResult:
    command: list[str]
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    duration_s: float = 0.0

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    def tail(self, chars: int = 3000) -> str:
        text = (self.stdout + ("\n" + self.stderr if self.stderr else "")).strip()
        return text[-chars:] if text else self.silent_failure()

    def silent_failure(self) -> str:
        """Say how a command that printed nothing ended, so a failure is never blank."""
        if self.timed_out:
            return f"(no output: stopped after {self.duration_s:.0f}s, the time limit)"
        if self.returncode == 0:
            return ""
        how = f"exit code {self.returncode}"
        number = self.returncode - 128 if self.returncode > 128 else -self.returncode
        if number in {s.value for s in signal.Signals}:
            how += f", killed by {signal.Signals(number).name}"
        return f"(no output: {how})"


class Sandbox(Protocol):
    name: str

    @property
    def is_isolated(self) -> bool: ...

    def run(
        self,
        command: list[str],
        *,
        cwd: Path,
        timeout: int,
        network: NetworkPolicy = NetworkPolicy.NONE,
        env: dict[str, str] | None = None,
    ) -> CommandResult: ...


def get_sandbox() -> Sandbox:
    from app.config import get_settings

    settings = get_settings()
    if settings.sandbox_backend == "docker":
        from app.sandbox.docker import DockerSandbox

        return DockerSandbox(
            image=settings.sandbox_docker_image, runtime=settings.sandbox_docker_runtime
        )
    from app.sandbox.local import LocalSandbox

    return LocalSandbox(settings)


def sandbox_status(settings=None) -> dict:
    """What isolation this server gives repository code, and whether it may run strangers' code."""
    from app.config import get_settings

    s = settings or get_settings()
    if s.sandbox_backend == "docker":
        return {
            "backend": "docker",
            "isolation": f"container {s.sandbox_docker_runtime}".strip(),
            "network": "none for tests; bridge for installs",
            "ready": True,
            "reason": "",
        }
    from app.sandbox.local import LocalSandbox

    box = LocalSandbox(s)
    info = box.describe()
    ready, reason = True, ""
    if s.environment == "production" and not s.sandbox_allow_unsafe_local:
        if box.run_as is None:
            ready = False
            reason = "SANDBOX_RUN_AS_USER is not set or the server is not root"
        elif not box.is_isolated and not s.sandbox_allow_weak_isolation:
            ready = False
            reason = (
                "this host does not allow Linux namespaces, so code cannot get a private "
                "network; set SANDBOX_ALLOW_WEAK_ISOLATION=true to accept the basic tier"
            )
        elif s.sandbox_isolation == "namespaces" and not box.is_isolated:
            ready, reason = False, "SANDBOX_ISOLATION=namespaces but namespaces are unavailable"
    info.update(ready=ready, reason=reason)
    return info

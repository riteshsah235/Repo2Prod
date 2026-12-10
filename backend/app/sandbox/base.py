from __future__ import annotations

import enum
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
        return text[-chars:]


class Sandbox(Protocol):
    name: str
    is_isolated: bool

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

    return LocalSandbox(run_as_user=settings.sandbox_run_as_user)

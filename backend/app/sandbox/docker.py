"""Docker sandbox: one throwaway container per command, no network unless installing.

Set SANDBOX_DOCKER_RUNTIME=runsc to run under gVisor. In production the same interface
is implemented by a microVM provider (E2B, Modal, Daytona) with a domain allowlist.
"""

from __future__ import annotations

import subprocess
import time
import uuid
from pathlib import Path

from app.sandbox.base import CommandResult, NetworkPolicy


class DockerSandbox:
    name = "docker"
    is_isolated = True

    def __init__(self, image: str, runtime: str = "") -> None:
        self.image = image
        self.runtime = runtime

    def build_command(
        self, command: list[str], *, cwd: Path, network: NetworkPolicy, env: dict[str, str] | None
    ) -> tuple[str, list[str]]:
        name = f"r2p-{uuid.uuid4().hex[:12]}"
        args = [
            "docker",
            "run",
            "--rm",
            "--name",
            name,
            "--network",
            "none" if network is NetworkPolicy.NONE else "bridge",
            "--cpus",
            "2",
            "--memory",
            "4g",
            "--pids-limit",
            "512",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            "1000:1000",
            "-e",
            "HOME=/workspace",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-v",
            f"{cwd.resolve()}:/workspace",
            "-w",
            "/workspace",
        ]
        if self.runtime:
            args += ["--runtime", self.runtime]
        for key, value in (env or {}).items():
            args += ["-e", f"{key}={value}"]
        return name, [*args, self.image, *command]

    def run(
        self,
        command: list[str],
        *,
        cwd: Path,
        timeout: int,
        network: NetworkPolicy = NetworkPolicy.NONE,
        env: dict[str, str] | None = None,
    ) -> CommandResult:
        name, docker_cmd = self.build_command(command, cwd=cwd, network=network, env=env)
        start = time.monotonic()
        try:
            proc = subprocess.run(docker_cmd, capture_output=True, timeout=timeout, check=False)
            return CommandResult(
                command=command,
                returncode=proc.returncode,
                stdout=proc.stdout.decode(errors="replace"),
                stderr=proc.stderr.decode(errors="replace"),
                duration_s=round(time.monotonic() - start, 2),
            )
        except subprocess.TimeoutExpired as exc:
            subprocess.run(["docker", "kill", name], capture_output=True, check=False)
            return CommandResult(
                command=command,
                returncode=-9,
                stdout=(exc.stdout or b"").decode(errors="replace"),
                stderr=(exc.stderr or b"").decode(errors="replace"),
                timed_out=True,
                duration_s=round(time.monotonic() - start, 2),
            )

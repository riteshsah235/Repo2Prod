"""Clone a repository safely and enforce the size caps before any analysis."""

from __future__ import annotations

import base64
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.adapters.base import LANGUAGE_BY_SUFFIX
from app.config import Settings
from app.pipeline.context import PipelineError
from app.pipeline.files import iter_files, iter_symlinks

GITHUB_URL = re.compile(
    r"^https://github\.com/(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/"
    r"(?P<repo>[A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$"
)
# Every language Repo2Prod recognises, plus web pages (static sites) and build files.
SOURCE_SUFFIXES = set(LANGUAGE_BY_SUFFIX) | {".html", ".htm", ".css", ".vue", ".svelte"}
SOURCE_NAMES = {"Dockerfile", "Makefile", "CMakeLists.txt"}
DATA_SUFFIXES = {
    ".csv",
    ".parquet",
    ".pkl",
    ".pickle",
    ".joblib",
    ".h5",
    ".pt",
    ".pth",
    ".onnx",
    ".npy",
    ".npz",
    ".bin",
    ".safetensors",
    ".zip",
    ".gz",
    ".tar",
}
IGNORED_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__"}


@dataclass(slots=True, frozen=True)
class RepoRef:
    url: str
    full_name: str
    is_local: bool = False


def parse_repo_url(url: str, *, allow_local: bool) -> RepoRef:
    url = url.strip()
    match = GITHUB_URL.match(url)
    if match:
        owner, repo = match.group("owner"), match.group("repo")
        if repo in {".", ".."}:
            raise PipelineError("That does not look like a GitHub repository URL.")
        return RepoRef(f"https://github.com/{owner}/{repo}.git", f"{owner}/{repo}")
    if allow_local:
        path = Path(url.removeprefix("file://")).expanduser()
        if path.is_dir():
            return RepoRef(str(path.resolve()), f"local/{path.resolve().name}", is_local=True)
    raise PipelineError("Paste a public GitHub repository URL, like https://github.com/owner/repo")


def _git_env() -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        in {
            "PATH",
            "HOME",
            "HTTPS_PROXY",
            "HTTP_PROXY",
            "NO_PROXY",
            "https_proxy",
            "http_proxy",
            "no_proxy",
            "SSL_CERT_FILE",
            "GIT_SSL_CAINFO",
        }
    }
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_LFS_SKIP_SMUDGE": "1"})
    return env


def _git_cmd(
    args: list[str],
    cwd: Path | None = None,
    token: str | None = None,
    git_dir: Path | None = None,
) -> list[str]:
    cmd = [
        "git",
        "-c",
        "protocol.file.allow=user",
        "-c",
        "core.symlinks=false",
        "-c",
        "advice.detachedHead=false",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.hooksPath=/dev/null",
    ]
    if git_dir is not None:
        # The work tree belongs to the sandbox user; the git dir is the server's own.
        cmd += ["-c", "safe.directory=*", "--git-dir", str(git_dir), "--work-tree", str(cwd)]
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        cmd += ["-c", f"http.extraHeader=Authorization: Basic {basic}"]
    return [*cmd, *args]


def run_git(
    args: list[str],
    cwd: Path | None = None,
    timeout: int = 120,
    token: str | None = None,
    git_dir: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        _git_cmd(args, cwd, token, git_dir),
        cwd=cwd,
        env=_git_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",  # file names and diffs in other encodings must not crash a run
        timeout=timeout,
        check=False,
    )


PROGRESS = re.compile(
    r"(Receiving objects|Resolving deltas|Updating files|Checking out files):\s+(\d+)%"
)


def _human(seconds: int) -> str:
    return f"{seconds // 60} minutes" if seconds >= 120 else f"{seconds} seconds"


def clone(
    ref: RepoRef,
    dest: Path,
    *,
    branch: str | None,
    token: str | None,
    timeout: int = 900,
    stall_timeout: int = 180,
    on_progress: Callable[[str], None] | None = None,
) -> None:
    """Shallow-clone ``ref`` into ``dest``.

    git's progress output is streamed to ``on_progress`` (at most every few seconds), and
    the clone is stopped when it runs past ``timeout`` or git prints nothing for
    ``stall_timeout`` seconds, so a slow or stuck clone fails with a clear message instead
    of hanging the job.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    args = ["clone", "--progress", "--depth", "1", "--single-branch", "--no-tags"]
    if branch:
        args += ["--branch", branch]
    source = ref.url if not ref.is_local else Path(ref.url).as_uri()
    proc = subprocess.Popen(
        _git_cmd([*args, "--", source, str(dest)], token=token),
        env=_git_env(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    tail: list[str] = []
    last_output = [time.monotonic()]
    last_report = [0.0, ""]

    def pump() -> None:
        assert proc.stderr is not None
        buf = b""
        while chunk := proc.stderr.read1(4096):
            last_output[0] = time.monotonic()
            buf += chunk
            *lines, buf = re.split(rb"[\r\n]", buf)
            for raw in lines:
                line = raw.decode(errors="replace").strip()
                if not line:
                    continue
                tail.append(line)
                del tail[:-20]
                m = PROGRESS.search(line)
                now = time.monotonic()
                if on_progress and m and now - last_report[0] >= 5 and m[0] != last_report[1]:
                    last_report[0], last_report[1] = now, m[0]
                    on_progress(line.removeprefix("remote: "))
        if buf.strip():
            tail.append(buf.decode(errors="replace").strip())

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    started = time.monotonic()
    failure = None
    while proc.poll() is None:
        time.sleep(0.5)
        now = time.monotonic()
        if now - started > timeout:
            failure = (
                f"Cloning took longer than {_human(timeout)}, so it was stopped. The repository "
                "may be very large or GitHub may be slow right now; try again, or try a branch "
                "with less history and fewer large files."
            )
        elif now - last_output[0] > stall_timeout:
            failure = (
                f"Cloning stalled: git received nothing for {_human(stall_timeout)}. "
                "GitHub may be slow or the connection dropped; please try again."
            )
        if failure:
            _kill_group(proc)
            break
    reader.join(timeout=5)
    if failure:
        shutil.rmtree(dest, ignore_errors=True)
        raise PipelineError(failure)
    if proc.returncode != 0:
        errors = [ln for ln in tail if not PROGRESS.search(ln)]
        hint = errors[-1] if errors else "unknown error"
        lower = hint.lower()
        if "remote branch" in lower and "not found" in lower:
            hint = f"the branch {branch!r} does not exist"
        elif "not found" in lower or "could not read username" in lower:
            hint = "repository not found, or it is private and the Repo2Prod App is not installed"
        elif "no space left" in lower:
            hint = "the server ran out of disk space for this repository"
        raise PipelineError(f"Could not clone the repository: {hint}")


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()
    proc.wait(timeout=10)


def remove_symlinks(root: Path) -> int:
    """Symlinks could point outside the workspace (e.g. /etc/passwd); drop them all."""
    removed = 0
    for path in list(iter_symlinks(root)):
        path.unlink()
        removed += 1
    return removed


def measure(root: Path) -> tuple[int, int, list[str]]:
    """Return (bytes excluding .git and data files, source file count, data files)."""
    total = 0
    sources = 0
    data_files: list[str] = []
    for rel, path in iter_files(root, skip_dirs=IGNORED_DIRS):
        suffix = path.suffix.lower()
        if suffix in DATA_SUFFIXES:
            data_files.append(rel)
            continue
        try:
            total += path.stat().st_size
        except OSError:
            continue
        if suffix in SOURCE_SUFFIXES or path.name in SOURCE_NAMES:
            sources += 1
    return total, sources, sorted(data_files)


def enforce_caps(root: Path, settings: Settings) -> dict:
    size, sources, data_files = measure(root)
    if settings.max_repo_mb and size > settings.max_repo_mb * 1024 * 1024:
        raise PipelineError(
            f"The repository is {size / 1024 / 1024:.1f} MB of code; the limit is "
            f"{settings.max_repo_mb} MB."
        )
    if settings.max_source_files and sources > settings.max_source_files:
        raise PipelineError(
            f"The repository has {sources} source files; the limit is {settings.max_source_files}."
        )
    if sources == 0:
        raise PipelineError("No source files were found in the repository.")
    return {"size_bytes": size, "source_files": sources, "data_files": data_files}


def head_info(repo: Path) -> tuple[str | None, str | None]:
    proc = run_git(["log", "-1", "--format=%H %cI"], cwd=repo, timeout=30)
    if proc.returncode != 0 or not proc.stdout.strip():
        return None, None
    sha, date = proc.stdout.strip().split(" ", 1)
    return sha, date


def make_working_copy(src: Path, dest: Path, git_dir: Path) -> None:
    """Copy the clone to the output folder and move both copies' git metadata out of the
    workspace, where code from the repository can never write to it."""
    shutil.copytree(src, dest, symlinks=False, ignore=shutil.ignore_patterns(".git"))
    git_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(git_dir, ignore_errors=True)
    shutil.copytree(src / ".git", git_dir, symlinks=False)
    shutil.rmtree(src / ".git", ignore_errors=True)
    exclude = git_dir / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    with exclude.open("a") as fh:
        fh.write(
            "\n.r2p/\n__pycache__/\n.pytest_cache/\n.ruff_cache/\n.coverage\n"
            "node_modules/\ntarget/\ncoverage/\n/vendor/\n/build/\n/obj/\n/.build/\n/_build/\n"
            "/deps/\n.dart_tool/\n"
        )

"""Turn the working copy into a diff, downloadable artifacts and (when possible) a GitHub PR."""

from __future__ import annotations

import io
import os
import shutil
import zipfile
from pathlib import Path
from typing import Any

from app.analyzers.secrets import redact
from app.db import session_scope
from app.events import emit
from app.integrations.github import GitHubClient, GitHubError
from app.models import JobArtifact, JobOutcome
from app.pipeline.context import PipelineContext
from app.pipeline.files import iter_files
from app.pipeline.workspace import run_git

BOT_IDENTITY = ["-c", "user.name=Repo2Prod", "-c", "user.email=bot@repo2prod.dev"]
MAX_DIFF_BYTES = 2_000_000


# Lets a `/repo2prod rerun` comment find the run behind a pull request (app/api/webhooks.py).
JOB_MARKER_TEMPLATE = "<!-- repo2prod:job={job_id} -->"
ARTIFACTS = {"patch": "changes.patch", "zip": "repo.zip"}


def save_artifact(job_id: str, name: str, data: bytes) -> None:
    """Downloads live in the database: the API may run on another machine than the worker,
    and a free host can wipe its disk on every restart."""
    with session_scope() as session:
        session.merge(JobArtifact(job_id=job_id, name=name, data=data))


def load_artifact(job_id: str, name: str) -> bytes | None:
    with session_scope() as session:
        row = session.get(JobArtifact, (job_id, name))
        return bytes(row.data) if row is not None else None


SCRATCH_DIRS = {".r2p", "__pycache__", ".pytest_cache", ".ruff_cache"}
# Build output and installed packages: removed unless the original repo tracked them.
BUILD_DIRS = {
    "node_modules",
    "target",
    "coverage",
    "vendor",
    "build",
    ".build",
    "_build",
    "deps",
    ".dart_tool",
    # JavaScript build output (the build gate runs `npm run build`)
    "dist",
    ".next",
    ".nuxt",
    ".output",
    ".svelte-kit",
    ".turbo",
    ".vercel",
}
# Written under $HOME (the workspace) by toolchains; never part of a PR unless tracked.
HOME_DIRS = {
    ".config",
    ".cache",
    ".npm",
    ".m2",
    ".gradle",
    ".java",
    "go",
    ".cargo",
    ".rustup",
    ".bundle",
    ".gem",
    ".composer",
    ".mix",
    ".hex",
    ".nuget",
    ".dotnet",
    ".local",
    ".pub-cache",
    ".swiftpm",
}


def _stage_changes(out: Path, original: Path, git_dir: Path) -> None:
    # Top-down, so a removed folder is never walked (an installed node_modules can hold
    # hundreds of thousands of files).
    for dirpath, dirnames, filenames in os.walk(out, followlinks=False):
        parent = Path(dirpath)
        if parent == out and ".git" in dirnames:
            dirnames.remove(".git")
        for name in list(dirnames):
            path = parent / name
            rel = path.relative_to(out)
            tool_dir = name in BUILD_DIRS | HOME_DIRS or (
                # .NET writes bin/ and obj/ next to each project file
                name in {"bin", "obj"}
                and any(parent.glob("*.csproj")) | any(parent.glob("*.fsproj"))
            )
            if name in SCRATCH_DIRS or (tool_dir and not (original / rel).exists()):
                shutil.rmtree(path, ignore_errors=True)
                dirnames.remove(name)
        if ".coverage" in filenames:
            (parent / ".coverage").unlink(missing_ok=True)
    run_git(["add", "-A"], cwd=out, git_dir=git_dir)


def changed_files(out: Path, git_dir: Path) -> list[dict[str, Any]]:
    numstat = run_git(["diff", "--cached", "--numstat"], cwd=out, git_dir=git_dir).stdout
    status = run_git(["diff", "--cached", "--name-status"], cwd=out, git_dir=git_dir).stdout
    kinds = {}
    for line in status.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            kinds[parts[-1]] = {"A": "added", "M": "modified", "D": "deleted"}.get(
                parts[0][0], "changed"
            )
    files = []
    for line in numstat.splitlines():
        add, delete, path = ([*line.split("\t"), "", "", ""])[:3]
        files.append(
            {
                "path": path,
                "status": kinds.get(path, "changed"),
                "additions": int(add) if add.isdigit() else 0,
                "deletions": int(delete) if delete.isdigit() else 0,
            }
        )
    return sorted(files, key=lambda f: (f["status"] != "added", f["path"]))


def build_artifacts(ctx: PipelineContext) -> dict[str, Any]:
    out = ctx.out_dir
    _stage_changes(out, ctx.repo_dir, ctx.git_dir)
    diff = run_git(
        ["diff", "--cached", "--no-color"], cwd=out, timeout=120, git_dir=ctx.git_dir
    ).stdout
    # Removed lines would echo old secrets; the viewable patch never contains them.
    save_artifact(ctx.job_id, ARTIFACTS["patch"], redact(diff, ctx.secrets).encode())
    buffer = io.BytesIO()
    limit = ctx.settings.artifact_max_mb * 1024 * 1024
    too_big = False
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, path in iter_files(out):
            if rel == ".git" or rel.startswith(".git/"):
                continue
            zf.write(path, rel)
            if buffer.tell() > limit:  # stop early: never hold a huge zip in memory
                too_big = True
                break
    if not too_big and buffer.tell() <= limit:
        save_artifact(ctx.job_id, ARTIFACTS["zip"], buffer.getvalue())
    else:
        ctx.notes.append(
            f"The zip download was skipped because it is over {ctx.settings.artifact_max_mb} MB; "
            "the patch and the pull request have every change."
        )
    files = changed_files(out, ctx.git_dir)
    return {"files": files, "diff_bytes": len(diff.encode())}


def pr_body(ctx: PipelineContext, outcome: JobOutcome, files: list[dict]) -> str:
    sc = ctx.scorecard

    def fmt(v: Any, suffix: str = "") -> str:
        return "-" if v is None else f"{v}{suffix}"

    status = {
        JobOutcome.READY: "All gates passed. Ready to review and merge.",
        JobOutcome.DRAFT: "Some gates failed. Opened as a draft with diagnostics below.",
        JobOutcome.REPORT: "Readiness report only (no adapter for this language yet).",
    }[outcome]
    rows = [
        ("Test coverage", fmt(sc.get("coverage_before"), "%"), fmt(sc.get("coverage_after"), "%")),
        ("Avg. complexity", fmt(sc.get("complexity_before")), fmt(sc.get("complexity_after"))),
        (
            "Maintainability",
            fmt(sc.get("maintainability_before")),
            fmt(sc.get("maintainability_after")),
        ),
        ("Lint errors", fmt(sc.get("lint_errors_before")), fmt(sc.get("lint_errors_after"))),
        (
            "Secrets in code",
            fmt(sc.get("secrets_found")),
            "0" if outcome != JobOutcome.DRAFT else "-",
        ),
    ]
    lines = [
        f"## Repo2Prod hardening\n\n{status}\n",
        "| Metric | Before | After |",
        "| --- | --- | --- |",
        *[f"| {a} | {b} | {c} |" for a, b, c in rows],
        "",
        f"**Tests:** {sc.get('tests_passed', 0)}/{sc.get('tests_generated', 0)} passed. "
        f"**Behaviour preserved:** {sc.get('golden_tests_passed', 0)}/"
        f"{sc.get('golden_tests_recorded', 0)} original outputs reproduced.",
        "",
        "### Gates",
        "",
        "| Gate | Result |",
        "| --- | --- |",
    ]
    for g in ctx.gates:
        icon = "skipped" if g.skipped else ("pass" if g.passed else "**fail**")
        lines.append(f"| {g.label} | {icon}: {g.summary} |")
    parts = ctx.report.get("parts") or []
    if parts:
        lines += [
            "",
            "### Parts",
            "",
            "| Folder | Language | Gates passed | Gates failed |",
            "| --- | --- | --- | --- |",
            *[
                f"| `{p['part']}/` | {p['language']} | {p['gates_passed']} | {p['gates_failed']} |"
                for p in parts
            ],
        ]
    secrets = sorted({s.env_name for s in ctx.secrets})
    if secrets:
        lines += [
            "",
            "### Rotate these keys now",
            "",
            "They were committed to git and are still in its history:",
            "",
            *[f"- `{name}`" for name in secrets],
        ]
    failing = [g for g in ctx.gates if not g.passed and not g.skipped]
    if failing:
        lines += ["", "### Diagnostics", ""]
        for g in failing:
            lines += [
                f"<details><summary>{g.label}</summary>",
                "",
                "```",
                g.output[-2500:],
                "```",
                "",
                "</details>",
            ]
    if ctx.notes:
        lines += ["", "### Notes", "", *[f"- {n}" for n in ctx.notes]]
    lines += [
        "",
        "Pushed fixes or changed the repository? Comment `/repo2prod rerun` on this pull "
        "request to run Repo2Prod again.",
        "",
        f"<sub>{len(files)} files changed · generated by Repo2Prod</sub>",
        JOB_MARKER_TEMPLATE.format(job_id=ctx.job_id),
    ]
    return "\n".join(lines)


def publish(ctx: PipelineContext, outcome: JobOutcome, github: GitHubClient) -> str | None:
    """Open a PR when GitHub access exists; return its URL (artifacts are always built)."""
    if ctx.repo_url.startswith("/") or not github.configured:
        emit(
            ctx.job_id,
            "PUBLISHING",
            "GitHub publishing is not configured; your patch and zip are ready to download",
        )
        return None
    token = github.token_for(ctx.repo_full_name)
    if not token:
        emit(
            ctx.job_id,
            "PUBLISHING",
            "The Repo2Prod GitHub App is not installed on this repo; download the patch instead",
            level="warning",
        )
        return None
    branch = f"repo2prod/harden-{ctx.job_id[:8]}"
    base = (
        run_git(
            ["rev-parse", "--abbrev-ref", "HEAD"], cwd=ctx.out_dir, git_dir=ctx.git_dir
        ).stdout.strip()
        or "main"
    )
    title = "Repo2Prod: production-ready service" + (
        " (draft)" if outcome != JobOutcome.READY else ""
    )
    out = ctx.out_dir
    steps = [
        ["checkout", "-b", branch],
        [*BOT_IDENTITY, "commit", "-m", f"{title}\n\nGenerated by Repo2Prod job {ctx.job_id}."],
    ]
    for args in steps:
        proc = run_git(args, cwd=out, git_dir=ctx.git_dir)
        if proc.returncode != 0:
            emit(
                ctx.job_id,
                "PUBLISHING",
                f"git {args[0]} failed: {proc.stderr[-300:]}",
                level="warning",
            )
            return None
    push = run_git(
        ["push", ctx.repo_url, f"HEAD:refs/heads/{branch}"],
        cwd=out,
        token=token,
        timeout=180,
        git_dir=ctx.git_dir,
    )
    if push.returncode != 0:
        emit(
            ctx.job_id,
            "PUBLISHING",
            "Push was refused (no write access?); download the patch instead",
            level="warning",
        )
        return None
    files = ctx.report.get("files", [])
    try:
        url = github.open_pull_request(
            token,
            ctx.repo_full_name,
            head=branch,
            base=base,
            title=title,
            body=pr_body(ctx, outcome, files),
            draft=outcome != JobOutcome.READY,
        )
    except (GitHubError, Exception) as exc:
        emit(ctx.job_id, "PUBLISHING", f"Could not open the PR: {exc}", level="warning")
        return None
    emit(ctx.job_id, "PUBLISHING", f"Opened pull request {url}")
    return url

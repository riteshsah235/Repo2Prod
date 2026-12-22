"""Real-repo benchmark: run the whole pipeline on pinned public repositories.

    uv run python scripts/benchmark.py                    # every repo in benchmark/repos.txt
    uv run python scripts/benchmark.py --only Go --jobs 2
    uv run python scripts/benchmark.py --report           # rebuild the summary from results

Each repo runs in its own process with its own data directory, through the same sandbox
settings as the server (export SANDBOX_RUN_AS_USER=sandbox to test the production sandbox).
Results go to benchmark/results/<repo>.json and the summary to benchmark/RESULTS.md.

A repo "passes" when it ends READY: every gate green, so the PR would open ready for review.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
LIST = BACKEND / "benchmark" / "repos.txt"
RESULTS = BACKEND / "benchmark" / "results"
SUMMARY = BACKEND / "benchmark" / "RESULTS.md"
STABLE_BAR = 0.8  # share of READY runs a language needs, with no crashes, to be called stable


def load(only: str | None) -> list[tuple[str, str, str]]:
    entries = []
    for line in LIST.read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        group, repo, sha = (p.strip() for p in line.split("|"))
        wanted = [o.strip() for o in (only or "").split(",") if o.strip()]
        # "Java" means the Java group, not JavaScript; "Python" still matches "Python + Jupyter".
        g = group.lower()
        if not wanted or any(
            o.lower() == g or g.startswith(o.lower() + " ") or o == repo for o in wanted
        ):
            entries.append((group, repo, sha))
    return entries


def checkout(repo: str, sha: str, cache: Path) -> Path:
    dest = cache / repo.replace("/", "__")
    if (dest / ".git").exists():
        head = subprocess.run(
            ["git", "-C", str(dest), "rev-parse", "HEAD"], capture_output=True, text=True
        )
        if head.stdout.strip() == sha:
            return dest
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    git = ["git", "-C", str(dest)]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "remote", "add", "origin", f"https://github.com/{repo}.git"], check=True)
    subprocess.run([*git, "fetch", "-q", "--depth", "1", "origin", sha], check=True, timeout=300)
    subprocess.run([*git, "checkout", "-q", "FETCH_HEAD"], check=True)
    return dest


def _clip(text: str, keep: int = 1500) -> str:
    """Head and tail of a gate's output: failures are listed first, the run ends last."""
    return text if len(text) <= 2 * keep else text[:keep] + "\n...\n" + text[-keep:]


def run_single(path: str, name: str, out: str) -> None:
    """Child process: one job, one fresh database."""
    sys.path.insert(0, str(BACKEND))
    from app.config import get_settings
    from app.db import init_db, session_scope
    from app.models import Job, JobEvent, User
    from app.worker import Worker

    settings = get_settings()
    init_db()
    with session_scope() as s:
        user = User(token_hash="b" * 64)
        s.add(user)
        s.flush()
        job = Job(user_id=user.id, repo_url=path, repo_full_name=name)
        s.add(job)
        s.flush()
        job_id = job.id
    start = time.monotonic()
    Worker(settings).run_once()
    with session_scope() as s:
        job = s.get(Job, job_id)
        gates = job.gates or []
        result = {
            "repo": name,
            "language": job.language,
            "status": job.status.value,
            "outcome": job.outcome.value if job.outcome else None,
            "error": job.error_summary,
            "duration_s": round(time.monotonic() - start, 1),
            "gates": {
                g["name"]: "skipped" if g["skipped"] else "pass" if g["passed"] else "fail"
                for g in gates
            },
            "failing": [
                {"gate": g["name"], "summary": g["summary"], "output": _clip(g["output"])}
                for g in gates
                if not g["passed"] and not g["skipped"]
            ],
            "notes": (job.report or {}).get("notes", [])[:10],
            # The run's last log lines: why an install failed when its gate output is empty.
            "log_tail": [
                e.message[:300]
                for e in s.query(JobEvent)
                .filter(JobEvent.job_id == job_id, JobEvent.kind == "log")
                .order_by(JobEvent.seq.desc())
                .limit(25)
            ][::-1],
        }
    Path(out).write_text(json.dumps(result, indent=2))


def run_one(entry: tuple[str, str, str], cache: Path, work: Path) -> dict:
    group, repo, sha = entry
    slug = repo.replace("/", "__")
    out = RESULTS / f"{slug}.json"
    try:
        path = checkout(repo, sha, cache)
    except Exception as exc:
        result = {"repo": repo, "status": "CLONE_FAILED", "error": str(exc)}
        out.write_text(json.dumps(result, indent=2))
        return result | {"group": group}
    data = work / slug
    shutil.rmtree(data, ignore_errors=True)
    data.mkdir(parents=True)
    data.chmod(0o711)
    env = dict(
        os.environ,
        DATA_DIR=str(data),
        DATABASE_URL=f"sqlite:///{data}/bench.db",
        ALLOW_LOCAL_REPOS="true",
        EMBEDDED_WORKER="false",
    )
    cmd = [sys.executable, __file__, "--single", str(path), "--name", repo, "--out", str(out)]
    try:
        proc = subprocess.run(cmd, env=env, cwd=BACKEND, capture_output=True, timeout=1500)
        if proc.returncode != 0 or not out.exists():
            tail = proc.stderr.decode(errors="replace")[-1500:]
            out.write_text(json.dumps({"repo": repo, "status": "HARNESS_ERROR", "error": tail}))
    except subprocess.TimeoutExpired:
        out.write_text(json.dumps({"repo": repo, "status": "TIMEOUT", "error": "over 25 min"}))
    finally:
        if not os.environ.get("R2P_BENCH_KEEP"):
            shutil.rmtree(data, ignore_errors=True)
    result = json.loads(out.read_text())
    if result.get("status") == "FAILED" and "proc" in locals():
        # An internal error: keep the traceback the worker logged, so it can be fixed.
        result["log"] = proc.stderr.decode(errors="replace")[-3000:]
    result["group"], result["commit"] = group, sha
    out.write_text(json.dumps(result, indent=2))
    print(f"{result.get('outcome') or result['status']:>12}  {repo}", flush=True)
    return result


def load_notes() -> dict[str, str]:
    """Hand-written reasons for known drafts: `owner/repo: reason` lines in notes.txt."""
    path = RESULTS.parent / "notes.txt"
    if not path.exists():
        return {}
    pairs = (
        line.split(":", 1)
        for line in path.read_text().splitlines()
        if ":" in line and not line.startswith("#")
    )
    return {repo.strip(): reason.strip() for repo, reason in pairs}


def report() -> str:
    entries = load(None)
    rows = []
    for group, repo, _ in entries:
        path = RESULTS / f"{repo.replace('/', '__')}.json"
        if path.exists():
            rows.append(json.loads(path.read_text()) | {"group": group})
    lines = [
        "# Real-repo benchmark",
        "",
        f"{len(rows)} public repositories, pinned in `benchmark/repos.txt`, run through the full "
        "pipeline in the production sandbox. READY means every gate passed and the pull "
        "request would open ready for review; DRAFT means Repo2Prod finished but at least one "
        "gate failed, so the PR would open as a draft that says which. A language is stable "
        f"when at least {STABLE_BAR:.0%} of its repos are READY and none crash.",
        "",
        "| Language | Repos | READY | DRAFT | Crashed | Pass rate | Median time | Status |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for group in dict.fromkeys(g for g, _, _ in entries):
        mine = [r for r in rows if r["group"] == group]
        if not mine:
            continue
        ready = sum(r.get("outcome") == "READY" for r in mine)
        draft = sum(r.get("outcome") == "DRAFT" for r in mine)
        crashed = len(mine) - ready - draft
        rate = ready / len(mine)
        durations = [r["duration_s"] for r in mine if r.get("duration_s")]
        median = f"{statistics.median(durations):.0f}s" if durations else "-"
        status = "stable" if rate >= STABLE_BAR and crashed == 0 else "beta"
        lines.append(
            f"| {group} | {len(mine)} | {ready} | {draft} | {crashed} | {rate:.0%} | "
            f"{median} | {status} |"
        )
    notes = load_notes()
    lines += ["", "## Every repo", "", "| Repo | Language | Result | Failing gates | Time | Why |"]
    lines.append("|---|---|---|---|---|---|")
    for r in rows:
        failing = ", ".join(f["gate"] for f in r.get("failing", [])) or (
            (r.get("error") or "")[:80].replace("|", "/").replace("\n", " ")
        )
        why = notes.get(r["repo"], "") if r.get("outcome") != "READY" else ""
        lines.append(
            f"| [{r['repo']}](https://github.com/{r['repo']}) | {r.get('language') or r['group']}"
            f" | {r.get('outcome') or r['status']} | {failing} | {r.get('duration_s', '-')}s"
            f" | {why} |"
        )
    text = "\n".join(lines) + "\n"
    SUMMARY.write_text(text)
    return text


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="language groups or owner/repo, comma-separated")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--cache", default="/tmp/r2p-bench/repos")  # noqa: S108
    parser.add_argument("--work", default="/tmp/r2p-bench/data")  # noqa: S108
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--single")
    parser.add_argument("--name")
    parser.add_argument("--out")
    args = parser.parse_args()
    if args.single:
        run_single(args.single, args.name, args.out)
        return
    if not args.report:
        RESULTS.mkdir(parents=True, exist_ok=True)
        cache, work = Path(args.cache), Path(args.work)
        cache.mkdir(parents=True, exist_ok=True)
        work.mkdir(parents=True, exist_ok=True)
        for p in (cache.parent, cache, work):
            p.chmod(0o755)
        with ThreadPoolExecutor(args.jobs) as pool:
            list(pool.map(lambda e: run_one(e, cache, work), load(args.only)))
    print(report())


if __name__ == "__main__":
    main()

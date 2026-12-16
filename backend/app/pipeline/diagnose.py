"""Turn a failed run or a failing gate into "what went wrong, and what to do now".

Pure functions over what a job already stores (its error and its gate results), so the API
can answer for every run, old ones included, without re-running anything.
"""

from __future__ import annotations

import re
from typing import Any

# (pattern in the error message, short title, steps to fix). First match wins.
FAILURES: list[tuple[re.Pattern[str], str, list[str]]] = [
    (
        re.compile(r"not found, or it is private|could not read username", re.I),
        "Repository not found or private",
        [
            "Check the URL for typos and open it in a private browser window.",
            "For a private repository, install the Repo2Prod GitHub App on it first.",
        ],
    ),
    (
        re.compile(r"branch .* does not exist|remote branch .* not found", re.I),
        "Branch not found",
        ["Leave the branch empty to use the default branch, or check its exact name."],
    ),
    (
        re.compile(r"Cloning stalled|Cloning took longer", re.I),
        "The clone was too slow",
        [
            "Run it again: GitHub is sometimes slow for a few minutes.",
            "Very large histories or Git LFS files slow clones down; try a branch with "
            "fewer large files.",
        ],
    ),
    (
        re.compile(r"ran out of memory|MemoryError|OOM", re.I),
        "Out of memory",
        [
            "The job needed more memory than this server has. The website itself is fine.",
            "Try a smaller part of the repository (a branch or a single service), or run "
            "Repo2Prod on a worker with more memory (docs/WORKER.md).",
        ],
    ),
    (
        re.compile(r"limit is|longer than the .*-minute limit|Stopped: ", re.I),
        "A size or time limit was reached",
        ["Try a branch with less code, or raise the limit on a self-hosted server."],
    ),
    (
        re.compile(r"No source files|source files were found|could be parsed", re.I),
        "No code Repo2Prod can work with",
        [
            "Make sure the code is committed on the branch you chose (not only in releases "
            "or Git LFS).",
            "Python 2 code is not supported; Python 3.11+ is.",
        ],
    ),
    (
        re.compile(r"toolchain", re.I),
        "This server lacks the language toolchain",
        ["The run still produces a readiness report; self-host with that toolchain installed."],
    ),
    (
        re.compile(r"sandbox is not safe", re.I),
        "The server's sandbox is not ready",
        ["This is a server setting, not a problem with your repository. Try again later."],
    ),
    (
        re.compile(r"GitHub repository URL", re.I),
        "That is not a GitHub repository URL",
        ["Paste a URL like https://github.com/owner/repo"],
    ),
    (
        re.compile(r"restarted|worker stopped", re.I),
        "The server restarted during the run",
        ["Press Run again. Nothing was published from the interrupted run."],
    ),
    (
        re.compile(r"internal error|stopped unexpectedly", re.I),
        "Repo2Prod hit a bug",
        [
            "Press Run again; if it fails the same way, open an issue with the run ID so it "
            "can be reproduced.",
        ],
    ),
]

# gate name (the part after "part/") -> what to do when it fails
GATE_FIXES: dict[str, str] = {
    "tests": "Read the first failing test below; run the same test command locally to "
    "reproduce it.",
    "existing_tests": "Your own test suite fails on the original code too; fix it first or "
    "mark the flaky tests.",
    "pytest": "Read the first failing test below; run pytest locally to reproduce it.",
    "build": "The project does not compile. Fix the first compiler error below; missing "
    "dependencies are the usual cause.",
    "boot": "The service did not answer on its port. It must read the PORT environment "
    "variable and must not need secrets or a database at startup.",
    "docker": "The Dockerfile does not build. Run `docker build .` locally; a missing system "
    "package or lockfile is the usual cause.",
    "dockerfile": "The Dockerfile has a problem; see the output below.",
    "golden": "The refactored code changed behaviour: an original output was not "
    "reproduced. Review the diff of the function named below.",
    "honest_tests": "A test was skipped or does not assert anything.",
    "types": "The type checker found errors; fix them or loosen the checker's config.",
    "lint": "The linter found errors that could not be fixed automatically.",
    "format": "Run the formatter named in the check on the files listed below.",
    "syntax": "A file does not parse; see the file and line below.",
    "secrets": "A secret is still in the code. Move it to an environment variable and rotate it.",
    "links": "A page links to a file that does not exist.",
    "adapter": "This language is only partly supported; the report lists what to do by hand.",
}
ERROR_LINE = re.compile(
    r"(?i)(?:\berror\b|\bfailed\b|\bfailure\b|exception|traceback|panic:|cannot find|"
    r"not found|undefined|refused|timed out|ModuleNotFoundError|SyntaxError)"
)


OUT_OF_MEMORY = re.compile(
    r"(?i)Fatal process out of memory|Failed to reserve virtual memory|"
    r"JavaScript heap out of memory|java\.lang\.OutOfMemoryError|MemoryError|"
    r"Cannot allocate memory|\[sandbox\] stopped: the job used more than \d+ MB of memory|"
    r"runtime: out of memory|fatal error: out of memory"
)
OOM_FIX = (
    "The tool ran out of memory inside the sandbox. Raise SANDBOX_TOTAL_MEMORY_MB on a "
    "self-hosted worker, or run big projects on the standalone worker (docs/WORKER.md)."
)


def summarize_tool_error(output: str, limit: int = 300) -> str:
    """One readable line for a failed install or build (skips banners like '#')."""
    if m := OUT_OF_MEMORY.search(output):
        return f"out of memory ({m.group(0).strip()})"
    if line := first_error_line(output, limit):
        return line
    for line in output.splitlines():
        text = line.strip().strip("#").strip()
        if text:
            return text[:limit]
    return "no error output"


def first_error_line(output: str, limit: int = 300) -> str | None:
    """The most telling line of a tool's output: the first one that reads like an error."""
    for line in output.splitlines():
        text = line.strip()
        if text and ERROR_LINE.search(text):
            return text[:limit]
    return None


def explain_failure(error: str | None) -> dict[str, Any] | None:
    if not error:
        return None
    for pattern, title, steps in FAILURES:
        if pattern.search(error):
            return {"title": title, "steps": steps}
    return {"title": "The run failed", "steps": ["Press Run again; the message above says why."]}


def explain_gates(gates: list[dict[str, Any]] | None, limit: int = 5) -> list[dict[str, Any]]:
    """Failing checks, most fundamental first, each with its first error line and a fix."""
    order = ["build", "syntax", "existing_tests", "tests", "pytest", "boot", "golden", "docker"]
    failing = [g for g in gates or [] if not g.get("passed") and not g.get("skipped")]

    def rank(gate: dict[str, Any]) -> int:
        name = str(gate.get("name", "")).rsplit("/", 1)[-1]
        return order.index(name) if name in order else len(order)

    out = []
    for gate in sorted(failing, key=rank)[:limit]:
        name = str(gate.get("name", "")).rsplit("/", 1)[-1]
        output = str(gate.get("output") or "")
        oom = OUT_OF_MEMORY.search(output)
        out.append(
            {
                "gate": gate.get("name"),
                "label": gate.get("label"),
                "summary": gate.get("summary"),
                "error": oom.group(0) if oom else first_error_line(output),
                "fix": OOM_FIX if oom else GATE_FIXES.get(name, "See the check's output below."),
            }
        )
    return out


def diagnose(status: str, error: str | None, gates: list[dict[str, Any]] | None) -> dict | None:
    """What the run page shows first when something needs the user's attention."""
    if status == "FAILED":
        return {"failure": explain_failure(error), "checks": explain_gates(gates)}
    checks = explain_gates(gates)
    if checks:
        return {"failure": None, "checks": checks}
    return None

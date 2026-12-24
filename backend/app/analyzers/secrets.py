"""Secret detection: maintained-format rules plus an entropy check on credential-like names.

Uses gitleaks when the binary is installed; the built-in rules are the fallback and
cover current key formats (OpenAI sk-proj-, Anthropic sk-ant-, GitHub github_pat_, ...).
Detected values never leave this module unmasked.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from app.adapters.base import LANGUAGE_BY_SUFFIX
from app.pipeline.files import list_files

RULES: list[tuple[str, re.Pattern[str]]] = [
    ("ANTHROPIC_API_KEY", re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")),
    ("OPENAI_API_KEY", re.compile(r"sk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{20,}")),
    (
        "GITHUB_TOKEN",
        re.compile(r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,}"),
    ),
    ("AWS_ACCESS_KEY_ID", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GOOGLE_API_KEY", re.compile(r"AIza[0-9A-Za-z_\-]{35}")),
    ("SLACK_TOKEN", re.compile(r"xox[abposr]-[A-Za-z0-9\-]{10,}")),
    ("STRIPE_SECRET_KEY", re.compile(r"\b[rs]k_live_[A-Za-z0-9]{20,}")),
    ("HUGGINGFACE_TOKEN", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("PRIVATE_KEY", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    (
        "DATABASE_URL",
        re.compile(
            r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^\s:'\"/@]+:[^\s'\"@]+@[^\s'\"]+"
        ),
    ),
]
# name = "value" where the name looks like a credential and the value looks random
ASSIGNMENT = re.compile(
    r"""(?ix)
    \b(?P<name>[A-Z0-9_]*(?:api[_-]?key|secret|token|passw(?:or)?d|pwd|access[_-]?key|auth)[A-Z0-9_]*)
    \s*[:=]\s*
    (?P<q>['"])(?P<value>[^'"\s]{8,})(?P=q)
    """
)
TEXT_SUFFIXES = {
    ".py",
    ".ipynb",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".cfg",
    ".ini",
    ".env",
    ".txt",
    ".md",
    ".sh",
    ".go",
    ".java",
    ".rb",
    ".php",
    ".rs",
    ".kt",
    ".cs",
    ".r",
    ".sql",
    # every source language Repo2Prod recognises, plus common config and markup files
    *LANGUAGE_BY_SUFFIX,
    ".xml",
    ".properties",
    ".gradle",
    ".config",
    ".conf",
    ".html",
    ".vue",
    ".svelte",
    ".tf",
    ".tfvars",
}
SECRET_FILE_NAMES = {"Dockerfile", "docker-compose.yml", "compose.yaml", "Makefile"}
SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    ".next",
    ".nuxt",
    ".output",
    ".svelte-kit",
    ".turbo",
    ".vercel",
    # third-party code checked into the repo: not the author's secrets to move
    "vendor",
    "target",
    "bower_components",
    "obj",  # .NET intermediate build output
}
# Values that read as words or code names (AUTH_FAILED, password_reset, authFailed): enum
# members and labels, not credentials. Real secrets mix in digits or random casing.
WORDLIKE = re.compile(r"[A-Z]+(?:[_.\-][A-Z]+)*|[a-z]+(?:[_.\-][a-z]+)*|[a-z]+(?:[A-Z][a-z]+)+")
PLACEHOLDERS = re.compile(
    r"(?i)^(?:x+|your[_-]?|changeme|example|placeholder|dummy|test|<.*>|\$\{.*\}|\*+"
    # template tokens: Ant/Maven `$next-version$`, `@token@`, `%VAR%`, `{{ var }}`, `$(VAR)`
    r"|\$[\w.\-]+\$$|@[\w.\-]+@$|%[\w.\-]+%$|\{\{.*\}\}$|\$\(.*\)$)"
)


@dataclass(slots=True, frozen=True)
class SecretFinding:
    rule: str
    file: str
    line: int
    masked: str
    env_name: str
    # Exact raw value, kept only in memory so the refactor can replace it. Never serialized.
    value: str = ""

    def public(self) -> dict:
        data = asdict(self)
        data.pop("value")
        return data


def shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts = {c: value.count(c) for c in set(value)}
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())


def mask(value: str) -> str:
    if len(value) <= 8:
        return "****"
    return f"{value[:4]}…{value[-2:]}"


def redact(text: str, findings: list[SecretFinding]) -> str:
    """Replace secret values with <REDACTED:NAME> before text goes to an LLM or a log."""
    for finding in findings:
        if finding.value:
            text = text.replace(finding.value, f"<REDACTED:{finding.env_name}>")
    return text


def _env_name_for(rule: str, assigned_name: str | None) -> str:
    if assigned_name and rule == "GENERIC_SECRET":
        return re.sub(r"[^A-Z0-9_]", "_", assigned_name.upper()).strip("_")
    return rule


def _iter_files(root: Path):
    for _, path in list_files(root, skip_dirs=SKIP_DIRS):
        if (
            path.suffix.lower() in TEXT_SUFFIXES
            or path.name.startswith(".env")
            or path.name in SECRET_FILE_NAMES
        ) and path.stat().st_size <= 2_000_000:
            # .NET build output: generated binding redirects are full of public-key tokens
            if path.name.lower().endswith((".dll.config", ".exe.config")):
                continue
            yield path


def scan_text(text: str, rel_path: str) -> list[SecretFinding]:
    findings: list[SecretFinding] = []
    seen: set[str] = set()
    for lineno, line in enumerate(text.splitlines(), start=1):
        for rule, pattern in RULES:
            for match in pattern.finditer(line):
                value = match.group(0)
                if value in seen or PLACEHOLDERS.match(value):
                    continue
                seen.add(value)
                findings.append(SecretFinding(rule, rel_path, lineno, mask(value), rule, value))
        for match in ASSIGNMENT.finditer(line):
            value = match.group("value")
            name = match.group("name")
            if (
                value in seen
                or PLACEHOLDERS.match(value)
                or WORDLIKE.fullmatch(value)
                or value.upper() == name.upper()
                or shannon_entropy(value) < 3.0
            ):
                continue
            seen.add(value)
            findings.append(
                SecretFinding(
                    "GENERIC_SECRET",
                    rel_path,
                    lineno,
                    mask(value),
                    _env_name_for("GENERIC_SECRET", name),
                    value,
                )
            )
    return findings


def scan_repo(root: Path) -> list[SecretFinding]:
    findings: list[SecretFinding] = []
    for path in _iter_files(root):
        rel = path.relative_to(root).as_posix()
        findings.extend(scan_text(path.read_text(errors="replace"), rel))
    if shutil.which("gitleaks"):
        findings.extend(_gitleaks(root, {f.value for f in findings}))
    return _dedupe_env_names(findings)


def _gitleaks(root: Path, known: set[str]) -> list[SecretFinding]:
    with tempfile.NamedTemporaryFile(suffix=".json") as report:
        subprocess.run(
            [
                "gitleaks",
                "dir",
                str(root),
                "--report-format",
                "json",
                "--report-path",
                report.name,
                "--no-banner",
                "--exit-code",
                "0",
            ],
            capture_output=True,
            timeout=120,
            check=False,
        )
        try:
            items = json.loads(Path(report.name).read_text() or "[]")
        except (json.JSONDecodeError, OSError):
            return []
    out = []
    for item in items:
        value = item.get("Secret") or ""
        if not value or value in known:
            continue
        rule = re.sub(r"[^A-Z0-9_]", "_", str(item.get("RuleID", "SECRET")).upper())
        out.append(
            SecretFinding(
                rule, item.get("File", ""), int(item.get("StartLine", 0)), mask(value), rule, value
            )
        )
    return out


def _dedupe_env_names(findings: list[SecretFinding]) -> list[SecretFinding]:
    """Give each distinct value its own env var name (OPENAI_API_KEY, OPENAI_API_KEY_2, ...)."""
    by_value: dict[str, str] = {}
    used: dict[str, int] = {}
    result = []
    for f in findings:
        if f.value in by_value:
            name = by_value[f.value]
        else:
            count = used.get(f.env_name, 0) + 1
            used[f.env_name] = count
            name = f.env_name if count == 1 else f"{f.env_name}_{count}"
            by_value[f.value] = name
        result.append(SecretFinding(f.rule, f.file, f.line, f.masked, name, f.value))
    return result

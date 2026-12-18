"""Characterization (golden) tests: run the ORIGINAL code on sample inputs, record outputs.

The generated tests later assert that the refactored module returns exactly the same values,
which is what lets a passing suite mean "behaviour preserved", not just "new code agrees
with itself".
"""

from __future__ import annotations

import keyword
import re
from dataclasses import dataclass, field
from typing import Any

from app.adapters.python.analyzer import FunctionInfo, Param

SIMPLE_TYPES = {"int", "float", "str", "bool", "list", "dict", "Any", "None"}
RESERVED_FIELDS = {
    "model_config",
    "model_fields",
    "json",
    "dict",
    "copy",
    "schema",
    "construct",
    "validate",
    "fields",
    "body",
    "request",
}
NAME_HINTS: list[tuple[re.Pattern[str], list[Any]]] = [
    (
        re.compile(
            r"^(?:x|y|a|b|n|k|i|j|num|number|count|size|value|amount|age|year|limit|steps?|total|bill|"
            r"price|cost|cents|qty|quantity|people|percent|percentage|score|width|height|index|days?|hours?|minutes?|seconds?)$"
        ),
        [3, 7],
    ),
    (
        re.compile(r"(?:text|string|^s$|name|word|sentence|message|query|prompt|title|label|city)"),
        ["hello world", "Repo2Prod"],
    ),
    (
        re.compile(r"(?:values|nums|numbers|data|items|lst|arr|xs|scores|prices|vector)"),
        [[1, 2, 3], [4.5, 0.5]],
    ),
    (re.compile(r"(?:rate|ratio|prob|weight|alpha|beta|temperature|threshold)"), [0.5, 0.25]),
    (re.compile(r"^(?:flag|verbose|enabled|is_\w+|use_\w+)$"), [True, False]),
]
TYPE_SAMPLES: dict[str, list[Any]] = {
    "int": [3, 7],
    "float": [2.5, 0.5],
    "str": ["hello world", "Repo2Prod"],
    "bool": [True, False],
    "list": [[1, 2, 3], [4, 5]],
    "list[int]": [[1, 2, 3], [4, 5]],
    "list[float]": [[1.5, 2.5, 3.0], [0.5]],
    "list[str]": [["alpha", "beta"], ["gamma"]],
    "dict": [{"a": 1, "b": 2}, {"x": 0}],
    "dict[str, int]": [{"a": 1, "b": 2}, {"x": 0}],
    "dict[str, float]": [{"a": 1.5}, {"x": 0.25}],
    "dict[str, str]": [{"a": "b"}, {"key": "value"}],
}


@dataclass
class EndpointSpec:
    module: str  # import path, e.g. "src.app" or "utils"
    original_module: str  # import path used by the golden harness
    func: str
    doc: str
    fields: list[tuple[str, str, str | None]]  # (name, type, default repr or None)
    cases: list[dict[str, Any]] = field(default_factory=list)
    golden: list[dict[str, Any]] = field(default_factory=list)
    model_prefix: str = ""  # set when two modules expose a function with the same name

    @property
    def model_name(self) -> str:
        words = [*self.model_prefix.split("_"), *self.func.split("_")]
        return "".join(part[:1].upper() + part[1:] for part in words if part) + "Request"


def disambiguate(endpoints: list[EndpointSpec]) -> None:
    """Give same-named functions from different modules distinct request model names."""
    counts: dict[str, int] = {}
    for ep in endpoints:
        counts[ep.func] = counts.get(ep.func, 0) + 1
    for ep in endpoints:
        if counts[ep.func] > 1:
            ep.model_prefix = re.sub(r"[^A-Za-z0-9]+", "_", ep.module)


def normalise_type(annotation: str | None) -> str | None:
    """Map a source annotation to a JSON-friendly pydantic type, or None if unsupported."""
    if annotation is None:
        return "Any"
    ann = annotation.replace("typing.", "").replace(" ", "")
    ann = re.sub(r"\bList\b", "list", ann)
    ann = re.sub(r"\bDict\b", "dict", ann)
    ann = re.sub(r"\bTuple\b|\btuple\b", "list", ann)
    if m := re.fullmatch(r"Optional\[(.+)\]", ann):
        inner = normalise_type(m.group(1))
        return f"{inner} | None" if inner else None
    if ann.endswith("|None"):
        inner = normalise_type(ann[: -len("|None")])
        return f"{inner} | None" if inner else None
    tokens = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", ann))
    if not tokens <= SIMPLE_TYPES:
        return None
    return ann.replace(",", ", ")


CLI_NAMES = {"main", "cli", "parse_args", "run_cli", "entrypoint", "entry_point", "command_line"}


def exposable(fn: FunctionInfo) -> tuple[bool, str, list[tuple[str, str, str | None]]]:
    if fn.name.startswith("_"):
        return False, "private helper", []
    if fn.is_async:
        return False, "async functions are not wrapped yet", []
    if fn.name in CLI_NAMES or any(p.name == "argv" for p in fn.params):
        return False, "command-line entry point (reads arguments, may exit)", []
    fields: list[tuple[str, str, str | None]] = []
    for p in fn.params:
        if p.name in RESERVED_FIELDS or keyword.iskeyword(p.name):
            return False, f"parameter name '{p.name}' is reserved", []
        typ = normalise_type(p.annotation)
        if typ is None:
            return False, f"parameter '{p.name}: {p.annotation}' is not JSON-friendly", []
        if p.has_default and not p.default_is_literal:
            continue  # keep the function's own default; not part of the API
        default = repr(p.default_literal) if p.has_default else None
        fields.append((p.name, typ, default))
    return True, "", fields


def _sample_for(p: Param, variant: int) -> tuple[bool, Any]:
    if p.has_default:
        return False, None  # rely on the default
    key = normalise_type(p.annotation) or ""
    key = key.removesuffix(" | None")
    if key in TYPE_SAMPLES:
        return True, TYPE_SAMPLES[key][variant % 2]
    if key in {"Any", ""}:
        for pattern, values in NAME_HINTS:
            if pattern.search(p.name.lower()):
                return True, values[variant % len(values)]
    raise LookupError(p.name)


def sample_cases(fn: FunctionInfo) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for variant in range(2):
        args: dict[str, Any] = {}
        try:
            for p in fn.params:
                if p.has_default and not p.default_is_literal:
                    continue
                use, value = _sample_for(p, variant)
                if use:
                    args[p.name] = value
        except LookupError:
            return []
        if args not in cases:
            cases.append(args)
    return cases


HARNESS = r'''
"""Repo2Prod golden harness: runs original definitions on sample inputs (inside the sandbox)."""
import importlib
import json
import math
import signal
import sys

sys.path.insert(0, ".")
sys.path.insert(0, ".r2p/original")


def norm(value, depth=0):
    if depth > 20:
        raise TypeError("too deep")
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise TypeError("non-finite float")
        return value
    if isinstance(value, (list, tuple)):
        return [norm(v, depth + 1) for v in value]
    if isinstance(value, dict) and all(isinstance(k, str) for k in value):
        return {k: norm(v, depth + 1) for k, v in value.items()}
    for attr in ("item", "tolist"):
        if hasattr(value, attr):
            return norm(getattr(value, attr)(), depth + 1)
    raise TypeError(f"cannot record a {type(value).__name__}")


def alarm(_sig, _frame):
    raise TimeoutError("call took longer than 10s")


signal.signal(signal.SIGALRM, alarm)
cases = json.load(open(".r2p/cases.json"))
out = []
modules = {}
for case in cases:
    record = dict(case)
    try:
        signal.alarm(20)
        mod = modules.get(case["original_module"]) or importlib.import_module(case["original_module"])
        modules[case["original_module"]] = mod
        fn = getattr(mod, case["func"])
        signal.alarm(10)
        first_raw = fn(**case["args"])
        second_raw = fn(**case["args"])
        signal.alarm(0)
    except BaseException as exc:  # noqa: BLE001 - user code may raise anything
        signal.alarm(0)
        record.update(ok=False, error=type(exc).__name__, message=str(exc)[:300])
        out.append(record)
        continue
    try:
        first, second = norm(first_raw), norm(second_raw)
        record.update(ok=True, result=first, deterministic=first == second)
    except BaseException as exc:  # noqa: BLE001 - a result JSON cannot hold (bytes, objects)
        record.update(ok=False, error="Unrecordable", message=str(exc)[:300])
    out.append(record)
json.dump(out, open(".r2p/golden.json", "w"))
print(f"recorded {sum(1 for r in out if r.get('ok'))} of {len(out)} cases")
'''

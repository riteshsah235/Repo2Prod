"""Language-neutral description of a function Repo2Prod can call, test and expose over HTTP.

Every adapter maps its own type system onto a small JSON-friendly set so that sample inputs,
golden recording and the generated tests work the same way in every language.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.adapters.python.characterize import NAME_HINTS

# The JSON-friendly types every adapter understands ("any" = unknown, guessed from the name).
JSON_TYPES = {"int", "float", "str", "bool", "int[]", "float[]", "str[]", "any"}
SAMPLES: dict[str, list[Any]] = {
    "int": [3, 7],
    "float": [2.5, 0.5],
    "str": ["hello world", "Repo2Prod"],
    "bool": [True, False],
    "int[]": [[1, 2, 3], [4, 5]],
    "float[]": [[1.5, 2.5, 3.0], [0.5]],
    "str[]": [["alpha", "beta"], ["gamma"]],
}
MAX_ENDPOINTS = 25


@dataclass
class Param:
    name: str
    type: str  # one of JSON_TYPES
    optional: bool = False  # has a default in the source; left out of samples


@dataclass
class FunctionSpec:
    module: str  # language-specific locator: file path (JS), import path (Go), class (Java)
    name: str
    params: list[Param]
    returns: str = "any"
    doc: str = ""
    file: str = ""  # source file, relative to the project root
    extra: dict[str, Any] = field(default_factory=dict)
    cases: list[dict[str, Any]] = field(default_factory=list)
    golden: list[dict[str, Any]] = field(default_factory=list)
    route: str = ""

    @property
    def key(self) -> str:
        return f"{self.module}:{self.name}"

    @property
    def passing_golden(self) -> list[dict[str, Any]]:
        return [g for g in self.golden if g.get("ok")]


def guess_type(name: str) -> str | None:
    """Infer a JSON type from a parameter name (used when the source has no types)."""
    lowered = name.lower()
    for pattern, values in NAME_HINTS:
        if pattern.search(lowered):
            sample = values[0]
            if isinstance(sample, bool):
                return "bool"
            if isinstance(sample, int):
                return "int"
            if isinstance(sample, float):
                return "float"
            if isinstance(sample, str):
                return "str"
            if isinstance(sample, list):
                return "float[]" if any(isinstance(v, float) for v in values[1]) else "int[]"
    return None


def sample_cases(fn: FunctionSpec) -> list[dict[str, Any]]:
    """Two input sets per function, or none when a parameter type cannot be sampled."""
    cases: list[dict[str, Any]] = []
    for variant in range(2):
        args: dict[str, Any] = {}
        for p in fn.params:
            if p.optional:
                continue
            typ = p.type if p.type != "any" else guess_type(p.name)
            if typ not in SAMPLES:
                return []
            args[p.name] = SAMPLES[typ][variant % 2]
        if args not in cases:
            cases.append(args)
    return cases


def kebab(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", name).replace("_", "-").lower()


def assign_routes(functions: list[FunctionSpec]) -> None:
    """`/run/<name>`, or `/run/<module leaf>/<name>` when two modules share a name."""
    for fn in functions:
        clash = sum(1 for other in functions if other.name == fn.name) > 1
        leaf = re.split(r"[/.]", fn.module.removesuffix(".ts").removesuffix(".js"))[-1]
        name = fn.name.replace("::", "/").replace(".", "/")  # Ruby `Module.method`
        fn.route = f"/run/{kebab(leaf)}/{name}" if clash else f"/run/{name}"


def keep_golden(fn: FunctionSpec, record: dict[str, Any], rewritten: set[str]) -> bool:
    """Deterministic successes, plus clean errors, become golden cases."""
    if record.get("ok"):
        import json

        dumped = json.dumps(record.get("result"))
        return bool(record.get("deterministic")) and not any(v in dumped for v in rewritten)
    return bool(record.get("error")) and not record.get("crashed")

"""Extract the reusable logic of a script or notebook into a clean, side-effect-free module.

Kept: imports, literal constants, and functions/classes whose free names all resolve to kept
names. Dropped: top-level side effects (training runs, plots, prints, file reads) and the
__main__ block. Hardcoded absolute paths and secrets are rewritten to read from settings.
"""

from __future__ import annotations

import ast
import builtins
from dataclasses import dataclass, field
from pathlib import PurePosixPath, PureWindowsPath

from app.adapters.python.analyzer import SourceUnit
from app.analyzers.secrets import SecretFinding

BUILTINS = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "display", "get_ipython"}


@dataclass
class Extraction:
    unit: SourceUnit
    kept: list[str] = field(default_factory=list)  # defs and constants, in order
    dropped_functions: dict[str, str] = field(default_factory=dict)  # name -> reason
    module_text: str = ""  # rewritten module (paths/secrets -> settings)
    original_text: str = ""  # same selection from the untouched source (for golden runs)
    settings_fields: dict[str, str] = field(default_factory=dict)  # field -> kind
    paths_fixed: int = 0
    secrets_fixed: int = 0
    side_effect_statements: int = 0


# ---------------------------------------------------------------------------- free names
class _Names(ast.NodeVisitor):
    def __init__(self) -> None:
        self.loaded: set[str] = set()
        self.bound: set[str] = set()

    def visit_Name(self, node: ast.Name) -> None:
        (self.loaded if isinstance(node.ctx, ast.Load) else self.bound).add(node.id)

    def visit_arg(self, node: ast.arg) -> None:
        self.bound.add(node.arg)
        self.generic_visit(node)

    def _bind_def(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
        self.bound.add(node.name)
        self.generic_visit(node)

    visit_FunctionDef = _bind_def
    visit_AsyncFunctionDef = _bind_def
    visit_ClassDef = _bind_def

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.bound.add((alias.asname or alias.name).split(".")[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            self.bound.add(alias.asname or alias.name)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self.bound.add(node.name)
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global) -> None:  # globals must exist at module level
        self.loaded.update(node.names)

    def visit_MatchAs(self, node: ast.MatchAs) -> None:
        if node.name:
            self.bound.add(node.name)
        self.generic_visit(node)


def free_names(node: ast.AST) -> set[str]:
    visitor = _Names()
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        # Decorators, defaults and annotations are evaluated in the enclosing scope.
        outer = _Names()
        for expr in [*node.decorator_list]:
            outer.visit(expr)
        if isinstance(node, ast.ClassDef):
            for base in [*node.bases, *(k.value for k in node.keywords)]:
                outer.visit(base)
        else:
            for default in [*node.args.defaults, *(d for d in node.args.kw_defaults if d)]:
                outer.visit(default)
        for stmt in node.body:
            visitor.visit(stmt)
        if not isinstance(node, ast.ClassDef):
            for arg in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]:
                visitor.bound.add(arg.arg)
            if node.args.vararg:
                visitor.bound.add(node.args.vararg.arg)
            if node.args.kwarg:
                visitor.bound.add(node.args.kwarg.arg)
        return (visitor.loaded - visitor.bound - BUILTINS) | (outer.loaded - BUILTINS)
    visitor.visit(node)
    return visitor.loaded - visitor.bound - BUILTINS


# ------------------------------------------------------------------------ classification
def _is_literal_assign(node: ast.stmt) -> list[str] | None:
    targets: list[ast.expr]
    if isinstance(node, ast.Assign):
        targets, value = node.targets, node.value
    elif isinstance(node, ast.AnnAssign) and node.value is not None:
        targets, value = [node.target], node.value
    else:
        return None
    if not all(isinstance(t, ast.Name) for t in targets):
        return None
    try:
        ast.literal_eval(value)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        if not _reads_only_settings(value) and not _is_type_expression(value):
            return None
    return [t.id for t in targets]  # type: ignore[attr-defined]


def _is_type_expression(value: ast.expr) -> bool:
    """True for alias-like values such as Literal["a", "b"], dict[str, int] or int | None."""
    allowed = (
        ast.Name, ast.Attribute, ast.Subscript, ast.Constant, ast.Tuple, ast.List,
        ast.BinOp, ast.BitOr, ast.Load, ast.Slice,
    )  # fmt: skip
    return isinstance(value, ast.Subscript | ast.BinOp) and all(
        isinstance(sub, allowed) for sub in ast.walk(value)
    )


def _reads_only_settings(value: ast.expr) -> bool:
    """True for rewritten literals such as settings.x or str(settings.data_dir / "f.csv")."""
    for sub in ast.walk(value):
        if isinstance(sub, ast.Name) and sub.id not in {"settings", "str"}:
            return False
        if isinstance(sub, ast.Call) and not (
            isinstance(sub.func, ast.Name) and sub.func.id == "str"
        ):
            return False
    return any(isinstance(sub, ast.Name) and sub.id == "settings" for sub in ast.walk(value))


def _is_import_only_try(node: ast.stmt) -> bool:
    return isinstance(node, ast.Try) and all(
        isinstance(s, ast.Import | ast.ImportFrom) for s in node.body
    )


def _bound_by_import(node: ast.stmt) -> set[str]:
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Import):
            names.update((a.asname or a.name).split(".")[0] for a in sub.names)
        elif isinstance(sub, ast.ImportFrom):
            names.update(a.asname or a.name for a in sub.names if a.name != "*")
        elif isinstance(sub, ast.Assign):
            names.update(t.id for t in sub.targets if isinstance(t, ast.Name))
    return names


def select_nodes(tree: ast.Module) -> tuple[list[ast.stmt], dict[str, str], int]:
    """Return kept top-level nodes, dropped function names with reasons, side-effect count."""
    imports: list[ast.stmt] = []
    available: set[str] = {"settings"}
    defs: dict[str, ast.stmt] = {}  # last definition wins (notebooks redefine)
    order: list[str] = []
    side_effects = 0
    for node in tree.body:
        if isinstance(node, ast.Import | ast.ImportFrom) or _is_import_only_try(node):
            if isinstance(node, ast.ImportFrom) and node.level:
                side_effects += 1  # relative imports cannot move with the code
                continue
            imports.append(node)
            available |= _bound_by_import(node)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            defs[node.name] = node
            order = [n for n in order if n != node.name] + [node.name]
        elif _is_literal_assign(node) == ["__all__"]:
            continue  # the export list of the old module; names in it may not move
        elif (names := _is_literal_assign(node)) is not None:
            key = "=" + ",".join(names)
            defs[key] = node
            order = [n for n in order if n != key] + [key]
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue  # docstrings / bare strings
        else:
            side_effects += 1

    def provided(key: str) -> set[str]:
        return set(key[1:].split(",")) if key.startswith("=") else {key}

    kept = set(order)
    dropped: dict[str, str] = {}
    changed = True
    while changed:
        changed = False
        names = set(available)
        for key in kept:
            names |= provided(key)
        for key in list(kept):
            missing = free_names(defs[key]) - names
            if missing:
                kept.discard(key)
                if not key.startswith("="):
                    dropped[key] = (
                        "depends on "
                        + ", ".join(sorted(missing)[:4])
                        + " (created by top-level code, not a function argument)"
                    )
                changed = True
    nodes = imports + [defs[k] for k in order if k in kept]
    nodes.sort(key=lambda n: n.lineno)
    return nodes, dropped, side_effects


# --------------------------------------------------------------------------- rewriting
def _line_offsets(text: str) -> list[int]:
    offsets, total = [0], 0
    for line in text.splitlines(keepends=True):
        total += len(line.encode())
        offsets.append(total)
    return offsets


def apply_replacements(text: str, replacements: list[tuple[int, int, int, int, str]]) -> str:
    """Replace (line, col, end_line, end_col) spans; columns are UTF-8 byte offsets (ast)."""
    data = text.encode()
    offsets = _line_offsets(text)
    for line, col, end_line, end_col, new in sorted(replacements, reverse=True):
        start = offsets[line - 1] + col
        end = offsets[end_line - 1] + end_col
        data = data[:start] + new.encode() + data[end:]
    return data.decode()


def _path_basename(value: str) -> str:
    win = PureWindowsPath(value)
    name = win.name if ("\\" in value or ":" in value[:3]) else PurePosixPath(value).name
    return name or "data"


def rewrite_source(
    source: str, tree: ast.Module, secrets: list[SecretFinding], *, use_settings: bool
) -> tuple[str, dict[str, str], int, int]:
    """Rewrite secret and absolute-path literals. Returns text, settings fields, counts."""
    from app.adapters.python.analyzer import ABSOLUTE_PATH

    by_value = {s.value: s.env_name for s in secrets if s.value}
    fields: dict[str, str] = {}
    replacements = []
    paths = secrets_fixed = 0
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        if node.end_lineno != node.lineno or node.end_col_offset is None:
            continue  # only single-line literals, so line numbers stay stable
        span = (node.lineno, node.col_offset, node.end_lineno, node.end_col_offset)
        if node.value in by_value:
            env = by_value[node.value]
            field_name = env.lower()
            fields[field_name] = "secret"
            new = f"settings.{field_name}" if use_settings else f'os.environ.get("{env}", "")'
            replacements.append((*span, new))
            secrets_fixed += 1
        elif use_settings and ABSOLUTE_PATH.match(node.value) and "\n" not in node.value:
            fields["data_dir"] = "path"
            replacements.append((*span, f'str(settings.data_dir / "{_path_basename(node.value)}")'))
            paths += 1
    return apply_replacements(source, replacements), fields, paths, secrets_fixed


def extract(
    unit: SourceUnit, secrets: list[SecretFinding], *, config_module: str = "src.config"
) -> Extraction:
    assert unit.tree is not None
    result = Extraction(unit)
    unit_secrets = [s for s in secrets if s.value and s.value in unit.source]
    rewritten, fields, paths, fixed = rewrite_source(
        unit.source, unit.tree, unit_secrets, use_settings=True
    )
    result.settings_fields, result.paths_fixed, result.secrets_fixed = fields, paths, fixed

    new_tree = ast.parse(rewritten)
    nodes, dropped, side_effects = select_nodes(new_tree)
    result.dropped_functions = dropped
    result.side_effect_statements = side_effects
    result.kept = [
        n.name
        for n in nodes
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
    ]
    result.module_text = _render(
        rewritten, nodes, unit, config_module=config_module if fields else None
    )

    original_nodes = [n for n in unit.tree.body if _matches_any(n, nodes)]
    result.original_text = _render(unit.source, original_nodes, unit, config_module=None)
    return result


def _matches_any(node: ast.stmt, kept: list[ast.stmt]) -> bool:
    key = _node_key(node)
    return key is not None and any(_node_key(k) == key and k.lineno == node.lineno for k in kept)


def _node_key(node: ast.stmt) -> str | None:
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return "def:" + node.name
    if isinstance(node, ast.Import | ast.ImportFrom | ast.Try):
        return "import"
    if isinstance(node, ast.Assign | ast.AnnAssign):
        return "assign"
    return None


def _render(
    text: str, nodes: list[ast.stmt], unit: SourceUnit, *, config_module: str | None
) -> str:
    lines = text.splitlines()
    parts = [f'"""Logic extracted by Repo2Prod from {unit.rel_path}."""', ""]
    if config_module:
        parts.append(f"from {config_module} import settings")
    is_import = lambda n: isinstance(n, ast.Import | ast.ImportFrom | ast.Try)  # noqa: E731
    ordered = [n for n in nodes if is_import(n)] + [n for n in nodes if not is_import(n)]
    for node in ordered:
        start = node.lineno - 1
        if getattr(node, "decorator_list", None):
            start = min(d.lineno for d in node.decorator_list) - 1  # type: ignore[attr-defined]
        segment = "\n".join(lines[start : node.end_lineno])
        parts.append(segment)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            parts.append("")
    return "\n".join(parts).rstrip() + "\n"

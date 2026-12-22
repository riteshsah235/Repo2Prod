"""Deterministic, zero-token analysis of Python sources and Jupyter notebooks."""

from __future__ import annotations

import ast
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from radon.complexity import cc_visit
from radon.metrics import mi_visit

from app.adapters.python.pypi_map import to_distribution
from app.pipeline.files import list_files

EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    "build",
    "dist",
    "site-packages",
    ".ipynb_checkpoints",
    "docs",
    "migrations",
    ".r2p",
    ".tox",
    ".nox",
    ".eggs",
}
TEST_DIR = re.compile(r"^(?:tests?|testing|bench(?:marks?)?|\w+_tests?|tests?_\w+)$")
EXCLUDED_FILES = {"setup.py", "conftest.py", "manage.py", "noxfile.py", "tasks.py"}
ABSOLUTE_PATH = re.compile(
    r"^(?:[A-Za-z]:[\\/]|/home/|/Users/|/mnt/|/content/|/kaggle/|/root/|~[\\/])"
)
FRAMEWORK_IMPORTS = {
    "flask": "Flask",
    "fastapi": "FastAPI",
    "streamlit": "Streamlit",
    "gradio": "Gradio",
    "django": "Django",
}
MIN_PYTHON = (3, 11)


@dataclass(slots=True)
class Param:
    name: str
    annotation: str | None
    has_default: bool
    default_literal: object = None
    default_is_literal: bool = False


@dataclass(slots=True)
class FunctionInfo:
    name: str
    params: list[Param]
    returns: str | None
    lineno: int
    doc: str
    is_async: bool
    has_varargs: bool


@dataclass(slots=True)
class HardcodedPath:
    line: int
    col: int
    end_line: int
    end_col: int
    value: str


@dataclass
class SourceUnit:
    rel_path: str
    kind: str  # "script" | "notebook" | "module"
    source: str
    tree: ast.Module | None = None
    error: str | None = None
    module_name: str = ""
    imports: set[str] = field(default_factory=set)
    has_main_guard: bool = False
    frameworks: set[str] = field(default_factory=set)
    functions: list[FunctionInfo] = field(default_factory=list)
    hardcoded_paths: list[HardcodedPath] = field(default_factory=list)
    imported_by_repo: bool = False
    in_package: bool = False

    @property
    def is_extractable(self) -> bool:
        """Notebooks and stand-alone scripts get their logic extracted into src/."""
        return self.tree is not None and (
            self.kind == "notebook" or (not self.imported_by_repo and not self.in_package)
        )


def notebook_to_source(raw: str) -> str:
    """Join code cells; comment out IPython magics and shell escapes."""
    nb = json.loads(raw)
    chunks = []
    for index, cell in enumerate(nb.get("cells", [])):
        if cell.get("cell_type") != "code":
            continue
        src = cell.get("source", "")
        src = "".join(src) if isinstance(src, list) else str(src)
        lines = []
        for line in src.splitlines():
            stripped = line.lstrip()
            if stripped.startswith(("%", "!")) or (stripped.endswith("?") and " " not in stripped):
                lines.append("# " + line)
            else:
                lines.append(line)
        chunks.append(f"# %% cell {index + 1}\n" + "\n".join(lines))
    return "\n\n".join(chunks) + "\n"


def _annotation(node: ast.expr | None) -> str | None:
    return ast.unparse(node) if node is not None else None


def _params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[list[Param], bool]:
    args = fn.args
    positional = [*args.posonlyargs, *args.args]
    defaults: list[ast.expr | None] = [None] * (len(positional) - len(args.defaults))
    defaults += list(args.defaults)
    params: list[Param] = []
    for arg, default in [
        *zip(positional, defaults, strict=True),
        *zip(args.kwonlyargs, args.kw_defaults, strict=True),
    ]:
        if arg.arg in {"self", "cls"}:
            continue
        param = Param(arg.arg, _annotation(arg.annotation), default is not None)
        if default is not None:
            try:
                param.default_literal = ast.literal_eval(default)
                param.default_is_literal = True
            except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
                pass
        params.append(param)
    return params, bool(args.vararg or args.kwarg)


def _is_main_guard(node: ast.stmt) -> bool:
    if not isinstance(node, ast.If):
        return False
    test = node.test
    return (
        isinstance(test, ast.Compare)
        and isinstance(test.left, ast.Name)
        and test.left.id == "__name__"
        and any(isinstance(c, ast.Constant) and c.value == "__main__" for c in test.comparators)
    )


def _docstring_ids(tree: ast.Module) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def analyze_unit(unit: SourceUnit) -> None:
    try:
        unit.tree = ast.parse(unit.source, feature_version=MIN_PYTHON)
    except SyntaxError as exc:
        unit.error = f"line {exc.lineno}: {exc.msg}"
        return
    tree = unit.tree
    docstrings = _docstring_ids(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            unit.imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            unit.imports.add(node.module)
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
            and ABSOLUTE_PATH.match(node.value)
            and "\n" not in node.value
            and node.end_lineno == node.lineno
        ):
            unit.hardcoded_paths.append(
                HardcodedPath(
                    node.lineno,
                    node.col_offset,
                    node.end_lineno or node.lineno,
                    node.end_col_offset or node.col_offset,
                    node.value,
                )
            )
    for name in unit.imports:
        top = name.split(".")[0]
        if top in FRAMEWORK_IMPORTS:
            unit.frameworks.add(FRAMEWORK_IMPORTS[top])
    for node in tree.body:
        if _is_main_guard(node):
            unit.has_main_guard = True
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            params, varargs = _params(node)
            doc = (ast.get_docstring(node) or "").strip().splitlines()
            unit.functions.append(
                FunctionInfo(
                    node.name,
                    params,
                    _annotation(node.returns),
                    node.lineno,
                    doc[0] if doc else "",
                    isinstance(node, ast.AsyncFunctionDef),
                    varargs,
                )
            )


def discover(repo: Path) -> list[SourceUnit]:
    units: list[SourceUnit] = []
    for rel_posix, path in list_files(repo, skip_dirs=EXCLUDED_DIRS, skip_hidden_dirs=True):
        rel = Path(rel_posix)
        name = path.name
        if name in EXCLUDED_FILES or name.startswith("test_") or name.endswith("_test.py"):
            continue
        if any(TEST_DIR.match(p) for p in rel.parts[:-1]):
            continue  # test suites and benchmarks, at any depth (package/tests/utils.py)
        if path.suffix == ".py":
            kind, source = "script", path.read_text(errors="replace")
        elif path.suffix == ".ipynb":
            try:
                kind, source = "notebook", notebook_to_source(path.read_text(errors="replace"))
            except (json.JSONDecodeError, AttributeError, TypeError):
                continue
        else:
            continue
        module_parts = list(rel.with_suffix("").parts)
        unit = SourceUnit(rel.as_posix(), kind, source, module_name=".".join(module_parts))
        unit.in_package = kind == "script" and (path.parent / "__init__.py").exists()
        if name == "__init__.py":
            unit.kind = "module"
        analyze_unit(unit)
        units.append(unit)

    imported: set[str] = set()
    for unit in units:
        imported.update(unit.imports)
    for unit in units:
        if unit.kind != "notebook" and (
            unit.module_name in imported
            or any(i.startswith(unit.module_name + ".") for i in imported)
        ):
            unit.imported_by_repo = True
            if unit.kind == "script":
                unit.kind = "module"
    return units


# Python 2 names of standard-library modules, still common in old notebooks and tutorials.
PY2_STDLIB = frozenset(
    {
        "Tkinter", "tkMessageBox", "tkFileDialog", "urllib2", "urlparse", "ConfigParser",
        "cPickle", "cStringIO", "StringIO", "Queue", "HTMLParser", "httplib", "cookielib",
        "SocketServer", "BaseHTTPServer", "SimpleHTTPServer", "commands", "__builtin__",
        "thread", "dummy_thread", "xmlrpclib", "copy_reg", "anydbm", "dbhash", "md5", "sha",
    }
)  # fmt: skip


def _local_module_names(units: list[SourceUnit]) -> set[str]:
    names = set()
    for unit in units:
        if unit.kind == "notebook":
            continue
        # Every level counts: notebooks often import a helper folder next to them
        # (notebooks/fig_code -> "import fig_code"), which is not a PyPI package.
        names.update(unit.module_name.split("."))
    return names


def third_party_requirements(units: list[SourceUnit]) -> list[str]:
    local = _local_module_names(units)
    stdlib = set(sys.stdlib_module_names)
    dists: set[str] = set()
    for unit in units:
        for module in unit.imports:
            top = module.split(".")[0]
            if top in stdlib or top in PY2_STDLIB or top in local or top.startswith("_"):
                continue
            dist = to_distribution(module)
            if dist:
                dists.add(dist)
    return sorted(dists, key=str.lower)


def declared_requirements(repo: Path) -> list[str]:
    """Requirements the author declared (requirements.txt, pyproject.toml), as names with
    their extras (``pydantic[email]``) and no versions: versions are resolved by date."""
    found: list[str] = []
    lines: list[str] = []
    for candidate in ("requirements.txt", "requirements.in"):
        path = repo / candidate
        if path.is_file():
            lines += path.read_text(errors="replace").splitlines()
    pyproject = repo / "pyproject.toml"
    if pyproject.is_file():
        import tomllib

        try:
            data = tomllib.loads(pyproject.read_text(errors="replace"))
        except (tomllib.TOMLDecodeError, ValueError):
            data = {}
        deps = data.get("project", {}).get("dependencies", [])
        lines += [d for d in deps if isinstance(d, str)]
    for line in lines:
        line = line.split("#", 1)[0].split(";", 1)[0].strip()
        if not line or line.startswith(("-", "git+", "http")):
            continue
        m = re.match(r"([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[A-Za-z0-9,._\s-]+\])?", line)
        if m:
            extras = re.sub(r"\s+", "", m.group(2) or "")
            found.append(m.group(1) + extras)
    return found


def requirement_key(name: str) -> str:
    """The distribution a requirement names, normalised: ``Pydantic[email]`` -> ``pydantic``."""
    return re.sub(r"[-_.]+", "-", name.split("[", 1)[0]).lower()


def complexity(source: str) -> tuple[float | None, float | None]:
    """Average cyclomatic complexity per function and maintainability index."""
    try:
        blocks = cc_visit(source)
        avg = round(sum(b.complexity for b in blocks) / len(blocks), 2) if blocks else None
        mi = round(float(mi_visit(source, multi=True)), 1)
    except (SyntaxError, ValueError, RecursionError):
        return None, None
    return avg, mi


def aggregate_complexity(sources: list[str]) -> tuple[float | None, float | None]:
    ccs, mis = [], []
    for src in sources:
        cc, mi = complexity(src)
        if cc is not None:
            ccs.append(cc)
        if mi is not None:
            mis.append(mi)
    avg = lambda xs: round(sum(xs) / len(xs), 2) if xs else None  # noqa: E731
    return avg(ccs), avg(mis)

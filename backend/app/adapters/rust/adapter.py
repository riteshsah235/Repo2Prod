"""Rust adapter: cargo build, cargo test and cargo fmt, with a std-only HTTP service for libraries.

Library crates (``src/lib.rs``) get their public functions recorded by a generated example
binary, golden integration tests, and ``src/bin/repo2prod-service.rs``. Crates that already
run a server (axum, actix-web, rocket, warp, hyper...) keep it and read ``$PORT``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from app.adapters.common.functions import FunctionSpec, Param
from app.adapters.rust import scripts
from app.adapters.universal.base import ProfileAdapter, first_match, read
from app.pipeline.context import GateResult, PipelineContext

INTS = {"i8", "i16", "i32", "i64", "i128", "isize", "u8", "u16", "u32", "u64", "u128", "usize"}
FLOATS = {"f32", "f64"}
SERVICE_BIN = "repo2prod-service"
PUB_FN = re.compile(r"^pub\s+(?:const\s+)?fn\s+(?P<name>[a-z_][a-z0-9_]*)\s*(?P<generics><)?", re.M)


# ===================================================================== signature parsing
def split_top(text: str, sep: str = ",") -> list[str]:
    out, depth, cur = [], 0, ""
    for c in text:
        if c in "<([":
            depth += 1
        elif c in ">)]":
            depth -= 1
        if c == sep and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += c
    if cur.strip():
        out.append(cur)
    return [p.strip() for p in out]


def param_kind(rust_type: str) -> str | None:
    """JSON kind of a parameter type, or None when it cannot come from JSON."""
    t = re.sub(r"&'\w+\s*", "&", rust_type.replace(" ", ""))
    if t in INTS:
        return "int"
    if t in FLOATS:
        return "float"
    if t in {"String", "&str", "&String"}:
        return "str"
    if t == "bool":
        return "bool"
    m = re.fullmatch(r"(?:Vec<(.+)>|&\[(.+)\]|&Vec<(.+)>)", t)
    if m:
        inner = next(g for g in m.groups() if g)
        kind = param_kind(inner)
        if kind in {"int", "float", "str"}:
            return f"{kind}[]"
    return None


def return_ok(rust_type: str) -> bool:
    """True when a return type (inside Result/Option) can be written as JSON."""
    t = re.sub(r"&'\w+\s*", "&", rust_type.replace(" ", ""))
    if t in INTS | FLOATS | {"bool", "char", "String", "&str"}:
        return True
    if m := re.fullmatch(r"(?:Vec|Option)<(.+)>", t):
        return return_ok(m.group(1))
    if m := re.fullmatch(r"&\[(.+)\]", t):
        return return_ok(m.group(1))
    if t.startswith("(") and t.endswith(")"):
        items = split_top(t[1:-1])
        return 2 <= len(items) <= 3 and all(return_ok(i) for i in items)
    return False


def parse_functions(text: str) -> list[dict[str, Any]]:
    """Top-level `pub fn` items of one file: name, params and return type."""
    found = []
    for m in PUB_FN.finditer(text):
        start = text.index("(", m.end() - 1 if not m.group("generics") else m.end())
        depth, i = 0, start
        while i < len(text):
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            if depth == 0:
                break
            i += 1
        params_text = text[start + 1 : i]
        rest = text[i + 1 : i + 400]
        ret = ""
        if (arrow := re.match(r"\s*->\s*", rest)) is not None:
            end = re.search(r"\{|\bwhere\b|;", rest[arrow.end() :])
            ret = rest[arrow.end() : arrow.end() + (end.start() if end else 0)].strip()
        doc = []
        for line in reversed(text[: m.start()].splitlines()):
            if line.strip().startswith("///"):
                doc.insert(0, line.strip()[3:].strip())
            elif line.strip().startswith("#["):
                continue
            else:
                break
        params = []
        for raw in split_top(params_text):
            if raw.startswith(("self", "&self", "&mut self", "mut self")):
                params = None
                break
            name, _, typ = raw.partition(":")
            params.append({"name": name.replace("mut ", "").strip(), "type": typ.strip()})
        found.append(
            {
                "name": m.group("name"),
                "generic": bool(m.group("generics")) or "impl " in params_text,
                "params": params,
                "returns": ret,
                "doc": " ".join(doc)[:300],
            }
        )
    return found


# ======================================================================= code generation
def rust_str(text: str) -> str:
    out = []
    for c in text:
        if c in '"\\':
            out.append("\\" + c)
        elif c == "\n":
            out.append("\\n")
        elif c == "\t":
            out.append("\\t")
        elif c == "\r":
            out.append("\\r")
        elif ord(c) < 0x20:
            out.append(f"\\u{{{ord(c):x}}}")
        else:
            out.append(c)
    return '"' + "".join(out) + '"'


def rust_raw(text: str) -> str:
    hashes = "#"
    while f'"{hashes}' in text:
        hashes += "#"
    return f'r{hashes}"{text}"{hashes}'


def scalar(value: Any, kind: str) -> str:
    if kind == "float":
        text = repr(float(value))
        return text if "." in text or "e" in text else text + ".0"
    if kind == "str":
        return rust_str(value)
    return json.dumps(value)


def literal(value: Any, rust_type: str) -> str:
    """A Rust expression of `rust_type` holding a JSON sample value."""
    t = re.sub(r"&'\w+\s*", "&", rust_type.replace(" ", ""))
    kind = param_kind(t) or ""
    base = kind.removesuffix("[]")
    if not kind.endswith("[]"):
        text = scalar(value, base)
        if t == "String":
            return f"String::from({text})"
        if t == "&String":
            return f"&String::from({text})"
        return text
    inner = next(g for g in re.fullmatch(r"(?:Vec<(.+)>|&\[(.+)\]|&Vec<(.+)>)", t).groups() if g)
    items = [literal(v, inner) for v in value]
    body = ", ".join(items)
    if t.startswith("Vec<"):
        return f"vec![{body}]" if items else "Vec::new()"
    if t.startswith("&Vec<"):
        return f"&vec![{body}]" if items else "&Vec::new()"
    return f"&[{body}]" if items else "&[]"


def from_json(var: str, field: str, rust_type: str) -> list[str]:
    """Statements that read `field` from the request body into `var` (for the service)."""
    t = re.sub(r"&'\w+\s*", "&", rust_type.replace(" ", ""))
    kind = param_kind(t) or ""
    get = f'field(body, "{field}")?'

    def conv(src: str, elem_type: str, k: str) -> str:
        if k == "int":
            return (
                f'{elem_type}::try_from({src}.as_i64("{field}")?)'
                f".map_err(|_| \"'{field}' is out of range\".to_string())?"
            )
        if k == "float":
            return f'{src}.as_f64("{field}")? as {elem_type}'
        if k == "bool":
            return f'{src}.as_bool("{field}")?'
        return f'{src}.as_string("{field}")?'

    if not kind.endswith("[]"):
        elem = t if kind in {"int", "float"} else ""
        return [f"let {var} = {conv(get, elem, kind)};"]
    inner = next(g for g in re.fullmatch(r"(?:Vec<(.+)>|&\[(.+)\]|&Vec<(.+)>)", t).groups() if g)
    k = kind.removesuffix("[]")
    elem = inner if k in {"int", "float"} else "String"
    lines = [
        f"let mut {var}: Vec<{elem}> = Vec::new();",
        f'for item in {get}.as_array("{field}")? {{',
        f"    {var}.push({conv('item', elem, k)});",
        "}",
    ]
    if inner.replace(" ", "") in {"&str"} or re.fullmatch(r"&'\w+str", inner.replace(" ", "")):
        lines.append(f"let {var}: Vec<&str> = {var}.iter().map(|s| s.as_str()).collect();")
    return lines


def arg_expr(var: str, rust_type: str) -> str:
    t = re.sub(r"&'\w+\s*", "&", rust_type.replace(" ", ""))
    if t.startswith("&"):
        return f"&{var}"
    if t == "String":
        return f"{var}.clone()"
    if t.startswith("Vec<"):
        return f"{var}.clone()"
    return var


class RustAdapter(ProfileAdapter):
    name = "rust"
    display_name = "Rust"
    languages = frozenset({"Rust"})
    manifests = ("Cargo.toml",)
    toolchain = ("cargo",)
    toolchain_label = "Rust"
    suffixes = (".rs",)
    gitignore_lines = ("/target/",)
    dependabot_ecosystem = "cargo"
    skip_markers = (r"#\[ignore\]",)
    assert_markers = (r"assert",)
    test_globs = ("tests/*.rs",)
    server_patterns = (
        r"\bTcpListener::bind\b",
        r"\bHttpServer::new\b",
        r"\baxum::serve\b",
        r"#\[(?:rocket::)?launch\]",
        r"\bwarp::serve\b",
        r"\bServer::(?:bind|http)\b",
    )
    framework_markers = {
        "axum": "axum",
        "actix-web": "actix-web",
        "rocket": "Rocket",
        "warp": "warp",
        "hyper": "hyper",
        "poem": "poem",
        "tiny_http": "tiny_http",
    }
    env_template = 'std::env::var("{name}").unwrap_or_default()'
    port_rules = (
        (
            r'"(?:0\.0\.0\.0|127\.0\.0\.1|localhost|\[::\]):(\d{2,5})"',
            r'format!("0.0.0.0:{}", std::env::var("PORT").unwrap_or_else(|_| "\1".to_string()))',
        ),
        (
            r'\(\s*"(?:127\.0\.0\.1|0\.0\.0\.0|localhost)"\s*,\s*(\d{2,5})\s*\)',
            r'("0.0.0.0", std::env::var("PORT").ok().and_then(|p| p.parse().ok()).unwrap_or(\1))',
        ),
    )
    install_hint = "Install Rust with rustup (https://rustup.rs) to verify it locally."

    def __init__(self) -> None:
        super().__init__()
        self.crate = "app"
        self.bins: list[str] = []
        self.candidates: list[dict[str, Any]] = []

    # ---------------------------------------------------------------- discovery
    def is_test(self, rel: str) -> bool:
        return rel.startswith(("tests/", "benches/", "examples/")) or rel == "build.rs"

    def has_tests(self, root: Path) -> bool:
        if any(root.glob("tests/*.rs")):
            return True
        return any("#[test]" in read(root / s) for s in self.sources)

    def inspect(self, ctx: PipelineContext) -> None:
        cargo = read(ctx.repo_dir / "Cargo.toml")
        package = first_match(r'^\[package\][^\[]*?^name\s*=\s*"([^"]+)"', cargo.replace("\r", ""))
        package = package or re.sub(r"[^a-z0-9_-]", "-", ctx.project_name.lower())
        lib_name = first_match(r'^\[lib\][^\[]*?^name\s*=\s*"([^"]+)"', cargo)
        self.crate = (lib_name or package).replace("-", "_")
        bins = re.findall(r'^\[\[bin\]\][^\[]*?^name\s*=\s*"([^"]+)"', cargo, re.M | re.S)
        if (ctx.repo_dir / "src" / "main.rs").exists():
            bins.insert(0, package)
        bins += [p.stem for p in sorted((ctx.repo_dir / "src" / "bin").glob("*.rs"))]
        self.bins = list(dict.fromkeys(bins))
        self.app_name = self.bins[0] if self.bins else package
        self.facts = {
            "package": package,
            "workspace": "[workspace]" in cargo and "[package]" not in cargo,
            "lib": (ctx.repo_dir / "src" / "lib.rs").exists(),
            "rocket": bool(re.search(r"^rocket\s*=", cargo, re.M)),
            "edition": first_match(r'^edition\s*=\s*"(\d+)"', cargo, "2021"),
        }

    def detect_service(self, ctx: PipelineContext) -> bool:
        found = super().detect_service(ctx)
        # Only binaries serve; a library that mentions TcpListener is still a library.
        self.service_files = [
            f for f in self.service_files if f.endswith("main.rs") or "/bin/" in f
        ]
        return bool(self.service_files) if found else False

    def _module_files(self, root: Path) -> list[tuple[str, str]]:
        """(module path, file) for lib.rs and the `pub mod` files it declares, two levels deep."""
        out = [("", "src/lib.rs")]
        queue = [("", root / "src" / "lib.rs", root / "src")]
        while queue:
            prefix, path, folder = queue.pop(0)
            for name in re.findall(r"^pub\s+mod\s+(\w+)\s*;", read(path), re.M):
                for candidate in (folder / f"{name}.rs", folder / name / "mod.rs"):
                    if candidate.exists():
                        mod = f"{prefix}::{name}" if prefix else name
                        out.append((mod, candidate.relative_to(root).as_posix()))
                        if mod.count("::") < 2:
                            queue.append((mod, candidate, folder / name))
                        break
        return out

    def can_wrap(self, ctx: PipelineContext) -> bool:
        if not self.facts.get("lib"):
            return False
        for module, rel in self._module_files(ctx.repo_dir):
            for item in parse_functions(read(ctx.repo_dir / rel)):
                item.update(module=module, file=rel)
                self.candidates.append(item)
        return bool(self.candidates)

    # ------------------------------------------------------------------ toolchain
    def tool_env(self, ctx: PipelineContext) -> dict[str, str]:
        env = super().tool_env(ctx)
        cache = ctx.cache_dir / "cargo"
        cache.mkdir(parents=True, exist_ok=True)
        env["CARGO_HOME"] = str(cache)
        env["CARGO_TERM_COLOR"] = "never"
        rustup = os.environ.get("RUSTUP_HOME") or str(Path.home() / ".rustup")
        if Path(rustup).is_dir():
            env["RUSTUP_HOME"] = rustup
            # A rust-toolchain file pins a channel or components the worker does not have, and
            # rustup would try to download them; build with the installed toolchain instead.
            pinned = any(
                (ctx.repo_dir / f).exists() for f in ("rust-toolchain", "rust-toolchain.toml")
            )
            installed = sorted(p.name for p in (Path(rustup) / "toolchains").glob("*"))
            if pinned and installed:
                stable = [t for t in installed if t.startswith("stable")]
                env["RUSTUP_TOOLCHAIN"] = (stable or installed)[0]
        # `#![deny(warnings)]` turns every lint a newer compiler adds into a build error.
        env["RUSTFLAGS"] = "--cap-lints=warn"
        return env

    def run(self, ctx, command, *, timeout=300, network=None, env=None, cwd=None):
        from app.sandbox.base import NetworkPolicy

        network = network or NetworkPolicy.NONE
        extra = {"CARGO_NET_OFFLINE": "true"} if network is NetworkPolicy.NONE else {}
        return super().run(
            ctx, command, timeout=timeout, network=network, env={**extra, **(env or {})}, cwd=cwd
        )

    def install_cmd(self, ctx):
        return ["cargo", "fetch"]

    def install(self, ctx, log) -> bool:
        if not (ctx.out_dir / "Cargo.toml").exists():
            self.install_error = "Cargo.toml is missing"
            return False
        ok = super().install(ctx, log)
        if (
            ok
            and not (ctx.repo_dir / "Cargo.lock").exists()
            and (ctx.out_dir / "Cargo.lock").exists()
        ):
            log("Created Cargo.lock so builds are reproducible")
        return ok

    def build_cmd(self, ctx):
        return ["cargo", "build", "--all-targets"]

    def test_cmd(self, ctx):
        return ["cargo", "test", "--no-fail-fast"]

    # --------------------------------------------------------------- introspect
    def introspect(self, ctx: PipelineContext, log) -> list[FunctionSpec]:
        functions = []
        for item in self.candidates:
            path = f"{item['module']}::{item['name']}" if item["module"] else item["name"]
            if item["generic"]:
                self.excluded[path] = "generic functions are not wrapped yet"
                continue
            if item["params"] is None:
                self.excluded[path] = "methods are not wrapped yet"
                continue
            ret = item["returns"]
            inner, result = ret, False
            if m := re.fullmatch(r"Result<(.+)>", ret.replace(" ", "")):
                parts = split_top(m.group(1))
                inner, result = parts[0], True
            if not ret or inner in {"()", ""}:
                self.excluded[path] = "returns nothing (side effects only)"
                continue
            if not return_ok(inner):
                self.excluded[path] = f"return type `{ret}` is not JSON-friendly yet"
                continue
            params = []
            for p in item["params"]:
                params.append(Param(p["name"], param_kind(p["type"]) or "unsupported"))
            functions.append(
                FunctionSpec(
                    module=item["module"] or self.crate,
                    name=item["name"],
                    params=params,
                    doc=item["doc"],
                    file=item["file"],
                    extra={
                        "path": f"{self.crate}::{path}",
                        "types": [p["type"] for p in item["params"]],
                        "result": result,
                    },
                )
            )
        return functions

    def _call(self, fn: FunctionSpec, args: dict) -> str:
        values = [
            literal(args[p.name], t) for p, t in zip(fn.params, fn.extra["types"], strict=True)
        ]
        return f"{fn.extra['path']}({', '.join(values)})"

    @staticmethod
    def _to_json(fn: FunctionSpec, call: str) -> str:
        if fn.extra["result"]:
            return f"match {call} {{ Ok(v) => Ok(v.r2p_json()), Err(e) => Err(r2p_err(e)) }}"
        return f"Ok({call}.r2p_json())"

    def record(self, ctx: PipelineContext, cases: list[dict], log) -> list[dict] | None:
        calls = []
        for i, case in enumerate(cases):
            fn = self.functions[case["key"]]
            body = self._to_json(fn, self._call(fn, case["args"]))
            calls.append(f"    out.push(r2p_case({i}, || {body}));")
        program = scripts.HARNESS.replace("__TO_JSON__", scripts.TO_JSON).replace(
            "__CALLS__", "\n".join(calls)
        )
        self.scratch(ctx)
        harness = ctx.out_dir / "examples" / "r2p_harness.rs"
        made_dir = not harness.parent.exists()
        harness.parent.mkdir(exist_ok=True)
        harness.write_text(program)
        try:
            result = self.run(
                ctx, ["cargo", "run", "--quiet", "--example", "r2p_harness"], timeout=600
            )
        finally:
            harness.unlink(missing_ok=True)
            if made_dir:
                shutil.rmtree(harness.parent, ignore_errors=True)
        records = self.read_json(ctx.out_dir / ".r2p" / "golden.json")
        if not result.ok or records is None:
            log("Golden recording failed:\n" + result.tail(), level="warning")
            return None
        return [{**cases[r["i"]], **r} for r in records]

    # ----------------------------------------------------------------- refactor
    def fix_secret_file(self, ctx, rel, text, findings) -> str:
        lines = []
        for line in text.splitlines(keepends=True):
            if any(f'"{f.value}"' in line for f in findings):
                # A `const`/`static` &str cannot call std::env::var: make it a function.
                m = re.match(
                    r'^(\s*)(pub(?:\([^)]*\))?\s+)?(?:const|static)\s+(\w+)\s*:\s*&(?:\'static\s+)?str\s*=\s*"[^"]*"\s*;',
                    line,
                )
                if m:
                    f = next(f for f in findings if f'"{f.value}"' in line)
                    indent, vis, name = m.group(1), m.group(2) or "", m.group(3)
                    line = (
                        f"{indent}#[allow(non_snake_case)]\n{indent}{vis}fn {name}() -> String {{\n"
                        f'{indent}    std::env::var("{f.env_name}").unwrap_or_default()\n{indent}}}\n'
                    )
                    text_rest = name
                    self.facts.setdefault("const_fns", []).append(text_rest)
            lines.append(line)
        text = "".join(lines)
        for name in self.facts.get("const_fns", []):
            text = re.sub(rf"(?<![\w:]){name}\b(?!\s*\()", f"{name}()", text)
            text = text.replace(f"fn {name}()()", f"fn {name}()")
        return super().fix_secret_file(ctx, rel, text, findings)

    # ------------------------------------------------------------------ package
    def write_service(self, ctx: PipelineContext) -> None:
        routes, tests = [], []
        for fn in self.endpoints:
            arg = "body" if fn.params else "_body"
            lines = [f'        "{fn.route}" => Some(|{arg}: &Json| {{']
            for i, (p, t) in enumerate(zip(fn.params, fn.extra["types"], strict=True)):
                lines += [f"            {s}" for s in from_json(f"a{i}", p.name, t)]
            args = ", ".join(arg_expr(f"a{i}", t) for i, t in enumerate(fn.extra["types"]))
            call = f"{fn.extra['path']}({args})"
            lines.append(f"            {self._to_json(fn, call)}")
            lines.append("        }),")
            routes.append("\n".join(lines))
            if fn.passing_golden:
                g = fn.passing_golden[0]
                tests.append(
                    f"\n    #[test]\n    fn api_{fn.name}() {{\n"
                    f'        let (status, body) = handle("POST", "{fn.route}", {rust_raw(json.dumps(g["args"]))});\n'
                    f'        assert_eq!(status, 200, "{{}}", body);\n'
                    f'        assert_eq!(body, format!("{{{{\\"result\\":{{}}}}}}", {rust_raw(g["raw"])}));\n'
                    "    }"
                )
        first = next((fn for fn in self.endpoints if fn.passing_golden), None)
        if first is not None:
            tests.append(
                "\n    #[test]\n    fn invalid_json() {\n"
                f'        assert_eq!(handle("POST", "{first.route}", "{{not json").0, 400);\n    }}'
            )
        text = (
            scripts.SERVICE.replace("__TO_JSON__", scripts.TO_JSON)
            .replace("__FROM_JSON__", scripts.FROM_JSON)
            .replace("__ROUTES__", "\n".join(routes))
            .replace("__API_TESTS__", "\n".join(tests))
        )
        self.api_tests = len(tests) + 2
        self.write(ctx, f"src/bin/{SERVICE_BIN}.rs", rustfmt(text, self.facts.get("edition")))

    def run_target(self) -> str | None:
        if self.mode == "library":
            return SERVICE_BIN
        return self.bins[0] if self.bins else None

    def dockerfile(self, ctx: PipelineContext) -> str:
        target = self.run_target()
        locked = " --locked" if (ctx.out_dir / "Cargo.lock").exists() else ""
        build = (
            f"RUN cargo build --release{locked} --bin {target} \\\n"
            f" && cp target/release/{target} /app-bin"
            if target
            else f"RUN cargo build --release{locked} && mkdir -p /app-bin"
        )
        rocket = (
            'ENV ROCKET_ADDRESS=0.0.0.0\nCMD ["sh", "-c", "ROCKET_PORT=${PORT} exec /app"]'
            if self.facts.get("rocket")
            else 'ENTRYPOINT ["/app"]'
        )
        runtime = (
            "debian:bookworm-slim\nRUN useradd --system --uid 10001 --no-create-home app\nUSER app"
            if self.facts.get("rocket")
            else "gcr.io/distroless/cc-debian12:nonroot\nUSER nonroot:nonroot"
        )
        return f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. Release build; the runtime image holds only the binary, non-root.
FROM rust:1-slim-bookworm AS build
WORKDIR /src
COPY . .
{build}

FROM {runtime}
COPY --from=build /app-bin /app
ENV PORT=8080
EXPOSE 8080
{rocket}
"""

    def ci_steps(self, ctx: PipelineContext) -> str:
        return """      - uses: dtolnay/rust-toolchain@stable
        with:
          components: rustfmt, clippy
      - uses: Swatinem/rust-cache@v2
      - run: cargo fmt --all --check
      - run: cargo build --all-targets
      - run: cargo test
"""

    def health_path(self) -> str:
        return "/health" if self.mode == "library" else "/"

    # -------------------------------------------------------------------- tests
    def write_tests(self, ctx: PipelineContext) -> dict[str, int]:
        written: dict[str, int] = {}
        cases = []
        for fn in self.functions:
            for n, g in enumerate(fn.golden, 1):
                call = self._call(fn, g["args"])
                head = f"\n#[test]\nfn golden_{fn.name}_{n}() {{"
                if g.get("ok"):
                    value = (
                        f'{call}.expect("the original returned Ok")' if fn.extra["result"] else call
                    )
                    cases.append(
                        f"{head}\n    let got = {value};\n"
                        f"    assert_eq!(got.r2p_json().as_deref(), Some({rust_raw(g['raw'])}));\n}}"
                    )
                elif g.get("error") == "panic":
                    cases.append(
                        f"{head}\n    assert!(std::panic::catch_unwind(|| {{ let _ = {call}; }}).is_err());\n}}"
                    )
                else:
                    cases.append(f"{head}\n    assert!({call}.is_err());\n}}")
        if cases:
            text = (
                "// Golden tests generated by Repo2Prod: outputs recorded by running the ORIGINAL\n"
                "// code. Do not edit these to make them pass; fix the code instead.\n"
                "#![allow(clippy::all, unused_imports)]\n"
                + scripts.TO_JSON
                + "\n".join(cases)
                + "\n"
            )
            rel = self.unique(ctx, "tests/repo2prod_golden.rs")
            written[self.write(ctx, rel, rustfmt(text, self.facts.get("edition")))] = len(cases)
        if self.mode == "library":
            written[f"src/bin/{SERVICE_BIN}.rs"] = getattr(self, "api_tests", 2)
        return written

    # -------------------------------------------------------------------- gates
    def language_gates(self, ctx: PipelineContext) -> list[GateResult]:
        gates = []
        if shutil.which("rustfmt"):
            gates.append(self._gate_fmt(ctx))
        gates.append(
            self.command_gate(
                ctx,
                "build",
                "Builds (cargo build)",
                ["cargo", "build", "--all-targets"],
                "Builds",
                timeout=900,
            )
        )
        gates.append(self._gate_tests(ctx))
        return gates

    def _gate_fmt(self, ctx: PipelineContext) -> GateResult:
        result = self.run(ctx, ["cargo", "fmt", "--all", "--check"], timeout=120)
        files = sorted(set(re.findall(r"^Diff in (\S+?)(?: at line|:)", result.stdout, re.M)))
        return GateResult(
            "format",
            "Formatting (cargo fmt)",
            result.ok,
            "Formatted" if result.ok else f"{len(files) or 'Some'} files need cargo fmt",
            "\n".join(files) or result.tail(1500),
        )

    def _gate_tests(self, ctx: PipelineContext) -> GateResult:
        if self.existing_test_cmd is None and not self.test_files:
            return GateResult(
                "tests", "Tests pass", True, "The project has no automated tests yet", skipped=True
            )
        start = time.monotonic()
        result = self.run(ctx, ["cargo", "test", "--no-fail-fast"], timeout=900)
        text = result.stdout + "\n" + result.stderr
        passed = sum(int(n) for n in re.findall(r"test result: \w+\. (\d+) passed", text))
        failed = sum(
            int(n) for n in re.findall(r"test result: \w+\. \d+ passed; (\d+) failed", text)
        )
        golden_failed = len(re.findall(r"^test golden_\w+ \.\.\. FAILED", text, re.M))
        # Failures in code Repo2Prod generated (golden tests, the service's own tests, or a
        # generated test target that did not compile) are never blamed on the original.
        ours = golden_failed or re.search(
            r"^test tests::(?:health|invalid_json|api_\w+|unknown\w*) \.\.\. FAILED"
            r"|`--test repo2prod|could not compile `\S*(?:service|repo2prod)",
            text,
            re.M,
        )
        return self.tests_gate(
            ctx,
            result,
            passed + failed,
            failed,
            sum(len(fn.golden) for fn in self.functions),
            golden_failed,
            None,
            start,
            own_failures=None if ours else failed,
            baseline_cmd=["cargo", "test", "--no-fail-fast"],
            baseline_evidence=r"test result: FAILED|error: test failed|target failed",
        )

    def boot_spec(self, ctx: PipelineContext) -> dict[str, Any] | None:
        target = self.run_target()
        if target is None or self.mode == "app":
            return None
        build = self.run(ctx, ["cargo", "build", "--bin", target], timeout=900)
        if not build.ok:
            return None
        spec: dict[str, Any] = {"cmd": [f"target/debug/{target}"], "wait": 60}
        if self.facts.get("rocket"):
            spec["cmd"] = ["sh", "-c", f"ROCKET_PORT=$PORT exec target/debug/{target}"]
        if self.mode == "service":
            spec |= {"lenient": True, "health": "/health"}
        return spec

    def autofix(self, ctx: PipelineContext, log) -> bool:
        if not any(g.name == "format" for g in ctx.failing_gates):
            return False
        result = self.run(ctx, ["cargo", "fmt", "--all"], timeout=120)
        log("Ran cargo fmt")
        return result.ok

    def commands(self) -> dict[str, str]:
        target = self.run_target()
        run = f"cargo run --bin {target}" if target else "cargo build --release"
        return {"install": "cargo build", "run": run, "test": "cargo test"}

    def layout(self) -> list[tuple[str, str]]:
        rows = []
        if self.mode == "library":
            rows.append((f"src/bin/{SERVICE_BIN}.rs", "HTTP service (std only, no deps)"))
        if self.functions:
            rows.append(
                ("tests/repo2prod_golden.rs", "golden tests recorded from the original code")
            )
        return rows + super().layout()


def rustfmt(text: str, edition: str | None = None) -> str:
    if not shutil.which("rustfmt"):
        return text
    try:
        proc = subprocess.run(
            ["rustfmt", "--edition", edition or "2021"],
            input=text,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=60,
            check=False,
            env={
                **os.environ,
                "RUSTUP_HOME": os.environ.get("RUSTUP_HOME", str(Path.home() / ".rustup")),
            },
        )
    except (OSError, subprocess.TimeoutExpired):
        return text
    return proc.stdout if proc.returncode == 0 and proc.stdout.strip() else text

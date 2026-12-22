"""Go adapter: go vet, gofmt and go test, with a net/http service for library packages."""

from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from app.adapters.common.functions import FunctionSpec, Param
from app.adapters.common.service import ServiceAdapter
from app.adapters.go import scripts
from app.pipeline.context import GateResult, PipelineContext
from app.pipeline.files import iter_files
from app.sandbox.base import NetworkPolicy

GO_TYPES = {
    **dict.fromkeys(
        ["int", "int8", "int16", "int32", "int64", "uint", "uint8", "uint16", "uint32", "uint64"],
        "int",
    ),
    "float32": "float",
    "float64": "float",
    "string": "str",
    "bool": "bool",
    "[]int": "int[]",
    "[]int64": "int[]",
    "[]float64": "float[]",
    "[]float32": "float[]",
    "[]string": "str[]",
}
SERVER_CODE = re.compile(
    r"ListenAndServe(?:TLS)?\s*\(|\.Run\s*\(\s*\"|\.Start\s*\(\s*\"|\.Listen\s*\(\s*\""
)
FRAMEWORKS = {
    "github.com/gin-gonic/gin": "gin",
    "github.com/labstack/echo": "echo",
    "github.com/gofiber/fiber": "fiber",
    "github.com/go-chi/chi": "chi",
    "github.com/gorilla/mux": "gorilla/mux",
}
MIN_GO = (1, 24)


class GoAdapter(ServiceAdapter):
    name = "go"
    baseline_links = ("go.mod", "go.sum", "vendor")
    golden_without_args = False
    display_name = "Go"
    languages = frozenset({"Go"})
    manifests = ("go.mod",)
    toolchain = ("go", "gofmt")
    toolchain_label = "Go"
    suffixes = (".go",)
    skip_markers = (r"\bt\.Skip(?:Now|f)?\s*\(",)
    assert_markers = (r"\bt\.Fatal", r"repo2prodClose\(")
    gitignore_lines = ("/bin/",)
    dependabot_ecosystem = "gomod"

    def __init__(self) -> None:
        super().__init__()
        self.module = ""
        self.go_version = "1.24"
        self.service_dir = "cmd/service"
        self.main_dirs: list[str] = []
        self.has_health = False

    # ---------------------------------------------------------------- discovery
    def is_test(self, rel: str) -> bool:
        return rel.endswith("_test.go")

    def detect_service(self, ctx: PipelineContext) -> bool:
        gomod = ctx.repo_dir / "go.mod"
        text = gomod.read_text() if gomod.exists() else ""
        if m := re.search(r"^module\s+(\S+)", text, re.M):
            self.module = m.group(1)
        elif "/" in ctx.repo_full_name and not ctx.repo_full_name.startswith("local/"):
            # Pre-modules repos import their own packages by their GitHub path.
            self.module = f"github.com/{ctx.repo_full_name}"
            if ctx.part:
                self.module += "/" + ctx.part.strip("/")
        else:
            # A dotted path can never shadow a standard-library package (a repo named "errors").
            name = re.sub(r"[^a-z0-9._-]", "-", ctx.project_name.lower()) or "app"
            self.module = f"example.com/{name}"
        if m := re.search(r"^go\s+(\d+)\.(\d+)", text, re.M):
            self.go_version = ".".join(map(str, max(MIN_GO, (int(m[1]), int(m[2])))))
        self.frameworks = [name for path, name in FRAMEWORKS.items() if path in text]
        if any(
            p.name.endswith("_test.go")
            for _, p in iter_files(ctx.repo_dir, skip_dirs={"vendor"}, skip_hidden_dirs=True)
        ):
            self.existing_test_cmd = ["go", "test", "./..."]
        for rel in self.sources:
            source = (ctx.repo_dir / rel).read_text(errors="replace")
            if re.search(r"^package\s+main\b", source, re.M):
                folder = str(Path(rel).parent)
                if folder not in self.main_dirs:
                    self.main_dirs.append(folder)
                if SERVER_CODE.search(source):
                    self.service_files.append(rel)
                    self.has_health = self.has_health or '"/health"' in source
        if (ctx.repo_dir / "cmd" / "service").exists():
            self.service_dir = "cmd/repo2prod-service"
        return bool(self.service_files)

    # ------------------------------------------------------------------ install
    def install(self, ctx: PipelineContext, log) -> bool:
        gomod = ctx.out_dir / "go.mod"
        if not gomod.exists():
            gomod.write_text(f"module {self.module}\n\ngo {self.go_version}\n")
            self.generated.append("go.mod")
            log(f"Created go.mod (module {self.module})")
        needs = "require" in gomod.read_text() or not (ctx.out_dir / "go.sum").exists()
        if not needs:
            return True
        external = re.compile(r'"(?!' + re.escape(self.module) + r'[/"])[a-z0-9.-]+\.[a-z]+/')
        if "require" not in gomod.read_text() and not any(
            external.search((ctx.out_dir / s).read_text(errors="replace")) for s in self.sources
        ):
            return True  # standard library only: nothing to download
        log("Resolving Go modules (go mod tidy)")
        result = self.run(ctx, ["go", "mod", "tidy"], timeout=300, network=NetworkPolicy.INSTALL)
        if not result.ok:
            self.install_error = result.tail(1500)
            return False
        if not (ctx.repo_dir / "go.sum").exists() and (ctx.out_dir / "go.sum").exists():
            log("Created go.sum so builds are reproducible")
        return True

    # --------------------------------------------------------------- introspect
    def introspect(self, ctx: PipelineContext, log) -> list[FunctionSpec]:
        scratch = self.scratch(ctx)
        (scratch / "introspect.go").write_text(scripts.INTROSPECT_GO)
        result = self.run(ctx, ["go", "run", ".r2p/introspect.go", "."], timeout=120)
        try:
            listed = json.loads(result.stdout or "null")
        except json.JSONDecodeError:
            listed = None
        if not result.ok or listed is None:
            log("Could not list Go functions:\n" + result.tail(), level="warning")
            return []
        functions = []
        for item in listed:
            key = f"{item['dir']}:{item['name']}"
            results = item["results"]
            if item["generic"]:
                self.excluded[key] = "generic functions are not wrapped yet"
                continue
            if not results:
                self.excluded[key] = "returns nothing (side effects only)"
                continue
            if len(results) > 2 or (len(results) == 2 and results[1] != "error"):
                self.excluded[key] = "multiple return values are not wrapped yet"
                continue
            params = []
            for p in item["params"]:
                params.append(Param(p["name"], GO_TYPES.get(p["type"], "unsupported")))
            import_path = self.module if item["dir"] == "." else f"{self.module}/{item['dir']}"
            functions.append(
                FunctionSpec(
                    module=import_path,
                    name=item["name"],
                    params=params,
                    doc=item["doc"][:300],
                    file=item["file"],
                    extra={
                        "dir": item["dir"],
                        "package": item["package"],
                        "go_types": [p["type"] for p in item["params"]],
                        "results": results,
                    },
                )
            )
        return functions

    def _call(self, fn: FunctionSpec, args: dict, qualifier: str) -> str:
        values = [
            go_literal(args[p.name], gotype)
            for p, gotype in zip(fn.params, fn.extra["go_types"], strict=True)
        ]
        return f"{qualifier}{fn.name}({', '.join(values)})"

    @staticmethod
    def _wrap(fn: FunctionSpec, call: str) -> str:
        results = fn.extra["results"]
        if results == ["error"]:
            return f"return nil, {call}"
        if len(results) == 2:
            return f"return {call}"
        return f"return {call}, nil"

    def record(self, ctx: PipelineContext, cases: list[dict], log) -> list[dict] | None:
        modules = sorted({self.functions[c["key"]].module for c in cases})
        alias = {m: f"p{i}" for i, m in enumerate(modules)}
        calls = []
        for i, case in enumerate(cases):
            fn = self.functions[case["key"]]
            call = self._call(fn, case["args"], f"{alias[fn.module]}.")
            calls.append(
                f"\tout = append(out, run({i}, func() (interface{{}}, error) {{ {self._wrap(fn, call)} }}))"
            )
        imports = "\n".join(f'\t{alias[m]} "{m}"' for m in modules)
        program = scripts.HARNESS_GO.replace("__IMPORTS__", imports).replace(
            "__CALLS__", "\n".join(calls)
        )
        harness = self.scratch(ctx) / "harness"
        harness.mkdir(exist_ok=True)
        (harness / "main.go").write_text(program)
        result = self.run(ctx, ["go", "run", "./.r2p/harness"], timeout=180)
        records = self.read_json(ctx.out_dir / ".r2p" / "golden.json")
        if not result.ok or records is None:
            log("Golden recording failed:\n" + result.tail(), level="warning")
            return None
        return [{**cases[r["i"]], **r} for r in records]

    # ----------------------------------------------------------------- refactor
    def env_expr(self, name: str) -> str:
        return f'os.Getenv("{name}")'

    def fix_secret_file(self, ctx: PipelineContext, rel: str, text: str, findings) -> str:
        values = [f.value for f in findings]
        lines = text.splitlines(keepends=True)
        out, moved, in_const = [], [], False
        for line in lines:
            hit = any(f'"{v}"' in line or f"`{v}`" in line for v in values)
            if re.match(r"^\s*const\s*\(\s*$", line):
                in_const = True
            elif in_const and re.match(r"^\s*\)\s*$", line):
                in_const = False
                out.append(line)
                out += [f"var {m.strip()}\n" for m in moved]
                moved = []
                continue
            if hit and in_const:
                moved.append(line)
                continue
            if hit:
                line = re.sub(r"^(\s*)const\b", r"\1var", line)
            out.append(line)
        text = super().fix_secret_file(ctx, rel, "".join(out), findings)
        text = ensure_import(text, "os")
        return gofmt(text)

    def fix_port(self, ctx: PipelineContext, log) -> None:
        for rel in self.service_files:
            path = ctx.out_dir / rel
            text = path.read_text()
            if 'Getenv("PORT")' in text:
                continue
            new = re.sub(
                r'(ListenAndServe(?:TLS)?\(\s*|\.Run\(\s*|\.Start\(\s*|\.Listen\(\s*)"(?:0\.0\.0\.0|localhost)?:(\d{2,5})"',
                r'\1":" + repo2prodPort("\2")',
                text,
            )
            if new == text:
                continue
            new = ensure_import(new, "os") + scripts.PORT_HELPER
            path.write_text(gofmt(new))
            self.generated.append(rel)
            log(f"{rel}: the port now comes from the PORT environment variable")

    # ------------------------------------------------------------------ package
    def write_service(self, ctx: PipelineContext) -> None:
        modules = sorted({fn.module for fn in self.endpoints})
        alias = {m: f"p{i}" for i, m in enumerate(modules)}
        routes = []
        for fn in self.endpoints:
            fields = "\n".join(
                f'\t\t\tF{i} *{gotype} `json:"{p.name}"`'
                for i, (p, gotype) in enumerate(zip(fn.params, fn.extra["go_types"], strict=True))
            )
            checks = "\n".join(
                f'\t\tif in.F{i} == nil {{\n\t\t\treturn nil, missing("{p.name}")\n\t\t}}'
                for i, p in enumerate(fn.params)
            )
            args = ", ".join(f"*in.F{i}" for i in range(len(fn.params)))
            call = f"{alias[fn.module]}.{fn.name}({args})"
            body = [
                f'\troute(mux, "{fn.route}", func(raw json.RawMessage) (interface{{}}, error) {{'
            ]
            if fn.params:
                body += [
                    "\t\tvar in struct {",
                    fields,
                    "\t\t}",
                    "\t\tif err := json.Unmarshal(raw, &in); err != nil {",
                    "\t\t\treturn nil, err",
                    "\t\t}",
                    checks,
                ]
            body += [f"\t\t{self._wrap(fn, call)}", "\t})"]
            routes.append("\n".join(body))
        imports = "\n".join(f'\t{alias[m]} "{m}"' for m in modules)
        text = scripts.SERVICE_GO.replace("__IMPORTS__", imports).replace(
            "__ROUTES__", "\n".join(routes)
        )
        self.write(ctx, f"{self.service_dir}/main.go", gofmt(text))

    def deploy_files(self, ctx: PipelineContext) -> dict[str, str]:
        if self.mode == "library":
            target = f"./{self.service_dir}"
        else:
            target = "./" + (str(Path(self.service_files[0]).parent) if self.service_files else ".")
            target = "." if target == "./." else target
        dockerfile = f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. Static binary on a distroless, non-root base image.
FROM golang:{self.go_version} AS build
WORKDIR /src
COPY go.mod go.sum* ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/app {target}

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /out/app /app
ENV PORT=8080
EXPOSE 8080
USER nonroot:nonroot
# distroless has no shell for a HEALTHCHECK; the platform probes {self.health_path()} instead.
ENTRYPOINT ["/app"]
"""
        ci = """name: CI

on:
  push:
    branches: [main, master]
  pull_request:

permissions:
  contents: read

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-go@v6
        with:
          go-version-file: go.mod
      - name: Format
        run: test -z "$(gofmt -l . | grep -v '^vendor/')"
      - name: Vet
        run: go vet ./...
      - name: Test
        run: go test -race -cover ./...
"""
        return {
            "Dockerfile": dockerfile,
            ".dockerignore": ".git\n.env\nbin/\n*.test\n",
            ".github/workflows/ci.yml": ci,
        }

    def health_path(self) -> str:
        return "/health" if self.mode == "library" or self.has_health else "/"

    # -------------------------------------------------------------------- tests
    def write_tests(self, ctx: PipelineContext) -> dict[str, int]:
        written: dict[str, int] = {}
        by_dir: dict[str, list[FunctionSpec]] = {}
        for fn in self.functions:
            if fn.golden:
                by_dir.setdefault(fn.extra["dir"], []).append(fn)
        for folder, fns in by_dir.items():
            lines = [
                "// Golden tests generated by Repo2Prod: outputs recorded by running the ORIGINAL",
                "// code. Do not edit these to make them pass; fix the code instead.",
                "",
                f"package {fns[0].extra['package']}",
                "",
                'import (\n\t"encoding/json"\n\t"math"\n\t"testing"\n)',
                "",
                "func TestRepo2ProdGolden(t *testing.T) {",
            ]
            count = 0
            for fn in fns:
                for n, g in enumerate(fn.golden, 1):
                    call = self._call(fn, g["args"], "")
                    results = fn.extra["results"]
                    lines.append(f'\tt.Run("{fn.name}_{n}", func(t *testing.T) {{')
                    if not g.get("ok"):
                        lines.append(
                            f"\t\tif err := {call}; err == nil {{"
                            if results == ["error"]
                            else f"\t\tif _, err := {call}; err == nil {{"
                        )
                        lines += ['\t\t\tt.Fatal("expected an error")', "\t\t}"]
                    elif results == ["error"]:
                        lines += [
                            f"\t\tif err := {call}; err != nil {{",
                            '\t\t\tt.Fatalf("unexpected error: %v", err)',
                            "\t\t}",
                        ]
                    elif len(results) == 2:
                        lines += [
                            f"\t\tgot, err := {call}",
                            "\t\tif err != nil {",
                            '\t\t\tt.Fatalf("unexpected error: %v", err)',
                            "\t\t}",
                            f"\t\trepo2prodClose(t, got, {go_string(json.dumps(g['result']))})",
                        ]
                    else:
                        lines.append(
                            f"\t\trepo2prodClose(t, {call}, {go_string(json.dumps(g['result']))})"
                        )
                    lines.append("\t})")
                    count += 1
            lines.append("}")
            lines.append(scripts.CLOSE_HELPER)
            rel = ("" if folder == "." else folder + "/") + "repo2prod_golden_test.go"
            written[self.write(ctx, rel, gofmt("\n".join(lines)))] = count
        if self.mode == "library":
            text, count = self._api_test()
            written[self.write(ctx, f"{self.service_dir}/main_test.go", gofmt(text))] = count
        return written

    def _api_test(self) -> tuple[str, int]:
        lines = [
            "// API tests generated by Repo2Prod.",
            "",
            "package main",
            "",
            'import (\n\t"encoding/json"\n\t"math"\n\t"net/http"\n\t"net/http/httptest"\n'
            '\t"strings"\n\t"testing"\n)',
            "",
            "func post(t *testing.T, url, body string) *http.Response {",
            "\tt.Helper()",
            '\tres, err := http.Post(url, "application/json", strings.NewReader(body))',
            "\tif err != nil {",
            "\t\tt.Fatal(err)",
            "\t}",
            "\tt.Cleanup(func() { res.Body.Close() })",
            "\treturn res",
            "}",
            "",
            "func TestHealth(t *testing.T) {",
            "\tsrv := httptest.NewServer(newMux())",
            "\tdefer srv.Close()",
            '\tres, err := http.Get(srv.URL + "/health")',
            "\tif err != nil {",
            "\t\tt.Fatal(err)",
            "\t}",
            "\tdefer res.Body.Close()",
            "\tif res.StatusCode != http.StatusOK {",
            '\t\tt.Fatalf("status %d", res.StatusCode)',
            "\t}",
            "}",
            "",
            "func TestUnknownRoute(t *testing.T) {",
            "\tsrv := httptest.NewServer(newMux())",
            "\tdefer srv.Close()",
            '\tif res := post(t, srv.URL+"/run/does-not-exist", "{}"); res.StatusCode != http.StatusNotFound {',
            '\t\tt.Fatalf("status %d", res.StatusCode)',
            "\t}",
            "}",
            "",
        ]
        count = 2
        first = next((fn for fn in self.endpoints if fn.passing_golden), None)
        if first is not None:
            lines += [
                "func TestInvalidJSON(t *testing.T) {",
                "\tsrv := httptest.NewServer(newMux())",
                "\tdefer srv.Close()",
                f'\tif res := post(t, srv.URL+"{first.route}", "{{not json"); res.StatusCode != http.StatusBadRequest {{',
                '\t\tt.Fatalf("status %d", res.StatusCode)',
                "\t}",
                "}",
                "",
            ]
            count += 1
        cases = [fn for fn in self.endpoints if fn.passing_golden]
        if cases:
            lines += ["func TestEndpointsMatchOriginal(t *testing.T) {"]
            lines += ["\tsrv := httptest.NewServer(newMux())", "\tdefer srv.Close()"]
            for fn in cases:
                g = fn.passing_golden[0]
                lines += [
                    f'\tt.Run("{fn.name}", func(t *testing.T) {{',
                    f'\t\tres := post(t, srv.URL+"{fn.route}", {go_string(json.dumps(g["args"]))})',
                    "\t\tif res.StatusCode != http.StatusOK {",
                    '\t\t\tt.Fatalf("status %d", res.StatusCode)',
                    "\t\t}",
                    "\t\tvar body struct {",
                    '\t\t\tResult interface{} `json:"result"`',
                    "\t\t}",
                    "\t\tif err := json.NewDecoder(res.Body).Decode(&body); err != nil {",
                    "\t\t\tt.Fatal(err)",
                    "\t\t}",
                    f"\t\trepo2prodClose(t, body.Result, {go_string(json.dumps(g['result']))})",
                    "\t})",
                ]
                count += 1
            lines.append("}")
        lines.append(scripts.CLOSE_HELPER)
        return "\n".join(lines), count

    # -------------------------------------------------------------------- gates
    def tool_env(self, ctx: PipelineContext) -> dict[str, str]:
        # A go.mod that needs a newer Go than the worker has downloads that toolchain through
        # the module proxy during installs; later offline steps find it in the module cache.
        return {**super().tool_env(ctx), "GOTOOLCHAIN": "auto"}

    def run(self, ctx, command, *, timeout=300, network=NetworkPolicy.NONE, env=None, cwd=None):
        if network is NetworkPolicy.NONE:
            cache = self.tool_env(ctx)["GOMODCACHE"]
            env = {
                "GOPROXY": f"file://{cache}/cache/download",
                "GOSUMDB": "off",
                **(env or {}),
            }
        return super().run(ctx, command, timeout=timeout, network=network, env=env, cwd=cwd)

    def language_gates(self, ctx: PipelineContext) -> list[GateResult]:
        return [
            self._gate_fmt(ctx),
            self._gate_vet(ctx),
            self._simple(ctx, "build", "Builds (go build)", ["go", "build", "./..."], "Builds"),
            self._gate_tests(ctx),
        ]

    def _gate_vet(self, ctx: PipelineContext) -> GateResult:
        """go vet, counting only findings the original code did not already have (new vet
        checks in newer Go releases flag code that was fine when it was written)."""
        gate = self._simple(ctx, "vet", "Vet (go vet)", ["go", "vet", "./..."], "No issues")
        if gate.passed:
            return gate
        base = self.baseline(ctx, ["go", "vet", "./..."])

        def findings(text: str) -> set[str]:
            return {
                re.sub(r":\d+:\d+:", ":", line.strip())
                for line in text.splitlines()
                if re.match(r"\s*\.?/?[\w./-]+\.go:\d+", line)
            }

        new = findings(gate.output) - findings(base.stdout + base.stderr)
        if not new and findings(gate.output):
            gate.passed = True
            gate.summary = "No new issues (the original already had the ones go vet reports)"
        return gate

    def _simple(
        self, ctx: PipelineContext, name: str, label: str, cmd: list[str], ok_text: str
    ) -> GateResult:
        start = time.monotonic()
        result = self.run(ctx, cmd, timeout=300)
        return GateResult(
            name,
            label,
            result.ok,
            ok_text if result.ok else f"{cmd[1]} failed",
            result.tail(3000),
            duration_s=round(time.monotonic() - start, 2),
        )

    def _unformatted(self, ctx: PipelineContext) -> list[str]:
        proc = subprocess.run(
            ["gofmt", "-l", "."],
            cwd=ctx.out_dir,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=60,
            check=False,
        )
        return [f for f in proc.stdout.split() if not f.startswith(("vendor/", ".r2p/"))]

    def _gate_fmt(self, ctx: PipelineContext) -> GateResult:
        files = self._unformatted(ctx)
        return GateResult(
            "format",
            "Formatting (gofmt)",
            not files,
            "Formatted" if not files else f"{len(files)} files need gofmt",
            "\n".join(files),
        )

    def _gate_tests(self, ctx: PipelineContext) -> GateResult:
        start = time.monotonic()
        profile = ".r2p/cover.out"
        result = self.run(
            ctx,
            [
                "go",
                "test",
                "-vet=off",  # vet is its own gate
                "-json",
                f"-coverprofile={profile}",
                "-coverpkg=./...",
                "./...",
            ],
            timeout=400,
        )
        outcome: dict[str, str] = {}
        for line in result.stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("Test") and event.get("Action") in {"pass", "fail"}:
                outcome[f"{event.get('Package')}/{event['Test']}"] = event["Action"]
        leaves = {
            k: v for k, v in outcome.items() if not any(o.startswith(k + "/") for o in outcome)
        }
        tests = len(leaves)
        failures = sum(1 for v in leaves.values() if v == "fail")
        golden_failed = sum(
            1 for k, v in leaves.items() if "/TestRepo2ProdGolden/" in k and v == "fail"
        )
        own_failures = sum(
            1
            for k, v in leaves.items()
            if v == "fail" and "/cmd/service/" not in k and "Repo2Prod" not in k
        )
        coverage = None
        if (ctx.out_dir / profile).exists():
            cover = self.run(ctx, ["go", "tool", "cover", f"-func={profile}"], timeout=60)
            if m := re.search(r"^total:.*?([\d.]+)%", cover.stdout, re.M):
                coverage = float(m.group(1))
        result.stdout = "".join(_test_output(line) for line in result.stdout.splitlines())
        return self.tests_gate(
            ctx,
            result,
            tests,
            failures,
            sum(len(fn.golden) for fn in self.functions),
            golden_failed,
            coverage,
            start,
            own_failures=own_failures,
            baseline_cmd=["go", "test", "-vet=off", "./..."],
            baseline_evidence=r"--- FAIL:",
        )

    def boot_spec(self, ctx: PipelineContext) -> dict[str, Any] | None:
        if self.mode == "library":
            target = f"./{self.service_dir}"
        elif self.service_files:
            target = "./" + str(Path(self.service_files[0]).parent)
        else:
            return None
        build = self.run(ctx, ["go", "build", "-o", ".r2p/service-bin", target], timeout=300)
        if not build.ok:
            return None
        spec: dict[str, Any] = {"cmd": ["./.r2p/service-bin"]}
        if self.mode == "service":
            spec |= {"lenient": True, "health": "/health"}
        return spec

    def autofix(self, ctx: PipelineContext, log) -> bool:
        if not any(g.name == "format" for g in ctx.failing_gates):
            return False
        files = self._unformatted(ctx)
        subprocess.run(["gofmt", "-w", *files], cwd=ctx.out_dir, timeout=60, check=False)
        log(f"Ran gofmt -w on {len(files)} files")
        return bool(files)

    def commands(self) -> dict[str, str]:
        run = f"go run ./{self.service_dir}" if self.mode == "library" else "go run ."
        if self.mode == "service" and self.service_files:
            folder = str(Path(self.service_files[0]).parent)
            run = "go run ." if folder == "." else f"go run ./{folder}"
        return {"install": "go mod download", "run": run, "test": "go test -cover ./..."}

    def layout(self) -> list[tuple[str, str]]:
        rows = []
        if self.mode == "library":
            rows.append((f"{self.service_dir}/main.go", "HTTP service (net/http, no deps)"))
        rows += [
            ("**/repo2prod_golden_test.go", "golden tests recorded from the original code"),
            ("Dockerfile, render.yaml", "distroless image and free Render deploy"),
        ]
        return rows


# ============================================================================ helpers
def _test_output(line: str) -> str:
    """Readable text from one `go test -json` line (build errors are not JSON)."""
    if not line.startswith("{"):
        return line + "\n"
    try:
        return json.loads(line).get("Output", "")
    except json.JSONDecodeError:
        return line + "\n"


def go_string(text: str) -> str:
    return "`" + text + "`" if "`" not in text else json.dumps(text)


def go_literal(value: Any, gotype: str) -> str:
    if gotype.startswith("[]"):
        return f"{gotype}{{{', '.join(json.dumps(v) for v in value)}}}"
    return json.dumps(value)


def ensure_import(text: str, pkg: str) -> str:
    quoted = f'"{pkg}"'
    if re.search(rf"^\s*(?:\w+\s+)?{re.escape(quoted)}\s*$", text, re.M) or re.search(
        rf"^import\s+{re.escape(quoted)}", text, re.M
    ):
        return text
    if m := re.search(r"^import\s*\(\s*$", text, re.M):
        return text[: m.end()] + f"\n\t{quoted}" + text[m.end() :]
    if m := re.search(r'^import\s+(\S*\s*"[^"]+")\s*$', text, re.M):
        return text[: m.start()] + f"import (\n\t{quoted}\n\t{m.group(1)}\n)" + text[m.end() :]
    m = re.search(r"^package\s+\w+.*$", text, re.M)
    end = m.end() if m else 0
    return text[:end] + f"\n\nimport {quoted}\n" + text[end:]


def gofmt(text: str) -> str:
    try:
        proc = subprocess.run(
            ["gofmt"], input=text, capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return text
    return proc.stdout if proc.returncode == 0 else text

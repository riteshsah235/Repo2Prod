"""JavaScript + TypeScript adapter: Node.js 22 with the standard library only.

Library code becomes a ``node:http`` service; an existing server is kept and made
configurable. TypeScript runs through Node's built-in type stripping, so no build step or
compiler download is needed to record, test or boot it.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import date
from typing import Any

from app.adapters.common.functions import FunctionSpec, Param, guess_type
from app.adapters.common.service import TEST_FIXTURE, ServiceAdapter
from app.adapters.javascript import scripts
from app.pipeline.context import GateResult, PipelineContext
from app.sandbox.base import NetworkPolicy

JS = (".js", ".mjs", ".cjs")
TS = (".ts", ".mts", ".cts")
CALLABLE = JS + TS
CONFIG_FILE = re.compile(r"(^|/)([\w.-]+\.config|\.?eslintrc|\.?prettierrc)\.[cm]?[jt]s$")
SERVER_CODE = re.compile(
    r"\.listen\s*\(|http\.createServer\s*\(|createServer\s*\(|Bun\.serve\s*\(|Deno\.serve\s*\("
)
# Test helpers outside tests/ (scripts/test-api.mjs, e2e/smoke.e2e.mjs) start servers too.
TEST_SCRIPT = re.compile(r"(?:^|/)(?:test|e2e)[-_.][\w.-]*$|[.-](?:e2e|test|spec)\.[cm]?[jt]sx?$")
SERVER_FRAMEWORKS = ("express", "fastify", "koa", "hono", "@nestjs/core", "@hapi/hapi")
UI_FRAMEWORKS = ("react", "vue", "svelte", "next", "nuxt", "vite", "@angular/core")
# Start scripts of framework apps: a service even without a listen() call in the sources.
FRAMEWORK_START = re.compile(
    r"^(?:next|nuxt|remix-serve|astro|vite|react-router|react-scripts|react-app-rewired|craco"
    r"|vue-cli-service|ng|gatsby|webpack(?:-dev-server)?|parcel|svelte-kit|serve)\b"
)
# webpack 4 (react-scripts < 5, Vue CLI < 5) hashes with MD4, which OpenSSL 3 dropped.
LEGACY_WEBPACK = {"react-scripts": 5, "webpack": 5, "@vue/cli-service": 5}


def needs_legacy_openssl(pkg: dict) -> bool:
    deps = {**pkg.get("devDependencies", {}), **pkg.get("dependencies", {})}
    for name, fixed_in in LEGACY_WEBPACK.items():
        m = re.search(r"\d+", str(deps.get(name, "")))
        if m and int(m.group(0)) < fixed_in:
            return True
    return False


# JSX in a .js file is for a bundler; node --check cannot parse it.
JSX = re.compile(r"(?:return|=>|=|\()\s*<(?:[A-Za-z][\w.]*|>)|ReactDOM\.|<\/[A-Za-z]")
DEFAULT_TEST = 'echo "Error: no test specified" && exit 1'
TS_TYPES = {
    "number": "int",
    "bigint": None,
    "string": "str",
    "boolean": "bool",
    "number[]": "int[]",
    "Array<number>": "int[]",
    "string[]": "str[]",
    "Array<string>": "str[]",
    "any": "any",
    "unknown": "any",
}
TAP_COUNT = re.compile(r"^# (tests|pass|fail) (\d+)", re.M)
TAP_FAIL = re.compile(r"^not ok \d+ - (.+)$", re.M)
COVERAGE = re.compile(r"^# all files\s*\|\s*([\d.]+)", re.M)


# Generated tests live outside every default test glob (ava, vitest, jest, mocha, node --test),
# so the project's own runner never picks them up; they run with an explicit file list.
TEST_DIR = "repo2prod"

# Steps of an npm test script that check style rather than behaviour. They would lint the
# files Repo2Prod adds with the author's style rules, so only the test runners are run.
LINTERS = {
    "xo",
    "eslint",
    "standard",
    "semistandard",
    "ts-standard",
    "prettier",
    "biome",
    "tslint",
    "oxlint",
    "stylelint",
    "markdownlint",
    "remark",
    "dprint",
    "publint",
    "attw",
    "knip",
}


def own_test_command(script: str) -> list[str] | None:
    """The repository's test script without its lint steps, run through a shell."""
    steps = [s.strip() for s in re.split(r"&&|;", script) if s.strip()]
    kept = []
    for step in steps:
        words = step.split()
        while words and ("=" in words[0] and not words[0].startswith("-")):
            words = words[1:]  # FOO=bar prefixes
        if words and words[0] in {"npx", "pnpm", "yarn"} and len(words) > 1:
            words = words[1:]
        first = words[0] if words else ""
        if first in LINTERS or re.match(r"npm run (lint|format|style)", step):
            continue
        if first == "tsc" and "--noEmit" in step:
            continue
        kept.append(step)
    return ["sh", "-c", " && ".join(kept)] if kept else None


class JavaScriptAdapter(ServiceAdapter):
    name = "javascript"
    display_name = "JavaScript / TypeScript"
    languages = frozenset({"JavaScript", "TypeScript"})
    manifests = ("package.json", "tsconfig.json")
    toolchain = ("node", "npm")
    toolchain_label = "Node.js"
    suffixes = (*CALLABLE, ".jsx", ".tsx")
    skip_markers = (r"\b(?:test|it|describe)\.(?:skip|todo)\s*\(", r"\{\s*skip\s*:\s*true")
    assert_markers = (r"\bassert\.", r"\bclose\(")
    gitignore_lines = ("node_modules/", "coverage/")
    dependabot_ecosystem = "npm"

    def __init__(self) -> None:
        super().__init__()
        self.pkg: dict[str, Any] = {}
        self.typescript = False
        self.needs_register = False
        self.service_dir = "service"
        self.entry: str | None = None
        self.has_health = False
        # browser files (they use `document`, `window`, ...) -> "page" or "script" load mode
        self.browser_files: dict[str, str] = {}

    # ---------------------------------------------------------------- discovery
    def is_test(self, rel: str) -> bool:
        parts = rel.split("/")
        return (
            bool(re.search(r"\.(test|spec)\.[cm]?[jt]sx?$", rel))
            or any(p in {"test", "tests", "__tests__", "e2e"} for p in parts[:-1])
            or rel.endswith(".d.ts")
            or bool(CONFIG_FILE.search(rel))
        )

    def _deps(self) -> dict[str, str]:
        return {**self.pkg.get("dependencies", {}), **self.pkg.get("devDependencies", {})}

    def detect_service(self, ctx: PipelineContext) -> bool:
        self.pkg = self.read_json(ctx.repo_dir / "package.json") or {}
        deps = self._deps()
        self.typescript = any(s.endswith(TS) for s in self.sources) or "typescript" in deps
        self.frameworks = [f for f in (*SERVER_FRAMEWORKS, *UI_FRAMEWORKS) if f in deps]
        test_script = self.pkg.get("scripts", {}).get("test", "")
        if test_script and test_script != DEFAULT_TEST:
            self.existing_test_cmd = own_test_command(test_script)
        self.service_files = [
            rel
            for rel in self.sources
            if rel.endswith(CALLABLE)
            and not TEST_FIXTURE.search(rel)
            and not TEST_SCRIPT.search(rel)
            and SERVER_CODE.search((ctx.repo_dir / rel).read_text(errors="replace"))
        ]
        self.has_health = any(
            "/health" in (ctx.repo_dir / rel).read_text(errors="replace")
            for rel in self.service_files
        )
        start = self.pkg.get("scripts", {}).get("start", "")
        if m := re.match(r"^node\s+(?:--[\w-]+(?:=\S+)?\s+)*([\w./-]+\.[cm]?[jt]s)\b", start):
            self.entry = m.group(1).removeprefix("./")
        elif start:
            self.entry = None  # `next start`, `nuxt start`, ...: the start script knows best
        elif self.service_files:
            main = self.pkg.get("main", "")
            self.entry = main if main in self.service_files else self.service_files[0]
        self.needs_register = self.typescript and any(
            re.search(r"""from\s+['"]\.{1,2}/[^'"]+(?<!\.ts)(?<!\.mjs)(?<!\.js)['"]""", t)
            or re.search(r"""from\s+['"]\.{1,2}/[^'"]+\.js['"]""", t)
            for t in (
                (ctx.repo_dir / s).read_text(errors="replace")
                for s in self.sources
                if s.endswith(TS)
            )
        )
        if (ctx.repo_dir / "service").exists():
            self.service_dir = "http-service"
        # A framework app (`next start`, `nuxt start`) is a service even with no listen() call.
        frameworks_cli = re.match(FRAMEWORK_START, start)
        return bool(self.service_files) or bool(frameworks_cli)

    def node_cmd(self, *args: str) -> list[str]:
        register = ["--import", f"./{self.service_dir}/register.mjs"] if self.needs_register else []
        return ["node", *register, *args]

    @staticmethod
    def _era(ctx: PipelineContext) -> str | None:
        if not ctx.commit_date:
            return None
        day = ctx.commit_date[:10]
        try:
            committed = date.fromisoformat(day)
        except ValueError:
            return None
        return None if (date.today() - committed).days < 30 else committed.isoformat()

    # ------------------------------------------------------------------ install

    def install(self, ctx: PipelineContext, log) -> bool:
        if self.needs_register:
            self.write(ctx, f"{self.service_dir}/register.mjs", scripts.REGISTER_MJS)
        if not self._deps():
            return True
        lock = (ctx.repo_dir / "package-lock.json").exists()
        cmd = ["npm", "ci" if lock else "install", "--ignore-scripts", "--no-audit", "--no-fund"]
        log(f"Installing npm packages ({'npm ci' if lock else 'npm install'}, scripts disabled)")
        result = None
        if not lock and (before := self._era(ctx)):
            # Without a lockfile, resolve versions as they were when the code was written, so
            # a newer @types/node or linter does not break a project that worked back then.
            result = self.run(
                ctx, [*cmd, f"--before={before}"], timeout=300, network=NetworkPolicy.INSTALL
            )
            if result.ok:
                log(f"Resolved dependencies as of {before} (the last commit)")
        if result is None or not result.ok:
            result = self.run(ctx, cmd, timeout=300, network=NetworkPolicy.INSTALL)
        if not result.ok:
            self.install_error = result.tail(1500)
            return False
        if not lock:
            log("Created package-lock.json so installs are reproducible")
        return True

    # --------------------------------------------------------------- introspect
    def introspect(self, ctx: PipelineContext, log) -> list[FunctionSpec]:
        candidates = [
            s
            for s in self.sources
            if s.endswith(CALLABLE)
            and s not in self.service_files
            and "process.argv" not in (ctx.repo_dir / s).read_text(errors="replace")
        ]
        if not candidates:
            return []
        scratch = self.scratch(ctx)
        (scratch / "js-files.json").write_text(json.dumps(candidates))
        (scratch / "introspect.mjs").write_text(scripts.INTROSPECT_MJS)
        (scratch / "browser.mjs").write_text(scripts.BROWSER_MJS)
        result = self.run(ctx, self.node_cmd(".r2p/introspect.mjs"), timeout=60)
        listed = self.read_json(scratch / "js-functions.json")
        if not result.ok or listed is None:
            log("Could not load the modules to list their functions:\n" + result.tail(), "warning")
            return []
        functions: list[FunctionSpec] = []
        for item in listed:
            if "error" in item:
                if item.get("browser"):
                    log(
                        f"Skipped {item['file']}: it is browser code and still fails to load "
                        f"with a stand-in page ({item['error']})",
                        "warning",
                    )
                else:
                    log(f"Skipped {item['file']}: it fails to load ({item['error']})", "warning")
                continue
            if "loaded" in item:
                self.browser_files[item["file"]] = item["loaded"]
                kind = "module" if item["loaded"] == "page" else "classic <script>"
                log(
                    f"{item['file']} is browser code (it uses the web page); loaded it as a "
                    f"{kind} with a stand-in page, found {item['count']} function(s) to test"
                )
                continue
            key = f"{item['file']}:{item['name']}"
            if item.get("async") or item.get("generator"):
                self.excluded[key] = "async and generator functions are not wrapped yet"
                continue
            if item.get("params") is None:
                self.excluded[key] = "classes and destructured or rest parameters are not wrapped"
                continue
            source = (ctx.repo_dir / item["file"]).read_text(errors="replace")
            types = declared_types(source, item["name"])
            params = [
                Param(p["name"], types.get(p["name"], "any"), optional=p["optional"])
                for p in item["params"]
            ]
            functions.append(
                FunctionSpec(
                    module=item["file"],
                    name=item["name"],
                    params=params,
                    doc=leading_doc(source, item["name"]),
                    file=item["file"],
                )
            )
        return functions

    def record(self, ctx: PipelineContext, cases: list[dict], log) -> list[dict] | None:
        for case in cases:
            fn = self.functions[case["key"]]
            case["order"] = [p.name for p in fn.params]
            case["browser"] = self.browser_files.get(fn.module)
        scratch = self.scratch(ctx)
        (scratch / "cases.json").write_text(json.dumps(cases))
        (scratch / "harness.mjs").write_text(scripts.HARNESS_MJS)
        (scratch / "browser.mjs").write_text(scripts.BROWSER_MJS)
        result = self.run(ctx, self.node_cmd(".r2p/harness.mjs"), timeout=120)
        records = self.read_json(scratch / "golden.json")
        if not result.ok or records is None:
            log("Golden recording failed:\n" + result.tail(), level="warning")
            return None
        return records

    # ----------------------------------------------------------------- refactor
    def env_expr(self, name: str) -> str:
        return f'(process.env.{name} ?? "")'

    def fix_port(self, ctx: PipelineContext, log) -> None:
        for rel in self.service_files:
            path = ctx.out_dir / rel
            text = path.read_text()
            if "process.env.PORT" in text:
                continue
            new = re.sub(r"\.listen\(\s*(\d{2,5})\b", r".listen(process.env.PORT || \1", text)
            new = re.sub(
                r"\b((?:const|let|var)\s+port\s*(?::\s*number\s*)?=\s*)(\d{2,5})\b",
                r"\1Number(process.env.PORT) || \2",
                new,
                flags=re.I,
            )
            if new != text:
                path.write_text(new)
                self.generated.append(rel)
                log(f"{rel}: the port now comes from the PORT environment variable")

    # ------------------------------------------------------------------ package
    def write_service(self, ctx: PipelineContext) -> None:
        sdir = self.service_dir
        imports, routes = [], []
        modules = sorted({fn.module for fn in self.endpoints})
        alias = {m: f"m{i}" for i, m in enumerate(modules)}
        imports += module_imports(modules, alias, self.browser_files, "./browser.mjs")
        if any(m in self.browser_files for m in modules):
            self.write(ctx, f"{sdir}/browser.mjs", scripts.BROWSER_MJS)
        for fn in self.endpoints:
            names = json.dumps([p.name for p in fn.params])
            required = json.dumps([p.name for p in fn.params if not p.optional])
            routes.append(
                f"  '{fn.route}': {{ fn: pick({alias[fn.module]}, '{fn.name}'), "
                f"params: {names}, required: {required} }},"
            )
        server = scripts.SERVER_MJS.replace("__IMPORTS__", "\n".join(imports)).replace(
            "__ROUTES__", "\n".join(routes)
        )
        self.write(ctx, f"{sdir}/server.mjs", server)

    def _update_package_json(self, ctx: PipelineContext) -> None:
        path = ctx.out_dir / "package.json"
        pkg = self.read_json(path) if path.exists() else None
        created = pkg is None
        if created:
            pkg = {
                "name": re.sub(r"[^a-z0-9-]", "-", ctx.project_name.lower()).strip("-") or "app",
                "version": "1.0.0",
                "private": True,
            }
        scripts_ = pkg.setdefault("scripts", {})
        test_cmd = self.test_command()
        if self.mode == "library":
            scripts_.setdefault("start", " ".join(self.node_cmd(f"{self.service_dir}/server.mjs")))
        if scripts_.get("test") in (None, "", DEFAULT_TEST):
            scripts_["test"] = test_cmd
        else:
            scripts_["test:repo2prod"] = test_cmd
        pkg.setdefault("engines", {"node": ">=22.18"})
        path.write_text(json.dumps(pkg, indent=2) + "\n")

    def test_command(self) -> str:
        register = f" --import ./{self.service_dir}/register.mjs" if self.needs_register else ""
        return f"node{register} --test {TEST_DIR}/*.check.mjs"

    def deploy_files(self, ctx: PipelineContext) -> dict[str, str]:
        self._update_package_json(ctx)
        has_deps = bool(self.pkg.get("dependencies")) or bool(self.pkg.get("devDependencies"))
        build = "build" in self.pkg.get("scripts", {})
        if build:
            install = "RUN npm ci --ignore-scripts && npm run build && npm prune --omit=dev\n"
        elif has_deps:
            install = "RUN npm ci --omit=dev --ignore-scripts\n"
        else:
            install = ""
        if self.mode == "library":
            cmd = json.dumps(self.node_cmd(f"{self.service_dir}/server.mjs"))
        elif self.entry:
            cmd = json.dumps(self.node_cmd(self.entry))
        else:
            cmd = '["npm", "start"]'
        health = self.health_path()
        legacy = (
            " \\\n    NODE_OPTIONS=--openssl-legacy-provider"
            if needs_legacy_openssl(self.pkg)
            else ""
        )
        dockerfile = f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. Small, non-root Node.js image.
FROM node:24-slim

ENV NODE_ENV=production \\
    PORT=8080{legacy}

WORKDIR /app
COPY package*.json ./
{install}COPY . .
USER node

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \\
  CMD node -e "fetch('http://127.0.0.1:' + (process.env.PORT || 8080) + '{health}').then((r) => process.exit(r.status < 500 ? 0 : 1), () => process.exit(1))"

CMD {cmd}
"""
        ci_install = "npm ci" if has_deps else "echo 'no dependencies to install'"
        cache = "\n          cache: npm" if has_deps else ""
        extra_test = (
            "\n      - name: Repo2Prod tests\n        run: npm run test:repo2prod"
            if self.existing_test_cmd
            else ""
        )
        ci = f"""name: CI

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
      - uses: actions/setup-node@v5
        with:
          node-version: 24{cache}
      - name: Install
        run: {ci_install}
      - name: Test
        run: npm test{extra_test}
"""
        dockerignore = ".git\nnode_modules\ncoverage\n.env\n*.log\n"
        return {
            "Dockerfile": dockerfile,
            ".dockerignore": dockerignore,
            ".github/workflows/ci.yml": ci,
        }

    def health_path(self) -> str:
        return "/health" if self.mode == "library" or self.has_health else "/"

    # -------------------------------------------------------------------- tests
    def write_tests(self, ctx: PipelineContext) -> dict[str, int]:
        written: dict[str, int] = {}
        golden = [fn for fn in self.functions if fn.golden]
        if golden:
            text, count = golden_tests(
                golden, self.browser_files, f"../{self.service_dir}/browser.mjs"
            )
            if any(fn.module in self.browser_files for fn in golden):
                self.write(ctx, f"{self.service_dir}/browser.mjs", scripts.BROWSER_MJS)
            written[self.write(ctx, f"{TEST_DIR}/golden.check.mjs", text)] = count
        if self.mode == "library":
            text, count = api_tests(self.endpoints, self.service_dir)
        else:
            text, count = smoke_test(
                self.node_cmd(self.entry) if self.entry else None,
                {"NODE_OPTIONS": "--openssl-legacy-provider"}
                if needs_legacy_openssl(self.pkg)
                else None,
            )
        written[self.write(ctx, f"{TEST_DIR}/api.check.mjs", text)] = count
        return written

    # -------------------------------------------------------------------- gates
    def language_gates(self, ctx: PipelineContext) -> list[GateResult]:
        gates = [self._gate_syntax(ctx), self._gate_tsc(ctx)]
        if build := self._gate_build(ctx):
            gates.append(build)
        gates.append(self._gate_tests(ctx))
        if self.existing_test_cmd:
            start = time.monotonic()
            env = {"PATH": f"{ctx.out_dir / 'node_modules' / '.bin'}:{os.environ.get('PATH', '')}"}
            result = self.run(ctx, self.existing_test_cmd, timeout=300, env=env)
            gate = GateResult(
                "existing_tests",
                "Existing tests pass",
                result.ok,
                "The project's tests pass" if result.ok else "The project's tests fail",
                result.tail(3000),
                duration_s=round(time.monotonic() - start, 2),
            )
            gates.append(
                self.preexisting(
                    ctx,
                    gate,
                    self.existing_test_cmd,
                    env=env,
                    evidence=(
                        r"not ok \d|✖|✘|\d+ (?:failed|failing)|Tests:.*failed|FAIL "
                        r"|(?:Syntax|Type|Reference)Error|error TS\d+"
                    ),
                )
            )
        return gates

    def _gate_build(self, ctx: PipelineContext) -> GateResult | None:
        """Run the project's build script, so `next start` or `node dist/...` has output to
        serve in the smoke test and boot check, exactly as the generated Dockerfile does."""
        if self.mode == "library" or "build" not in self.pkg.get("scripts", {}):
            return None
        if not self.installed:
            return None
        start = time.monotonic()
        cmd = ["npm", "run", "build", "--silent"]
        env = {"NEXT_TELEMETRY_DISABLED": "1", "NODE_ENV": "production"}
        if needs_legacy_openssl(self.pkg):
            env["NODE_OPTIONS"] = "--openssl-legacy-provider"
        # Builds may fetch web fonts or schemas, so they get the install network policy.
        result = self.run(ctx, cmd, timeout=900, env=env, network=NetworkPolicy.INSTALL)
        if not result.ok and "ERR_OSSL_EVP_UNSUPPORTED" in result.tail(20000):
            # webpack 4 (older Create React App, Vue CLI) hashes with MD4, which OpenSSL 3
            # dropped; Node's legacy provider brings it back for the build only.
            env = {**env, "NODE_OPTIONS": "--openssl-legacy-provider"}
            result = self.run(ctx, cmd, timeout=900, env=env, network=NetworkPolicy.INSTALL)
        gate = GateResult(
            "build",
            "Production build (npm run build)",
            result.ok,
            "The build succeeds" if result.ok else "The build fails",
            result.tail(3000),
            duration_s=round(time.monotonic() - start, 2),
        )
        return self.preexisting(ctx, gate, cmd, env=env, evidence=r"(?i)error|failed")

    def _gate_syntax(self, ctx: PipelineContext) -> GateResult:
        files = [f for f in [*self.find_sources(ctx.out_dir), *self.generated] if f.endswith(JS)]
        files += [f for f in self.test_files if f.endswith(JS)]
        problems = []
        bundled = 0
        for rel in sorted(set(files)):
            result = self.run(ctx, ["node", "--check", rel], timeout=30)
            if not result.ok:
                text = (ctx.out_dir / rel).read_text(errors="replace")
                if "Unexpected token '<'" in result.tail(400) and JSX.search(text):
                    bundled += 1  # JSX for the bundler: the production build checks it
                    continue
                problems.append(f"{rel}: {result.tail(400)}")
        return GateResult(
            "syntax",
            "Syntax check (node --check)",
            not problems,
            (
                f"{len(set(files)) - bundled} files parse"
                + (f" ({bundled} with JSX left to the build)" if bundled else "")
                if not problems
                else f"{len(problems)} files fail"
            ),
            "\n".join(problems),
        )

    def _gate_tsc(self, ctx: PipelineContext) -> GateResult:
        tsc = ctx.out_dir / "node_modules" / ".bin" / "tsc"
        if not (ctx.out_dir / "tsconfig.json").exists() or not tsc.exists():
            return GateResult(
                "types",
                "Type check (tsc)",
                True,
                "No tsconfig.json with TypeScript installed",
                skipped=True,
            )
        cmd = [str(tsc), "--noEmit", "-p", "."]
        result = self.run(ctx, cmd, timeout=180)
        gate = GateResult(
            "types",
            "Type check (tsc)",
            result.ok,
            "No type errors" if result.ok else "Type errors found",
            result.tail(3000),
        )
        return self.preexisting(ctx, gate, cmd, evidence=r"error TS\d+")

    def _gate_tests(self, ctx: PipelineContext) -> GateResult:
        start = time.monotonic()
        files = sorted(self.test_files)
        register = ["--import", f"./{self.service_dir}/register.mjs"] if self.needs_register else []
        result = self.run(
            ctx,
            [
                "node",
                *register,
                "--test",
                "--experimental-test-coverage",
                "--test-coverage-exclude=tests/**",
                f"--test-coverage-exclude={TEST_DIR}/**",
                "--test-coverage-exclude=.r2p/**",
                f"--test-coverage-exclude={self.service_dir}/register.mjs",
                "--test-reporter=tap",
                *files,
            ],
            timeout=300,
            env={"NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"},
        )
        counts = {k: int(v) for k, v in TAP_COUNT.findall(result.stdout)}
        failed = TAP_FAIL.findall(result.stdout)
        golden_total = sum(len(fn.golden) for fn in self.functions)
        golden_failed = sum(1 for name in failed if name.startswith("golden:"))
        cov = COVERAGE.search(result.stdout)
        return self.tests_gate(
            ctx,
            result,
            counts.get("tests", 0),
            counts.get("fail", 0),
            golden_total,
            golden_failed,
            float(cov.group(1)) if cov else None,
            start,
        )

    def boot_spec(self, ctx: PipelineContext) -> dict[str, Any] | None:
        if self.mode == "library":
            return {"cmd": self.node_cmd(f"{self.service_dir}/server.mjs")}
        if self.entry:
            return {"cmd": self.node_cmd(self.entry), "lenient": True, "health": "/health"}
        if self.pkg.get("scripts", {}).get("start"):
            spec = {"cmd": ["npm", "start", "--silent"], "lenient": True, "health": "/health"}
            if needs_legacy_openssl(self.pkg):
                spec["env"] = {"NODE_OPTIONS": "--openssl-legacy-provider"}
            return spec
        return None

    def commands(self) -> dict[str, str]:
        return {"install": "npm install", "run": "npm start", "test": "npm test"}

    def layout(self) -> list[tuple[str, str]]:
        rows = []
        if self.mode == "library":
            rows.append((f"{self.service_dir}/server.mjs", "HTTP service (node:http, no deps)"))
        else:
            rows.append((self.entry or "package.json start script", "the existing server"))
        rows += [
            (f"{TEST_DIR}/", "node:test suite; golden.check.mjs records original behaviour"),
            ("Dockerfile, render.yaml", "container image and free Render deploy"),
        ]
        return rows

    def autofix(self, ctx: PipelineContext, log) -> bool:
        return False


# ============================================================================ helpers
def _ts_type(annotation: str) -> str | None:
    ann = re.sub(r"\s+", "", annotation)
    ann = re.sub(r"^readonly", "", ann)
    if ann in TS_TYPES:
        return TS_TYPES[ann]
    if re.fullmatch(r"(['\"][^'\"]*['\"]\|?)+", ann):
        return "str"  # a union of string literals
    return "unsupported"


def declared_types(source: str, name: str) -> dict[str, str]:
    """Parameter types from TypeScript annotations or JSDoc @param tags."""
    pattern = (
        rf"(?:function\s+{re.escape(name)}\s*(?:<[^>]*>)?\s*\(|"
        rf"\b{re.escape(name)}\s*[:=]\s*(?:function\s*)?(?:<[^>]*>)?\s*\()"
    )
    types: dict[str, str] = {}
    if m := re.search(pattern, source):
        depth, i, start = 1, m.end(), m.end()
        while i < len(source) and depth:
            depth += {"(": 1, ")": -1}.get(source[i], 0)
            i += 1
        for part in _split_params(source[start : i - 1]):
            pm = re.match(
                r"\s*([A-Za-z_$][\w$]*)\s*\??\s*(?::\s*([^=]+?))?\s*(?:=.*)?$", part, re.S
            )
            if pm and pm.group(2):
                mapped = _ts_type(pm.group(2))
                types[pm.group(1)] = mapped if mapped is not None else "unsupported"
                if mapped in {"int", "int[]"}:
                    hint = guess_type(pm.group(1))
                    if hint in {"float", "float[]"}:
                        types[pm.group(1)] = hint
        doc = leading_doc(source, name, raw=True)
        for jm in re.finditer(r"@param\s+\{([^}]+)\}\s+\[?([A-Za-z_$][\w$]*)", doc):
            if jm.group(2) not in types:
                mapped = _ts_type(jm.group(1))
                types[jm.group(2)] = mapped if mapped is not None else "unsupported"
    return types


def _split_params(text: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for c in text:
        if c in "([{<":
            depth += 1
        elif c in ")]}>":
            depth -= 1
        if c == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += c
    if cur.strip():
        parts.append(cur)
    return parts


def leading_doc(source: str, name: str, raw: bool = False) -> str:
    m = re.search(
        rf"/\*\*((?:(?!\*/).)*)\*/\s*(?:export\s+)?(?:default\s+)?"
        rf"(?:function\s+|(?:const|let|var)\s+){re.escape(name)}\b",
        source,
        re.S,
    )
    if not m:
        return ""
    if raw:
        return m.group(1)
    lines = [re.sub(r"^\s*\*\s?", "", line).strip() for line in m.group(1).splitlines()]
    text = " ".join(line for line in lines if line and not line.startswith("@"))
    return text[:300]


def _js(value: Any) -> str:
    return json.dumps(value)


def module_imports(
    modules: list[str], alias: dict[str, str], browser: dict[str, str], loader: str
) -> list[str]:
    """Import lines for the original modules; browser files go through the stand-in page."""
    lines = [f"import {{ loadBrowser }} from '{loader}'"] if set(modules) & set(browser) else []
    for module in modules:
        if module in browser:
            lines.append(
                f"const {alias[module]} = await loadBrowser("
                f"new URL('../{module}', import.meta.url).href, '{browser[module]}')"
            )
        else:
            lines.append(f"import * as {alias[module]} from '../{module}'")
    return lines


def golden_tests(
    functions: list[FunctionSpec],
    browser: dict[str, str] | None = None,
    loader: str = "../service/browser.mjs",
) -> tuple[str, int]:
    modules = sorted({fn.module for fn in functions})
    alias = {m: f"m{i}" for i, m in enumerate(modules)}
    lines = [
        "// Golden tests generated by Repo2Prod: outputs recorded by running the ORIGINAL code.",
        "// Do not edit these to make them pass; fix the code instead.",
        "import { test } from 'node:test'",
        "import assert from 'node:assert/strict'",
        *module_imports(modules, alias, browser or {}, loader),
        "",
        "const pick = (mod, name) => (typeof mod[name] === 'function' ? mod[name] : mod.default?.[name])",
        scripts.CLOSE_HELPER,
    ]
    count = 0
    for fn in functions:
        for n, g in enumerate(fn.golden, 1):
            args = ", ".join(_js(g["args"][p.name]) for p in fn.params if p.name in g["args"])
            call = f"pick({alias[fn.module]}, '{fn.name}')({args})"
            title = f"golden: {fn.name} #{n}"
            if g.get("ok"):
                lines.append(
                    f"test('{title}', () => {{\n  close({call}, {_js(g['result'])})\n}})\n"
                )
            else:
                lines.append(
                    f"test('{title} throws', () => {{\n  assert.throws(() => {call})\n}})\n"
                )
            count += 1
    return "\n".join(lines), count


def api_tests(endpoints: list[FunctionSpec], service_dir: str) -> tuple[str, int]:
    lines = [
        "// API tests generated by Repo2Prod.",
        "import { test, before, after } from 'node:test'",
        "import assert from 'node:assert/strict'",
        f"import {{ createServer }} from '../{service_dir}/server.mjs'",
        "",
        "let server, base",
        "before(async () => {",
        "  server = createServer()",
        "  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))",
        "  base = `http://127.0.0.1:${server.address().port}`",
        "})",
        "after(() => server.close())",
        "",
        "const post = (path, body) =>",
        "  fetch(base + path, { method: 'POST', headers: { 'content-type': 'application/json' }, body })",
        "",
        scripts.CLOSE_HELPER,
        "test('health check answers ok', async () => {",
        "  const res = await fetch(base + '/health')",
        "  assert.equal(res.status, 200)",
        "  assert.deepEqual(await res.json(), { status: 'ok' })",
        "})",
        "",
        "test('unknown routes return 404', async () => {",
        "  assert.equal((await post('/run/does-not-exist', '{}')).status, 404)",
        "})",
        "",
    ]
    count = 2
    first = next((fn for fn in endpoints if fn.passing_golden), None)
    if first is not None:
        lines += [
            "test('invalid JSON returns 400', async () => {",
            f"  assert.equal((await post('{first.route}', '{{not json')).status, 400)",
            "})",
            "",
        ]
        count += 1
    for fn in endpoints:
        g = fn.passing_golden[0] if fn.passing_golden else None
        if g is None:
            continue
        body = json.dumps(json.dumps(g["args"]))
        lines += [
            f"test('POST {fn.route} matches the original', async () => {{",
            f"  const res = await post('{fn.route}', {body})",
            "  assert.equal(res.status, 200)",
            f"  close((await res.json()).result, {_js(g['result'])})",
            "})",
            "",
        ]
        count += 1
    return "\n".join(lines), count


def smoke_test(cmd: list[str] | None, env: dict[str, str] | None = None) -> tuple[str, int]:
    command = _js(cmd or ["npm", "start", "--silent"])
    extra_env = "".join(f", {k}: {_js(v)}" for k, v in (env or {}).items())
    text = f"""// Smoke test generated by Repo2Prod: the service starts and answers HTTP.
import {{ test }} from 'node:test'
import assert from 'node:assert/strict'
import {{ spawn }} from 'node:child_process'
import {{ createServer }} from 'node:net'

const freePort = () =>
  new Promise((resolve) => {{
    const srv = createServer().listen(0, () => {{
      const {{ port }} = srv.address()
      srv.close(() => resolve(port))
    }})
  }})

// Development servers (Create React App, Vite) compile before they answer: allow 90 seconds.
test('service starts and answers HTTP on $PORT', {{ timeout: 120000 }}, async () => {{
  const port = await freePort()
  const [cmd, ...args] = {command}
  const child = spawn(cmd, args, {{
    env: {{ ...process.env, PORT: String(port), BROWSER: 'none'{extra_env} }},
    stdio: 'ignore',
    detached: true,
  }})
  try {{
    let status = 0
    const deadline = Date.now() + 90000
    while (!status && Date.now() < deadline) {{
      try {{
        status = (await fetch(`http://127.0.0.1:${{port}}/`)).status
      }} catch {{
        await new Promise((r) => setTimeout(r, 200))
      }}
    }}
    assert.ok(status > 0 && status < 500, `expected an HTTP answer, got ${{status}}`)
  }} finally {{
    try {{
      process.kill(-child.pid) // the whole group: npm and the server it started
    }} catch {{
      child.kill()
    }}
  }}
}})
"""
    return text, 1

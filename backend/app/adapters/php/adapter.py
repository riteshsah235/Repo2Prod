"""PHP adapter: web apps (Laravel, Symfony, Slim, WordPress, plain PHP pages) are served by
FrankenPHP; function libraries get golden tests and a dependency-free JSON front controller."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from app.adapters.common.functions import FunctionSpec, Param
from app.adapters.php import scripts
from app.adapters.universal.base import ProfileAdapter, first_match, read
from app.pipeline.context import GateResult, PipelineContext
from app.sandbox.base import NetworkPolicy

PHP_TYPES = {
    "int": "int",
    "float": "float",
    "string": "str",
    "bool": "bool",
    "int[]": "int[]",
    "float[]": "float[]",
    "string[]": "str[]",
    "array<int>": "int[]",
    "array<float>": "float[]",
    "array<string>": "str[]",
    "list<int>": "int[]",
    "list<float>": "float[]",
    "list<string>": "str[]",
}
SERVICE = "service/index.php"
GOLDEN = "tests/repo2prod_golden_test.php"
API_TEST = "tests/repo2prod_api_test.php"
WEB_CODE = re.compile(
    r"\$_(?:GET|POST|SERVER|REQUEST|SESSION|COOKIE)\b|^\s*<(?:!doctype|html)", re.I | re.M
)


def php_literal(value: Any) -> str:
    return f"json_decode({php_str(json.dumps(value))}, true)"


def php_str(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


DIST_REFUSED = re.compile(
    r"Could not authenticate against github\.com|API rate limit|rate limit exceeded"
    r"|Failed to download \S+ from dist|status code 403",
    re.I,
)


PHP_TOO_OLD = re.compile(r"requires php [^\n]*your php version", re.I)


class PhpAdapter(ProfileAdapter):
    name = "php"
    display_name = "PHP"
    languages = frozenset({"PHP"})
    manifests = ("composer.json", "index.php", "artisan")
    toolchain = ("php",)
    toolchain_label = "PHP"
    suffixes = (".php",)
    gitignore_lines = ("/vendor/",)
    dependabot_ecosystem = "composer"
    skip_markers = (r"markTestSkipped", r"markTestIncomplete")
    assert_markers = (r"r2p_assert|assert",)
    test_globs = ("tests/**/*Test.php", "test/**/*Test.php")
    framework_markers = {
        "laravel/framework": "Laravel",
        "symfony/framework-bundle": "Symfony",
        "slim/slim": "Slim",
        "codeigniter4/framework": "CodeIgniter",
        "cakephp/cakephp": "CakePHP",
        "laminas/": "Laminas",
    }
    env_template = "(getenv('{name}') ?: '')"
    install_hint = "Install PHP 8.2+ and Composer to verify it locally."

    # ---------------------------------------------------------------- discovery
    def is_test(self, rel: str) -> bool:
        return rel.startswith(("tests/", "test/", "vendor/")) or rel.endswith("Test.php")

    def inspect(self, ctx: PipelineContext) -> None:
        root = ctx.repo_dir
        composer = read(root / "composer.json")
        wordpress = (
            (root / "wp-config.php").exists()
            or (root / "wp-content").is_dir()
            or (root / "wp-config-sample.php").exists()
        )
        docroot = next(
            (d for d in ("public", "web", "htdocs", "public_html") if (root / d).is_dir()), ""
        )
        web_files = [s for s in self.sources if WEB_CODE.search(read(root / s))]
        php = first_match(r'"php"\s*:\s*"[^\d]*(\d+\.\d+)', composer, "8.4")
        self.facts = {
            "composer": bool(composer),
            "laravel": (root / "artisan").exists(),
            "wordpress": wordpress,
            "docroot": docroot,
            "server": bool(web_files)
            or wordpress
            or bool(docroot)
            or (root / "index.php").exists(),
            "phpunit": "phpunit/phpunit" in composer,
            "php": php if tuple(map(int, php.split("."))) >= (8, 2) else "8.4",
        }
        self.service_files = web_files[:5]
        if composer:
            self.toolchain = ("php", "composer")

    def detect_service(self, ctx: PipelineContext) -> bool:
        found = super().detect_service(ctx)
        if self.facts.get("wordpress"):
            self.frameworks.append("WordPress")
        return found

    def has_tests(self, root) -> bool:
        return any(root.glob("tests/**/*Test.php")) and "phpunit" in read(root / "composer.json")

    def can_wrap(self, ctx: PipelineContext) -> bool:
        return any(
            re.search(r"^\s*function\s+\w+\s*\(", read(ctx.repo_dir / s), re.M)
            for s in self.sources
        )

    # ------------------------------------------------------------------ toolchain
    def tool_env(self, ctx: PipelineContext) -> dict[str, str]:
        env = super().tool_env(ctx)
        cache = ctx.cache_dir / "composer"
        cache.mkdir(parents=True, exist_ok=True)
        env.update(COMPOSER_HOME=str(cache), COMPOSER_NO_INTERACTION="1")
        if token := ctx.settings.composer_github_token:
            # Lifts GitHub's 60 requests/hour limit for package downloads (see config.py).
            auth = {"github-oauth": {"github.com": token.get_secret_value()}}
            env["COMPOSER_AUTH"] = json.dumps(auth)
        return env

    def install_cmd(self, ctx):
        if not self.facts.get("composer"):
            return None
        return ["composer", "install", "--no-interaction", "--no-progress", "--prefer-dist"]

    def install(self, ctx: PipelineContext, log) -> bool:
        if super().install(ctx, log) or not self.facts.get("composer"):
            return True
        if PHP_TOO_OLD.search(self.install_error or ""):
            # The lock file was made on a newer PHP than the worker's. Most packages still run;
            # the tests decide, and the Dockerfile uses the PHP version the project asks for.
            log("The lock file wants a newer PHP than this worker has; installing anyway")
            result = self.run(
                ctx,
                [*self.install_cmd(ctx), "--ignore-platform-req=php"],
                timeout=900,
                network=NetworkPolicy.INSTALL,
            )
            self.install_error = None if result.ok else result.tail(1500)
            if result.ok:
                return True
        if not DIST_REFUSED.search(self.install_error or ""):
            return False
        # GitHub refused the zip downloads (60 requests an hour without a token, or a proxy
        # that blocks its API): clone the packages with git instead, which has no such limit.
        log("GitHub refused the package downloads; cloning the packages with git instead")
        result = self.run(
            ctx,
            ["composer", "install", "--no-interaction", "--no-progress", "--prefer-source"],
            timeout=900,
            network=NetworkPolicy.INSTALL,
            env={"GIT_TERMINAL_PROMPT": "0"},
        )
        self.install_error = None if result.ok else result.tail(1500)
        return result.ok

    # --------------------------------------------------------------- introspect
    def introspect(self, ctx: PipelineContext, log) -> list[FunctionSpec]:
        scratch = self.scratch(ctx)
        (scratch / "introspect.php").write_text(scripts.INTROSPECT_PHP)
        functions = []
        for rel in self.sources[:60]:
            if rel in self.service_files:
                continue
            result = self.run(ctx, ["php", ".r2p/introspect.php", rel], timeout=30)
            try:
                listed = (
                    json.loads(result.stdout.strip().splitlines()[-1])
                    if result.stdout.strip()
                    else None
                )
            except (json.JSONDecodeError, IndexError):
                listed = None
            if not listed:
                continue
            if "error" in listed:
                ctx.notes.append(f"{ctx.log_prefix}`{rel}` could not be loaded: {listed['error']}")
                continue
            for item in listed["functions"]:
                key = f"{rel}:{item['name']}"
                if any(p["variadic"] or p["byref"] for p in item["params"]):
                    self.excluded[key] = "variadic or by-reference parameters are not wrapped yet"
                    continue
                if item["returns"] in {"void", "never"}:
                    self.excluded[key] = "returns nothing (side effects only)"
                    continue
                params = []
                for p in item["params"]:
                    declared = p["type"].lstrip("?")
                    typ = PHP_TYPES.get(p["doc"].lstrip("?")) or PHP_TYPES.get(declared)
                    if declared == "array" and not typ:
                        typ = "unsupported"
                    params.append(
                        Param(
                            p["name"],
                            typ or ("any" if not declared else "unsupported"),
                            optional=p["optional"],
                        )
                    )
                functions.append(
                    FunctionSpec(
                        module=rel,
                        name=item["name"],
                        params=params,
                        doc=item["doc"][:300],
                        file=rel,
                    )
                )
        return functions

    def record(self, ctx: PipelineContext, cases: list[dict], log) -> list[dict] | None:
        payload = []
        for n, c in enumerate(cases):
            fn = self.functions[c["key"]]
            order = [p.name for p in fn.params if p.name in c["args"]]
            payload.append(
                {"i": n, "file": fn.module, "func": fn.name, "args": c["args"], "order": order}
            )
        scratch = self.scratch(ctx)
        (scratch / "cases.json").write_text(json.dumps(payload))
        (scratch / "harness.php").write_text(
            scripts.HARNESS_PHP.replace("__NORM__", scripts.NORM_PHP)
        )
        result = self.run(ctx, ["php", ".r2p/harness.php"], timeout=180)
        records = self.read_json(scratch / "golden.json")
        if not result.ok or records is None:
            log("Golden recording failed:\n" + result.tail(), level="warning")
            return None
        keep = {"ok", "result", "raw", "deterministic", "error", "message", "crashed"}
        return [{**cases[r["i"]], **{k: v for k, v in r.items() if k in keep}} for r in records]

    # ----------------------------------------------------------------- refactor
    def fix_secret_file(self, ctx, rel, text, findings) -> str:
        lines = []
        for line in text.splitlines(keepends=True):
            hit = any(f.value in line for f in findings)
            m = re.match(r"^const\s+(\w+)\s*=\s*(['\"])", line) if hit else None
            if m:
                # A global constant cannot call getenv(): use define() instead.
                f = next(f for f in findings if f.value in line)
                line = f"define('{m.group(1)}', getenv('{f.env_name}') ?: '');\n"
            lines.append(line)
        return super().fix_secret_file(ctx, rel, "".join(lines), findings)

    # ------------------------------------------------------------------ package
    def write_service(self, ctx: PipelineContext) -> None:
        requires = sorted({fn.module for fn in self.endpoints})
        routes = []
        for fn in self.endpoints:
            params = [p.name for p in fn.params]
            required = [p.name for p in fn.params if not p.optional]
            routes.append(
                f"    {php_str(fn.route)} => ['func' => {php_str(fn.name)}, "
                f"'params' => {json.dumps(params)}, 'required' => {json.dumps(required)}],"
            )
        text = (
            scripts.SERVICE_PHP.replace(
                "__REQUIRES__",
                "\n".join(f"require_once __DIR__ . {php_str('/../' + r)};" for r in requires),
            )
            .replace("__NORM__", scripts.NORM_PHP)
            .replace("__ROUTES__", "\n".join(routes))
        )
        self.write(ctx, self.unique(ctx, SERVICE), text)

    def write_tests(self, ctx: PipelineContext) -> dict[str, int]:
        written: dict[str, int] = {}
        files = sorted({fn.module for fn in self.functions if fn.golden})
        tests = []
        for fn in self.functions:
            for n, g in enumerate(fn.golden, 1):
                args = ", ".join(
                    php_literal(g["args"][p.name]) for p in fn.params if p.name in g["args"]
                )
                call = f"{fn.name}({args})"
                if g.get("ok"):
                    body = (
                        f"    $got = r2p_norm({call});\n"
                        f"    r2p_assert(r2p_close({php_literal(g['result'])}, $got), "
                        f"'expected ' . {php_str(g.get('raw') or json.dumps(g['result']))} . ', got ' . r2p_json($got));"
                    )
                else:
                    body = (
                        f"    try {{\n        {call};\n    }} catch (Throwable $e) {{\n"
                        f"        return;\n    }}\n    r2p_assert(false, 'expected an error');"
                    )
                tests.append(f"r2p_test('{fn.name}_{n}', function () {{\n{body}\n}});")
        if tests:
            requires = "\n".join(f"require_once __DIR__ . {php_str('/../' + f)};" for f in files)
            text = (
                "<?php\n// Golden tests generated by Repo2Prod: outputs recorded by running the ORIGINAL\n"
                "// code. Do not edit these to make them pass; fix the code instead.\n"
                "// Run: php tests/repo2prod_golden_test.php\n"
                f"ob_start();\n{requires}\nob_end_clean();\n{scripts.NORM_PHP}\n{scripts.RUNNER_PHP}\n"
                + "\n\n".join(tests)
                + "\n\nr2p_run();\n"
            )
            written[self.write(ctx, self.unique(ctx, GOLDEN), text)] = len(tests)
        if self.mode == "library":
            text, count = self._api_test()
            written[self.write(ctx, self.unique(ctx, API_TEST), text)] = count
        return written

    def _api_test(self) -> tuple[str, int]:
        service = next((p for p in self.generated if p.startswith("service/")), SERVICE)
        lines = [
            "<?php",
            "// API tests generated by Repo2Prod. Run: php tests/repo2prod_api_test.php",
            f"require_once __DIR__ . {php_str('/../' + service)};",
            scripts.RUNNER_PHP,
            "r2p_test('health', function () {",
            "    r2p_assert(r2p_handle('GET', '/health', '') === [200, ['status' => 'ok']], 'health');",
            "});",
            "r2p_test('unknown_route', function () {",
            "    r2p_assert(r2p_handle('POST', '/run/does-not-exist', '{}')[0] === 404, 'expected 404');",
            "});",
        ]
        count = 2
        first = next((fn for fn in self.endpoints if fn.passing_golden), None)
        if first is not None:
            lines += [
                "r2p_test('invalid_json', function () {",
                f"    r2p_assert(r2p_handle('POST', {php_str(first.route)}, '{{not json')[0] === 400, 'expected 400');",
                "});",
            ]
            count += 1
        for fn in self.endpoints:
            if not fn.passing_golden:
                continue
            g = fn.passing_golden[0]
            lines += [
                f"r2p_test('endpoint_{fn.name}', function () {{",
                f"    [$status, $body] = r2p_handle('POST', {php_str(fn.route)}, {php_str(json.dumps(g['args']))});",
                '    r2p_assert($status === 200, "status $status");',
                f"    r2p_assert(r2p_close({php_literal(g['result'])}, $body['result']), 'result differs');",
                "});",
            ]
            count += 1
        lines.append("r2p_run();")
        return "\n".join(lines) + "\n", count

    def _docroot(self) -> str:
        if self.mode == "library":
            return ""
        return self.facts.get("docroot") or ""

    def dockerfile(self, ctx: PipelineContext) -> str:
        php = self.facts.get("php", "8.4")
        vendor = ""
        if self.facts.get("composer"):
            vendor = (
                "FROM composer:2 AS vendor\nWORKDIR /app\nCOPY composer.json composer.lock* ./\n"
                "RUN composer install --no-dev --no-interaction --no-scripts --prefer-dist "
                "--optimize-autoloader --ignore-platform-reqs\n\n"
            )
        copy_vendor = "COPY --from=vendor /app/vendor /app/vendor\n" if vendor else ""
        if self.mode == "library":
            serve = "exec frankenphp php-server --listen :${PORT} --root /app/service"
        else:
            root = f"/app/{self._docroot()}" if self._docroot() else "/app"
            serve = f"exec frankenphp php-server --listen :${{PORT}} --root {root}"
        return f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. FrankenPHP (Caddy + PHP) serves the app on $PORT as a non-root user.
{vendor}FROM dunglas/frankenphp:1-php{php}
WORKDIR /app
COPY . /app
{copy_vendor}RUN useradd --system --uid 10001 --no-create-home app \\
 && setcap -r /usr/local/bin/frankenphp \\
 && chown -R app:app /data/caddy /config/caddy
USER app
ENV PORT=8080
EXPOSE 8080
CMD ["sh", "-c", "{serve}"]
"""

    def ci_steps(self, ctx: PipelineContext) -> str:
        php = self.facts.get("php", "8.4")
        steps = f"""      - uses: shivammathur/setup-php@v2
        with:
          php-version: "{php}"
"""
        if self.facts.get("composer"):
            steps += "      - run: composer install --no-interaction --no-progress\n"
        steps += "      - run: find . -name '*.php' -not -path './vendor/*' -print0 | xargs -0 -n1 php -l\n"
        if self.facts.get("phpunit"):
            steps += "      - run: vendor/bin/phpunit\n"
        for rel in self.test_files:
            steps += f"      - run: php {rel}\n"
        return steps

    def health_path(self) -> str:
        return "/health" if self.mode == "library" else "/"

    def run_cmd(self, ctx: PipelineContext) -> list[str] | None:
        if self.mode == "library":
            service = next((p for p in self.generated if p.startswith("service/")), SERVICE)
            return ["sh", "-c", f"exec php -S 127.0.0.1:$PORT {service}"]
        root = self._docroot() or "."
        return ["sh", "-c", f"exec php -S 127.0.0.1:$PORT -t {root}"]

    # -------------------------------------------------------------------- gates
    def language_gates(self, ctx: PipelineContext) -> list[GateResult]:
        gates = [self._gate_lint(ctx), self._gate_tests(ctx)]
        if self.facts.get("phpunit") and (ctx.out_dir / "vendor" / "bin" / "phpunit").exists():
            gate = self.command_gate(
                ctx,
                "phpunit",
                "Tests pass (phpunit)",
                ["vendor/bin/phpunit"],
                "phpunit passed",
                timeout=900,
            )
            # The project's own suite can need the internet (DNS checks, remote fixtures),
            # which the sandbox does not give tests: compare with the untouched original.
            gates.append(
                self.preexisting(ctx, gate, ["vendor/bin/phpunit"], evidence=r"FAILURES!|ERRORS!")
            )
        return gates

    def _gate_lint(self, ctx: PipelineContext) -> GateResult:
        bad = []
        for rel in dict.fromkeys([*self.sources, *self.generated, *self.test_files]):
            if rel.endswith(".php") and (ctx.out_dir / rel).exists():
                result = self.run(ctx, ["php", "-l", rel], timeout=30)
                if not result.ok:
                    bad.append(result.tail(300))
        return GateResult(
            "lint",
            "Syntax (php -l)",
            not bad,
            "Every file parses" if not bad else f"{len(bad)} files do not parse",
            "\n".join(bad),
        )

    def _gate_tests(self, ctx: PipelineContext) -> GateResult:
        if not self.test_files:
            return GateResult(
                "tests", "Tests pass", True, "No generated tests to run", skipped=True
            )
        start = time.monotonic()
        outputs, ok, tests, failures, golden_failed = [], True, 0, 0, 0
        result = None
        for rel in self.test_files:
            result = self.run(ctx, ["php", rel], timeout=300)
            text = result.stdout + result.stderr
            outputs.append(f"$ php {rel}\n{text}")
            ok = ok and result.ok
            if m := re.search(r"# tests (\d+), failures (\d+)", text):
                tests += int(m.group(1))
                failures += int(m.group(2))
                if rel.endswith("golden_test.php"):
                    golden_failed += int(m.group(2))
            else:
                ok = False
        result.stdout = "\n".join(outputs)
        result.stderr = ""
        result.returncode = 0 if ok else 1
        return self.tests_gate(
            ctx,
            result,
            tests,
            failures,
            sum(len(fn.golden) for fn in self.functions),
            golden_failed,
            None,
            start,
        )

    def commands(self) -> dict[str, str]:
        install = "composer install" if self.facts.get("composer") else "php -v"
        if self.mode == "library":
            run = f"php -S 0.0.0.0:8080 {SERVICE}"
        else:
            run = f"php -S 0.0.0.0:8080 -t {self._docroot() or '.'}"
        test = " && ".join(f"php {t}" for t in self.test_files) or (
            "vendor/bin/phpunit" if self.facts.get("phpunit") else ""
        )
        return {"install": install, "run": run, "test": test}

    def layout(self) -> list[tuple[str, str]]:
        rows = []
        if self.mode == "library":
            rows.append((SERVICE, "JSON front controller (no dependencies)"))
        if self.functions:
            rows.append((GOLDEN, "golden tests recorded from the original code"))
        return rows + super().layout()

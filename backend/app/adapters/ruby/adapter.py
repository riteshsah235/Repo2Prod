"""Ruby adapter: Rails, Rack and Sinatra apps are hardened in place; plain Ruby libraries get
golden tests (minitest) and a standard-library HTTP service (socket + json)."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from app.adapters.common.functions import FunctionSpec, Param
from app.adapters.ruby import scripts
from app.adapters.universal.base import ProfileAdapter, first_match, read
from app.pipeline.context import GateResult, PipelineContext

YARD_TYPES = {
    "Integer": "int",
    "Float": "float",
    "Numeric": "float",
    "String": "str",
    "Symbol": "str",
    "Boolean": "bool",
    "TrueClass": "bool",
    "Array<Integer>": "int[]",
    "Array<Float>": "float[]",
    "Array<Numeric>": "float[]",
    "Array<String>": "str[]",
}
SERVICE = "service/server.rb"
GOLDEN = "test/repo2prod_golden_test.rb"
API_TEST = "test/repo2prod_api_test.rb"


def ruby_literal(value: Any) -> str:
    return f"JSON.parse({json.dumps(json.dumps(value))})"


class RubyAdapter(ProfileAdapter):
    name = "ruby"
    display_name = "Ruby"
    languages = frozenset({"Ruby"})
    manifests = ("Gemfile", "*.gemspec", "config.ru", "Rakefile")
    toolchain = ("ruby",)
    toolchain_label = "Ruby"
    suffixes = (".rb",)
    gitignore_lines = ("/vendor/bundle/", "/.bundle/")
    dependabot_ecosystem = "bundler"
    skip_markers = (r"^\s*skip\b", r"\bpending\b")
    assert_markers = (r"\bassert",)
    test_globs = ("test/**/*_test.rb", "test/**/test_*.rb", "spec/**/*_spec.rb")
    server_patterns = (
        r"^\s*require\s+['\"]sinatra['\"]",
        r"\bTCPServer\.new\b",
        r"\bWEBrick::HTTPServer\b",
    )
    framework_markers = {
        "rails": "Rails",
        "sinatra": "Sinatra",
        "roda": "Roda",
        "hanami": "Hanami",
        "grape": "Grape",
        "rack": "Rack",
    }
    env_template = "ENV.fetch('{name}', '')"
    port_rules = (
        (r"\bset\s+:port,\s*(\d{2,5})\b", r"set :port, Integer(ENV.fetch('PORT', '\1'))"),
        (r"(TCPServer\.new\([^,()]+,\s*)(\d{2,5})\)", r"\1Integer(ENV.fetch('PORT', '\2')))"),
        (r"(\bPort:\s*)(\d{2,5})\b", r"\1Integer(ENV.fetch('PORT', '\2'))"),
    )
    install_hint = "Install Ruby 3.2+ and Bundler to verify it locally."

    def __init__(self) -> None:
        super().__init__()
        self.lib_files: list[str] = []

    # ---------------------------------------------------------------- discovery
    def is_test(self, rel: str) -> bool:
        return (
            rel.startswith(("test/", "spec/", "config/", "db/", "bin/", "vendor/"))
            or rel.endswith(("_test.rb", "_spec.rb"))
            or rel in {"Rakefile", "Gemfile"}
        )

    def inspect(self, ctx: PipelineContext) -> None:
        root = ctx.repo_dir
        gemfile = read(root / "Gemfile")
        lock = read(root / "Gemfile.lock")
        rails = (root / "config" / "application.rb").exists() and "rails" in gemfile
        rack = (root / "config.ru").exists()
        version = first_match(r"(\d+\.\d+)", read(root / ".ruby-version")) or first_match(
            r"^ruby\s+['\"](\d+\.\d+)", gemfile, "3.4"
        )
        sinatra_app = ""
        for rel in self.sources:
            if re.search(r"^\s*require\s+['\"]sinatra['\"]", read(root / rel), re.M):
                sinatra_app = rel
                break
        self.facts = {
            "bundler": bool(gemfile),
            "rails": rails,
            "rack": rack,
            "puma": "puma" in lock or "puma" in gemfile,
            "sinatra_app": sinatra_app,
            "ruby": version if tuple(map(int, version.split("."))) >= (3, 2) else "3.4",
            "server": rails or rack,
            # A spec/ folder may hold minitest specs; rspec only when the project uses it.
            "rspec": (root / "spec").is_dir()
            and (
                (root / ".rspec").exists()
                or "rspec" in gemfile
                or "rspec" in lock
                or any("rspec" in read(g) for g in root.glob("*.gemspec"))
            ),
        }
        if gemfile:
            self.toolchain = ("ruby", "bundle")
        main = next(
            (s for s in ("main.rb", "app.rb", f"{ctx.project_name}.rb") if (root / s).exists()), ""
        )
        main = main or next((s for s in self.sources if s.startswith("bin/")), "")
        self.app_name = main
        self.lib_files = [s for s in self.sources if not s.startswith("bin/")][:40]

    def can_wrap(self, ctx: PipelineContext) -> bool:
        return any(
            re.search(r"^\s*def\s+(?:self\.)?[a-z_]\w*[?!]?", read(ctx.repo_dir / s), re.M)
            for s in self.lib_files
        )

    # ------------------------------------------------------------------ toolchain
    def tool_env(self, ctx: PipelineContext) -> dict[str, str]:
        env = super().tool_env(ctx)
        cache = ctx.cache_dir / "bundle"
        cache.mkdir(parents=True, exist_ok=True)
        env.update(
            BUNDLE_PATH=str(cache),
            BUNDLE_APP_CONFIG=str(ctx.out_dir / ".r2p" / "bundle"),
            BUNDLE_SILENCE_ROOT_WARNING="1",
            GEM_HOME=str(cache / "gems"),
        )
        return env

    def _ruby(self, *args: str) -> list[str]:
        return ["bundle", "exec", "ruby", *args] if self.facts.get("bundler") else ["ruby", *args]

    def install(self, ctx: PipelineContext, log) -> bool:
        if not self.facts.get("bundler"):
            return True
        gemfile = ctx.out_dir / "Gemfile"
        text = gemfile.read_text()
        if self.mode == "library" and not re.search(r"^\s*gem\s+['\"]minitest['\"]", text, re.M):
            gemfile.write_text(text.rstrip() + '\n\ngem "minitest", group: :test\n')
            log("Added minitest to the Gemfile's test group for the generated tests")
        log("Installing gems (bundle install)")
        from app.sandbox.base import NetworkPolicy

        result = self.run(
            ctx, ["bundle", "install", "--jobs", "4"], timeout=900, network=NetworkPolicy.INSTALL
        )
        if not result.ok:
            self.install_error = result.tail(1500)
        return result.ok

    # --------------------------------------------------------------- introspect
    def introspect(self, ctx: PipelineContext, log) -> list[FunctionSpec]:
        scratch = self.scratch(ctx)
        (scratch / "rb-files.json").write_text(json.dumps(self.lib_files))
        (scratch / "introspect.rb").write_text(scripts.INTROSPECT_RB)
        result = self.run(ctx, self._ruby(".r2p/introspect.rb"), timeout=120)
        listed = self.read_json(scratch / "rb-functions.json")
        if listed is None:
            log("Could not list Ruby methods:\n" + result.tail(), level="warning")
            return []
        functions = []
        for item in listed:
            if "error" in item:
                ctx.notes.append(
                    f"{ctx.log_prefix}`{item['file']}` could not be loaded: {item['error']}"
                )
                continue
            owner = item.get("owner")
            label = f"{owner}.{item['name']}" if owner else item["name"]
            key = f"{item['file']}:{label}"
            if item["name"].endswith(("=", "!")):
                self.excluded[key] = "setters and bang methods change state"
                continue
            types = self._yard_types(ctx.repo_dir / item["file"], item.get("line") or 0)
            params, keywords, bad = [], [], ""
            for kind, pname in item["params"]:
                if kind in {"rest", "keyrest", "nokey"}:
                    bad = "splat arguments are not wrapped yet"
                    break
                if kind == "block":
                    continue
                param = Param(pname, types.get(pname, "any"), optional=kind in {"opt", "key"})
                params.append(param)
                if kind in {"key", "keyreq"}:
                    keywords.append(pname)
            if bad:
                self.excluded[key] = bad
                continue
            functions.append(
                FunctionSpec(
                    module=item["file"],
                    name=item["name"] if not owner else f"{owner}.{item['name']}",
                    params=params,
                    file=item["file"],
                    extra={"owner": owner, "func": item["name"], "keywords": keywords},
                )
            )
        return functions

    @staticmethod
    def _yard_types(path: Path, line: int) -> dict[str, str]:
        lines = read(path).splitlines()
        types: dict[str, str] = {}
        i = line - 2
        while 0 <= i < len(lines) and lines[i].strip().startswith("#"):
            if m := re.search(r"@param\s+(\w+)\s+\[([^\]]+)\]", lines[i]):
                types[m.group(1)] = YARD_TYPES.get(m.group(2).replace(" ", ""), "any")
            elif m := re.search(r"@param\s+\[([^\]]+)\]\s+(\w+)", lines[i]):
                types[m.group(2)] = YARD_TYPES.get(m.group(1).replace(" ", ""), "any")
            i -= 1
        if 0 <= i < len(lines) and (m := re.search(r"\bsig\s*\{\s*params\((.*?)\)", lines[i])):
            for name, typ in re.findall(r"(\w+):\s*([\w:\[\]]+)", m.group(1)):
                types[name] = YARD_TYPES.get(
                    typ.replace("T::Array[", "Array<").replace("]", ">"), "any"
                )
        return types

    def _case(self, fn: FunctionSpec, args: dict, i: int) -> dict:
        positional = [
            p.name for p in fn.params if p.name not in fn.extra["keywords"] and p.name in args
        ]
        keywords = [k for k in fn.extra["keywords"] if k in args]
        return {
            "key": i,
            "file": fn.module,
            "owner": fn.extra["owner"],
            "func": fn.extra["func"],
            "args": args,
            "order": positional,
            "keywords": keywords,
        }

    def record(self, ctx: PipelineContext, cases: list[dict], log) -> list[dict] | None:
        payload = [
            {**self._case(self.functions[c["key"]], c["args"], c["key"]), "i": n}
            for n, c in enumerate(cases)
        ]
        scratch = self.scratch(ctx)
        (scratch / "cases.json").write_text(json.dumps(payload))
        (scratch / "harness.rb").write_text(scripts.HARNESS_RB.replace("__NORM__", scripts.NORM_RB))
        result = self.run(ctx, self._ruby(".r2p/harness.rb"), timeout=180)
        records = self.read_json(scratch / "golden.json")
        if not result.ok or records is None:
            log("Golden recording failed:\n" + result.tail(), level="warning")
            return None
        return [
            {**cases[r["i"]], **{k: v for k, v in r.items() if k not in {"key", "args"}}}
            for r in records
        ]

    # ------------------------------------------------------------------ package
    def write_service(self, ctx: PipelineContext) -> None:
        requires = sorted({fn.module for fn in self.endpoints})
        routes = []
        for fn in self.endpoints:
            positional = [p.name for p in fn.params if p.name not in fn.extra["keywords"]]
            required = [p.name for p in fn.params if not p.optional]
            routes.append(
                f"    {json.dumps(fn.route)} => {{ owner: {json.dumps(fn.extra['owner']) if fn.extra['owner'] else 'nil'}, "
                f"func: {json.dumps(fn.extra['func'])}, params: {json.dumps(positional)}, "
                f"keywords: {json.dumps(fn.extra['keywords'])}, required: {json.dumps(required)} }},"
            )
        norm = "\n".join(
            ("  " + line) if line.strip() else "" for line in scripts.NORM_RB.splitlines()
        )
        text = (
            scripts.SERVICE_RB.replace(
                "__REQUIRES__",
                "\n".join(f"require_relative {json.dumps('../' + r)}" for r in requires),
            )
            .replace("__NORM__", norm)
            .replace("__ROUTES__", "\n".join(routes))
        )
        self.write(ctx, self.unique(ctx, SERVICE), text)

    def write_tests(self, ctx: PipelineContext) -> dict[str, int]:
        written: dict[str, int] = {}
        files = sorted({fn.module for fn in self.functions if fn.golden})
        cases = []
        for fn in self.functions:
            for n, g in enumerate(fn.golden, 1):
                c = self._case(fn, g["args"], 0)
                args = ", ".join(ruby_literal(g["args"][p]) for p in c["order"])
                kwargs = ", ".join(f"{k}: {ruby_literal(g['args'][k])}" for k in c["keywords"])
                target = f"{c['owner']}." if c["owner"] else ""
                call = f"{target}{c['func']}({', '.join(x for x in (args, kwargs) if x)})"
                test = re.sub(r"\W", "_", fn.name.lower())
                if g.get("ok"):
                    body = f"    assert_r2p({ruby_literal(g['result'])}, r2p_norm({call}))"
                else:
                    error = g.get("error") or "StandardError"
                    if not re.fullmatch(r"[A-Z][\w:]*", error):
                        error = "StandardError"
                    body = f"    assert_raises({error}) {{ {call} }}"
                cases.append(f"  def test_{test}_{n}\n{body}\n  end")
        if cases:
            requires = "\n".join(f"require_relative {json.dumps('../' + f)}" for f in files)
            text = (
                "# Golden tests generated by Repo2Prod: outputs recorded by running the ORIGINAL\n"
                "# code. Do not edit these to make them pass; fix the code instead.\n"
                "require 'minitest/autorun'\nrequire 'json'\n"
                f"{requires}\n\n{scripts.NORM_RB}\n"
                "class Repo2ProdGoldenTest < Minitest::Test\n"
                f"{scripts.CLOSE_RB}\n" + "\n\n".join(cases) + "\nend\n"
            )
            written[self.write(ctx, self.unique(ctx, GOLDEN), text)] = len(cases)
        if self.mode == "library":
            text, count = self._api_test()
            written[self.write(ctx, self.unique(ctx, API_TEST), text)] = count
        return written

    def _api_test(self) -> tuple[str, int]:
        lines = [
            "# API tests generated by Repo2Prod.",
            "require 'minitest/autorun'",
            "require 'json'",
            "require_relative '../service/server'",
            "",
            "class Repo2ProdApiTest < Minitest::Test",
            "  def call(path, body = nil)",
            "    Repo2ProdService.handle(body.nil? ? 'GET' : 'POST', path, body)",
            "  end",
            "",
            "  def test_health",
            "    assert_equal [200, { 'status' => 'ok' }], call('/health')",
            "  end",
            "",
            "  def test_unknown_route",
            "    assert_equal 404, call('/run/does-not-exist', '{}').first",
            "  end",
        ]
        count = 2
        first = next((fn for fn in self.endpoints if fn.passing_golden), None)
        if first is not None:
            lines += [
                "",
                "  def test_invalid_json",
                f"    assert_equal 400, call({json.dumps(first.route)}, '{{not json').first",
                "  end",
            ]
            count += 1
        for fn in self.endpoints:
            if not fn.passing_golden:
                continue
            g = fn.passing_golden[0]
            test = re.sub(r"\W", "_", fn.name.lower())
            lines += [
                "",
                f"  def test_endpoint_{test}",
                f"    status, body = call({json.dumps(fn.route)}, {json.dumps(json.dumps(g['args']))})",
                "    assert_equal 200, status",
                f"    expected = {ruby_literal(g['result'])}",
                "    actual = JSON.parse(JSON.generate(body))['result']",
                "    if expected.is_a?(Float)",
                "      assert_in_delta expected, actual, 1e-9 * [1.0, expected.abs].max",
                "    else",
                "      assert_equal expected, actual",
                "    end",
                "  end",
            ]
            count += 1
        lines.append("end")
        return "\n".join(lines) + "\n", count

    def dockerfile(self, ctx: PipelineContext) -> str:
        v = self.facts.get("ruby", "3.4")
        bundler = self.facts.get("bundler")
        gems = (
            "COPY Gemfile Gemfile.lock* ./\n"
            "RUN bundle config set --local without 'development test' \\\n"
            " && bundle install --jobs 4\n"
            if bundler
            else ""
        )
        env = "ENV PORT=8080"
        cmd = self._start(ctx, docker=True)
        if self.facts.get("rails"):
            env += " RAILS_ENV=production RAILS_LOG_TO_STDOUT=1 RAILS_SERVE_STATIC_FILES=1"
        return f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. Gems are compiled on the full image (it has the compilers); the slim
# runtime image runs the app as a non-root user.
FROM ruby:{v} AS build
WORKDIR /app
{gems}COPY . .

FROM ruby:{v}-slim
WORKDIR /app
COPY --from=build /usr/local/bundle /usr/local/bundle
COPY --from=build /app /app
RUN useradd --system --uid 10001 --no-create-home app
USER app
{env}
EXPOSE 8080
CMD {cmd}
"""

    def _start(self, ctx: PipelineContext, *, docker: bool) -> str:
        host = "0.0.0.0" if docker else "127.0.0.1"  # noqa: S104 - inside the container
        exe = "bundle exec " if self.facts.get("bundler") else ""
        if self.mode == "library":
            path = next((p for p in self.generated if p.startswith("service/")), SERVICE)
            return json.dumps(["ruby", path]) if docker else f"exec ruby {path}"
        if self.facts.get("rails"):
            line = f"{exe}rails server -b {host} -p ${{PORT}}"
        elif self.facts.get("rack"):
            line = (
                f"{exe}puma -b tcp://{host}:${{PORT}} config.ru"
                if self.facts.get("puma")
                else f"{exe}rackup -o {host} -p ${{PORT}} config.ru"
            )
        elif self.facts.get("sinatra_app"):
            line = f"{exe}ruby {self.facts['sinatra_app']} -o {host} -p ${{PORT}}"
        elif self.service_files:
            line = f"{exe}ruby {self.service_files[0]}"
        else:
            line = f"{exe}ruby {self.app_name or 'main.rb'}"
        return json.dumps(["sh", "-c", f"exec {line}"]) if docker else f"exec {line}"

    def run_cmd(self, ctx: PipelineContext) -> list[str] | None:
        return ["sh", "-c", self._start(ctx, docker=False).replace("${PORT}", "$PORT")]

    def ci_steps(self, ctx: PipelineContext) -> str:
        v = self.facts.get("ruby", "3.4")
        steps = f"""      - uses: ruby/setup-ruby@v1
        with:
          ruby-version: "{v}"
          bundler-cache: {"true" if self.facts.get("bundler") else "false"}
"""
        return steps + "".join(f"      - run: {cmd}\n" for cmd in self._test_commands())

    def _test_commands(self) -> list[str]:
        cmds = []
        exe = "bundle exec " if self.facts.get("bundler") else ""
        if (
            self.test_files
            or any(Path(p).match("test/*") for p in self.sources)
            or self.existing_test_cmd
        ):
            cmds.append(
                f'{exe}ruby -Ilib -Itest -e \'Dir["test/**/*_test.rb", "test/**/test_*.rb"].each {{ |f| require File.expand_path(f) }}\''
            )
        if self.facts.get("rspec"):
            cmds.append(f"{exe}rspec")
        return cmds or ["ruby -c $(git ls-files '*.rb')"]

    def health_path(self) -> str:
        return "/health" if self.mode == "library" else "/"

    # -------------------------------------------------------------------- gates
    def language_gates(self, ctx: PipelineContext) -> list[GateResult]:
        gates = [self._gate_syntax(ctx), self._gate_tests(ctx)]
        if self.facts.get("rspec"):
            exe = ["bundle", "exec"] if self.facts.get("bundler") else []
            gates.append(
                self.command_gate(
                    ctx, "rspec", "Specs pass (rspec)", [*exe, "rspec"], "Specs pass", timeout=900
                )
            )
        return gates

    def _gate_syntax(self, ctx: PipelineContext) -> GateResult:
        bad = []
        for rel in [*self.sources, *self.generated]:
            if rel.endswith(".rb") and (ctx.out_dir / rel).exists():
                result = self.run(ctx, ["ruby", "-c", rel], timeout=30)
                if not result.ok:
                    bad.append(result.tail(300))
        return GateResult(
            "syntax",
            "Syntax (ruby -c)",
            not bad,
            "Every file parses" if not bad else f"{len(bad)} files do not parse",
            "\n".join(bad),
        )

    def _gate_tests(self, ctx: PipelineContext) -> GateResult:
        files = [p for p in self.test_files] + [
            p.relative_to(ctx.out_dir).as_posix()
            for pattern in ("test/**/*_test.rb", "test/**/test_*.rb")
            for p in ctx.out_dir.glob(pattern)
        ]
        files = list(dict.fromkeys(files))
        if not files:
            return GateResult(
                "tests", "Tests pass", True, "The project has no minitest tests", skipped=True
            )
        start = time.monotonic()
        script = "ARGV.each { |f| require File.expand_path(f) }"
        result = self.run(ctx, [*self._ruby("-Ilib", "-Itest", "-e", script), *files], timeout=600)
        text = result.stdout + result.stderr
        # minitest: "N runs, ..."; test-unit (Ruby's own gems): "N tests, ...". Both can
        # appear when a project's test-unit suite runs next to the generated minitest files.
        tests = failures = 0
        for counts in re.findall(
            r"(\d+) (?:runs|tests), \d+ assertions, (\d+) failures, (\d+) errors", text
        ):
            tests += int(counts[0])
            failures += int(counts[1]) + int(counts[2])
        golden_failed = len(
            re.findall(r"Repo2ProdGoldenTest#test_\w+ \[|: test_\w+\(Repo2ProdGoldenTest\)", text)
        )
        # Every generated test class is named Repo2Prod...Test.
        generated_failed = len(
            re.findall(
                r"(?:Failure|Error):\n\s*Repo2Prod\w*#|(?:Failure|Error): test_\w+\(Repo2Prod", text
            )
        )
        own = [f for f in files if f not in self.test_files]
        return self.tests_gate(
            ctx,
            result,
            tests,
            failures,
            sum(len(fn.golden) for fn in self.functions),
            golden_failed,
            None,
            start,
            own_failures=failures - generated_failed,
            baseline_cmd=[*self._ruby("-Ilib", "-Itest", "-e", script), *own] if own else None,
            baseline_env={"BUNDLE_GEMFILE": str(ctx.out_dir / "Gemfile")},
            baseline_evidence=(
                r"\d+ (?:runs|tests), \d+ assertions, (?:[1-9]\d* failures|\d+ failures, [1-9])"
            ),
        )

    def commands(self) -> dict[str, str]:
        install = "bundle install" if self.facts.get("bundler") else "ruby -v"
        run = self._start_cmd_for_docs()
        return {"install": install, "run": run, "test": self._test_commands()[0]}

    def _start_cmd_for_docs(self) -> str:
        if self.mode == "library":
            return f"ruby {SERVICE}"
        if self.facts.get("rails"):
            return "bin/rails server"
        if self.facts.get("rack"):
            return "bundle exec rackup"
        if self.facts.get("sinatra_app"):
            return f"ruby {self.facts['sinatra_app']}"
        return f"ruby {self.app_name or 'main.rb'}"

    def layout(self) -> list[tuple[str, str]]:
        rows = []
        if self.mode == "library":
            rows.append((SERVICE, "HTTP service (stdlib socket + json, no gems)"))
        if self.functions:
            rows.append((GOLDEN, "golden tests recorded from the original code"))
        return rows + super().layout()

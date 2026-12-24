"""Detection and generated files for languages whose toolchain this worker may not have."""

import json
from pathlib import Path

import pytest

from app.adapters.base import select_adapter
from app.adapters.generic import GenericAdapter
from app.adapters.mixed import find_parts


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


@pytest.mark.parametrize(
    ("files", "adapter"),
    [
        ({"Cargo.toml": "[package]\nname='a'\n", "src/lib.rs": "pub fn a() {}\n"}, "rust"),
        ({"Gemfile": "", "app.rb": "def a; end\n"}, "ruby"),
        ({"composer.json": "{}", "src/a.php": "<?php\n"}, "php"),
        ({"Api.csproj": "<Project/>", "Program.cs": "class P {}\n"}, "csharp"),
        ({"build.gradle.kts": "", "src/main/kotlin/A.kt": "fun a() = 1\n"}, "kotlin"),
        ({"build.sbt": "", "src/main/scala/A.scala": "object A\n"}, "scala"),
        ({"Package.swift": "", "Sources/App/main.swift": "print(1)\n"}, "swift"),
        ({"mix.exs": "", "lib/a.ex": "defmodule A do end\n"}, "elixir"),
        ({"pubspec.yaml": "name: a\n", "bin/a.dart": "void main() {}\n"}, "dart"),
        ({"CMakeLists.txt": "", "src/a.cpp": "int main() {}\n", "src/a.h": ""}, "cpp"),
    ],
)
def test_each_language_has_an_adapter(tmp_path, files, adapter):
    chosen, _ = select_adapter(_write(tmp_path, files))
    assert chosen.name == adapter


def test_fallbacks(tmp_path):
    site = _write(tmp_path / "site", {"public/index.html": "<html></html>", "notes.md": ""})
    chosen, label = select_adapter(site)
    assert isinstance(chosen, GenericAdapter) and chosen.kind == "static"
    assert chosen.static_root == "public" and label == "Static website"
    docker = _write(tmp_path / "docker", {"Dockerfile": "FROM x:1\n", "main.zig": ""})
    assert select_adapter(docker)[0].kind == "container"
    unknown = _write(tmp_path / "unknown", {"main.jl": "println(1)\n"})
    chosen, label = select_adapter(unknown)
    assert chosen.kind == "report" and label == "Julia (readiness report)"


def test_mixed_parts_use_the_new_adapters(tmp_path):
    root = _write(
        tmp_path,
        {
            "api/Cargo.toml": "[package]\nname='a'\n",
            "api/src/main.rs": "fn main() {}\n",
            "app/build.gradle.kts": "",
            "app/src/main/kotlin/A.kt": "fun a() = 1\n",
            "site/mix.exs": "",
            "site/lib/a.ex": "",
        },
    )
    assert find_parts(root) == [("api", "rust"), ("app", "kotlin"), ("site", "elixir")]


def _profile(tmp_path, files, monkeypatch, tools=()):
    """Run analyze + package for one profile adapter with only `tools` installed."""
    import shutil as real_shutil

    import app.adapters.universal.base as base
    from app.config import get_settings
    from app.pipeline.context import PipelineContext
    from app.sandbox.local import LocalSandbox

    real = real_shutil.which
    monkeypatch.setattr(base.shutil, "which", lambda t: real(t) if t in tools else None)
    ws = tmp_path / "ws"
    _write(ws / "original", files)
    real_shutil.copytree(ws / "original", ws / "output")
    ctx = PipelineContext(
        job_id="j" * 8,
        repo_url="local",
        repo_full_name="me/demo",
        settings=get_settings(),
        sandbox=LocalSandbox(),
        workspace=ws,
    )
    adapter, _ = select_adapter(ctx.repo_dir)
    monkeypatch.setattr("app.adapters.common.service.emit", lambda *a, **k: None)
    adapter.analyze(ctx)
    adapter.characterize(ctx)
    adapter.refactor(ctx)
    adapter.package(ctx)
    gates = adapter.verify(ctx)
    read = lambda rel: (ws / "output" / rel).read_text()  # noqa: E731
    return adapter, gates, read


def test_swift_vapor_profile(tmp_path, monkeypatch):
    manifest = (
        "// swift-tools-version:5.9\nimport PackageDescription\nlet package = Package(\n"
        '  name: "api",\n  dependencies: [.package(url: "https://github.com/vapor/vapor.git", '
        'from: "4.0.0")],\n  targets: [.executableTarget(name: "App")]\n)\n'
    )
    adapter, gates, read = _profile(
        tmp_path,
        {"Package.swift": manifest, "Sources/App/main.swift": "print(1)\n"},
        monkeypatch,
    )
    assert adapter.mode == "service" and adapter.frameworks == ["Vapor"]
    docker = read("Dockerfile")
    assert "FROM swift:6.1 AS build" in docker and "--static-swift-stdlib" in docker
    assert "serve --env production --hostname 0.0.0.0 --port ${PORT}" in docker
    assert "container: swift:6.1" in read(".github/workflows/ci.yml")
    build = next(g for g in gates if g.name == "build")
    assert not build.passed and not build.skipped


def test_elixir_phoenix_profile(tmp_path, monkeypatch):
    mix = (
        'defmodule Shop.MixProject do\n  def project, do: [app: :shop, elixir: "~> 1.17"]\n'
        '  defp deps, do: [{:phoenix, "~> 1.7"}]\n  defp aliases, do: ["assets.deploy": []]\nend\n'
    )
    adapter, _, read = _profile(
        tmp_path, {"mix.exs": mix, "lib/shop.ex": "defmodule Shop do end\n"}, monkeypatch
    )
    assert adapter.mode == "service" and "Phoenix" in adapter.frameworks
    docker = read("Dockerfile")
    assert "mix release" in docker and 'CMD ["/app/bin/shop", "start"]' in docker
    assert "mix assets.deploy" in docker and "PHX_SERVER=true" in docker


def test_dart_shelf_server_profile(tmp_path, monkeypatch):
    server = (
        "import 'dart:io';\nimport 'package:shelf/shelf_io.dart' as shelf_io;\n"
        "void main() async { await shelf_io.serve(handler, '0.0.0.0', 8080); }\n"
    )
    adapter, _, read = _profile(
        tmp_path,
        {"pubspec.yaml": "name: api\ndependencies:\n  shelf: ^1.4.0\n", "bin/server.dart": server},
        monkeypatch,
    )
    assert adapter.mode == "service"
    assert "Platform.environment['PORT']" in read("bin/server.dart")
    docker = read("Dockerfile")
    assert "dart compile exe bin/server.dart" in docker and "FROM scratch" in docker


def test_scala_sbt_profile(tmp_path, monkeypatch):
    adapter, _, read = _profile(
        tmp_path,
        {
            "build.sbt": 'name := "tally"\n',
            "project/build.properties": "sbt.version=1.10.7\n",
            "src/main/scala/tally/Main.scala": "package tally\nobject Main extends App {\n}\n",
        },
        monkeypatch,
    )
    assert adapter.mode == "app"
    docker = read("Dockerfile")
    assert "ARG SBT_VERSION=1.10.7" in docker and '"tally.Main"' in docker
    assert "sbt/setup-sbt@v1" in read(".github/workflows/ci.yml")


def test_kotlin_spring_profile(tmp_path, monkeypatch):
    build = 'plugins { id("org.springframework.boot") version "3.4.0" }\n'
    adapter, _, read = _profile(
        tmp_path,
        {
            "build.gradle.kts": build,
            "settings.gradle.kts": 'rootProject.name = "orders"\n',
            "src/main/kotlin/App.kt": "@SpringBootApplication\nclass App\n",
        },
        monkeypatch,
    )
    assert adapter.mode == "service" and adapter.frameworks == ["Spring Boot"]
    docker = read("Dockerfile")
    assert "bootJar -x test" in docker and "-Dserver.port=${PORT}" in docker


def test_ctest_counts_parse_cmake_3_and_4_output():
    from app.adapters.universal.languages import CppAdapter

    count = CppAdapter().count_tests
    assert count("100% tests passed, 0 tests failed out of 3") == (3, 0)
    assert count("50% tests passed, 1 test failed out of 2") == (2, 1)
    assert count("100% tests passed out of 1") == (1, 0)


def test_next_app_is_started_by_its_own_script_not_a_test_helper(tmp_path):
    from types import SimpleNamespace

    from app.adapters.javascript.adapter import JavaScriptAdapter

    (tmp_path / "scripts").mkdir()
    (tmp_path / "src").mkdir()
    # A test helper that starts the app's server for HTTP tests is not the app.
    (tmp_path / "scripts" / "test-ai-http.mjs").write_text(
        "import { createServer } from 'node:net'\ncreateServer().listen(0)\n"
    )
    (tmp_path / "src" / "page.tsx").write_text("export default function Page() { return null }\n")
    (tmp_path / "package.json").write_text(
        json.dumps(
            {
                "scripts": {"build": "next build", "start": "next start"},
                "dependencies": {"next": "16.0.0", "react": "19.0.0"},
            }
        )
    )
    adapter = JavaScriptAdapter()
    adapter.sources = ["scripts/test-ai-http.mjs", "src/page.tsx"]
    assert adapter.detect_service(SimpleNamespace(repo_dir=tmp_path)) is True
    assert adapter.service_files == []
    assert adapter.entry is None  # boot and Dockerfile use `npm start`


def test_kotlin_multiplatform_builds_only_the_jvm_target(tmp_path):
    from app.adapters.universal.languages import is_multiplatform

    conv = tmp_path / "buildSrc" / "src" / "main" / "kotlin"
    conv.mkdir(parents=True)
    (tmp_path / "build.gradle.kts").write_text('plugins { id("kotlin-conventions") }\n')
    assert not is_multiplatform(tmp_path)
    (conv / "kotlin-conventions.gradle.kts").write_text('plugins { kotlin("multiplatform") }\n')
    assert is_multiplatform(tmp_path)


def test_composer_fallbacks_recognise_their_errors():
    from app.adapters.php.adapter import DIST_REFUSED, PHP_TOO_OLD

    assert DIST_REFUSED.search("Could not authenticate against github.com")
    assert DIST_REFUSED.search("Failed to download psr/log from dist: 403")
    assert PHP_TOO_OLD.search(
        "sebastian/version 7.1.0 requires php >=8.4 -> your php version (8.3.6) does not"
    )
    assert not PHP_TOO_OLD.search("Your requirements could not be resolved")


def test_secrets_in_config_files_get_placeholders_not_code():
    from types import SimpleNamespace

    from app.adapters.java.adapter import JavaAdapter

    finding = SimpleNamespace(value="q8ZtR4nW2vLx9Kp3", env_name="API_TOKEN")
    adapter = JavaAdapter()
    xml = adapter.fix_secret_file(None, "pom.xml", '<p token="q8ZtR4nW2vLx9Kp3"/>', [finding])
    assert xml == '<p token="${env.API_TOKEN}"/>'
    yml = adapter.fix_secret_file(None, "app.yml", "token: 'q8ZtR4nW2vLx9Kp3'", [finding])
    assert yml == "token: '${API_TOKEN}'"
    java = adapter.fix_secret_file(None, "A.java", 'String t = "q8ZtR4nW2vLx9Kp3";', [finding])
    assert "System.getenv" in java


def test_csharp_and_swift_stay_out_of_tmp_and_skip_benchmark_projects(tmp_path, monkeypatch):
    from app.analyzers.secrets import SKIP_DIRS

    lib = '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
    exe = lib + "<OutputType>Exe</OutputType>"
    adapter, _, _ = _profile(
        tmp_path,
        {
            "Lib.sln": "",
            "src/Lib/Lib.csproj": lib + "<TargetFrameworks>net11.0;net10.0</TargetFrameworks>"
            "</PropertyGroup></Project>",
            "src/Lib/Lib.cs": "public class L {}\n",
            "benchmarks/Bench/Bench.csproj": exe + "</PropertyGroup></Project>",
            "benchmarks/Bench/Program.cs": "class P {}\n",
        },
        monkeypatch,
    )
    assert adapter.facts["project"] == "src/Lib/Lib.csproj" and adapter.facts["dotnet"] == "11.0"
    assert '"src/Lib/Lib.csproj" -c Release -f net11.0' in adapter.dockerfile(None)
    # MSBuild puts its node sockets in /tmp whatever $TMPDIR says; the sandbox refuses /tmp.
    for cmd in (adapter.install_cmd(None), adapter.build_cmd(None), adapter.test_cmd(None)):
        assert "-m:1" in cmd
    assert "obj" in SKIP_DIRS  # generated binding redirects are full of key tokens

    from app.adapters.universal.languages import SwiftAdapter

    swift = SwiftAdapter()
    assert swift.build_cmd(None)[:4] == ["swift", "build", "--build-system", "native"]
    assert swift.test_cmd(None) == ["swift", "test", "--build-system", "native"]


def test_csharp_testing_platform_mode_names_the_solution(tmp_path, monkeypatch):
    adapter, _, _ = _profile(
        tmp_path,
        {
            "global.json": '{"test": {"runner": "Microsoft.Testing.Platform"}}',
            "App.slnx": "",
            "src/App/App.csproj": "<Project><PropertyGroup><TargetFramework>net10.0"
            "</TargetFramework></PropertyGroup></Project>",
            "src/App/A.cs": "class A {}\n",
        },
        monkeypatch,
    )
    assert adapter.test_cmd(None)[-2:] == ["--solution", "App.slnx"]

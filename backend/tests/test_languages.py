"""End-to-end runs for the v0.3.0 languages: Rust, Ruby, PHP, C/C++, Kotlin, C#, static sites,
existing Dockerfiles, profile-only languages and the readiness-report fallback."""

import shutil

import pytest

from app.models import JobOutcome, JobStatus
from tests.sample_repos import (
    FAKE_OPENAI_KEY,
    FAKE_STRIPE_KEY,
    make_c_repo,
    make_cpp_repo,
    make_csharp_lib_repo,
    make_csharp_repo,
    make_dart_repo,
    make_docker_repo,
    make_elixir_repo,
    make_haskell_repo,
    make_kotlin_repo,
    make_php_repo,
    make_php_site_repo,
    make_polyglot_repo,
    make_ruby_repo,
    make_rust_repo,
    make_rust_server_repo,
    make_scala_repo,
    make_static_site_repo,
)
from tests.test_pipeline import _assert_clean_tree, _assert_ready, _files, _run

needs = {
    tool: pytest.mark.skipif(not shutil.which(tool), reason=f"{tool} not installed")
    for tool in (
        "cargo",
        "ruby",
        "php",
        "cmake",
        "gradle",
        "composer",
        "bundle",
        "dotnet",
        "dart",
        "mix",
        "sbt",
    )
}


@needs["cargo"]
def test_rust_library_becomes_a_verified_service(tmp_path, isolated_settings):
    job = _run(make_rust_repo(tmp_path / "stats"), isolated_settings)
    _assert_ready(job, "format", "build", "tests", "golden", "boot", "secrets")
    assert job.language == "Rust"
    assert job.scorecard.golden_tests_recorded >= 10
    routes = {e["route"] for e in job.report["endpoints"]}
    assert {"/run/mean", "/run/parse_score", "/run/long_words"} <= routes
    excluded = {e["name"]: e["reason"] for e in job.report["excluded"]}
    assert "generic" in excluded["text::label"]
    files = _files(isolated_settings, job)
    _assert_clean_tree(files)
    assert not any(n.startswith("examples/") for n in files)
    assert FAKE_OPENAI_KEY not in files["src/lib.rs"]
    assert 'std::env::var("OPENAI_API_KEY")' in files["src/lib.rs"]
    assert "fn golden_parse_score_2()" in files["tests/repo2prod_golden.rs"]
    assert "gcr.io/distroless/cc-debian12:nonroot" in files["Dockerfile"]
    assert "--bin repo2prod-service" in files["Dockerfile"]
    assert "Cargo.lock" in files and "package-ecosystem: cargo" in files[".github/dependabot.yml"]


@needs["cargo"]
def test_rust_server_keeps_its_server_and_reads_port(tmp_path, isolated_settings):
    job = _run(make_rust_server_repo(tmp_path / "hello"), isolated_settings)
    gates = _assert_ready(job, "build", "boot")
    assert gates["tests"]["skipped"]
    assert job.report["mode"] == "service"
    main = _files(isolated_settings, job)["src/main.rs"]
    assert 'std::env::var("PORT")' in main


@needs["ruby"]
def test_ruby_library_becomes_a_verified_service(tmp_path, isolated_settings):
    job = _run(make_ruby_repo(tmp_path / "pricing"), isolated_settings)
    _assert_ready(job, "syntax", "tests", "golden", "boot", "secrets")
    routes = {e["route"] for e in job.report["endpoints"]}
    assert {"/run/discount", "/run/slugify", "/run/Cart/total"} <= routes
    files = _files(isolated_settings, job)
    assert FAKE_STRIPE_KEY not in files["lib/pricing.rb"]
    assert "ENV.fetch('STRIPE_SECRET_KEY', '')" in files["lib/pricing.rb"]
    assert "def test_cart_total_1" in files["test/repo2prod_golden_test.rb"]
    assert "require 'socket'" in files["service/server.rb"]
    assert (
        "USER app" in files["Dockerfile"]
        and "ruby/setup-ruby@v1" in files[".github/workflows/ci.yml"]
    )


@needs["php"]
def test_php_functions_become_a_verified_service(tmp_path, isolated_settings):
    job = _run(make_php_repo(tmp_path / "geo"), isolated_settings)
    _assert_ready(job, "lint", "tests", "golden", "boot", "secrets")
    excluded = {e["name"]: e["reason"] for e in job.report["excluded"]}
    assert "side effects" in excluded["src/geometry.php:log_visit"]
    files = _files(isolated_settings, job)
    assert "define('MAPS_KEY', getenv('OPENAI_API_KEY') ?: '');" in files["src/geometry.php"]
    assert "frankenphp php-server --listen :${PORT} --root /app/service" in files["Dockerfile"]
    assert "r2p_test('ratio_" in files["tests/repo2prod_golden_test.php"]


@needs["php"]
def test_php_web_page_is_served_as_is(tmp_path, isolated_settings):
    job = _run(make_php_site_repo(tmp_path / "site"), isolated_settings)
    _assert_ready(job, "lint", "boot")
    assert job.report["mode"] == "service"
    assert '--root /app"]' in _files(isolated_settings, job)["Dockerfile"]


@needs["cmake"]
def test_cmake_project_builds_and_runs_ctest(tmp_path, isolated_settings):
    job = _run(make_cpp_repo(tmp_path / "wc"), isolated_settings)
    gates = _assert_ready(job, "build", "tests")
    assert gates["tests"]["summary"] == "1/1 passed"
    files = _files(isolated_settings, job)
    assert "render.yaml" not in files  # a command-line program has no port to serve
    assert "ctest --test-dir build" in files[".github/workflows/ci.yml"]
    _assert_clean_tree(files)
    assert not any(n.startswith("build/") for n in files)


@needs["cmake"]
def test_plain_c_gets_a_cmake_build(tmp_path, isolated_settings):
    job = _run(make_c_repo(tmp_path / "calc"), isolated_settings)
    _assert_ready(job, "build")
    files = _files(isolated_settings, job)
    assert "add_executable(app calc.c)" in files["CMakeLists.txt"]


def test_static_site_is_served_by_nginx(tmp_path, isolated_settings):
    job = _run(make_static_site_repo(tmp_path / "site"), isolated_settings)
    _assert_ready(job, "links", "boot")
    assert job.language == "Static website"
    files = _files(isolated_settings, job)
    assert "nginxinc/nginx-unprivileged" in files["Dockerfile"]
    assert "listen ${PORT};" in files["Dockerfile"]
    assert "healthCheckPath: /health" in files["render.yaml"]


def test_existing_dockerfile_is_kept_and_checked(tmp_path, isolated_settings):
    job = _run(make_docker_repo(tmp_path / "lua"), isolated_settings)
    assert job.outcome == JobOutcome.DRAFT
    gates = {g["name"]: g for g in job.gates}
    assert not gates["dockerfile"]["passed"] and "root" in gates["dockerfile"]["summary"]
    files = _files(isolated_settings, job)
    assert files["Dockerfile"].startswith("FROM alpine:3")
    assert "docker build -t app ." in files[".github/workflows/ci.yml"]


def test_unknown_language_gets_starter_files_and_a_report(tmp_path, isolated_settings):
    job = _run(make_haskell_repo(tmp_path / "hs"), isolated_settings)
    assert job.status == JobStatus.NEEDS_REVIEW and job.outcome == JobOutcome.REPORT
    assert job.language == "Haskell (readiness report)"
    files = _files(isolated_settings, job)
    assert "FROM haskell:9 AS build" in files["Dockerfile"]
    assert "haskell-actions/setup@v2" in files[".github/workflows/ci.yml"]
    assert "starter built on `haskell:9`" in files["REPO2PROD_REPORT.md"]
    assert FAKE_OPENAI_KEY not in files["Main.hs"]
    docker = next(g for g in job.gates if g["name"] == "docker")
    assert docker["skipped"] and "not built" in docker["summary"]


def test_missing_toolchain_opens_a_draft_with_ci(tmp_path, isolated_settings, monkeypatch):
    import app.adapters.universal.base as base

    real = shutil.which
    # No dotnet and no Docker daemon: nothing on this worker can build the project.
    monkeypatch.setattr(
        base.shutil, "which", lambda t: None if t in ("dotnet", "docker") else real(t)
    )
    job = _run(make_csharp_repo(tmp_path / "todo"), isolated_settings)
    assert job.outcome == JobOutcome.DRAFT and job.language == "C#"
    gates = {g["name"]: g for g in job.gates}
    assert not gates["build"]["passed"] and "CI workflow" in gates["build"]["summary"]
    files = _files(isolated_settings, job)
    assert 'System.Environment.GetEnvironmentVariable("PORT") ?? "5000"' in files["Program.cs"]
    assert "mcr.microsoft.com/dotnet/aspnet:8.0" in files["Dockerfile"]
    assert "USER $APP_UID" in files["Dockerfile"]
    assert 'dotnet-version: "8.0.x"' in files[".github/workflows/ci.yml"]


@needs["gradle"]
def test_kotlin_gradle_app_builds_and_tests(tmp_path, isolated_settings):
    job = _run(make_kotlin_repo(tmp_path / "greeter"), isolated_settings)
    _assert_ready(job, "build", "tests")
    files = _files(isolated_settings, job)
    assert 'CMD ["/app/bin/greeter"]' in files["Dockerfile"]
    assert "eclipse-temurin:21-jre" in files["Dockerfile"]
    _assert_clean_tree(files)
    assert not any(n.startswith(("build/", ".gradle/")) for n in files)


@needs["cargo"]
@needs["ruby"]
@needs["php"]
@needs["composer"]
@needs["bundle"]
def test_polyglot_repo_gets_one_adapter_per_part(tmp_path, isolated_settings):
    job = _run(make_polyglot_repo(tmp_path / "poly"), isolated_settings)
    _assert_ready(job, "core/golden", "web/golden", "admin/golden", "core/boot", "web/boot")
    assert job.language == "Mixed: PHP + Rust + Ruby"
    files = _files(isolated_settings, job)
    ci = files[".github/workflows/ci-core.yml"]
    assert "workspaces: core" in ci and "working-directory: core" in ci
    assert "working-directory: web" in files[".github/workflows/ci-web.yml"]
    assert {"core/Dockerfile", "web/Dockerfile", "admin/Dockerfile", "docker-compose.yml"} <= set(
        files
    )


# Toolchains the production image carries since v0.8.3: each language builds and tests for real.
@needs["dotnet"]
def test_csharp_web_api_builds_and_boots(tmp_path, isolated_settings):
    job = _run(make_csharp_repo(tmp_path / "todo"), isolated_settings)
    _assert_ready(job, "build", "boot")


@needs["dotnet"]
def test_csharp_library_builds_and_runs_xunit(tmp_path, isolated_settings):
    job = _run(make_csharp_lib_repo(tmp_path / "calc"), isolated_settings)
    _assert_ready(job, "build", "tests")


@needs["dart"]
def test_dart_package_builds_and_tests(tmp_path, isolated_settings):
    job = _run(make_dart_repo(tmp_path / "greeter"), isolated_settings)
    _assert_ready(job, "tests")


@needs["mix"]
def test_elixir_project_builds_and_tests(tmp_path, isolated_settings):
    job = _run(make_elixir_repo(tmp_path / "greeter"), isolated_settings)
    _assert_ready(job, "build", "tests")


@needs["sbt"]
def test_scala_project_builds_and_tests(tmp_path, isolated_settings):
    job = _run(make_scala_repo(tmp_path / "greeter"), isolated_settings)
    _assert_ready(job, "build", "tests")

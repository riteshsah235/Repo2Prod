"""Build-and-ship profiles: C#, Kotlin, Scala, Swift, Elixir, Dart and C/C++.

Each class only says how its ecosystem builds, tests, runs and containerises a project; the
shared flow (secrets, PORT, gates, Render, docs) lives in ``ProfileAdapter``.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.adapters.common.jdk import jdk_env_for_gradle
from app.adapters.universal.base import ProfileAdapter, first_match, read, slug
from app.pipeline.context import PipelineContext
from app.pipeline.files import list_files

SKIP = {"bin", "obj", "build", "target", ".build", "_build", "deps", "node_modules", "vendor"}
NON_ROOT = "RUN useradd --system --uid 10001 --no-create-home app\nUSER app\n"


def _files(root: Path, pattern: str) -> list[Path]:
    return [
        path
        for _, path in list_files(root, skip_dirs=SKIP, skip_hidden_dirs=True)
        if path.match(pattern)
    ]


# =================================================================================== C# / .NET
class CSharpAdapter(ProfileAdapter):
    name = "csharp"
    display_name = "C#"
    languages = frozenset({"C#", "F#"})
    manifests = ("*.sln", "*.slnx", "*.csproj", "*.fsproj", "src/*/*.csproj", "src/*/*.fsproj")
    toolchain = ("dotnet",)
    toolchain_label = ".NET SDK"
    suffixes = (".cs", ".fs")
    gitignore_lines = ("bin/", "obj/")
    dependabot_ecosystem = "nuget"
    test_globs = ("**/*Tests.csproj", "**/*Test.csproj", "**/*.Tests/*.csproj", "**/*Tests.fsproj")
    server_patterns = (r"WebApplication\.Create(?:Slim)?Builder\(", r"\bHttpListener\b")
    framework_markers = {
        "Microsoft.NET.Sdk.Web": "ASP.NET Core",
        "Microsoft.AspNetCore": "ASP.NET Core",
    }
    env_template = '(System.Environment.GetEnvironmentVariable("{name}") ?? "")'
    port_rules = (
        (
            r'\.(Run|UseUrls)\(\s*"https?://(?:localhost|0\.0\.0\.0|\*|\+|127\.0\.0\.1):(\d+)"\s*\)',
            r'.\1($"http://0.0.0.0:{System.Environment.GetEnvironmentVariable("PORT") ?? "\2"}")',
        ),
    )
    install_hint = "Install the .NET SDK (https://dot.net) to verify it locally."

    def is_test(self, rel: str) -> bool:
        return bool(re.search(r"(?:^|/)[^/]*Tests?(?:/|\.cs$)", rel))

    def inspect(self, ctx: PipelineContext) -> None:
        projects = _files(ctx.repo_dir, "*.csproj") + _files(ctx.repo_dir, "*.fsproj")
        tests, apps = [], []
        for proj in projects:
            text = read(proj)
            is_test = "Microsoft.NET.Test.Sdk" in text or re.search(
                r"Tests?\.[cf]sproj$", proj.name
            )
            (tests if is_test else apps).append((proj, text))
        # Benchmarks, samples and demos are runnable too, but they are not the product.
        aside = re.compile(r"(^|/)(benchmarks?|samples?|examples?|demos?|sandbox)(/|$)", re.I)
        product = [p for p in apps if not aside.search(p[0].relative_to(ctx.repo_dir).as_posix())]
        apps = product or apps
        web = [p for p in apps if "Sdk.Web" in p[1]]
        exe = [p for p in apps if re.search(r"<OutputType>\s*Exe", p[1], re.I)]
        main, text = (web or exe or apps or [(None, "")])[0]
        rel = main.relative_to(ctx.repo_dir).as_posix() if main else ""
        props = ""  # TargetFrameworks often live in a Directory.Build.props above the project
        if main is not None and "<TargetFramework" not in text:
            for folder in [main.parent, *main.parent.parents]:
                props = read(folder / "Directory.Build.props")
                if "<TargetFramework" in props or folder == ctx.repo_dir:
                    break
        found = first_match(r"<TargetFrameworks?>\s*([^<]+)", text + props, "")
        tfms = found.replace(" ", "").split(";")
        versions = sorted(
            (m.group(1) for t in tfms if (m := re.fullmatch(r"net(\d+\.\d+)", t))),
            key=lambda v: tuple(map(int, v.split("."))),
        )
        tfm = versions[-1] if versions else "10.0"
        solution = next(iter(sorted(ctx.repo_dir.glob("*.sln*"))), None)
        self.app_name = first_match(r"<AssemblyName>\s*([^<\s]+)", text) or (
            main.stem if main else slug(ctx.project_name)
        )
        self.facts = {
            "project": rel,
            "dotnet": tfm if float(tfm) >= 8 else "8.0",
            "web": bool(web),
            "server": bool(web),
            "target": solution.name if solution else rel,
            # A multi-targeted project publishes one framework at a time.
            "framework": f"net{tfm}" if len([t for t in tfms if t]) > 1 and versions else "",
            # .NET 10's Microsoft.Testing.Platform mode takes --solution/--project, not a path.
            "mtp": "Microsoft.Testing.Platform" in read(ctx.repo_dir / "global.json"),
        }
        if tests:
            self.existing_test_cmd = ["dotnet", "test"]
        if not main:
            self.facts["server"] = False

    def tool_env(self, ctx):
        env = super().tool_env(ctx)
        cache = ctx.cache_dir / "nuget"
        cache.mkdir(parents=True, exist_ok=True)
        env.update(
            NUGET_PACKAGES=str(cache),
            DOTNET_CLI_TELEMETRY_OPTOUT="1",
            DOTNET_NOLOGO="1",
            DOTNET_CLI_HOME=str(ctx.out_dir / ".r2p"),
            # Older target frameworks (net6.0, net8.0) run on the newest runtime installed.
            DOTNET_ROLL_FORWARD="Major",
            # W^X double-maps JIT code through a file sized like the address space, which
            # trips the sandbox's largest-file limit (SIGXFSZ) as soon as the app starts.
            DOTNET_EnableWriteXorExecute="0",
            # No build servers or node reuse: they talk over named pipes and mutexes that the
            # sandbox's private home and temp folders do not share between steps.
            MSBUILDDISABLENODEREUSE="1",
            DOTNET_CLI_DO_NOT_USE_MSBUILD_SERVER="1",
            DOTNET_CLI_USE_MSBUILD_SERVER="0",
            UseSharedCompilation="false",
            XDG_DATA_HOME=str(ctx.cache_dir / "xdg-data"),
        )
        # NuGet's one-time migration takes a named mutex whose files live under the user's
        # passwd home, which the sandbox hides. Marking it done skips the mutex entirely.
        marker = ctx.cache_dir / "xdg-data" / "NuGet" / "Migrations" / "1"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
        return env

    # One in-process MSBuild node: extra nodes talk over sockets that MSBuild always puts in
    # /tmp (not $TMPDIR), which the sandbox does not let a job write, so they never start
    # and the build waits for them until the step's time limit.
    def install_cmd(self, ctx):
        target = self.facts.get("target")
        # NuGet's audit turns each newly published advisory into a restore error in projects
        # that treat warnings as errors, so the same commit stops building as time passes.
        # Dependabot (generated) and the security scan report vulnerable packages instead.
        return ["dotnet", "restore", "-m:1", "-p:NuGetAudit=false", *([target] if target else [])]

    def build_cmd(self, ctx):
        target = self.facts.get("target")
        return [
            "dotnet",
            "build",
            "--no-restore",
            "-m:1",
            "-c",
            "Release",
            *([target] if target else []),
        ]

    def test_cmd(self, ctx):
        target = self.facts.get("target")
        if self.facts.get("mtp"):  # already built; this mode runs no MSBuild nodes
            flag = "--solution" if re.search(r"\.slnx?$", target or "") else "--project"
            return [
                "dotnet",
                "test",
                "--no-build",
                "-c",
                "Release",
                *([flag, target] if target else []),
            ]
        return [
            "dotnet",
            "test",
            "--no-restore",
            "-m:1",
            "-c",
            "Release",
            *([target] if target else []),
        ]

    def run_cmd(self, ctx):
        project = self.facts.get("project")
        if not project:
            return None
        return [
            "sh",
            "-c",
            "ASPNETCORE_URLS=http://127.0.0.1:$PORT exec dotnet run --no-build -c Release "
            f'--project "{project}"',
        ]

    def count_tests(self, output: str):
        rows = re.findall(
            r"Failed:\s*(\d+), Passed:\s*(\d+), Skipped:\s*(\d+), Total:\s*(\d+)", output
        )
        if not rows:
            rows2 = re.findall(r"total:\s*(\d+), failed:\s*(\d+)", output)
            if not rows2:
                return None
            return sum(int(t) for t, _ in rows2), sum(int(f) for _, f in rows2)
        return sum(int(r[3]) for r in rows), sum(int(r[0]) for r in rows)

    def fix_secret_file(self, ctx, rel, text, findings):
        lines = []
        for line in text.splitlines(keepends=True):
            if any(f.value in line for f in findings) and re.search(r"\bconst\s+string\b", line):
                if re.search(r"\b(public|private|internal|protected)\b", line):
                    line = re.sub(r"\bconst\s+string\b", "static readonly string", line)
                else:
                    line = re.sub(r"\bconst\s+string\b", "string", line)
            lines.append(line)
        return super().fix_secret_file(ctx, rel, "".join(lines), findings)

    def dockerfile(self, ctx):
        v = self.facts.get("dotnet", "10.0")
        project = self.facts.get("project") or "."
        runtime = "aspnet" if self.facts.get("web") else "runtime"
        framework = f" -f {self.facts['framework']}" if self.facts.get("framework") else ""
        return f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. Publish with the SDK, run on the slim {runtime} image as a non-root user.
FROM mcr.microsoft.com/dotnet/sdk:{v} AS build
ENV DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
WORKDIR /src
COPY . .
RUN dotnet publish "{project}" -c Release{framework} -o /out /p:UseAppHost=false

FROM mcr.microsoft.com/dotnet/{runtime}:{v}
WORKDIR /app
COPY --from=build /out ./
ENV PORT=8080 DOTNET_EnableDiagnostics=0
EXPOSE 8080
USER $APP_UID
CMD ["sh", "-c", "ASPNETCORE_HTTP_PORTS=${{PORT}} exec dotnet {self.app_name}.dll"]
"""

    def ci_steps(self, ctx):
        v = self.facts.get("dotnet", "10.0")
        return f"""      - uses: actions/setup-dotnet@v5
        with:
          dotnet-version: "{v}.x"
      - run: dotnet restore
      - run: dotnet build --no-restore -c Release
      - run: dotnet test --no-build -c Release
"""

    def commands(self):
        project = self.facts.get("project") or "."
        return {
            "install": "dotnet restore",
            "run": f"dotnet run --project {project}",
            "test": "dotnet test",
        }


# ============================================================================== Kotlin / JVM
def is_multiplatform(root: Path) -> bool:
    """Whether the Gradle build (or its convention plugins) applies Kotlin Multiplatform."""
    candidates = [
        *root.glob("*.gradle.kts"),
        *root.glob("*.gradle"),
        *root.glob("*/build.gradle.kts"),
        *root.glob("buildSrc/**/*.gradle.kts"),
        *root.glob("build-logic/**/*.gradle.kts"),
    ]
    pattern = re.compile(r'kotlin\("multiplatform"\)|kotlin\.multiplatform|kotlin-multiplatform')
    return any(pattern.search(read(path)) for path in candidates[:200])


class KotlinAdapter(ProfileAdapter):
    name = "kotlin"
    display_name = "Kotlin"
    languages = frozenset({"Kotlin"})
    manifests = ("build.gradle.kts", "build.gradle", "settings.gradle.kts", "pom.xml")
    toolchain = ("java",)
    toolchain_label = "JDK + Gradle"
    suffixes = (".kt", ".kts")
    gitignore_lines = ("build/", ".gradle/", "target/")
    dependabot_ecosystem = "gradle"
    test_globs = ("src/test/**/*.kt", "src/test/**/*.java", "**/src/test/**/*.kt")
    server_patterns = (r"\bembeddedServer\s*\(", r"@SpringBootApplication", r"\bJavalin\.create\b")
    framework_markers = {
        "org.springframework.boot": "Spring Boot",
        "io.ktor": "Ktor",
        "io.javalin": "Javalin",
        "org.http4k": "http4k",
        "io.micronaut": "Micronaut",
    }
    env_template = '(System.getenv("{name}") ?: "")'
    port_rules = (
        (r"\bport\s*=\s*(\d{4,5})\b", r'port = System.getenv("PORT")?.toIntOrNull() ?: \1'),
        (
            r"\bJavalin\.create\(\)\.start\((\d{4,5})\)",
            r'Javalin.create().start(System.getenv("PORT")?.toIntOrNull() ?: \1)',
        ),
    )
    install_hint = "Install JDK 21 and Gradle to verify it locally."

    def is_test(self, rel: str) -> bool:
        return "/test/" in f"/{rel}" or rel.endswith("Test.kt")

    def inspect(self, ctx: PipelineContext) -> None:
        root = ctx.repo_dir
        build = read(root / "build.gradle.kts") or read(root / "build.gradle")
        settings = read(root / "settings.gradle.kts") or read(root / "settings.gradle")
        pom = read(root / "pom.xml")
        tool = "maven" if pom and not build else "gradle"
        wrapper = (root / "gradlew").exists() if tool == "gradle" else (root / "mvnw").exists()
        name = first_match(r'rootProject\.name\s*=\s*["\']([^"\']+)', settings) or (
            first_match(r"<artifactId>([^<]+)</artifactId>", pom) if pom else ""
        )
        text = build + pom
        jdk = first_match(r"jvmToolchain\((\d+)\)", text) or first_match(
            r"<(?:maven\.compiler\.release|java\.version)>(\d+)<", text, "21"
        )
        spring = "org.springframework.boot" in text
        self.app_name = slug(name or ctx.project_name)
        self.facts = {
            "build_tool": tool,
            "wrapper": wrapper,
            "spring": spring,
            "jdk": jdk if int(jdk) >= 17 else "17",
            "application": bool(re.search(r"\bapplication\b|mainClass", build)),
            # Kotlin Multiplatform: build and test only the JVM target, so no native
            # compiler download is needed and `test`/`testClasses` (which KMP lacks) are not run.
            "multiplatform": tool == "gradle" and is_multiplatform(root),
        }
        if not wrapper:
            self.toolchain = ("java", "gradle" if tool == "gradle" else "mvn")

    def tool_env(self, ctx):
        env = super().tool_env(ctx)
        if self.facts.get("build_tool") == "gradle":
            # An old Gradle wrapper cannot start on the newest JDK; use one it supports.
            env.update(jdk_env_for_gradle(ctx.repo_dir))
        return env

    def run(self, ctx, command, *, timeout=300, network=None, env=None, cwd=None):
        """Offline first; Gradle resolves some test runtime artifacts only when tests start,
        so a miss in the offline cache retries with package-registry access (like Maven)."""
        from app.sandbox.base import NetworkPolicy

        network = network or NetworkPolicy.NONE
        result = super().run(ctx, command, timeout=timeout, network=network, env=env, cwd=cwd)
        missed = "offline mode" in result.stdout + result.stderr
        if not result.ok and "--offline" in command and missed:
            online = [c for c in command if c != "--offline"]
            result = super().run(
                ctx, online, timeout=timeout, network=NetworkPolicy.INSTALL, env=env, cwd=cwd
            )
        return result

    def _gradle(self, *args: str, offline: bool = True) -> list[str]:
        base = ["./gradlew"] if self.facts.get("wrapper") else ["gradle"]
        return [*base, "--no-daemon", "--console=plain", *(["--offline"] if offline else []), *args]

    def _mvn(self, ctx, *args: str, offline: bool = True) -> list[str]:
        base = ["./mvnw"] if self.facts.get("wrapper") else ["mvn"]
        repo = self.tool_env(ctx)["R2P_MAVEN_REPO"]
        return [
            *base,
            "-B",
            "--no-transfer-progress",
            f"-Dmaven.repo.local={repo}",
            *(["-o"] if offline else []),
            *args,
        ]

    def _jar_task(self) -> str:
        if self.facts.get("multiplatform"):
            return "jvmJar"
        if self.facts.get("spring"):
            return "bootJar"
        return "installDist" if self.facts.get("application") else "assemble"

    def install_cmd(self, ctx):
        if self.facts.get("build_tool") == "maven":
            return self._mvn(ctx, "-q", "test-compile", offline=False)
        tests = "jvmTestClasses" if self.facts.get("multiplatform") else "testClasses"
        return self._gradle("-q", tests, self._jar_task(), offline=False)

    def build_cmd(self, ctx):
        if self.facts.get("build_tool") == "maven":
            return self._mvn(ctx, "-q", "package", "-DskipTests")
        return self._gradle("-q", self._jar_task())

    def test_cmd(self, ctx):
        if self.facts.get("build_tool") == "maven":
            return self._mvn(ctx, "test")
        return self._gradle("jvmTest" if self.facts.get("multiplatform") else "test")

    def count_tests(self, output: str):
        rows = re.findall(r"Tests run:\s*(\d+), Failures:\s*(\d+), Errors:\s*(\d+)", output)
        if not rows:
            return None
        t, f, e = rows[-1]
        return int(t), int(f) + int(e)

    def run_cmd(self, ctx):
        if self.facts.get("build_tool") == "maven":
            jar = "target/*.jar"
        elif self.facts.get("spring"):
            jar = "build/libs/*.jar"
        elif self.facts.get("application"):
            return ["sh", "-c", f"exec build/install/{self.app_name}/bin/{self.app_name}"]
        else:
            return None
        return [
            "sh",
            "-c",
            f"exec java -Dserver.port=$PORT -jar $(ls {jar} | grep -v -e plain -e sources | head -1)",
        ]

    def dockerfile(self, ctx):
        jdk = self.facts.get("jdk", "21")
        if self.facts.get("build_tool") == "maven":
            build_image = f"maven:3-eclipse-temurin-{jdk}"
            tool = "./mvnw" if self.facts.get("wrapper") else "mvn"
            build = f"RUN {tool} -B -q package -DskipTests \\\n && cp $(ls target/*.jar | grep -v -e sources -e original | head -1) /app.jar"
            copy, cmd = "COPY --from=build /app.jar /app/app.jar", "-jar /app/app.jar"
        else:
            build_image = (
                f"eclipse-temurin:{jdk}-jdk" if self.facts.get("wrapper") else f"gradle:8-jdk{jdk}"
            )
            tool = "./gradlew" if self.facts.get("wrapper") else "gradle"
            task = self._jar_task()
            if task == "installDist":
                build = f"RUN {tool} --no-daemon -q installDist -x test \\\n && mv build/install/{self.app_name} /dist"
                copy = "COPY --from=build /dist /app"
                return f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. Gradle build, JRE-only runtime as a non-root user.
FROM {build_image} AS build
WORKDIR /src
COPY . .
{build}

FROM eclipse-temurin:{jdk}-jre
WORKDIR /app
{copy}
{NON_ROOT}ENV PORT=8080 JAVA_OPTS="-XX:MaxRAMPercentage=75"
EXPOSE 8080
CMD ["/app/bin/{self.app_name}"]
"""
            # Kotlin Multiplatform has no `test` task, and a multi-project build puts the jar
            # under its subproject's build/libs.
            skip = "" if self.facts.get("multiplatform") else " -x test"
            build = (
                f"RUN {tool} --no-daemon -q {task}{skip} \\\n"
                " && cp $(find . -path '*/build/libs/*.jar' -not -name '*-plain.jar'"
                " -not -name '*-sources.jar' -not -name '*-javadoc.jar' | sort | head -1) /app.jar"
            )
            copy, cmd = "COPY --from=build /app.jar /app/app.jar", "-jar /app/app.jar"
        return f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. JVM build, JRE-only runtime as a non-root user.
FROM {build_image} AS build
WORKDIR /src
COPY . .
{build}

FROM eclipse-temurin:{jdk}-jre
WORKDIR /app
{copy}
{NON_ROOT}ENV PORT=8080
EXPOSE 8080
CMD ["sh", "-c", "exec java -XX:MaxRAMPercentage=75 -Dserver.port=${{PORT}} {cmd}"]
"""

    def ci_steps(self, ctx):
        jdk = self.facts.get("jdk", "21")
        setup = f"""      - uses: actions/setup-java@v5
        with:
          distribution: temurin
          java-version: {jdk}
"""
        if self.facts.get("build_tool") == "maven":
            tool = "./mvnw" if self.facts.get("wrapper") else "mvn"
            return setup + f"      - run: {tool} -B verify\n"
        tool = "./gradlew" if self.facts.get("wrapper") else "gradle"
        return (
            setup
            + "      - uses: gradle/actions/setup-gradle@v5\n"
            + f"      - run: {tool} build\n"
        )

    def commands(self):
        if self.facts.get("build_tool") == "maven":
            return {
                "install": "mvn -q package -DskipTests",
                "run": "java -jar target/*.jar",
                "test": "mvn test",
            }
        tool = "./gradlew" if self.facts.get("wrapper") else "gradle"
        run = "bootRun" if self.facts.get("spring") else "run"
        return {"install": f"{tool} assemble", "run": f"{tool} {run}", "test": f"{tool} test"}


# ===================================================================================== Scala
class ScalaAdapter(ProfileAdapter):
    name = "scala"
    display_name = "Scala"
    languages = frozenset({"Scala"})
    manifests = ("build.sbt",)
    toolchain = ("sbt",)
    toolchain_label = "sbt"
    suffixes = (".scala", ".sc")
    gitignore_lines = ("target/", ".bsp/", ".metals/")
    dependabot_ecosystem = ""
    test_globs = ("src/test/**/*.scala", "**/src/test/**/*.scala")
    server_patterns = (
        r"\bEmberServerBuilder\b",
        r"\bHttp\(\)\.newServerAt\b",
        r"\bcask\.MainRoutes\b",
        r"\bBlazeServerBuilder\b",
        r"\bHttpServer\.create\b",
    )
    framework_markers = {
        "http4s": "http4s",
        "akka-http": "Akka HTTP",
        "pekko-http": "Pekko HTTP",
        "cask": "Cask",
        "play": "Play",
        "zio-http": "ZIO HTTP",
    }
    env_template = 'sys.env.getOrElse("{name}", "")'
    port_rules = (
        (
            r"\b(withPort|bindHttp|newServerAt\([^)]*?)\b(\d{4,5})\b",
            r'\1sys.env.get("PORT").map(_.toInt).getOrElse(\2)',
        ),
    )
    install_hint = "Install a JDK and sbt to verify it locally."

    def tool_env(self, ctx):
        env = super().tool_env(ctx)
        dirs = {k: ctx.cache_dir / "sbt" / k for k in ("global", "boot", "ivy", "coursier")}
        for d in dirs.values():
            d.mkdir(parents=True, exist_ok=True)
        # The JVM takes its home from the passwd entry, which the sandbox hides, so point
        # every sbt and Coursier folder at the shared cache instead.
        env.update(
            SBT_OPTS=" ".join(
                (
                    f"-Dsbt.global.base={dirs['global']}",
                    f"-Dsbt.boot.directory={dirs['boot']}",
                    f"-Dsbt.ivy.home={dirs['ivy']}",
                    f"-Dsbt.coursier.home={dirs['coursier']}",
                    f"-Duser.home={ctx.cache_dir / 'sbt'}",
                    "-Dsbt.server.forcestart=false",
                    "-Dsbt.supershell=false",
                    "-Dsbt.color=false",
                )
            ),
            COURSIER_CACHE=str(dirs["coursier"] / "cache"),
        )
        return env

    def is_test(self, rel: str) -> bool:
        return "/test/" in f"/{rel}"

    def inspect(self, ctx: PipelineContext) -> None:
        build = read(ctx.repo_dir / "build.sbt")
        sbt = first_match(
            r"sbt\.version\s*=\s*([\d.]+)",
            read(ctx.repo_dir / "project" / "build.properties"),
            "1.11.7",
        )
        main = ""
        for rel in self.sources:
            text = read(ctx.repo_dir / rel)
            pkg = first_match(r"^\s*package\s+([\w.]+)", text)
            name = first_match(
                r"^\s*object\s+(\w+)\s+extends\s+(?:IOApp|App|ZIOAppDefault|cask\.MainRoutes)", text
            )
            if not name and re.search(r"def\s+main\s*\(\s*args", text):
                name = first_match(r"^\s*object\s+(\w+)", text)
            if not name:
                name = first_match(r"^\s*@main\s+def\s+(\w+)", text)
            if name:
                main = f"{pkg}.{name}" if pkg else name
                break
        self.app_name = slug(first_match(r'\bname\s*:=\s*"([^"]+)"', build) or ctx.project_name)
        self.facts = {"sbt": sbt, "main_class": main, "jdk": "21"}

    def _sbt(self, *args: str) -> list[str]:
        return ["sbt", "-batch", "-Dsbt.supershell=false", "-Dsbt.server.forcestart=false", *args]

    def install_cmd(self, ctx):
        return self._sbt("Test/compile")

    def build_cmd(self, ctx):
        return self._sbt("compile")

    def test_cmd(self, ctx):
        return self._sbt("test")

    def count_tests(self, output: str):
        m = re.findall(r"Tests: succeeded (\d+), failed (\d+)", output)
        if not m:
            m2 = re.findall(r"Passed: Total (\d+), Failed (\d+)", output)
            return (int(m2[-1][0]), int(m2[-1][1])) if m2 else None
        s, f = m[-1]
        return int(s) + int(f), int(f)

    def run_cmd(self, ctx):
        return self._sbt("run") if self.facts.get("main_class") else None

    def dockerfile(self, ctx):
        sbt = self.facts.get("sbt", "1.11.7")
        main = self.facts.get("main_class") or "Main"
        return f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. sbt resolves the runtime classpath; the JRE image runs it as non-root.
FROM eclipse-temurin:21-jdk AS build
ARG SBT_VERSION={sbt}
RUN curl -fsSL "https://github.com/sbt/sbt/releases/download/v${{SBT_VERSION}}/sbt-${{SBT_VERSION}}.tgz" \\
  | tar -xz -C /opt
ENV PATH=/opt/sbt/bin:$PATH
WORKDIR /src
COPY . .
RUN mkdir -p /out/lib \\
 && sbt -batch "export Runtime/fullClasspathAsJars" | tail -n 1 | tr ':' '\\n' \\
  | while read -r jar; do [ -f "$jar" ] && cp "$jar" /out/lib/; done

FROM eclipse-temurin:21-jre
WORKDIR /app
COPY --from=build /out/lib /app/lib
{NON_ROOT}ENV PORT=8080
EXPOSE 8080
CMD ["java", "-XX:MaxRAMPercentage=75", "-cp", "/app/lib/*", "{main}"]
"""

    def ci_steps(self, ctx):
        return """      - uses: actions/setup-java@v5
        with:
          distribution: temurin
          java-version: 21
          cache: sbt
      - uses: sbt/setup-sbt@v1
      - run: sbt -batch test
"""

    def commands(self):
        return {"install": "sbt compile", "run": "sbt run", "test": "sbt test"}


# ===================================================================================== Swift
class SwiftAdapter(ProfileAdapter):
    name = "swift"
    display_name = "Swift"
    languages = frozenset({"Swift"})
    manifests = ("Package.swift",)
    toolchain = ("swift",)
    toolchain_label = "Swift"
    suffixes = (".swift",)
    gitignore_lines = (".build/",)
    dependabot_ecosystem = "swift"
    test_globs = ("Tests/**/*.swift",)
    framework_markers = {"vapor/vapor": "Vapor", "hummingbird-project/hummingbird": "Hummingbird"}
    env_template = '(ProcessInfo.processInfo.environment["{name}"] ?? "")'
    port_rules = (
        (
            r"\bport:\s*(\d{4,5})\b",
            r'port: Int(ProcessInfo.processInfo.environment["PORT"] ?? "") ?? \1',
        ),
    )
    install_hint = "Install Swift (https://swift.org/install) to verify it locally."

    def is_test(self, rel: str) -> bool:
        return rel.startswith("Tests/") or rel == "Package.swift"

    def inspect(self, ctx: PipelineContext) -> None:
        manifest = read(ctx.repo_dir / "Package.swift")
        exe = first_match(r'\.executableTarget\(\s*name:\s*"([^"]+)"', manifest) or first_match(
            r'\.executable\(\s*name:\s*"([^"]+)"', manifest
        )
        vapor = "vapor/vapor" in manifest
        self.app_name = exe or slug(ctx.project_name)
        self.facts = {
            "executable": exe,
            "vapor": vapor,
            "server": vapor or "hummingbird" in manifest,
        }

    def install_cmd(self, ctx):
        return ["swift", "package", "resolve"]

    # The native build system: Swift 6.4's default (Swift Build) writes to /tmp whatever
    # $TMPDIR says, which the sandbox refuses, so every link step failed "permissionDenied".
    # The native one also keeps products in .build/release, where run_cmd looks.
    NATIVE = ("--build-system", "native")

    def build_cmd(self, ctx):
        return ["swift", "build", *self.NATIVE, "-c", "release"]

    def test_cmd(self, ctx):
        return ["swift", "test", *self.NATIVE]

    def count_tests(self, output: str):
        m = re.findall(r"Executed (\d+) tests?, with (\d+) failures?", output)
        return (int(m[-1][0]), int(m[-1][1])) if m else None

    def run_cmd(self, ctx):
        exe = self.facts.get("executable")
        if not exe:
            return None
        args = " serve --hostname 127.0.0.1 --port $PORT" if self.facts.get("vapor") else ""
        return ["sh", "-c", f"exec .build/release/{exe}{args}"]

    def dockerfile(self, ctx):
        exe = self.facts.get("executable") or self.app_name
        serve = (
            '"serve", "--env", "production", "--hostname", "0.0.0.0", "--port", "8080"'
            if self.facts.get("vapor")
            else ""
        )
        cmd = (
            f'CMD ["sh", "-c", "exec /app/{exe} serve --env production --hostname 0.0.0.0 --port ${{PORT}}"]'
            if serve
            else f'CMD ["/app/{exe}"]'
        )
        return f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. Release build with a static Swift stdlib on the slim runtime image.
FROM swift:6.1 AS build
WORKDIR /src
COPY Package.* ./
RUN swift package resolve
COPY . .
RUN swift build -c release --static-swift-stdlib \\
 && cp "$(swift build -c release --show-bin-path)/{exe}" /{exe}

FROM swift:6.1-slim
WORKDIR /app
COPY --from=build /{exe} /app/{exe}
{NON_ROOT}ENV PORT=8080
EXPOSE 8080
{cmd}
"""

    ci_container = "swift:6.1"

    def ci_steps(self, ctx):
        return "      - run: swift build\n      - run: swift test\n"

    def commands(self):
        return {"install": "swift build", "run": "swift run", "test": "swift test"}


# ==================================================================================== Elixir
class ElixirAdapter(ProfileAdapter):
    name = "elixir"
    display_name = "Elixir"
    languages = frozenset({"Elixir", "Erlang"})
    manifests = ("mix.exs",)
    toolchain = ("mix", "elixir")
    toolchain_label = "Elixir"
    suffixes = (".ex", ".exs")
    gitignore_lines = ("_build/", "deps/")
    dependabot_ecosystem = "mix"
    test_globs = ("test/**/*_test.exs",)
    server_patterns = (r"\bPlug\.Cowboy\b", r"\bBandit\b")
    framework_markers = {":phoenix": "Phoenix", ":plug_cowboy": "Plug", ":bandit": "Bandit"}
    env_template = 'System.get_env("{name}", "")'
    port_rules = (
        (r"\bport:\s*(\d{4,5})\b", r'port: String.to_integer(System.get_env("PORT", "\1"))'),
    )
    install_hint = "Install Elixir (https://elixir-lang.org/install.html) to verify it locally."

    def is_test(self, rel: str) -> bool:
        return rel.startswith("test/") or rel == "mix.exs" or rel.startswith("config/")

    def inspect(self, ctx: PipelineContext) -> None:
        mix = read(ctx.repo_dir / "mix.exs")
        app = first_match(r"\bapp:\s*:(\w+)", mix, slug(ctx.project_name).replace("-", "_"))
        phoenix = ":phoenix" in mix
        self.app_name = app
        self.facts = {
            "phoenix": phoenix,
            "server": phoenix,
            "assets": phoenix and '"assets.deploy"' in mix,
            "elixir": first_match(r'elixir:\s*"~>\s*(\d+\.\d+)', mix, "1.18"),
        }

    def tool_env(self, ctx):
        env = super().tool_env(ctx)
        cache = ctx.cache_dir
        for key, sub in (("MIX_HOME", "mix"), ("HEX_HOME", "hex")):
            (cache / sub).mkdir(parents=True, exist_ok=True)
            env[key] = str(cache / sub)
        # Mix 1.18+ coordinates builds over a loopback TCP socket; the sandbox may block IP
        # sockets, and every step runs alone anyway, so turn the lock off.
        env["MIX_OS_CONCURRENCY_LOCK"] = "0"
        return env

    def install_cmd(self, ctx):
        return [
            "sh",
            "-c",
            # Hex and rebar only matter for dependencies; a project without any still builds
            # when hex.pm cannot be reached, and deps.get reports the real error otherwise.
            "{ mix local.hex --force --if-missing && mix local.rebar --force --if-missing; } || true;"
            " mix deps.get && MIX_ENV=test mix deps.compile",
        ]

    def build_cmd(self, ctx):
        return ["mix", "compile"]

    def test_cmd(self, ctx):
        return ["mix", "test"]

    def count_tests(self, output: str):
        m = re.findall(r"(\d+) tests?, (\d+) failures?", output)
        return (int(m[-1][0]), int(m[-1][1])) if m else None

    def run_cmd(self, ctx):
        return ["mix", "phx.server"] if self.facts.get("phoenix") else ["mix", "run", "--no-halt"]

    def dockerfile(self, ctx):
        v = self.facts.get("elixir", "1.18")
        v = v if tuple(map(int, v.split("."))) >= (1, 17) else "1.18"
        assets = "\nRUN mix assets.deploy" if self.facts.get("assets") else ""
        return f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. A mix release on the slim Elixir image, run as a non-root user.
FROM elixir:{v} AS build
ENV MIX_ENV=prod
WORKDIR /src
RUN mix local.hex --force && mix local.rebar --force
COPY . .
RUN mix deps.get --only prod && mix compile{assets}
RUN mix release --overwrite --path /out

FROM elixir:{v}-slim
WORKDIR /app
COPY --from=build /out /app
{NON_ROOT}ENV PORT=8080 PHX_SERVER=true MIX_ENV=prod
EXPOSE 8080
CMD ["/app/bin/{self.app_name}", "start"]
"""

    def ci_steps(self, ctx):
        return """      - uses: erlef/setup-beam@v1
        with:
          elixir-version: "1.18"
          otp-version: "27"
      - run: mix deps.get
      - run: mix compile --warnings-as-errors
      - run: mix test
"""

    def commands(self):
        run = "mix phx.server" if self.facts.get("phoenix") else "mix run --no-halt"
        return {"install": "mix deps.get", "run": run, "test": "mix test"}


# ====================================================================================== Dart
class DartAdapter(ProfileAdapter):
    name = "dart"
    display_name = "Dart"
    languages = frozenset({"Dart"})
    manifests = ("pubspec.yaml",)
    toolchain = ("dart",)
    toolchain_label = "Dart SDK"
    suffixes = (".dart",)
    gitignore_lines = (".dart_tool/", "build/")
    dependabot_ecosystem = "pub"
    test_globs = ("test/**/*_test.dart",)
    server_patterns = (r"\bHttpServer\.bind\b", r"\bshelf_io\.serve\b", r"\bserve\(\s*\w+")
    framework_markers = {"shelf": "shelf", "dart_frog": "Dart Frog", "flutter:": "Flutter"}
    env_template = "(Platform.environment['{name}'] ?? '')"
    port_rules = (
        (
            r"(\bserve\([^)]*?,\s*[^,]+,\s*)(\d{4,5})\b",
            r"\1int.tryParse(Platform.environment['PORT'] ?? '') ?? \2",
        ),
        (
            r"(HttpServer\.bind\([^,]+,\s*)(\d{4,5})\b",
            r"\1int.tryParse(Platform.environment['PORT'] ?? '') ?? \2",
        ),
    )
    install_hint = "Install the Dart SDK (https://dart.dev/get-dart) to verify it locally."

    def is_test(self, rel: str) -> bool:
        return rel.startswith("test/")

    def inspect(self, ctx: PipelineContext) -> None:
        pubspec = read(ctx.repo_dir / "pubspec.yaml")
        flutter = bool(re.search(r"^\s+flutter:\s*$|sdk:\s*flutter", pubspec, re.M))
        bins = (
            sorted(p.name for p in (ctx.repo_dir / "bin").glob("*.dart"))
            if (ctx.repo_dir / "bin").is_dir()
            else []
        )
        entry = "server.dart" if "server.dart" in bins else (bins[0] if bins else "")
        self.app_name = first_match(r"^name:\s*(\S+)", pubspec, slug(ctx.project_name))
        self.facts = {"flutter": flutter, "entry": entry}
        if flutter:
            self.toolchain = ("flutter",)
            self.toolchain_label = "Flutter SDK"

    def detect_service(self, ctx):
        if self.facts.get("flutter"):
            self.frameworks = ["Flutter"]
            return False
        return super().detect_service(ctx)

    def tool_env(self, ctx):
        env = super().tool_env(ctx)
        cache = ctx.cache_dir / "pub"
        cache.mkdir(parents=True, exist_ok=True)
        env.update(
            PUB_CACHE=str(cache), DART_SUPPRESS_ANALYTICS="true", FLUTTER_SUPPRESS_ANALYTICS="true"
        )
        return env

    def _tool(self) -> str:
        return "flutter" if self.facts.get("flutter") else "dart"

    def install_cmd(self, ctx):
        return [self._tool(), "pub", "get"]

    def build_cmd(self, ctx):
        if self.facts.get("flutter"):
            return ["flutter", "build", "web", "--release"]
        entry = self.facts.get("entry")
        return (
            ["sh", "-c", f"mkdir -p .r2p && exec dart compile exe bin/{entry} -o .r2p/app"]
            if entry
            else ["dart", "analyze"]
        )

    def test_cmd(self, ctx):
        budget = ctx.settings.sandbox_total_memory_mb
        # Each test isolate is a separate VM heap: one at a time on small hosts (Render free).
        return [self._tool(), "test", *(["--concurrency=1"] if 0 < budget < 1024 else [])]

    def count_tests(self, output: str):
        m = re.findall(
            r"\+(\d+)(?: ~\d+)?(?: -(\d+))?: (?:All tests passed|Some tests failed)", output
        )
        return (int(m[-1][0]) + int(m[-1][1] or 0), int(m[-1][1] or 0)) if m else None

    def run_cmd(self, ctx):
        entry = self.facts.get("entry")
        return ["dart", "run", f"bin/{entry}"] if entry else None

    def dockerfile(self, ctx):
        if self.facts.get("flutter"):
            return f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. Flutter web build, served by unprivileged nginx on $PORT.
FROM ghcr.io/cirruslabs/flutter:stable AS build
WORKDIR /src
COPY . .
RUN flutter pub get && flutter build web --release

{STATIC_RUNTIME.format(src="/src/build/web")}"""
        entry = self.facts.get("entry") or "main.dart"
        return f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. AOT-compiled binary on an empty base image (the official pattern).
FROM dart:stable AS build
WORKDIR /src
COPY pubspec.* ./
RUN dart pub get
COPY . .
RUN dart pub get --offline && dart compile exe bin/{entry} -o /src/server

FROM scratch
COPY --from=build /runtime/ /
COPY --from=build /src/server /app/server
ENV PORT=8080
EXPOSE 8080
USER 10001:10001
CMD ["/app/server"]
"""

    def ci_steps(self, ctx):
        if self.facts.get("flutter"):
            return """      - uses: subosito/flutter-action@v2
        with:
          channel: stable
      - run: flutter pub get
      - run: flutter test
      - run: flutter build web --release
"""
        return """      - uses: dart-lang/setup-dart@v1
      - run: dart pub get
      - run: dart analyze
      - run: dart test
"""

    def commands(self):
        tool = self._tool()
        entry = self.facts.get("entry")
        run = (
            "flutter run -d chrome" if tool == "flutter" else f"dart run bin/{entry or 'main.dart'}"
        )
        return {"install": f"{tool} pub get", "run": run, "test": f"{tool} test"}


# ===================================================================================== C/C++
class CppAdapter(ProfileAdapter):
    name = "cpp"
    display_name = "C/C++"
    languages = frozenset({"C", "C++"})
    manifests = ("CMakeLists.txt", "Makefile", "makefile", "meson.build")
    toolchain = ("cc",)
    toolchain_label = "C/C++ compiler"
    suffixes = (".c", ".cc", ".cpp", ".cxx", ".h", ".hpp")
    gitignore_lines = ("build/", "*.o")
    dependabot_ecosystem = ""
    test_globs = ("test/**/*.c*", "tests/**/*.c*", "**/test_*.c", "**/*_test.c*")
    server_patterns = (
        r"\blisten\s*\(\s*\w+\s*,\s*\d+\s*\)",
        r'#include\s*[<"](?:httplib\.h|crow\.h|crow_all\.h|drogon/drogon\.h|civetweb\.h|mongoose\.h)',
    )
    env_template = '(getenv("{name}") ? getenv("{name}") : "")'
    port_rules = (
        (r"\bhtons\s*\(\s*(\d{2,5})\s*\)", r'htons(getenv("PORT") ? atoi(getenv("PORT")) : \1)'),
        (
            r'(\.listen\(\s*"[^"]*"\s*,\s*)(\d{2,5})\s*\)',
            r'\1getenv("PORT") ? atoi(getenv("PORT")) : \2)',
        ),
        (r"(\.port\(\s*)(\d{2,5})\s*\)", r'\1getenv("PORT") ? atoi(getenv("PORT")) : \2)'),
    )
    install_hint = "Install gcc/clang, make and CMake to verify it locally."

    def is_test(self, rel: str) -> bool:
        name = Path(rel).name
        return rel.startswith(("test/", "tests/")) or name.startswith("test_") or "_test." in name

    def find_sources(self, root):
        return [
            s for s in super().find_sources(root) if not s.endswith((".h", ".hpp"))
        ] or super().find_sources(root)

    def inspect(self, ctx: PipelineContext) -> None:
        root = ctx.repo_dir
        cmake = read(root / "CMakeLists.txt")
        make = read(root / "Makefile") or read(root / "makefile")
        if cmake:
            system = "cmake"
            exe = first_match(r"add_executable\(\s*([\w.-]+)", cmake)
            tests = bool(re.search(r"\badd_test\s*\(", cmake))
            self.toolchain = ("cmake", "cc")
        elif make:
            system = "make"
            exe = ""
            tests = bool(re.search(r"^(?:test|check)\s*:", make, re.M))
            self.toolchain = ("make", "cc")
        else:
            system = "plain"
            exe = "app"
            tests = False
        mains = [s for s in self.sources if re.search(r"\bint\s+main\s*\(", read(root / s))]
        cpp = any(s.endswith((".cc", ".cpp", ".cxx")) for s in self.sources)
        self.app_name = exe or slug(ctx.project_name)
        self.facts = {
            "build_system": system,
            "executable": exe,
            "mains": len(mains),
            "cpp": cpp,
            "make_tests": tests,
        }
        if system == "plain":
            self.facts["executable"] = "app"
        self.existing_test_cmd = ["tests"] if tests else None

    def has_tests(self, root):
        return bool(self.facts.get("make_tests"))

    def package(self, ctx):
        if self.facts.get("build_system") == "plain" and self.facts.get("mains") == 1:
            sources = " ".join(s for s in self.sources if not s.endswith((".h", ".hpp")))
            lang = "CXX" if self.facts.get("cpp") else "C"
            self.write(
                ctx,
                "CMakeLists.txt",
                f"# Generated by Repo2Prod so the project builds the same way everywhere.\n"
                f"cmake_minimum_required(VERSION 3.16)\nproject({slug(ctx.project_name).replace('-', '_')} LANGUAGES {lang})\n"
                f"add_executable(app {sources})\n",
            )
            self.facts["build_system"] = "cmake"
            self.toolchain = ("cmake", "cc")
        super().package(ctx)

    def build_cmd(self, ctx):
        system = self.facts.get("build_system")
        if system == "cmake" or (ctx.out_dir / "CMakeLists.txt").exists():
            return [
                "sh",
                "-c",
                "cmake -S . -B build -DCMAKE_BUILD_TYPE=Release >/dev/null && cmake --build build -j 2",
            ]
        if system == "make":
            return ["make", "-j", "2"]
        return None

    def test_cmd(self, ctx):
        if self.facts.get("build_system") == "make":
            make = read(ctx.out_dir / "Makefile") or read(ctx.out_dir / "makefile")
            target = "test" if re.search(r"^test\s*:", make, re.M) else "check"
            return ["make", target]
        return ["ctest", "--test-dir", "build", "--output-on-failure"]

    def count_tests(self, output: str):
        # CMake 4 drops the failure count when nothing failed.
        m = re.findall(r"\d+% tests passed(?:, (\d+) tests? failed)? out of (\d+)", output)
        return (int(m[-1][1]), int(m[-1][0] or 0)) if m else None

    def run_cmd(self, ctx):
        exe = self.facts.get("executable")
        if not exe:
            return None
        path = f"build/{exe}" if (ctx.out_dir / "CMakeLists.txt").exists() else f"./{exe}"
        return [path]

    def dockerfile(self, ctx):
        exe = self.facts.get("executable") or "app"
        if (ctx.out_dir / "CMakeLists.txt").exists() or self.facts.get("build_system") == "cmake":
            build = (
                "RUN cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \\\n"
                f' && cmake --build build -j "$(nproc)" \\\n && cp build/{exe} /out-app'
            )
        else:
            build = f'RUN make -j "$(nproc)" && cp {exe} /out-app'
        return f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. Compiled on Debian, run on the matching slim image as a non-root user.
FROM debian:trixie AS build
RUN apt-get update \\
 && apt-get install -y --no-install-recommends build-essential cmake \\
 && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY . .
{build}

FROM debian:trixie-slim
COPY --from=build /out-app /usr/local/bin/{exe}
{NON_ROOT}ENV PORT=8080
EXPOSE 8080
CMD ["/usr/local/bin/{exe}"]
"""

    def ci_steps(self, ctx):
        if (ctx.out_dir / "CMakeLists.txt").exists():
            return """      - run: cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
      - run: cmake --build build -j 2
      - run: ctest --test-dir build --output-on-failure
"""
        steps = "      - run: make -j 2\n"
        if self.facts.get("make_tests"):
            steps += f"      - run: make {self.test_cmd(ctx)[1]}\n"
        return steps

    def commands(self):
        if self.facts.get("build_system") == "make":
            return {"install": "make", "run": f"./{self.app_name}", "test": "make test"}
        return {
            "install": "cmake -S . -B build && cmake --build build",
            "run": f"./build/{self.facts.get('executable') or 'app'}",
            "test": "ctest --test-dir build",
        }


STATIC_RUNTIME = """FROM nginxinc/nginx-unprivileged:stable-alpine
COPY --from=build {src} /usr/share/nginx/html
# nginx fills ${{PORT}} in from the environment when it starts (Render and Cloud Run set it).
COPY <<'EOF' /etc/nginx/templates/default.conf.template
server {{
  listen ${{PORT}};
  root /usr/share/nginx/html;
  location = /health {{ return 200 "ok"; }}
  location / {{ try_files $uri $uri/ /index.html; }}
}}
EOF
ENV PORT=8080
EXPOSE 8080
"""

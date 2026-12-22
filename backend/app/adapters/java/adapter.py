"""Java adapter: Maven, Gradle or plain sources, JUnit 5 golden tests and a JDK-only service.

Plain repos (``.java`` files with no build tool) are moved into the standard Maven layout and
get a pom.xml, the same way the Python adapter moves notebook logic into ``src/``.
"""

from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

import defusedxml.ElementTree as ET

from app.adapters.common.functions import FunctionSpec, Param
from app.adapters.common.jdk import installed_jdks, jdk_env, jdk_env_for_gradle
from app.adapters.common.service import ServiceAdapter
from app.adapters.java import runtime
from app.pipeline.context import GateResult, PipelineContext
from app.sandbox.base import CommandResult, NetworkPolicy

JAVA_TYPES = {
    **dict.fromkeys(
        ["int", "long", "short", "byte", "java.lang.Integer", "java.lang.Long", "java.lang.Short"],
        "int",
    ),
    "java.lang.Byte": "int",
    "double": "float",
    "float": "float",
    "java.lang.Double": "float",
    "java.lang.Float": "float",
    "boolean": "bool",
    "java.lang.Boolean": "bool",
    "java.lang.String": "str",
    "int[]": "int[]",
    "long[]": "int[]",
    "double[]": "float[]",
    "float[]": "float[]",
    "java.lang.String[]": "str[]",
}
BOXED = {
    "int": "Integer",
    "long": "Long",
    "short": "Short",
    "byte": "Byte",
    "double": "Double",
    "float": "Float",
    "boolean": "Boolean",
}
SERVER_CODE = re.compile(
    r"@SpringBootApplication|HttpServer\.create\s*\(|Javalin\.create\s*\(|new\s+ServerSocket\s*\("
)
FRAMEWORKS = {
    "spring-boot": "Spring Boot",
    "io.javalin": "Javalin",
    "io.micronaut": "Micronaut",
    "io.quarkus": "Quarkus",
}
JUNIT = "5.11.4"
SUREFIRE = "3.5.2"
JACOCO = "org.jacoco:jacoco-maven-plugin:0.8.12"
STYLE_CHECK_SKIPS = (
    "rat.skip",
    "checkstyle.skip",
    "spotless.check.skip",
    "pmd.skip",
    "cpd.skip",
    "spotbugs.skip",
    "japicmp.skip",
    "revapi.skip",
    "animal.sniffer.skip",
    "license.skip",
    "maven.javadoc.skip",
)
# The build needs an older JDK than the worker's default (old compiler plugins, forked javac,
# `<source>1.6</source>`, Lombok or Error Prone versions that cannot read JDK 21 class files).
JDK_MISMATCH = re.compile(
    r"class file has wrong version|Unsupported class file major version"
    r"|(?:release|source|target) (?:version )?\S+ (?:is )?not supported"
    r"|Source option \d+ is no longer supported|Target option \d+ is no longer supported"
    r"|invalid (?:target|source) release|NoSuchFieldError: TYPE_?TAG|com\.sun\.tools\.javac"
    r"|IllegalAccessError: class lombok",
    re.I,
)
# A module needs a sibling module's SNAPSHOT that was never built.
SIBLING_MISSING = re.compile(r"Could not (?:resolve|find artifact)[^\n]*-SNAPSHOT", re.I)
MODULE_INSTALL_SKIPS = [
    "--fail-at-end",  # one odd module (a shrinker test, a benchmark) must not stop the rest
    "-Dmaven.test.skip=true",
    "-Dmaven.javadoc.skip=true",
    "-Dmaven.source.skip=true",
    "-Dgpg.skip=true",
    "-Denforcer.skip=true",
    "-Danimal.sniffer.skip=true",
    "-Djapicmp.skip=true",
    "-Dproguard.skip=true",
]
OFFLINE_MISS = re.compile(
    r"offline|Could not resolve|Cannot access|has not been downloaded|Could not find artifact"
    r"|Plugin .* could not be resolved|Non-resolvable",
    re.I,
)


def project_child_close(pom: str, tag: str) -> int | None:
    """Offset of ``</tag>`` for the element that is a direct child of <project>."""
    clean = re.sub(r"<!--.*?-->", lambda m: " " * len(m.group()), pom, flags=re.S)
    depth = 0
    for m in re.finditer(r"<(/?)([A-Za-z][\w.-]*)[^>]*?(/?)>", clean):
        closing, name, selfclosing = m.group(1), m.group(2), m.group(3)
        if selfclosing or name.startswith("?"):
            continue
        if closing:
            depth -= 1
            if depth == 1 and name == tag:
                return m.start()
        else:
            depth += 1
    return None


class JavaAdapter(ServiceAdapter):
    name = "java"
    # Maven and Gradle resolve from the shared cache; the original builds its own target/.
    baseline_links = ()
    display_name = "Java"
    languages = frozenset({"Java"})
    manifests = ("pom.xml", "build.gradle", "build.gradle.kts")
    toolchain = ("java", "javac")

    def tool_env(self, ctx: PipelineContext) -> dict[str, str]:
        # An old Gradle wrapper cannot start on the newest JDK; use one it supports. A Maven
        # build that only works on an older JDK pins one in self.jdk_env (see mvn()).
        return {**super().tool_env(ctx), **jdk_env_for_gradle(ctx.repo_dir), **self.jdk_env}

    toolchain_label = "Java (JDK)"
    suffixes = (".java",)
    skip_markers = (r"@Disabled\b", r"Assumptions\.assume", r"@Ignore\b")
    assert_markers = (r"\bassert[A-Z]\w*\(",)
    gitignore_lines = ("target/", "build/", ".gradle/")
    dependabot_ecosystem = "maven"

    def __init__(self) -> None:
        super().__init__()
        self.build = "plain"  # maven | gradle | plain
        self.classpath = ""
        self.pkg = "service"  # package of the generated service ("" = default package)
        self.spring = False
        self.main_class = ""
        self.moves: dict[str, str] = {}  # plain layout -> Maven layout
        self.jdk_env: dict[str, str] = {}  # older JDK pinned for this build, if it needs one
        self.jdk_tried = False
        self.pinned_jdk: int | None = None

    # ---------------------------------------------------------------- discovery
    def is_test(self, rel: str) -> bool:
        name = Path(rel).name
        return (
            "src/test/" in f"/{rel}"
            or name.endswith(("Test.java", "Tests.java", "IT.java"))
            or "/test/" in f"/{rel}"
        )

    def detect_service(self, ctx: PipelineContext) -> bool:
        root = ctx.repo_dir
        if (root / "pom.xml").exists():
            self.build = "maven"
        elif (root / "build.gradle").exists() or (root / "build.gradle.kts").exists():
            self.build = "gradle"
            self.dependabot_ecosystem = "gradle"
        manifest = " ".join(
            (root / m).read_text(errors="replace") for m in self.manifests if (root / m).exists()
        )
        self.frameworks = [name for key, name in FRAMEWORKS.items() if key in manifest]
        if list(root.glob("src/test/java/**/*.java")):
            self.existing_test_cmd = (
                ["mvn", "test"] if self.build != "gradle" else ["gradle", "test"]
            )
        for rel in self.sources:
            source = (root / rel).read_text(errors="replace")
            if SERVER_CODE.search(source):
                self.service_files.append(rel)
                self.spring = self.spring or "@SpringBootApplication" in source
                if "static void main" in source and not self.main_class:
                    self.main_class = class_name(rel, source)
        return bool(self.service_files)

    def _mvn_base(self, ctx: PipelineContext) -> list[str]:
        repo = self.tool_env(ctx)["R2P_MAVEN_REPO"]
        # The project's own style and licence checks would flag the generated files, which
        # carry no licence header and follow Repo2Prod's style; they are not behaviour.
        skips = [f"-D{name}=true" for name in STYLE_CHECK_SKIPS]
        return ["mvn", "-B", "--no-transfer-progress", f"-Dmaven.repo.local={repo}", *skips]

    def mvn(self, ctx: PipelineContext, args: list[str], timeout: int = 400) -> CommandResult:
        """Run Maven offline first; go online only when something is not in the cache yet."""
        result = self._mvn_once(ctx, args, timeout)
        if result.ok or self.jdk_tried or not JDK_MISMATCH.search(result.stdout + result.stderr):
            return result
        # Retry on each older installed JDK, newest first, and keep the first one that works.
        self.jdk_tried = True
        jdks = installed_jdks()
        for major in sorted((m for m in jdks if m < max(jdks)), reverse=True):
            self.jdk_env = jdk_env(jdks[major])
            retry = self._mvn_once(ctx, args, timeout)
            if retry.ok:
                ctx.notes.append(
                    f"The Maven build needs an older JDK, so it ran on JDK {major}; the "
                    f"Dockerfile and CI use JDK {major} too."
                )
                self.pinned_jdk = major
                return retry
        self.jdk_env = {}
        return result

    def _mvn_once(self, ctx: PipelineContext, args: list[str], timeout: int) -> CommandResult:
        result = self.run(ctx, [*self._mvn_base(ctx), "-o", *args], timeout=timeout)
        if not result.ok and OFFLINE_MISS.search(result.stdout + result.stderr):
            result = self.run(
                ctx, [*self._mvn_base(ctx), *args], timeout=timeout, network=NetworkPolicy.INSTALL
            )
        return result

    def _gradle(self, ctx: PipelineContext) -> list[str]:
        wrapper = ctx.out_dir / "gradlew"
        return ["./gradlew"] if wrapper.exists() else ["gradle"]

    # ------------------------------------------------------------------ install
    def install(self, ctx: PipelineContext, log) -> bool:
        if (
            self.build == "gradle"
            and not shutil.which("gradle")
            and not (ctx.out_dir / "gradlew").exists()
        ):
            self.install_error = (
                "Gradle is not installed on this worker and the repo has no gradlew"
            )
            return False
        if self.build in {"maven", "plain"} and not shutil.which("mvn"):
            self.install_error = "Maven is not installed on this worker"
            return False
        if self.build != "maven":
            return True
        log("Resolving Maven dependencies")
        self.scratch(ctx)
        classpath = ["dependency:build-classpath", "-Dmdep.outputFile=.r2p/cp.txt"]
        result = self.mvn(ctx, classpath, timeout=400)
        pom = (ctx.out_dir / "pom.xml").read_text(errors="replace")
        if (
            not result.ok
            and "<modules>" in pom
            and SIBLING_MISSING.search(result.stdout + result.stderr)
        ):
            # A multi-module build: modules depend on each other's SNAPSHOT jars, which only
            # exist once the reactor has built them. Build and install them (into the job's
            # own Maven cache), then resolve again.
            log("Building the project's modules first (multi-module Maven build)")
            self.mvn(ctx, ["-q", "install", *MODULE_INSTALL_SKIPS], timeout=900)
            result = self.mvn(ctx, classpath, timeout=400)
        if not result.ok:
            self.install_error = result.tail(1500)
            return False
        cp = ctx.out_dir / ".r2p" / "cp.txt"
        self.classpath = cp.read_text().strip() if cp.exists() else ""
        return True

    # --------------------------------------------------------------- introspect
    def _compile_original(self, ctx: PipelineContext, log) -> bool:
        scratch = self.scratch(ctx)
        (scratch / "sources.txt").write_text("\n".join(self.sources) + "\n")
        cp = ["-cp", self.classpath] if self.classpath else []
        result = self.run(
            ctx,
            [
                "javac",
                "-parameters",
                "-encoding",
                "UTF-8",
                "-nowarn",
                "-d",
                ".r2p/classes",
                *cp,
                "@.r2p/sources.txt",
            ],
            timeout=240,
        )
        if not result.ok:
            log("Could not compile the original sources:\n" + result.tail(), level="warning")
            return False
        (scratch / "Json.java").write_text(runtime.JSON_JAVA)
        (scratch / "R2PHarness.java").write_text(runtime.HARNESS_JAVA)
        result = self.run(
            ctx,
            [
                "javac",
                "-nowarn",
                "-d",
                ".r2p/harness",
                "-cp",
                ".r2p/classes",
                ".r2p/Json.java",
                ".r2p/R2PHarness.java",
            ],
            timeout=120,
        )
        if not result.ok:
            log("Could not compile the golden harness:\n" + result.tail(), level="warning")
        return result.ok

    def _harness(self, ctx: PipelineContext, mode: str, infile: str, outfile: str) -> Any:
        cp = ":".join(p for p in (".r2p/harness", ".r2p/classes", self.classpath) if p)
        result = self.run(
            ctx, ["java", "-cp", cp, "R2PHarness", mode, infile, outfile], timeout=180
        )
        data = self.read_json(ctx.out_dir / outfile)
        return data if result.ok else None, result

    def introspect(self, ctx: PipelineContext, log) -> list[FunctionSpec]:
        if not self._compile_original(ctx, log):
            return []
        classes = [
            class_name(rel, (ctx.repo_dir / rel).read_text(errors="replace"))
            for rel in self.sources
            if rel not in self.service_files
        ]
        (ctx.out_dir / ".r2p" / "classes.txt").write_text("\n".join(classes))
        listed, result = self._harness(ctx, "list", ".r2p/classes.txt", ".r2p/methods.json")
        if listed is None:
            log("Could not list Java methods:\n" + result.tail(), level="warning")
            return []
        files = {
            class_name(rel, (ctx.repo_dir / rel).read_text(errors="replace")): rel
            for rel in self.sources
        }
        functions = []
        for item in listed:
            if "error" in item:
                log(f"Skipped {item['class']}: {item['error'][:200]}", level="warning")
                continue
            key = f"{item['class']}:{item['name']}"
            if item["overloaded"]:
                self.excluded[key] = "overloaded methods are not wrapped yet"
                continue
            if item["returns"] == "void":
                self.excluded[key] = "returns nothing (side effects only)"
                continue
            params = [
                Param(p["name"], JAVA_TYPES.get(p["type"], "unsupported")) for p in item["params"]
            ]
            functions.append(
                FunctionSpec(
                    module=item["class"],
                    name=item["name"],
                    params=params,
                    file=files.get(item["class"], ""),
                    doc=javadoc(ctx.repo_dir / files.get(item["class"], ""), item["name"]),
                    extra={"java_types": [p["type"] for p in item["params"]]},
                )
            )
        return functions

    def prepare_recheck(self, ctx: PipelineContext, log) -> bool:
        return self._compile_original(ctx, log)

    def record(self, ctx: PipelineContext, cases: list[dict], log) -> list[dict] | None:
        for i, case in enumerate(cases):
            case["i"] = i
            case["order"] = [p.name for p in self.functions[case["key"]].params]
        (ctx.out_dir / ".r2p" / "cases.json").write_text(json.dumps(cases))
        records, result = self._harness(ctx, "run", ".r2p/cases.json", ".r2p/golden.json")
        if records is None:
            log("Golden recording failed:\n" + result.tail(), level="warning")
            return None
        return [{**cases[r["i"]], **r} for r in records]

    # ----------------------------------------------------------------- refactor
    def env_expr(self, name: str) -> str:
        return f'System.getenv().getOrDefault("{name}", "")'

    def refactor(self, ctx: PipelineContext) -> None:
        super().refactor(ctx)
        if self.build == "plain":
            self._move_to_maven_layout(ctx)

    def _move_to_maven_layout(self, ctx: PipelineContext) -> None:
        log = self._log(ctx, "REFACTORING")
        everything = [
            p.relative_to(ctx.out_dir).as_posix()
            for p in ctx.out_dir.rglob("*.java")
            if not p.relative_to(ctx.out_dir).parts[0].startswith(".")
        ]
        for rel in everything:
            if rel.startswith("src/main/java/") or rel.startswith("src/test/java/"):
                continue
            text = (ctx.out_dir / rel).read_text(errors="replace")
            pkg = package_of(text)
            base = "src/test/java" if self.is_test(rel) else "src/main/java"
            target = f"{base}/{pkg.replace('.', '/') + '/' if pkg else ''}{Path(rel).name}"
            if (ctx.out_dir / target).exists():
                continue
            (ctx.out_dir / target).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(ctx.out_dir / rel, ctx.out_dir / target)
            self.moves[rel] = target
        self.sources = [self.moves.get(s, s) for s in self.sources]
        self.service_files = [self.moves.get(s, s) for s in self.service_files]
        for fn in self.functions:
            fn.file = self.moves.get(fn.file, fn.file)
        if self.moves:
            log(f"Moved {len(self.moves)} Java files into the standard src/main/java layout")
        self.build = "maven"
        self.write(ctx, "pom.xml", pom_xml(ctx.project_name), track=False)

    def fix_port(self, ctx: PipelineContext, log) -> None:
        if self.spring:
            props = ctx.out_dir / "src" / "main" / "resources" / "application.properties"
            yml = ctx.out_dir / "src" / "main" / "resources" / "application.yml"
            text = props.read_text() if props.exists() else ""
            if "server.port" not in text and not (yml.exists() and "port:" in yml.read_text()):
                props.parent.mkdir(parents=True, exist_ok=True)
                props.write_text(
                    text
                    + ("\n" if text and not text.endswith("\n") else "")
                    + "server.port=${PORT:8080}\n"
                )
                log("Spring Boot now listens on $PORT (server.port=${PORT:8080})")
            return
        for rel in self.service_files:
            path = ctx.out_dir / rel
            text = path.read_text()
            new = re.sub(
                r"new\s+InetSocketAddress\(\s*(\d{2,5})\s*\)",
                r'new InetSocketAddress(Integer.parseInt(System.getenv().getOrDefault("PORT", "\1")))',
                text,
            )
            if new != text:
                path.write_text(new)
                self.generated.append(rel)
                log(f"{rel}: the port now comes from the PORT environment variable")

    # ------------------------------------------------------------------ package
    def _choose_package(self) -> None:
        if any("." not in fn.module for fn in self.functions):
            self.pkg = ""  # classes in the default package can only be called from there
        elif any(fn.module.startswith("service.") for fn in self.functions):
            self.pkg = "repo2prod.service"

    def _java_dir(self, base: str) -> str:
        return f"src/{base}/java" + (f"/{self.pkg.replace('.', '/')}" if self.pkg else "")

    def _header(self) -> str:
        return f"package {self.pkg};\n\n" if self.pkg else ""

    def _ref(self, fn: FunctionSpec) -> str:
        return fn.module if self.pkg else fn.module.rsplit(".", 1)[-1]

    def write_service(self, ctx: PipelineContext) -> None:
        self._choose_package()
        main = self._java_dir("main")
        self.write(ctx, f"{main}/Json.java", self._header() + runtime.JSON_JAVA)
        routes = []
        for fn in self.endpoints:
            args = [
                f'({cast_type(t)}) Json.convert(Json.arg(b, "{p.name}"), {class_literal(t)})'
                for p, t in zip(fn.params, fn.extra["java_types"], strict=True)
            ]
            joined = "".join(f"\n                {a}," for a in args).rstrip(",")
            routes.append(
                f'        ROUTES.put("{fn.route}", b -> {self._ref(fn)}.{fn.name}({joined}));'
            )
        text = runtime.API_SERVER_JAVA.replace("__PACKAGE__", self._header()).replace(
            "__ROUTES__", "\n".join(routes)
        )
        self.write(ctx, f"{main}/ApiServer.java", text)

    def _service_main(self) -> str:
        return f"{self.pkg}.ApiServer" if self.pkg else "ApiServer"

    def package(self, ctx: PipelineContext) -> None:
        if self.build == "maven":
            self._ensure_junit_in_pom(ctx)
        elif self.build == "gradle":
            self._ensure_junit_in_gradle(ctx)
        super().package(ctx)

    def _ensure_junit_in_pom(self, ctx: PipelineContext) -> None:
        path = ctx.out_dir / "pom.xml"
        text = path.read_text()
        if "junit-jupiter" not in text:
            dep = (
                "    <dependency>\n      <groupId>org.junit.jupiter</groupId>\n"
                f"      <artifactId>junit-jupiter</artifactId>\n      <version>{JUNIT}</version>\n"
                "      <scope>test</scope>\n    </dependency>\n"
            )
            idx = project_child_close(text, "dependencies")
            if idx is not None:
                # the project's own <dependencies>, not a plugin's, a profile's or
                # dependencyManagement's
                text = text[:idx] + dep + "  " + text[idx:]
            else:
                text = text.replace(
                    "</project>", f"  <dependencies>\n{dep}  </dependencies>\n</project>"
                )
        if "maven-surefire-plugin" not in text:
            plugin = (
                "      <plugin>\n        <artifactId>maven-surefire-plugin</artifactId>\n"
                f"        <version>{SUREFIRE}</version>\n      </plugin>\n"
            )
            if "<plugins>" in text and "<pluginManagement>" not in text:
                text = text.replace("<plugins>\n", "<plugins>\n" + plugin, 1)
            elif "<build>" not in text:
                text = text.replace(
                    "</project>",
                    f"  <build>\n    <plugins>\n{plugin}    </plugins>\n  </build>\n</project>",
                )
        if text != path.read_text():
            path.write_text(text)

    def _ensure_junit_in_gradle(self, ctx: PipelineContext) -> None:
        kts = (ctx.out_dir / "build.gradle.kts").exists()
        path = ctx.out_dir / ("build.gradle.kts" if kts else "build.gradle")
        text = path.read_text()
        if "junit-jupiter" in text:
            return
        if kts:
            text += (
                "\n// Added by Repo2Prod for the generated JUnit 5 tests\ndependencies {\n"
                f'    testImplementation("org.junit.jupiter:junit-jupiter:{JUNIT}")\n'
                '    testRuntimeOnly("org.junit.platform:junit-platform-launcher")\n}\n\n'
                "tasks.test {\n    useJUnitPlatform()\n}\n"
            )
        else:
            text += (
                "\n// Added by Repo2Prod for the generated JUnit 5 tests\ndependencies {\n"
                f"    testImplementation 'org.junit.jupiter:junit-jupiter:{JUNIT}'\n"
                "    testRuntimeOnly 'org.junit.platform:junit-platform-launcher'\n}\n\n"
                "test {\n    useJUnitPlatform()\n}\n"
            )
        path.write_text(text)

    def deploy_files(self, ctx: PipelineContext) -> dict[str, str]:
        jdk = self.pinned_jdk or 21
        if self.build == "gradle":
            build_stage = (
                "FROM gradle:8-jdk21 AS build\nWORKDIR /src\nCOPY . .\n"
                "RUN gradle build -x test --no-daemon -q\n"
            )
            if self.spring:
                copy = "COPY --from=build /src/build/libs/ /tmp/libs/\nRUN cp $(ls /tmp/libs/*.jar | grep -v plain | head -1) /app/app.jar\n"
                cmd = '["java", "-jar", "/app/app.jar"]'
            else:
                copy = "COPY --from=build /src/build/classes/java/main /app/classes\n"
                cmd = json.dumps(["java", "-cp", "/app/classes", self._main()])
            ci_steps = (
                "      - uses: gradle/actions/setup-gradle@v4\n"
                "      - name: Test\n        run: "
                + ("./gradlew test" if (ctx.repo_dir / "gradlew").exists() else "gradle test")
            )
        else:
            # The whole project goes in: plugins such as license or API checks read files
            # outside src/. The project's own quality checks run in CI, not in the image build.
            skips = " ".join(
                f"-D{name}=true" for name in (*STYLE_CHECK_SKIPS, "gpg.skip", "enforcer.skip")
            )
            pom = ctx.out_dir / "pom.xml"
            multi = pom.exists() and "<modules>" in pom.read_text(errors="replace")
            if multi:
                # A multi-module build: install every module so siblings resolve each other,
                # then put all module jars and their runtime dependencies on one classpath.
                # One module that cannot build (a shrinker test, a benchmark) must not stop
                # the image; the classpath check below fails it if nothing usable was built.
                module_skips = " ".join(MODULE_INSTALL_SKIPS)
                build_stage = (
                    f"FROM maven:3.9-eclipse-temurin-{jdk} AS build\nWORKDIR /src\nCOPY . .\n"
                    "# Tests run in CI; the image only needs the compiled modules.\n"
                    f"RUN mkdir -p /out/lib \\\n && (mvn -B -q install {module_skips} {skips} || true) \\\n"
                    " && (mvn -B -q dependency:copy-dependencies -DincludeScope=runtime "
                    f"-DoutputDirectory=/out/lib --fail-at-end {skips} || true) \\\n"
                    " && find . -path '*/target/*.jar' -not -path '*/lib/*' "
                    "-not -name '*-sources.jar' -not -name '*-javadoc.jar' -not -name '*-tests.jar' "
                    "-not -name 'original-*' -exec cp {} /out/lib/ \\; \\\n"
                    " && ls /out/lib/*.jar >/dev/null\n"
                )
                if self.spring:
                    copy = (
                        "COPY --from=build /out/lib /tmp/lib\n"
                        "RUN cp $(ls -S /tmp/lib/*.jar | head -1) /app/app.jar && rm -rf /tmp/lib\n"
                    )
                    cmd = '["java", "-jar", "/app/app.jar"]'
                else:
                    copy = "COPY --from=build /out/lib /app/lib\n"
                    cmd = json.dumps(["java", "-cp", "/app/lib/*", self._main()])
            else:
                build_stage = (
                    f"FROM maven:3.9-eclipse-temurin-{jdk} AS build\nWORKDIR /src\nCOPY . .\n"
                    "# Tests run in CI; the image only needs the compiled classes.\n"
                    f"RUN mvn -B -q package -DskipTests {skips} \\\n"
                    " && mvn -B -q dependency:copy-dependencies -DincludeScope=runtime "
                    f"-DoutputDirectory=target/lib {skips} \\\n"
                    " && mkdir -p target/lib\n"
                )
                if self.spring:
                    copy = "COPY --from=build /src/target/*.jar /app/app.jar\n"
                    cmd = '["java", "-jar", "/app/app.jar"]'
                else:
                    copy = (
                        "COPY --from=build /src/target/classes /app/classes\n"
                        "COPY --from=build /src/target/lib /app/lib\n"
                    )
                    cmd = json.dumps(["java", "-cp", "/app/classes:/app/lib/*", self._main()])
            ci_steps = "      - name: Test\n        run: mvn -B verify"
        dockerfile = f"""# syntax=docker/dockerfile:1
# Generated by Repo2Prod. Built with the JDK, run on a slim JRE as a non-root user.
{build_stage}
FROM eclipse-temurin:{jdk}-jre
RUN useradd --system --uid 10001 app && mkdir -p /app
{copy}USER app
ENV PORT=8080
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s \\
  CMD bash -c 'exec 3<>/dev/tcp/127.0.0.1/$PORT' || exit 1
CMD {cmd}
"""
        cache = "gradle" if self.build == "gradle" else "maven"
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
      - uses: actions/setup-java@v5
        with:
          distribution: temurin
          java-version: {jdk}
          cache: {cache}
{ci_steps}
"""
        return {
            "Dockerfile": dockerfile,
            ".dockerignore": ".git\ntarget\nbuild\n.gradle\n.env\n",
            ".github/workflows/ci.yml": ci,
        }

    def _main(self) -> str:
        return self._service_main() if self.mode == "library" else (self.main_class or "Main")

    def health_path(self) -> str:
        return "/health" if self.mode == "library" else "/"

    # -------------------------------------------------------------------- tests
    def write_tests(self, ctx: PipelineContext) -> dict[str, int]:
        if self.mode == "service":
            self._choose_package()
        test_dir = self._java_dir("test")
        written: dict[str, int] = {}
        if self.mode == "service" and any(fn.golden for fn in self.functions):
            self.write(ctx, f"{test_dir}/Json.java", self._header() + runtime.JSON_JAVA)
        golden = [fn for fn in self.functions if fn.golden]
        if golden:
            methods, count = [], 0
            for fn in golden:
                simple = fn.module.rsplit(".", 1)[-1]
                for n, g in enumerate(fn.golden, 1):
                    call = self._call(fn, g["args"])
                    name = f"{simple}_{fn.name}_{n}"
                    if g.get("ok"):
                        expected = json.dumps(json.dumps(g["result"]))
                        methods.append(
                            f"    @Test\n    void {name}() {{\n        assertClose({call}, {expected});\n    }}\n"
                        )
                    else:
                        methods.append(
                            f"    @Test\n    void {name}_throws() {{\n"
                            f"        assertThrows(Throwable.class, () -> {call});\n    }}\n"
                        )
                    count += 1
            text = runtime.GOLDEN_TEST_JAVA.replace("__PACKAGE__", self._header()).replace(
                "__TESTS__", "\n".join(methods)
            )
            written[self.write(ctx, f"{test_dir}/Repo2ProdGoldenTest.java", text)] = count
        if self.mode == "library":
            text, count = self._api_test()
            written[self.write(ctx, f"{test_dir}/ApiServerTest.java", text)] = count
        return written

    def _call(self, fn: FunctionSpec, args: dict) -> str:
        values = [
            java_literal(args[p.name], t)
            for p, t in zip(fn.params, fn.extra["java_types"], strict=True)
        ]
        return f"{self._ref(fn)}.{fn.name}({', '.join(values)})"

    def _api_test(self) -> tuple[str, int]:
        tests = []
        first = next((fn for fn in self.endpoints if fn.passing_golden), None)
        count = 2
        if first is not None:
            tests.append(
                "    @Test\n    void invalidJsonIs400() throws IOException {\n"
                f'        assertEquals(400, call("POST", "{first.route}", "{{not json").status);\n    }}\n'
            )
            count += 1
        for fn in self.endpoints:
            if not fn.passing_golden:
                continue
            g = fn.passing_golden[0]
            body = json.dumps(json.dumps(g["args"]))
            expected = json.dumps(json.dumps(g["result"]))
            simple = fn.module.rsplit(".", 1)[-1]
            tests.append(
                f"    @Test\n    void {simple}_{fn.name}_matchesOriginal() throws IOException {{\n"
                f'        Response r = call("POST", "{fn.route}", {body});\n'
                "        assertEquals(200, r.status, r.body);\n"
                '        Object result = ((Map<?, ?>) Json.parse(r.body)).get("result");\n'
                f"        assertTrue(Json.close(result, Json.parse({expected})), r.body);\n    }}\n"
            )
            count += 1
        text = runtime.API_TEST_JAVA.replace("__PACKAGE__", self._header()).replace(
            "__TESTS__", "\n".join(tests)
        )
        return text, count

    # -------------------------------------------------------------------- gates
    def language_gates(self, ctx: PipelineContext) -> list[GateResult]:
        start = time.monotonic()
        if self.build == "gradle":
            build = self.run(
                ctx,
                [*self._gradle(ctx), "compileJava", "--no-daemon", "-q"],
                timeout=400,
                network=NetworkPolicy.INSTALL,
            )
        else:
            build = self.mvn(ctx, ["-q", "compile"], timeout=400)
        gates = [
            GateResult(
                "build",
                f"Builds ({'gradle' if self.build == 'gradle' else 'mvn'} compile)",
                build.ok,
                "Compiles" if build.ok else "Compilation failed",
                build.tail(3000),
                duration_s=round(time.monotonic() - start, 2),
            )
        ]
        gates.append(self._gate_tests(ctx))
        return gates

    def _gate_tests(self, ctx: PipelineContext) -> GateResult:
        start = time.monotonic()
        if self.build == "gradle":
            result = self.run(
                ctx,
                [*self._gradle(ctx), "test", "--no-daemon", "--continue"],
                timeout=500,
                network=NetworkPolicy.INSTALL,
            )
            reports = ctx.out_dir / "build" / "test-results" / "test"
        else:
            for stale in ("surefire-reports", "site/jacoco"):
                shutil.rmtree(ctx.out_dir / "target" / stale, ignore_errors=True)
            # A project that already wires JaCoCo gets its own agent during `test`; a second
            # one would fail to start.
            pom = ctx.out_dir / "pom.xml"
            own_jacoco = pom.exists() and "jacoco-maven-plugin" in pom.read_text(errors="replace")

            # A multi-module build runs to `package`: a module's tests may need a sibling's
            # finished jar (gson's JPMS tests need the modular jar), not just its classes.
            multi = pom.exists() and "<modules>" in pom.read_text(errors="replace")
            extra = [a for a in MODULE_INSTALL_SKIPS if "test" not in a] if multi else []

            def mvn_test(agent: bool) -> CommandResult:
                return self.mvn(
                    ctx,
                    [
                        *([f"{JACOCO}:prepare-agent"] if agent else []),
                        "package" if multi else "test",
                        f"{JACOCO}:report",
                        "-Dmaven.test.failure.ignore=true",
                        *extra,
                    ],
                    timeout=900 if multi else 500,
                )

            result = mvn_test(not own_jacoco)
            if not own_jacoco and "duplicate class definition for java.lang.$JaCoCo" in (
                result.stdout + result.stderr
            ):  # JaCoCo came from a parent POM
                result = mvn_test(False)
            reports = ctx.out_dir / "target" / "surefire-reports"
        tests = failures = golden_failed = generated_failed = 0
        found = sorted(reports.glob("TEST-*.xml"))
        if not found and self.build != "gradle":  # multi-module: one report folder per module
            found = sorted(ctx.out_dir.glob("*/target/surefire-reports/TEST-*.xml"))
        for report in found:
            try:
                root = ET.parse(report).getroot()
            except ET.ParseError:
                continue
            for case in root.iter("testcase"):
                tests += 1
                bad = any(child.tag in {"failure", "error"} for child in case)
                failures += bad
                if bad and "Repo2Prod" in case.get("classname", ""):
                    generated_failed += 1
                if bad and case.get("classname", "").endswith("Repo2ProdGoldenTest"):
                    golden_failed += 1
        coverage = None
        csv = ctx.out_dir / "target" / "site" / "jacoco" / "jacoco.csv"
        if csv.exists():
            missed = covered = 0
            for line in csv.read_text().splitlines()[1:]:
                cols = line.split(",")
                if len(cols) > 8:
                    missed += int(cols[7])
                    covered += int(cols[8])
            if missed + covered:
                coverage = 100 * covered / (missed + covered)
        # The project's own tests can fail without Repo2Prod (they need the internet, a newer
        # JDK default, a display): the same command on the untouched original tells.
        baseline = None
        if self.build == "maven":
            baseline = [*self._mvn_base(ctx), "-o", "test", "-Dsurefire.printSummary=true"]
        elif self.build == "gradle":
            baseline = [*self._gradle(ctx), "test", "--no-daemon", "--offline", "--continue"]
        return self.tests_gate(
            ctx,
            result,
            tests,
            failures,
            sum(len(fn.golden) for fn in self.functions),
            golden_failed,
            coverage,
            start,
            own_failures=failures - generated_failed,
            baseline_cmd=baseline,
            baseline_evidence=r"Tests run:.*(?:Failures|Errors): [1-9]|tests completed, \d+ failed",
        )

    def boot_spec(self, ctx: PipelineContext) -> dict[str, Any] | None:
        classes = "build/classes/java/main" if self.build == "gradle" else "target/classes"
        if not (ctx.out_dir / classes).exists():
            return None
        if self.mode == "library":
            return {"cmd": ["java", "-cp", classes, self._service_main()], "wait": 45}
        if self.spring and self.build == "maven":
            package = self.mvn(ctx, ["-q", "package", "-DskipTests"], timeout=400)
            jars = sorted((ctx.out_dir / "target").glob("*.jar"), key=lambda p: p.stat().st_size)
            if not package.ok or not jars:
                return None
            return {"cmd": ["java", "-jar", str(jars[-1])], "lenient": True, "wait": 90}
        if self.main_class:
            cp = ":".join(p for p in (classes, self.classpath) if p)
            return {"cmd": ["java", "-cp", cp, self.main_class], "lenient": True, "wait": 45}
        return None

    def commands(self) -> dict[str, str]:
        if self.build == "gradle":
            return {"install": "gradle build -x test", "run": "gradle run", "test": "gradle test"}
        run = f"mvn -q compile && java -cp target/classes {self._main()}"
        if self.spring:
            run = "mvn spring-boot:run"
        return {"install": "mvn -q dependency:go-offline", "run": run, "test": "mvn verify"}

    def layout(self) -> list[tuple[str, str]]:
        rows = []
        if self.mode == "library":
            rows.append(
                (
                    f"{self._java_dir('main')}/ApiServer.java",
                    "HTTP service (JDK HttpServer, no deps)",
                )
            )
        rows += [
            (
                f"{self._java_dir('test')}/",
                "JUnit 5 tests; Repo2ProdGoldenTest records original behaviour",
            ),
            ("Dockerfile, render.yaml", "JRE image and free Render deploy"),
        ]
        return rows


# ============================================================================ helpers
def package_of(source: str) -> str:
    m = re.search(r"^\s*package\s+([\w.]+)\s*;", source, re.M)
    return m.group(1) if m else ""


def class_name(rel: str, source: str) -> str:
    pkg = package_of(source)
    stem = Path(rel).stem
    return f"{pkg}.{stem}" if pkg else stem


def javadoc(path: Path, method: str) -> str:
    if not path.is_file():
        return ""
    m = re.search(
        rf"/\*\*((?:(?!\*/).)*)\*/\s*(?:@\w+\s*)*public\s+static\s+[\w<>\[\], ?]+\s+{re.escape(method)}\s*\(",
        path.read_text(errors="replace"),
        re.S,
    )
    if not m:
        return ""
    lines = [re.sub(r"^\s*\*\s?", "", line).strip() for line in m.group(1).splitlines()]
    return " ".join(line for line in lines if line and not line.startswith("@"))[:300]


def simple_type(java_type: str) -> str:
    return java_type.replace("java.lang.", "")


def cast_type(java_type: str) -> str:
    t = simple_type(java_type)
    return BOXED.get(t, t)


def class_literal(java_type: str) -> str:
    return f"{simple_type(java_type)}.class"


def java_literal(value: Any, java_type: str) -> str:
    t = simple_type(java_type)
    if t.endswith("[]"):
        component = t[:-2]
        return f"new {component}[]{{{', '.join(java_literal(v, component) for v in value)}}}"
    base = t.lower() if t not in BOXED.values() else {v: k for k, v in BOXED.items()}[t]
    if base in {"int"}:
        return str(int(value))
    if base == "long":
        return f"{int(value)}L"
    if base in {"short", "byte"}:
        return f"({base}) {int(value)}"
    if base == "double":
        return repr(float(value))
    if base == "float":
        return f"{float(value)!r}f"
    if base == "boolean":
        return "true" if value else "false"
    return json.dumps(value)


def pom_xml(name: str) -> str:
    artifact = re.sub(r"[^a-z0-9-]", "-", name.lower()).strip("-") or "app"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- Generated by Repo2Prod. -->
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">
  <modelVersion>4.0.0</modelVersion>
  <groupId>app</groupId>
  <artifactId>{artifact}</artifactId>
  <version>1.0.0</version>
  <packaging>jar</packaging>

  <properties>
    <maven.compiler.release>21</maven.compiler.release>
    <maven.compiler.parameters>true</maven.compiler.parameters>
    <project.build.sourceEncoding>UTF-8</project.build.sourceEncoding>
  </properties>

  <dependencies>
    <dependency>
      <groupId>org.junit.jupiter</groupId>
      <artifactId>junit-jupiter</artifactId>
      <version>{JUNIT}</version>
      <scope>test</scope>
    </dependency>
  </dependencies>

  <build>
    <plugins>
      <plugin>
        <artifactId>maven-surefire-plugin</artifactId>
        <version>{SUREFIRE}</version>
      </plugin>
    </plugins>
  </build>
</project>
"""

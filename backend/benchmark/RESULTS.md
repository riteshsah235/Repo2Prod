# Real-repo benchmark

102 public repositories, pinned in `benchmark/repos.txt`, run through the full pipeline in the production sandbox. READY means every gate passed and the pull request would open ready for review; DRAFT means Repo2Prod finished but at least one gate failed, so the PR would open as a draft that says which. A language is stable when at least 80% of its repos are READY and none crash.

## Summary (v0.9.1)

v0.9.0 re-ran the languages in the **live site's own sandbox mode**: the basic tier (no namespaces, as on Render) with `SANDBOX_BASIC_SOCKETS=true`, one job at a time (2026-12-22/23). Java comes from GitHub's runners (v0.8.6), because the benchmark machine is rate-limited by Maven Central. Kotlin, Elixir, C#, Swift and Scala were measured in v0.9.1 by the in-image benchmark on GitHub's runners (same basic tier, sockets allowed, one job at a time). Their drafts: kotlinx-cli (dead JetBrains Space plugin repository), Scrutor (crashes inside .NET's Microsoft.Testing.Platform runner), PathKit (its own tests fail), scopt and quicklens (cross-builds for Scala.js and Scala Native; Native needs clang, which the image does not carry).

| Language | Repos | READY | DRAFT | Crashed | Pass rate | Status |
|---|---|---|---|---|---|---|
| Python | 16 | 14 | 2 | 0 | 88% | stable |
| JavaScript / TypeScript | 12 | 11 | 1 | 0 | 92% | stable |
| Go | 8 | 8 | 0 | 0 | 100% | stable |
| Rust | 4 | 4 | 0 | 0 | 100% | stable |
| Ruby | 5 | 5 | 0 | 0 | 100% | stable |
| PHP | 13 | 12 | 1 | 0 | 92% | stable |
| Java | 12 | 10 | 2 | 0 | 83% | stable |
| Mixed | 5 | 4 | 1 | 0 | 80% | **stable (new in v0.9.0)** |
| Dart | 4 | 4 | 0 | 0 | 100% | **stable (new in v0.9.0)** |
| C/C++ | 4 | 4 | 0 | 0 | 100% | **stable (new in v0.9.0)** |
| Kotlin | 6 | 5 | 1 | 0 | 83% | **stable (v0.9.1)** |
| Elixir | 4 | 4 | 0 | 0 | 100% | **stable (v0.9.1)** |
| C# | 4 | 3 | 1 | 0 | 75% | build |
| Swift | 3 | 2 | 1 | 0 | 67% | build |
| Scala | 2 | 0 | 2 | 0 | 0% | build |

With sockets blocked in the basic tier (`SANDBOX_BASIC_SOCKETS=false`), JavaScript and Go library runs open as drafts, because their generated service tests start a local server: expressjs/cors, lukeed/dequal and joho/godotenv were DRAFT without it and READY with it.

Under Render's free-plan limits (`SANDBOX_TOTAL_MEMORY_MB=300`, 128 processes) a sample of Python, JavaScript, Go, Ruby, PHP, C and mixed repositories stayed READY; Rust (dtolnay/itoa, dtolnay/anyhow) and Dart (dart-lang/path, google/quiver-dart) stopped at the memory limit even one crate or test file at a time.

No repository crashed in the final runs.

### Not ready on GitHub's runners, and why

| Repo | Language | Failing gates | Why |
|---|---|---|---|
| [square/javapoet](https://github.com/square/javapoet) | Java | build | its Error Prone compiler setup needs the javac of JDK 9 (`cannot access java.io.IOException` on every newer JDK) |
| [jhy/jsoup](https://github.com/jhy/jsoup) | Java | tests | 2646 of 2650 tests pass; the 4 failures look like network tests (the runner's sandbox has no hardware network interface); on the benchmark machine they count as already failing and it is READY |
| [Kotlin/kotlinx-cli](https://github.com/Kotlin/kotlinx-cli) | Kotlin | tests, docker | its build plugin comes from JetBrains Space, which no longer serves it |
| [tiangolo/full-stack-fastapi-template](https://github.com/tiangolo/full-stack-fastapi-template) | Mixed | pytest, existing tests | the backend's tests import the built frontend (`backend/app/frontend`), and the frontend's Playwright tests need the backend running |

## Every repo: Java, Kotlin, PHP and mixed (benchmark machine, before the runner pass)

| Repo | Language | Result | Failing gates | Time | Why |
|---|---|---|---|---|---|
| [square/javapoet](https://github.com/square/javapoet) | Java | READY |  | 92.5s |  |
| [skyscreamer/JSONassert](https://github.com/skyscreamer/JSONassert) | Java | READY |  | 69.3s |  |
| [FasterXML/jackson-annotations](https://github.com/FasterXML/jackson-annotations) | Java | DRAFT | tests | 6.6s | needs a SNAPSHOT parent POM from central.sonatype.com, which the benchmark machine's network blocks (allowed in the product's allowlist) |
| [apache/commons-cli](https://github.com/apache/commons-cli) | Java | READY |  | 95.0s |  |
| [spring-projects/spring-petclinic](https://github.com/spring-projects/spring-petclinic) | Java | READY |  | 203.1s |  |
| [google/compile-testing](https://github.com/google/compile-testing) | Java | READY |  | 83.7s |  |
| [michaelbull/kotlin-result](https://github.com/michaelbull/kotlin-result) | Kotlin | DRAFT | tests | 452.5s | Kotlin Multiplatform; since v0.8.0 only the JVM target is built, but its convention plugin still downloads the Kotlin/Native compiler from download.jetbrains.com, which the benchmark machine's network blocks (allowed in the product's allowlist) |
| [Kotlin/kotlinx-cli](https://github.com/Kotlin/kotlinx-cli) | Kotlin | DRAFT | tests | 57.5s | its build plugin comes from JetBrains Space (maven.pkg.jetbrains.space), which no longer serves it (v0.6.0 runs its Gradle 7.6 on JDK 17, which got past the earlier JDK 21 failure) |
| [vlucas/phpdotenv](https://github.com/vlucas/phpdotenv) | PHP | READY |  | 554.5s |  |
| [symfony/polyfill-ctype](https://github.com/symfony/polyfill-ctype) | PHP | READY |  | 3.7s |  |
| [php-fig/log](https://github.com/php-fig/log) | PHP | READY |  | 2.6s |  |
| [slimphp/Slim-Skeleton](https://github.com/slimphp/Slim-Skeleton) | PHP | DRAFT | tests | 501.7s | phpstan/phpstan ships only as a zip from GitHub's API (no git source to fall back to), and the benchmark machine's proxy refuses those downloads; GitHub's own runners have no such block |
| [jhy/jsoup](https://github.com/jhy/jsoup) | Java | READY |  | 121.9s |  |
| [apache/commons-text](https://github.com/apache/commons-text) | Java | READY |  | 228.2s |  |
| [apache/commons-codec](https://github.com/apache/commons-codec) | Java | READY |  | 145.7s |  |
| [apache/commons-csv](https://github.com/apache/commons-csv) | Java | READY |  | 115.7s |  |
| [heroku/java-getting-started](https://github.com/heroku/java-getting-started) | Java | READY |  | 80.9s |  |
| [michaelbull/kotlin-retry](https://github.com/michaelbull/kotlin-retry) | Kotlin | READY |  | 218.7s |  |
| [square/kotlinpoet](https://github.com/square/kotlinpoet) | Kotlin | READY |  | 308.2s |  |
| [guzzle/psr7](https://github.com/guzzle/psr7) | PHP | DRAFT | tests | 499.8s | same phpstan download block as Slim-Skeleton |
| [nikic/FastRoute](https://github.com/nikic/FastRoute) | PHP | DRAFT | tests | 567.8s | same phpstan download block as Slim-Skeleton |
| [webmozarts/assert](https://github.com/webmozarts/assert) | PHP | READY |  | 3.4s |  |
| [doctrine/inflector](https://github.com/doctrine/inflector) | PHP | DRAFT | tests | 468.8s | same phpstan download block as Slim-Skeleton |
| [doctrine/lexer](https://github.com/doctrine/lexer) | PHP | DRAFT | tests | 487.5s | same phpstan download block as Slim-Skeleton |
| [egulias/EmailValidator](https://github.com/egulias/EmailValidator) | PHP | DRAFT | tests | 611.1s | same phpstan download block as Slim-Skeleton |
| [schmittjoh/php-option](https://github.com/schmittjoh/php-option) | PHP | READY |  | 532.3s |  |
| [vlucas/valitron](https://github.com/vlucas/valitron) | PHP | DRAFT | phpunit | 546.9s | same phpstan download block as Slim-Skeleton |
| [heroku/php-getting-started](https://github.com/heroku/php-getting-started) | PHP | DRAFT | tests | 2.4s | its lock file needs PHP 8.4 and the benchmark machine has 8.3 (the image has 8.4); v0.8.0 now installs anyway and lets the tests decide |
| [Shashwatology/Tayo](https://github.com/Shashwatology/Tayo) | Mixed: Python + JS/TS | READY |  | 338.2s |  |
| [testdrivenio/fastapi-react](https://github.com/testdrivenio/fastapi-react) | JavaScript / TypeScript | READY |  | 3.7s |  |

## Every repo: Python, JavaScript / TypeScript, Go, Rust and Ruby (v0.5.0)

| Repo | Language | Result | Failing gates | Time | Why |
|---|---|---|---|---|---|
| [un33k/python-slugify](https://github.com/un33k/python-slugify) | Python + Jupyter | READY |  | 8.8s |  |
| [pallets/itsdangerous](https://github.com/pallets/itsdangerous) | Python + Jupyter | READY |  | 7.6s |  |
| [python-humanize/humanize](https://github.com/python-humanize/humanize) | Python + Jupyter | DRAFT | pytest, boot | 11.1s | `_version.py` is generated by hatch-vcs at build time, so the source tree does not import without a build step |
| [sloria/environs](https://github.com/sloria/environs) | Python + Jupyter | READY |  | 16.5s |  |
| [jd/tenacity](https://github.com/jd/tenacity) | Python + Jupyter | READY |  | 20.0s |  |
| [carpedm20/emoji](https://github.com/carpedm20/emoji) | Python + Jupyter | READY |  | 13.7s |  |
| [jpadilla/pyjwt](https://github.com/jpadilla/pyjwt) | Python + Jupyter | READY |  | 7.6s |  |
| [pytest-dev/pluggy](https://github.com/pytest-dev/pluggy) | Python + Jupyter | READY |  | 7.4s |  |
| [theskumar/python-dotenv](https://github.com/theskumar/python-dotenv) | Python + Jupyter | READY |  | 15.4s |  |
| [tartley/colorama](https://github.com/tartley/colorama) | Python + Jupyter | READY |  | 7.4s |  |
| [pallets/markupsafe](https://github.com/pallets/markupsafe) | Python + Jupyter | READY |  | 9.2s |  |
| [hynek/structlog](https://github.com/hynek/structlog) | Python + Jupyter | DRAFT | pytest, boot | 49.6s | since FastAPI 0.165-0.167 (December 2026) the generated service fails at startup inside FastAPI's built-in OpenTelemetry logging, only next to structlog's own code; v0.4.0 hits the same, under investigation |
| [karpathy/micrograd](https://github.com/karpathy/micrograd) | Python + Jupyter | READY |  | 13.4s |  |
| [jakevdp/sklearn_tutorial](https://github.com/jakevdp/sklearn_tutorial) | Python + Jupyter | DRAFT | pytest, boot | 29.4s | 2013 Python 2 notebooks; the scikit-learn APIs they use no longer exist on Python 3.11+ |
| [miguelgrinberg/REST-tutorial](https://github.com/miguelgrinberg/REST-tutorial) | Python + Jupyter | READY |  | 6.9s |  |
| [heroku/python-getting-started](https://github.com/heroku/python-getting-started) | Python + Jupyter | READY |  | 8.0s |  |
| [sindresorhus/slugify](https://github.com/sindresorhus/slugify) | JavaScript / TypeScript | READY |  | 17.7s |  |
| [sindresorhus/p-limit](https://github.com/sindresorhus/p-limit) | JavaScript / TypeScript | READY |  | 77.4s |  |
| [sindresorhus/escape-string-regexp](https://github.com/sindresorhus/escape-string-regexp) | JavaScript / TypeScript | READY |  | 30.2s |  |
| [lukeed/clsx](https://github.com/lukeed/clsx) | JavaScript / TypeScript | READY |  | 4.3s |  |
| [lukeed/kleur](https://github.com/lukeed/kleur) | JavaScript / TypeScript | READY |  | 3.4s |  |
| [ai/nanoid](https://github.com/ai/nanoid) | JavaScript / TypeScript | DRAFT | tests, existing_tests, boot | 65.0s | the project's `oxlint` step crashes under the sandbox's per-process memory limit (it reserves large memory pools) |
| [jonschlinkert/is-number](https://github.com/jonschlinkert/is-number) | JavaScript / TypeScript | READY |  | 57.5s |  |
| [expressjs/cors](https://github.com/expressjs/cors) | JavaScript / TypeScript | READY |  | 13.9s |  |
| [chalk/chalk](https://github.com/chalk/chalk) | JavaScript / TypeScript | READY |  | 27.4s |  |
| [developit/mitt](https://github.com/developit/mitt) | JavaScript / TypeScript | READY |  | 38.7s |  |
| [lukeed/dequal](https://github.com/lukeed/dequal) | JavaScript / TypeScript | READY |  | 4.2s |  |
| [heroku/node-js-getting-started](https://github.com/heroku/node-js-getting-started) | JavaScript / TypeScript | READY |  | 8.9s |  |
| [google/uuid](https://github.com/google/uuid) | Go | READY |  | 31.5s |  |
| [pkg/errors](https://github.com/pkg/errors) | Go | READY |  | 29.7s |  |
| [fatih/color](https://github.com/fatih/color) | Go | READY |  | 37.3s |  |
| [joho/godotenv](https://github.com/joho/godotenv) | Go | READY |  | 26.5s |  |
| [gorilla/mux](https://github.com/gorilla/mux) | Go | READY |  | 31.1s |  |
| [rs/xid](https://github.com/rs/xid) | Go | READY |  | 26.5s |  |
| [spf13/cast](https://github.com/spf13/cast) | Go | READY |  | 27.9s |  |
| [heroku/go-getting-started](https://github.com/heroku/go-getting-started) | Go | READY |  | 52.7s |  |
| [dtolnay/itoa](https://github.com/dtolnay/itoa) | Rust | READY |  | 28.5s |  |
| [seanmonstar/num_cpus](https://github.com/seanmonstar/num_cpus) | Rust | READY |  | 8.4s |  |
| [dtolnay/anyhow](https://github.com/dtolnay/anyhow) | Rust | READY |  | 21.3s |  |
| [rust-lang-nursery/lazy-static.rs](https://github.com/rust-lang-nursery/lazy-static.rs) | Rust | READY |  | 15.2s |  |
| [dry-rb/dry-inflector](https://github.com/dry-rb/dry-inflector) | Ruby | READY |  | 31.0s |  |
| [piotrmurach/tty-color](https://github.com/piotrmurach/tty-color) | Ruby | READY |  | 15.1s |  |
| [jnunemaker/crack](https://github.com/jnunemaker/crack) | Ruby | READY |  | 11.8s |  |
| [rack/rack-test](https://github.com/rack/rack-test) | Ruby | READY |  | 4.3s |  |
| [ruby/ostruct](https://github.com/ruby/ostruct) | Ruby | READY |  | 5.0s |  |

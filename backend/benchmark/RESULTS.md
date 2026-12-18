# Real-repo benchmark

43 public repositories, pinned in `benchmark/repos.txt`, run through the full pipeline in the production sandbox. READY means every gate passed and the pull request would open ready for review; DRAFT means Repo2Prod finished but at least one gate failed, so the PR would open as a draft that says which. A language is stable when at least 80% of its repos are READY and none crash.

| Language | Repos | READY | DRAFT | Crashed | Pass rate | Median time | Status |
|---|---|---|---|---|---|---|---|
| JavaScript / TypeScript | 12 | 11 | 1 | 0 | 92% | 29s | stable |
| Java | 12 | 10 | 2 | 0 | 83% | 105s | stable |
| Kotlin | 4 | 2 | 2 | 0 | 50% | 263s | beta |
| PHP | 13 | 5 | 8 | 0 | 38% | 500s | beta |
| Mixed | 2 | 2 | 0 | 0 | 100% | 171s | stable |

## Every repo

| Repo | Language | Result | Failing gates | Time | Why |
|---|---|---|---|---|---|
| [sindresorhus/slugify](https://github.com/sindresorhus/slugify) | JavaScript / TypeScript | READY |  | 25.9s |  |
| [sindresorhus/p-limit](https://github.com/sindresorhus/p-limit) | JavaScript / TypeScript | READY |  | 85.8s |  |
| [sindresorhus/escape-string-regexp](https://github.com/sindresorhus/escape-string-regexp) | JavaScript / TypeScript | READY |  | 40.7s |  |
| [lukeed/clsx](https://github.com/lukeed/clsx) | JavaScript / TypeScript | READY |  | 6.5s |  |
| [lukeed/kleur](https://github.com/lukeed/kleur) | JavaScript / TypeScript | READY |  | 5.6s |  |
| [ai/nanoid](https://github.com/ai/nanoid) | JavaScript / TypeScript | DRAFT | tests, existing_tests, boot | 74.0s | the project's `oxlint` step crashes under the sandbox's per-process memory limit (it reserves large memory pools) |
| [jonschlinkert/is-number](https://github.com/jonschlinkert/is-number) | JavaScript / TypeScript | READY |  | 60.3s |  |
| [expressjs/cors](https://github.com/expressjs/cors) | JavaScript / TypeScript | READY |  | 18.1s |  |
| [chalk/chalk](https://github.com/chalk/chalk) | JavaScript / TypeScript | READY |  | 31.6s |  |
| [developit/mitt](https://github.com/developit/mitt) | JavaScript / TypeScript | READY |  | 55.3s |  |
| [lukeed/dequal](https://github.com/lukeed/dequal) | JavaScript / TypeScript | READY |  | 6.2s |  |
| [heroku/node-js-getting-started](https://github.com/heroku/node-js-getting-started) | JavaScript / TypeScript | READY |  | 10.4s |  |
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
| [google/gson](https://github.com/google/gson) | Java | DRAFT | tests | 145.4s | multi-module build; all 5011 tests pass, but the R8 shrinker test module needs dl.google.com, which the benchmark machine's network blocks (allowed in the product's allowlist) |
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

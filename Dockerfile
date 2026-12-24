# One image for the whole app: the Vue build is served by FastAPI, and the job worker runs
# inside the API process (EMBEDDED_WORKER=true), so it fits a single free Render service.

ARG WITH_DOTNET=true
ARG WITH_SWIFT=true

# ---- 1. Build the frontend -------------------------------------------------------------
FROM node:24-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- 2. .NET SDKs for C# (adds ~1.2 GB; leave them out with --build-arg WITH_DOTNET=false) ----
# Without them, C# repos still get a Dockerfile and CI, and open as a draft "verified in CI".
# .NET 11 builds net11.0 projects; the .NET 10 SDK serves repos whose global.json pins it.
FROM mcr.microsoft.com/dotnet/sdk:10.0 AS dotnet10
FROM mcr.microsoft.com/dotnet/sdk:11.0 AS dotnet-true
COPY --from=dotnet10 /usr/share/dotnet/sdk /usr/share/dotnet/sdk
COPY --from=dotnet10 /usr/share/dotnet/sdk-manifests /usr/share/dotnet/sdk-manifests
COPY --from=dotnet10 /usr/share/dotnet/shared /usr/share/dotnet/shared
COPY --from=dotnet10 /usr/share/dotnet/packs /usr/share/dotnet/packs
COPY --from=dotnet10 /usr/share/dotnet/templates /usr/share/dotnet/templates
RUN dotnet --list-sdks
FROM busybox:stable AS dotnet-false
RUN mkdir -p /usr/share/dotnet
FROM dotnet-${WITH_DOTNET} AS dotnet

# ---- 3. Python runtime -----------------------------------------------------------------
FROM python:3.13-slim AS runtime
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /uvx /usr/local/bin/

# git for cloning; compilers, CMake, Ruby, PHP and Erlang/OTP for the C/C++, Rust, Ruby,
# PHP and Elixir adapters.
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates build-essential cmake \
      ruby ruby-dev ruby-bundler libyaml-dev libffi-dev libssl-dev zlib1g-dev php-cli php-mbstring php-xml php-curl php-zip unzip \
      erlang-nox erlang-dev \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --create-home --home-dir /var/lib/sandbox --shell /usr/sbin/nologin sandbox

# Toolchains for the JavaScript / TypeScript, Go, Java, Kotlin, Rust and PHP adapters. Each is
# copied from its official image, so versions match the Dockerfiles Repo2Prod generates.
COPY --from=node:24-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:24-slim /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
COPY --from=golang:1.27 /usr/local/go /usr/local/go
COPY --from=eclipse-temurin:21-jdk /opt/java/openjdk /opt/java/openjdk
# Older Gradle wrappers (before 8.5) cannot run on JDK 21; jobs pick this one for them.
COPY --from=eclipse-temurin:17-jdk /opt/java/openjdk /opt/java/jdk-17
# Builds that only compile on an older JDK (old compiler plugins, Error Prone, Lombok, Java 8
# Gradle toolchains) fall back to these; see app/adapters/common/jdk.py.
COPY --from=eclipse-temurin:11-jdk /opt/java/openjdk /opt/java/jdk-11
COPY --from=eclipse-temurin:8-jdk /opt/java/openjdk /opt/java/jdk-8
COPY --from=maven:3-eclipse-temurin-21 /usr/share/maven /usr/share/maven
COPY --from=gradle:8-jdk21 /opt/gradle /opt/gradle
COPY --from=rust:1-slim-trixie /usr/local/rustup /usr/local/rustup
COPY --from=rust:1-slim-trixie /usr/local/cargo/bin /usr/local/cargo/bin
COPY --from=composer:2 /usr/bin/composer /usr/local/bin/composer
COPY --from=dotnet /usr/share/dotnet /usr/share/dotnet
# Dart SDK for Dart packages and servers (Flutter apps still get a draft verified in CI).
COPY --from=dart:stable /usr/lib/dart /usr/lib/dart
# Elixir 1.20 (Debian's 1.18 refuses to build when the sandbox blocks loopback sockets).
ADD https://github.com/elixir-lang/elixir/releases/download/v1.20.2/elixir-otp-27.zip /tmp/elixir.zip
# sbt launcher for Scala; it downloads the sbt and Scala versions each build asks for.
ADD https://github.com/sbt/sbt/releases/download/v1.11.7/sbt-1.11.7.tgz /tmp/sbt.tgz
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
 && ln -s /usr/share/maven/bin/mvn /usr/local/bin/mvn \
 && ln -s /opt/gradle/bin/gradle /usr/local/bin/gradle \
 && ln -s /usr/lib/dart/bin/dart /usr/local/bin/dart \
 && tar -xzf /tmp/sbt.tgz -C /opt && rm /tmp/sbt.tgz && ln -s /opt/sbt/bin/sbt /usr/local/bin/sbt \
 && mkdir /opt/elixir && unzip -q /tmp/elixir.zip -d /opt/elixir && rm /tmp/elixir.zip \
 && for t in elixir elixirc iex mix; do ln -s /opt/elixir/bin/$t /usr/local/bin/$t; done \
 && if [ -x /usr/share/dotnet/dotnet ]; then ln -s /usr/share/dotnet/dotnet /usr/local/bin/dotnet; fi

# Swift toolchain from swift.org (about 1 GB after pruning the debugger and IDE parts; leave
# it out with --build-arg WITH_SWIFT=false, and Swift repos open as a draft "verified in CI").
ARG WITH_SWIFT
ARG SWIFT_VERSION=6.4.4
RUN if [ "$WITH_SWIFT" = "true" ]; then \
      apt-get update \
   && apt-get install -y --no-install-recommends binutils-gold libcurl4-openssl-dev libxml2-dev \
        libedit2 libsqlite3-0 libncurses6 zlib1g-dev pkg-config tzdata \
   && rm -rf /var/lib/apt/lists/* \
   && arch="$(dpkg --print-architecture | sed 's/amd64//; s/arm64/-aarch64/')" \
   && url="https://download.swift.org/swift-${SWIFT_VERSION}-release/debian12${arch}/swift-${SWIFT_VERSION}-RELEASE/swift-${SWIFT_VERSION}-RELEASE-debian12${arch}.tar.gz" \
   && python3 -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], '/tmp/swift.tgz')" "$url" \
   && mkdir -p /opt/swift && tar -xzf /tmp/swift.tgz -C /opt/swift --strip-components=1 && rm /tmp/swift.tgz \
   && cd /opt/swift/usr && rm -rf bin/lldb* bin/sourcekit-lsp bin/docc lib/liblldb* lib/python3* lib/sourcekitd* share/doc share/docc share/man \
   && ln -s /opt/swift/usr/bin/swift /usr/local/bin/swift \
   && swift --version; \
    fi

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    JAVA_HOME=/opt/java/openjdk \
    RUSTUP_HOME=/usr/local/rustup \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 \
    PATH=/opt/venv/bin:/usr/local/go/bin:/opt/java/openjdk/bin:/usr/local/cargo/bin:$PATH \
    PYTHONUNBUFFERED=1

# The slim Rust image has no rustfmt or clippy; the Rust adapter's format gate needs rustfmt.
RUN rustup component add rustfmt clippy && cargo fmt --version

WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --extra postgres --extra github-app --extra llm

COPY backend/ ./
COPY --from=web /web/dist /app/static
COPY deploy/entrypoint.sh /usr/local/bin/entrypoint.sh

# The server runs as root only so that it can drop every sandboxed command to the
# unprivileged "sandbox" user (see app/sandbox/local.py). User code never runs as root.
ENV ENVIRONMENT=production \
    STATIC_DIR=/app/static \
    DATA_DIR=/data \
    DATABASE_URL=sqlite:////data/db/repo2prod.db \
    SANDBOX_BACKEND=local \
    SANDBOX_RUN_AS_USER=sandbox \
    EMBEDDED_WORKER=true \
    PORT=8000

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/v1/health',timeout=4)"
ENTRYPOINT ["entrypoint.sh"]
CMD ["api"]

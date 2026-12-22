"""Egress proxy for sandboxed installs: HTTPS CONNECT to package registries only.

It listens on a Unix socket that the sandbox launcher relays to 127.0.0.1 inside the job's
private network namespace. TLS is tunnelled, never inspected. When the server itself sits
behind a proxy (HTTPS_PROXY), tunnels are chained through it; its credentials never enter
the sandbox.
"""

from __future__ import annotations

import base64
import contextlib
import logging
import os
import select
import socket
import socketserver
import threading
from pathlib import Path
from urllib.parse import unquote, urlsplit

logger = logging.getLogger(__name__)

# Package registries and the hosts they redirect downloads to. A leading "." matches subdomains.
DEFAULT_ALLOWLIST = (
    # Python
    "pypi.org",
    "releases.astral.sh",  # uv: standalone Python builds for projects that need a newer one
    "files.pythonhosted.org",
    # JavaScript / TypeScript
    "registry.npmjs.org",
    "registry.yarnpkg.com",
    # Go
    "proxy.golang.org",
    "sum.golang.org",
    "storage.googleapis.com",
    # Java / Kotlin / Scala
    "repo.maven.apache.org",
    "repo1.maven.org",
    "central.sonatype.com",
    "s01.oss.sonatype.org",
    "oss.sonatype.org",
    ".gradle.org",
    "maven.google.com",  # Android and Google build tools (R8, AGP)
    "dl.google.com",
    "repo.scala-sbt.org",
    "api.foojay.io",  # Gradle toolchain downloads (the JDKs themselves come from github.com)
    "download.jetbrains.com",  # Kotlin/Native compilers for multiplatform builds
    "download-cdn.jetbrains.com",
    "cache-redirector.jetbrains.com",
    "scala.jfrog.io",
    # Rust
    "crates.io",
    "index.crates.io",
    "static.crates.io",
    # Ruby
    "rubygems.org",
    "index.rubygems.org",
    "rubygems.global.ssl.fastly.net",
    # PHP (Composer downloads dist zips from GitHub)
    "repo.packagist.org",
    "packagist.org",
    "api.github.com",
    "codeload.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",  # Gradle wrapper distributions
    "raw.githubusercontent.com",
    # .NET, Elixir, Dart, Swift
    "api.nuget.org",
    "globalcdn.nuget.org",
    "hex.pm",
    "repo.hex.pm",
    "builds.hex.pm",
    "pub.dev",
    "pub.dartlang.org",
)


def host_allowed(host: str, allowlist: tuple[str, ...] | list[str]) -> bool:
    host = host.lower().rstrip(".")
    for entry in allowlist:
        entry = entry.lower().strip()
        if not entry:
            continue
        if entry.startswith("."):
            if host.endswith(entry) or host == entry[1:]:
                return True
        elif host == entry:
            return True
    return False


def _pump(a: socket.socket, b: socket.socket) -> None:
    try:
        while True:
            ready, _, _ = select.select([a, b], [], [], 300)
            if not ready:
                return
            for src in ready:
                data = src.recv(65536)
                if not data:
                    return
                (b if src is a else a).sendall(data)
    except OSError:
        return


def _read_head(sock: socket.socket, limit: int = 16384) -> bytes:
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            break
        data += chunk
        if len(data) > limit:
            break
    return data


class _Handler(socketserver.BaseRequestHandler):
    server: EgressServer

    def handle(self) -> None:
        client: socket.socket = self.request
        client.settimeout(30)
        head = _read_head(client)
        line = head.split(b"\r\n", 1)[0].decode("latin-1", "replace")
        parts = line.split()
        if len(parts) < 2 or parts[0].upper() != "CONNECT":
            self._deny(client, 405, "only HTTPS (CONNECT) is allowed")
            return
        host, _, port_text = parts[1].rpartition(":")
        host = host.strip("[]")
        if not port_text.isdigit() or int(port_text) != 443:
            self._deny(client, 403, "only port 443 is allowed")
            return
        if not host_allowed(host, self.server.allowlist):
            self.server.denied.add(host)
            self._deny(client, 403, f"{host} is not a package registry on the allowlist")
            return
        try:
            upstream = self.server.open_tunnel(host, 443)
        except OSError as exc:
            self._deny(client, 502, f"could not reach {host}: {exc}")
            return
        client.settimeout(None)
        upstream.settimeout(None)
        client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        try:
            _pump(client, upstream)
        finally:
            upstream.close()

    @staticmethod
    def _deny(client: socket.socket, code: int, why: str) -> None:
        body = f"Repo2Prod sandbox: {why}\n".encode()
        reason = {403: "Forbidden", 405: "Method Not Allowed", 502: "Bad Gateway"}[code]
        with contextlib.suppress(OSError):
            client.sendall(
                f"HTTP/1.1 {code} {reason}\r\nContent-Length: {len(body)}\r\n"
                f"Connection: close\r\n\r\n".encode()
                + body
            )


class EgressServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def __init__(self, path: str, allowlist: list[str], upstream: str | None) -> None:
        self.allowlist = allowlist
        self.upstream = urlsplit(upstream) if upstream else None
        self.denied: set[str] = set()
        super().__init__(path, _Handler)

    def open_tunnel(self, host: str, port: int) -> socket.socket:
        if self.upstream is None or not self.upstream.hostname:
            return socket.create_connection((host, port), timeout=20)
        up = self.upstream
        sock = socket.create_connection((up.hostname, up.port or 80), timeout=20)
        headers = f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n"
        if up.username:
            cred = f"{unquote(up.username)}:{unquote(up.password or '')}"
            headers += f"Proxy-Authorization: Basic {base64.b64encode(cred.encode()).decode()}\r\n"
        sock.sendall((headers + "\r\n").encode())
        reply = _read_head(sock)
        status = reply.split(b"\r\n", 1)[0].split()
        if len(status) < 2 or status[1] != b"200":
            sock.close()
            raise OSError(f"upstream proxy refused ({b' '.join(status[1:]).decode()})")
        return sock


_lock = threading.Lock()
_server: EgressServer | None = None


def ensure_egress(run_dir: Path, allowlist: list[str]) -> Path:
    """Start the process-wide egress proxy once. Returns the directory holding egress.sock."""
    global _server
    with _lock:
        sock_path = run_dir / "egress.sock"
        if _server is not None and sock_path.exists():
            return run_dir
        run_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(run_dir, 0o711)  # noqa: S103 - sandbox users may only traverse
        if sock_path.exists():
            sock_path.unlink()
        upstream = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
        _server = EgressServer(str(sock_path), allowlist, upstream)
        os.chmod(sock_path, 0o666)  # noqa: S103  # nosec B103 - the sandbox user connects here
        threading.Thread(target=_server.serve_forever, name="r2p-egress", daemon=True).start()
        logger.info("sandbox egress proxy on %s (%d allowed hosts)", sock_path, len(allowlist))
        return run_dir


def denied_hosts() -> list[str]:
    return sorted(_server.denied) if _server else []

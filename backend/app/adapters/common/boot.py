"""Boot check run inside the sandbox: start the service on a free port and call it."""

from __future__ import annotations

from app.pipeline.context import GateResult, PipelineContext

BOOT_SCRIPT = r"""
import json, os, socket, subprocess, sys, time, urllib.error, urllib.request

spec = json.load(open(sys.argv[1]))
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
sock = socket.socket(); sock.bind(("127.0.0.1", 0)); port = sock.getsockname()[1]; sock.close()
env = dict(os.environ, PORT=str(port), HOST="127.0.0.1", **spec.get("env", {}))
cmd = spec["cmd"] + ([str(port)] if spec.get("port_arg") else [])
proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        start_new_session=True)


def call(path, body=None):
    data = None if body is None else body.encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="GET" if body is None else "POST")
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status, resp.read().decode(errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(errors="replace")


ok, detail = False, f"service did not answer within {spec.get('wait', 30)}s"
deadline = time.time() + spec.get("wait", 30)
health = spec.get("health", "/health")
while time.time() < deadline:
    if proc.poll() is not None:
        detail = "service exited during startup"
        break
    try:
        status, text = call(health)
    except Exception:
        time.sleep(0.3)
        continue
    if spec.get("lenient"):
        # An existing service: any non-5xx answer on the health path or / means it is up.
        if status >= 400 and health != "/":
            status, text = call("/")
            health = "/"
        ok = status < 500
    else:
        try:
            ok = status == 200 and json.loads(text).get("status") == "ok"
        except ValueError:
            ok = False
    detail = f"GET {health} -> {status}"
    break
probe = spec.get("probe")
if ok and probe:
    try:
        status, _ = call(probe["path"], json.dumps(probe["body"]))
        ok = status == 200
        detail += f"; POST {probe['path']} -> {status}"
    except Exception as exc:
        ok, detail = False, f"POST {probe['path']} failed: {exc}"
try:
    os.killpg(proc.pid, 15)
except Exception:
    proc.terminate()
try:
    out = proc.communicate(timeout=5)[0].decode(errors="replace")
except Exception:
    try:
        os.killpg(proc.pid, 9)
    except Exception:
        proc.kill()
    out = ""
print(detail)
print(out[-3000:])
sys.exit(0 if ok else 1)
"""


def boot_unavailable(ctx: PipelineContext) -> GateResult | None:
    """A skipped boot gate when the sandbox cannot open sockets at all, else None.

    Hosts without a private network namespace (Render's free plan) run commands with IP
    sockets blocked, so nothing can listen on a port. Say so instead of blaming the code.
    """
    if getattr(ctx.sandbox, "has_loopback", True):
        return None
    return GateResult(
        "boot",
        "Service boots",
        True,
        "Not checked on this worker: its sandbox blocks network sockets",
        "This host has no private network namespace, so the sandbox blocks every IP socket "
        "and no service can listen on a port. Run the service locally, or use a worker with "
        "namespaces (docs/WORKER.md), to check it.",
        skipped=True,
    )

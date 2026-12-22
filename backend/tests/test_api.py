import hashlib
import hmac
import json

from app import events
from app.db import session_scope
from app.models import Job, JobStatus


def _create(client, auth, url="https://github.com/octocat/hello-world", key="key-00000001"):
    return client.post(
        "/api/v1/jobs", json={"repo_url": url}, headers={**auth, "Idempotency-Key": key}
    )


def test_health_meta_and_security_headers(client):
    r = client.get("/api/v1/health")
    assert r.json()["status"] == "ok"
    assert r.headers["x-content-type-options"] == "nosniff"
    meta = client.get("/api/v1/meta").json()
    assert meta["languages"][0]["status"] == "stable"
    assert {"JavaScript / TypeScript", "Go", "Java"} <= {lang["name"] for lang in meta["languages"]}
    assert meta["features"]["llm"] is False


def test_jobs_require_auth(client):
    assert client.get("/api/v1/jobs").status_code == 401
    bad = client.get("/api/v1/jobs", headers={"Authorization": "Bearer r2p_nope"})
    assert bad.status_code == 401


def test_create_job_is_idempotent(client, auth):
    first = _create(client, auth)
    assert first.status_code == 201
    body = first.json()
    assert body["status"] == "QUEUED" and body["repo_full_name"] == "octocat/hello-world"
    again = _create(client, auth)
    assert again.status_code == 200 and again.json()["id"] == body["id"]


def test_idempotency_key_is_required(client, auth):
    r = client.post("/api/v1/jobs", json={"repo_url": "https://github.com/a/b"}, headers=auth)
    assert r.status_code == 422


def test_invalid_urls_are_rejected(client, auth, monkeypatch):
    monkeypatch.setenv("ALLOW_LOCAL_REPOS", "false")
    from app import config

    config.get_settings.cache_clear()
    for url in (
        "https://gitlab.com/a/b",
        "http://github.com/a/b",
        "https://github.com/a/b/../../x",
        "file:///etc",
        "https://github.com/a",
    ):
        r = _create(client, auth, url=url, key="k-" + hashlib.md5(url.encode()).hexdigest())  # noqa: S324
        assert r.status_code == 422, url


def test_concurrency_limit_and_cancel(client, auth):
    job_id = _create(client, auth).json()["id"]
    assert _create(client, auth, key="key-00000002").status_code == 429
    r = client.post(f"/api/v1/jobs/{job_id}/cancel", headers=auth)
    assert r.json()["status"] == "CANCELLED"
    assert client.post(f"/api/v1/jobs/{job_id}/cancel", headers=auth).status_code == 409
    rerun = client.post(f"/api/v1/jobs/{job_id}/rerun", headers=auth)
    assert rerun.status_code == 201 and rerun.json()["rerun_of"] == job_id


def test_users_cannot_see_each_others_jobs(client, auth):
    job_id = _create(client, auth).json()["id"]
    other = {"Authorization": "Bearer " + client.post("/api/v1/auth/guest").json()["token"]}
    assert client.get(f"/api/v1/jobs/{job_id}", headers=other).status_code == 404
    assert client.get("/api/v1/jobs", headers=other).json() == []
    assert len(client.get("/api/v1/jobs", headers=auth).json()) == 1


def test_sse_replays_after_last_event_id(client, auth):
    job_id = _create(client, auth).json()["id"]
    for i in range(3):
        events.emit(job_id, "CLONING", f"line {i}")
    with session_scope() as s:
        s.get(Job, job_id).status = JobStatus.COMPLETED
    events.emit(job_id, "COMPLETED", "done", kind="done")
    headers = {**auth, "Last-Event-ID": "2"}
    with client.stream("GET", f"/api/v1/jobs/{job_id}/events", headers=headers) as resp:
        text = "".join(resp.iter_text())
    ids = [int(line[4:]) for line in text.splitlines() if line.startswith("id: ")]
    assert ids == [3, 4, 5]
    assert "event: end" in text


def test_guest_signup_rate_limit(client):
    codes = [client.post("/api/v1/auth/guest").status_code for _ in range(25)]
    assert 429 in codes


def test_webhook_requires_valid_signature(client, monkeypatch):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "s3cret")
    from app import config

    config.get_settings.cache_clear()
    body = json.dumps({"action": "created"}).encode()
    sig = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    ok = client.post(
        "/api/v1/webhooks/github",
        content=body,
        headers={"X-GitHub-Event": "installation", "X-Hub-Signature-256": sig},
    )
    assert ok.json() == {"acknowledged": True, "handled": True}
    bad = client.post(
        "/api/v1/webhooks/github",
        content=body,
        headers={"X-GitHub-Event": "installation", "X-Hub-Signature-256": "sha256=00"},
    )
    assert bad.status_code == 401


def test_badge_is_public_svg(client, auth):
    job_id = _create(client, auth).json()["id"]
    r = client.get(f"/api/v1/badge/{job_id}.svg")
    assert r.headers["content-type"].startswith("image/svg+xml") and b"repo2prod" in r.content


def test_db_sessions_commit_before_the_response_is_sent():
    """A request-scoped session commits after the response, so a client that uses a fresh
    guest token at once can get a 401. Every route must use the function scope."""
    from fastapi.routing import APIRoute

    from app.api import auth, jobs, mcp, meta, webhooks
    from app.db import get_db

    def walk(dependant):
        for dep in dependant.dependencies:
            yield dep
            yield from walk(dep)

    checked = 0
    routes = [r for m in (auth, jobs, mcp, meta, webhooks) for r in m.router.routes]
    for route in routes:
        if isinstance(route, APIRoute):
            for dep in walk(route.dependant):
                if dep.call is get_db:
                    assert dep.scope == "function", route.path
                    checked += 1
    assert checked


def test_downloads_come_from_the_database(client, auth):
    """The worker may run on another machine, so the API serves artifacts from Postgres."""
    from app.pipeline.publisher import save_artifact

    job_id = _create(client, auth, key="key-artifacts").json()["id"]
    assert client.get(f"/api/v1/jobs/{job_id}/diff", headers=auth).status_code == 404
    save_artifact(job_id, "changes.patch", b"diff --git a/x b/x\n")
    save_artifact(job_id, "repo.zip", b"PK\x05\x06" + b"\0" * 18)
    diff = client.get(f"/api/v1/jobs/{job_id}/diff", headers=auth)
    assert diff.status_code == 200 and diff.json()["patch"].startswith("diff --git")
    patch = client.get(f"/api/v1/jobs/{job_id}/artifacts/patch", headers=auth)
    assert patch.status_code == 200 and "attachment" in patch.headers["content-disposition"]
    zipped = client.get(f"/api/v1/jobs/{job_id}/artifacts/zip", headers=auth)
    assert zipped.content.startswith(b"PK")
    assert client.get(f"/api/v1/jobs/{job_id}/artifacts/nope", headers=auth).status_code == 404


def test_hashed_assets_are_cached_and_pages_revalidate(tmp_path, isolated_settings):
    from fastapi.testclient import TestClient

    from app.main import create_app

    (tmp_path / "web" / "assets").mkdir(parents=True)
    (tmp_path / "web" / "index.html").write_text("<!doctype html><div id=app></div>")
    (tmp_path / "web" / "assets" / "index-abc123.js").write_text("console.log(1)")
    isolated_settings.static_dir = str(tmp_path / "web")
    with TestClient(create_app(isolated_settings, start_worker=False)) as c:
        asset = c.get("/assets/index-abc123.js")
        assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert c.get("/runs").headers["cache-control"] == "no-cache"
        assert c.get("/api/v1/health").headers["cache-control"] == "no-store"


def test_migrations_run_in_process(tmp_path, isolated_settings, monkeypatch):
    import sqlalchemy as sa

    from app import config, db
    from app.db import get_engine, run_migrations

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/fresh.db")
    config.get_settings.cache_clear()
    db.reset_engine()
    run_migrations()
    with get_engine().connect() as conn:
        assert conn.execute(sa.text("select version_num from alembic_version")).scalar()

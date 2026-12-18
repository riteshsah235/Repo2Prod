"""Sign in with GitHub, PR comment re-runs, the MCP server and per-repository badges."""

import hashlib
import hmac
import json
from urllib.parse import parse_qs, urlparse

import pytest

from app import config
from app.api import auth as auth_api
from app.db import session_scope
from app.models import Job, JobOutcome, JobStatus, User


def _create(client, headers, url="https://github.com/octocat/hello-world", key="key-int-0001"):
    return client.post(
        "/api/v1/jobs", json={"repo_url": url}, headers={**headers, "Idempotency-Key": key}
    )


def _finish(job_id, outcome=JobOutcome.READY):
    with session_scope() as db:
        job = db.get(Job, job_id)
        job.status = JobStatus.COMPLETED if outcome == JobOutcome.READY else JobStatus.NEEDS_REVIEW
        job.outcome = outcome
        job.gates = [{"label": "Tests", "passed": True, "skipped": False, "summary": "3/3"}]


# ---------------------------------------------------------------- Sign in with GitHub


@pytest.fixture
def signin(monkeypatch):
    monkeypatch.setenv("GITHUB_CLIENT_ID", "Iv1.test")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "shh")
    monkeypatch.setenv("PUBLIC_URL", "https://r2p.example")
    config.get_settings.cache_clear()
    identity = {"value": (4242, "octo")}
    monkeypatch.setattr(auth_api, "github_identity", lambda code, uri: identity["value"])
    return identity


def _sign_in(client, headers):
    start = client.post("/api/v1/auth/github/start", headers=headers)
    assert start.status_code == 200
    query = parse_qs(urlparse(start.json()["url"]).query)
    assert query["redirect_uri"] == ["https://r2p.example/api/v1/auth/github/callback"]
    return client.get(
        "/api/v1/auth/github/callback",
        params={"code": "abc", "state": query["state"][0]},
        follow_redirects=False,
    )


def test_github_signin_is_off_until_configured(client, auth):
    assert client.post("/api/v1/auth/github/start", headers=auth).status_code == 404
    assert client.get("/api/v1/meta").json()["features"]["github_signin"] is False
    assert client.get("/api/v1/auth/me", headers=auth).json()["github_signin"] is False


def test_github_signin_links_the_guest_and_raises_the_limit(client, auth, signin):
    before = client.get("/api/v1/auth/me", headers=auth).json()
    done = _sign_in(client, auth)
    assert done.status_code == 303 and done.headers["location"].endswith("/runs?signin=ok")
    me = client.get("/api/v1/auth/me", headers=auth).json()
    assert me["github_login"] == "octo" and me["user_id"] == before["user_id"]
    assert me["daily_limit"] > before["daily_limit"]


def test_signing_in_from_a_second_browser_merges_runs(client, signin):
    first = {"Authorization": "Bearer " + client.post("/api/v1/auth/guest").json()["token"]}
    _sign_in(client, first)
    second = {"Authorization": "Bearer " + client.post("/api/v1/auth/guest").json()["token"]}
    job_id = _create(client, second).json()["id"]
    _sign_in(client, second)
    me = client.get("/api/v1/auth/me", headers=second).json()
    assert me["github_login"] == "octo"
    assert [j["id"] for j in client.get("/api/v1/jobs", headers=second).json()] == [job_id]
    with session_scope() as db:
        assert db.query(User).filter(User.github_id == 4242).count() == 1


def test_forged_or_expired_state_is_refused(client, auth, signin):
    for state in ("", "nope", "eyJ1IjoieCJ9.deadbeef"):
        r = client.get(
            "/api/v1/auth/github/callback",
            params={"code": "abc", "state": state},
            follow_redirects=False,
        )
        assert r.headers["location"].endswith("signin=expired"), state
    assert client.get("/api/v1/auth/me", headers=auth).json()["github_login"] is None


# ---------------------------------------------------------------- PR comment re-runs


def _deliver(client, event, payload):
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(b"hook", body, hashlib.sha256).hexdigest()
    return client.post(
        "/api/v1/webhooks/github",
        content=body,
        headers={"X-GitHub-Event": event, "X-Hub-Signature-256": sig},
    ).json()


def _comment(job_id, text="/repo2prod rerun", association="OWNER", repo="octocat/hello-world"):
    return {
        "action": "created",
        "repository": {"full_name": repo},
        "issue": {
            "number": 7,
            "pull_request": {"url": "x"},
            "body": f"## Repo2Prod hardening\n<!-- repo2prod:job={job_id} -->",
        },
        "comment": {"body": text, "author_association": association, "user": {"login": "octo"}},
    }


def test_pr_comment_reruns_for_maintainers_only(client, auth, monkeypatch):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "hook")
    config.get_settings.cache_clear()
    job_id = _create(client, auth).json()["id"]
    _finish(job_id)

    assert _deliver(client, "issue_comment", _comment(job_id, association="NONE"))["command"] == (
        "ignored"
    )
    assert _deliver(client, "issue_comment", _comment(job_id, text="nice work"))["command"] is None
    other_repo = _comment(job_id, repo="evil/fork")
    assert _deliver(client, "issue_comment", other_repo)["reason"] == "unknown run"
    assert _deliver(client, "issue_comment", _comment(job_id, "/repo2prod help"))["command"] == (
        "help"
    )

    done = _deliver(client, "issue_comment", _comment(job_id))
    assert done["command"] == "rerun"
    new = client.get(f"/api/v1/jobs/{done['job_id']}", headers=auth).json()
    assert new["rerun_of"] == job_id and new["status"] == "QUEUED"
    # A second command while that run is queued hits the owner's concurrency limit.
    assert "error" in _deliver(client, "issue_comment", _comment(job_id))


def test_pr_body_carries_the_rerun_marker():
    from app.pipeline.publisher import JOB_MARKER_TEMPLATE

    assert JOB_MARKER_TEMPLATE.format(job_id="abc") == "<!-- repo2prod:job=abc -->"


# ---------------------------------------------------------------- MCP server


def _rpc(client, headers, method, params=None, rid=1):
    message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if rid is not None:
        message["id"] = rid
    return client.post("/api/v1/mcp", json=message, headers=headers)


def test_mcp_needs_a_token(client):
    assert _rpc(client, {}, "initialize").status_code == 401


def test_mcp_handshake_and_tool_list(client, auth):
    init = _rpc(client, auth, "initialize", {"protocolVersion": "2025-06-18"}).json()["result"]
    assert init["protocolVersion"] == "2025-06-18" and init["capabilities"]["tools"]
    assert _rpc(client, auth, "notifications/initialized", rid=None).status_code == 202
    names = {t["name"] for t in _rpc(client, auth, "tools/list").json()["result"]["tools"]}
    assert {"repo2prod_start_run", "repo2prod_get_run", "repo2prod_get_patch"} <= names
    assert _rpc(client, auth, "nope").json()["error"]["code"] == -32601
    assert client.get("/api/v1/mcp", headers=auth).status_code == 405


def test_mcp_runs_a_repository_end_to_end(client, auth):
    from app.pipeline.publisher import save_artifact

    call = lambda name, **args: _rpc(  # noqa: E731
        client, auth, "tools/call", {"name": name, "arguments": args}
    ).json()["result"]
    started = call("repo2prod_start_run", repo_url="https://github.com/octocat/hello-world")
    assert started["isError"] is False
    run_id = started["structuredContent"]["run_id"]
    assert call("repo2prod_get_run", run_id=run_id)["structuredContent"]["finished"] is False
    assert call("repo2prod_get_patch", run_id=run_id)["isError"] is True

    _finish(run_id)
    save_artifact(run_id, "changes.patch", b"diff --git a/x b/x\n")
    run = call("repo2prod_get_run", run_id=run_id)["structuredContent"]
    assert run["outcome"] == "READY" and run["gates"][0]["result"] == "pass"
    assert call("repo2prod_get_patch", run_id=run_id)["content"][0]["text"].startswith("diff")
    assert call("repo2prod_list_runs")["content"][0]["text"].count(run_id) == 1
    bad = call("repo2prod_start_run", repo_url="https://gitlab.com/a/b")
    assert bad["isError"] is True


def test_mcp_cannot_read_other_peoples_runs(client, auth):
    job_id = _create(client, auth).json()["id"]
    other = {"Authorization": "Bearer " + client.post("/api/v1/auth/guest").json()["token"]}
    result = _rpc(
        client, other, "tools/call", {"name": "repo2prod_get_run", "arguments": {"run_id": job_id}}
    ).json()["result"]
    assert result["isError"] is True


# ---------------------------------------------------------------- per-repository badge


def test_repository_badge_follows_the_latest_finished_run(client, auth):
    url = "/api/v1/badge/repo/Octocat/Hello-World.svg"
    assert b"unknown" in client.get(url).content
    job_id = _create(client, auth).json()["id"]
    _finish(job_id)
    assert b"verified" in client.get(url).content


def test_rerun_wakes_a_standalone_worker(client, auth, monkeypatch):
    from app.api import jobs

    woken = []
    monkeypatch.setattr(jobs, "wake_worker", lambda: woken.append(1))
    job_id = _create(client, auth).json()["id"]
    _finish(job_id)
    assert client.post(f"/api/v1/jobs/{job_id}/rerun", headers=auth).status_code == 201
    assert woken == [1, 1]

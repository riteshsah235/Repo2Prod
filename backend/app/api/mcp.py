"""MCP server: coding agents (Claude Code, Cursor, ...) call Repo2Prod as tools.

Streamable HTTP transport in its stateless form: every request is one JSON-RPC message
POSTed to /api/v1/mcp and answered with plain JSON, so it runs on the same free web service
as the rest of the API. Clients authenticate with the same bearer token the website uses:

    claude mcp add --transport http repo2prod https://<host>/api/v1/mcp \\
        --header "Authorization: Bearer r2p_..."
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import __version__
from app.adapters.base import supported_languages
from app.api.auth import public_base
from app.db import get_db
from app.models import Job, User
from app.pipeline.publisher import ARTIFACTS, load_artifact
from app.security import current_user
from app.worker_wake import wake_worker

router = APIRouter(tags=["mcp"])
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_PATCH_CHARS = 60_000
RUN_ID = {"type": "string", "description": "Run id returned by repo2prod_start_run"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "repo2prod_start_run",
        "title": "Harden a repository",
        "description": (
            "Start a Repo2Prod run on a public GitHub repository. Repo2Prod records what the "
            "code returns, refactors it, generates a tested HTTP service, Dockerfile and CI, "
            "and runs quality gates. Returns the run id; poll repo2prod_get_run until "
            "finished is true (runs take 1 to 10 minutes)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_url": {
                    "type": "string",
                    "description": "https://github.com/owner/repo",
                },
                "branch": {
                    "type": "string",
                    "description": "Branch to use (default branch if omitted)",
                },
            },
            "required": ["repo_url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "repo2prod_get_run",
        "title": "Check a run",
        "description": (
            "Status, outcome (READY, DRAFT or REPORT), quality gates, scorecard, pull request "
            "link and, when something failed, what went wrong and how to fix it."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"run_id": RUN_ID},
            "required": ["run_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "repo2prod_get_patch",
        "title": "Get a run's changes",
        "description": (
            "The unified diff of every change a finished run made. Apply it with `git apply` "
            "when no pull request was opened."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"run_id": RUN_ID},
            "required": ["run_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "repo2prod_list_runs",
        "title": "List my runs",
        "description": "Your most recent runs, newest first.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 50}},
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "repo2prod_languages",
        "title": "Supported languages",
        "description": "Languages Repo2Prod supports and how mature each adapter is.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True},
    },
]


class ToolError(Exception):
    """Reported to the agent as a tool result with isError, so it can read and react."""


def _rpc_result(rid: Any, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _rpc_error(rid: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def _owned(db: Session, user: User, run_id: Any) -> Job:
    job = db.get(Job, str(run_id)) if run_id else None
    if job is None or job.user_id != user.id:
        raise ToolError(f"No run with id {run_id!r} for this token.")
    return job


def _run_view(job: Job, base: str) -> dict[str, Any]:
    gates = job.gates or []
    view: dict[str, Any] = {
        "run_id": job.id,
        "repository": job.repo_full_name,
        "status": job.status.value,
        "finished": job.status.is_terminal,
        "outcome": job.outcome.value if job.outcome else None,
        "language": job.language,
        "url": f"{base}/runs/{job.id}",
        "pull_request": job.pr_url,
        "gates": [
            {
                "gate": g.get("label") or g.get("name"),
                "result": "skipped"
                if g.get("skipped")
                else ("pass" if g.get("passed") else "fail"),
                "summary": g.get("summary"),
            }
            for g in gates
        ],
    }
    if job.scorecard is not None:
        sc = job.scorecard
        view["scorecard"] = {
            "tests": f"{sc.tests_passed}/{sc.tests_generated} passed",
            "behaviour_preserved": f"{sc.golden_tests_passed}/{sc.golden_tests_recorded}",
            "coverage_after": sc.coverage_after,
            "secrets_found": sc.secrets_found,
            "endpoints_generated": sc.endpoints_generated,
        }
    if job.error_summary:
        view["error"] = job.error_summary
    if job.diagnosis:
        view["diagnosis"] = job.diagnosis
    if job.status.is_terminal:
        view["patch"] = "Call repo2prod_get_patch for the full diff."
    return view


def _call(
    name: str, args: dict, user: User, db: Session, base: str, background: BackgroundTasks
) -> Any:
    if name == "repo2prod_languages":
        return supported_languages()
    if name == "repo2prod_list_runs":
        limit = max(1, min(int(args.get("limit") or 10), 50))
        jobs = db.scalars(
            select(Job).where(Job.user_id == user.id).order_by(Job.created_at.desc()).limit(limit)
        )
        return [
            {
                "run_id": j.id,
                "repository": j.repo_full_name,
                "status": j.status.value,
                "outcome": j.outcome.value if j.outcome else None,
                "created_at": j.created_at.isoformat(),
            }
            for j in jobs
        ]
    if name == "repo2prod_get_run":
        return _run_view(_owned(db, user, args.get("run_id")), base)
    if name == "repo2prod_get_patch":
        job = _owned(db, user, args.get("run_id"))
        data = load_artifact(job.id, ARTIFACTS["patch"])
        if data is None:
            raise ToolError("This run has no patch yet. Wait until it has finished.")
        text = data.decode(errors="replace")
        if len(text) > MAX_PATCH_CHARS:
            text = (
                text[:MAX_PATCH_CHARS]
                + f"\n\n[truncated: the full patch is at {base}/runs/{job.id}]"
            )
        return text
    if name == "repo2prod_start_run":
        from app.api.jobs import enqueue_job

        repo_url = str(args.get("repo_url") or "").strip()
        branch = args.get("branch") or None
        try:
            job = enqueue_job(
                db,
                user,
                repo_url=repo_url,
                branch=branch,
                message="Queued from a coding agent (MCP).",
            )
        except HTTPException as exc:
            raise ToolError(str(exc.detail)) from exc
        background.add_task(wake_worker)
        return {
            "run_id": job.id,
            "status": job.status.value,
            "url": f"{base}/runs/{job.id}",
            "next": "Poll repo2prod_get_run with this run_id until finished is true.",
        }
    raise KeyError(name)


def _handle(
    message: Any, user: User, db: Session, base: str, background: BackgroundTasks
) -> dict | None:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _rpc_error(None, -32600, "Invalid JSON-RPC request")
    method = message.get("method")
    rid = message.get("id")
    params = message.get("params") or {}
    if rid is None:  # a notification (e.g. notifications/initialized): nothing to answer
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        return _rpc_result(
            rid,
            {
                "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "repo2prod", "title": "Repo2Prod", "version": __version__},
                "instructions": (
                    "Repo2Prod turns a GitHub repository into a tested, containerized service. "
                    "Start with repo2prod_start_run, poll repo2prod_get_run until finished, "
                    "then read the diagnosis or fetch the patch."
                ),
            },
        )
    if method == "ping":
        return _rpc_result(rid, {})
    if method == "tools/list":
        return _rpc_result(rid, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return _rpc_error(rid, -32602, "arguments must be an object")
        try:
            value = _call(str(name), args, user, db, base, background)
        except KeyError:
            return _rpc_error(rid, -32602, f"Unknown tool: {name}")
        except ToolError as exc:
            return _rpc_result(
                rid, {"content": [{"type": "text", "text": str(exc)}], "isError": True}
            )
        text = value if isinstance(value, str) else json.dumps(value, indent=2, default=str)
        result: dict[str, Any] = {"content": [{"type": "text", "text": text}], "isError": False}
        if isinstance(value, dict):
            result["structuredContent"] = value
        return _rpc_result(rid, result)
    return _rpc_error(rid, -32601, f"Method not found: {method}")


@router.post("/mcp")
async def mcp(
    request: Request,
    background: BackgroundTasks,
    user: User = Depends(current_user),
    db: Session = Depends(get_db, scope="function"),
) -> Response:
    try:
        message = json.loads(await request.body())
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JSONResponse(_rpc_error(None, -32700, "Parse error"), status_code=400)
    base = public_base(request)
    if isinstance(message, list):  # JSON-RPC batch (older protocol versions)
        replies = [r for m in message if (r := _handle(m, user, db, base, background))]
        return JSONResponse(replies) if replies else Response(status_code=202)
    reply = _handle(message, user, db, base, background)
    if reply is None:
        return Response(status_code=status.HTTP_202_ACCEPTED)
    return JSONResponse(reply)


@router.get("/mcp", include_in_schema=False)
def mcp_stream() -> Response:
    # Stateless server: no server-initiated messages, so no SSE stream to open.
    return Response(status_code=status.HTTP_405_METHOD_NOT_ALLOWED, headers={"Allow": "POST"})

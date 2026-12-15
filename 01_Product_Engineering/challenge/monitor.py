"""The monitor page: status, who asked what, the review queue, the log tail.

Behind a password (MONITOR_PASSWORD) and, in production, behind the SSO proxy as well. Without the
password set the page does not exist: a monitor that is open by default would be the leak.
"""

import hmac
import json
import logging
import os
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

import identity
import logtail
import memory
import requestlog
import retrieval
import tracing

PAGE = Path(__file__).parent / "frontend" / "monitor.html"
NOTE_CHARS = 1000
log = logging.getLogger("monitor")
_basic = HTTPBasic(auto_error=False)


def _guard(credentials: HTTPBasicCredentials | None = Depends(_basic)) -> None:
    password = os.getenv("MONITOR_PASSWORD")
    if not password:
        raise HTTPException(status_code=404)
    given = (credentials.password if credentials else "").encode()
    if not hmac.compare_digest(given, password.encode()):
        raise HTTPException(status_code=401, headers={"WWW-Authenticate": 'Basic realm="monitor"'})


class VerdictIn(BaseModel):
    flag_id: int
    verdict: str
    paper: str | None = None
    note: str = Field(default="", max_length=NOTE_CHARS)


_project_ids: dict[str, str] = {}


def _phoenix_project_id() -> str:
    """Phoenix links a trace by project id, which only Phoenix knows. Asked once, over the internal
    collector address; until it answers, links open the project list instead."""
    name = os.getenv("PHOENIX_PROJECT_NAME", "research-digest")
    if name in _project_ids:
        return _project_ids[name]
    collector = os.getenv("PHOENIX_COLLECTOR_ENDPOINT", "")
    if not collector:
        return ""
    base = collector.split("/v1/")[0].rstrip("/")
    try:
        with urllib.request.urlopen(f"{base}/v1/projects", timeout=2) as response:
            projects = json.loads(response.read()).get("data", [])
    except Exception as exc:  # noqa: BLE001 -- a link is not worth an error on the page
        log.info(f"Phoenix project list not read ({exc})")
        return ""
    found = next((p["id"] for p in projects if p.get("name") == name), "")
    if found:
        _project_ids[name] = found
    return found


def _trace_url(trace_id: str) -> str:
    project = _phoenix_project_id()
    if not trace_id or not project:
        return f"{tracing.phoenix_url()}/projects"
    return f"{tracing.phoenix_url()}/projects/{project}/traces/{trace_id}"


def mount(app: FastAPI, *, version: str = "", model: Callable[[], str] = lambda: "") -> None:
    started = time.monotonic()
    guarded = [Depends(_guard)]

    @app.get("/monitor", response_class=HTMLResponse, dependencies=guarded, include_in_schema=False)
    def page() -> str:
        return PAGE.read_text(encoding="utf-8")

    @app.get("/monitor/api/status", dependencies=guarded, include_in_schema=False)
    def status() -> dict:
        return {"status": "ok", "model": model(), "version": version, "uptime_s": int(time.monotonic() - started),
                "phoenix_url": tracing.phoenix_url(), "summary": requestlog.default().summary(hours=24)}

    @app.get("/monitor/api/requests", dependencies=guarded, include_in_schema=False)
    def requests(email: str | None = None, outcome: str | None = None, limit: int = 100) -> dict:
        store = requestlog.default()
        rows = store.recent(limit=min(limit, 500), email=email or None, outcome=outcome or None)
        return {"rows": [{**row, "trace_url": _trace_url(row["trace_id"])} for row in rows], "emails": store.emails()}

    @app.get("/monitor/api/queue", dependencies=guarded, include_in_schema=False)
    def queue() -> list[dict]:
        store = memory.default()
        return [{**flag, "history": {paper: store.history(paper) for paper in flag["retrieved"]}}
                for flag in store.open_flags()]

    @app.get("/monitor/api/verdicts", dependencies=guarded, include_in_schema=False)
    def verdicts() -> list[dict]:
        return memory.default().live_verdicts()

    @app.get("/monitor/api/logs", dependencies=guarded, include_in_schema=False)
    def logs(errors: int = 0) -> list[dict]:
        return logtail.lines(limit=200, min_level=logging.WARNING if errors else logging.NOTSET)

    @app.post("/monitor/api/verdict", dependencies=guarded, include_in_schema=False)
    def verdict(body: VerdictIn, request: Request) -> dict:
        reviewer = identity.user_email(request.headers)
        if reviewer == identity.UNKNOWN and os.getenv("APP_ENV") == "production":
            # A verdict changes what every researcher sees; in production it must have a name on it.
            raise HTTPException(status_code=403, detail="no signed-in reviewer")
        try:
            memory.default().record_verdict(flag_id=body.flag_id, verdict=body.verdict, paper=body.paper or None,
                                            note=body.note, reviewer=reviewer)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        retrieval.excluded_papers.cache_clear()
        log.info(f"verdict {body.verdict} on flag {body.flag_id} ({body.paper or 'no paper'}) by {reviewer}")
        return {"ok": True}

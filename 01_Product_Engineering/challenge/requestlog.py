"""Every request, one row: who asked what, what came back, how long it took.

Kept in its own file rather than beside the review memory, so a log that grows with every question
never locks or bloats the review queue. It holds researchers' emails and questions, so its retention
is the DPO's call; 90 days is the proposal (use_case/deployment.md).
"""

import json
import math
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

OUTCOMES = ("answered", "declined", "flagged", "withheld", "refused", "error")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    email TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    question TEXT NOT NULL,
    outcome TEXT NOT NULL,
    latency_ms INTEGER NOT NULL,
    sources TEXT NOT NULL DEFAULT '[]',
    error TEXT NOT NULL DEFAULT '',
    trace_id TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS requests_ts ON requests(ts);
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


class RequestLog:
    def __init__(self, path: str):
        self.path = path
        with closing(self._connect()) as db, db:
            db.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        # WAL lets the monitor page read while a request is being written.
        db.execute("PRAGMA journal_mode=WAL")
        return db

    def record(self, *, email: str, endpoint: str, question: str, outcome: str, latency_ms: int,
               sources=(), error: str = "", trace_id: str = "") -> None:
        if outcome not in OUTCOMES:
            raise ValueError(f"outcome must be one of {OUTCOMES}")
        with closing(self._connect()) as db, db:
            db.execute("""INSERT INTO requests (ts, email, endpoint, question, outcome, latency_ms, sources, error, trace_id)
                          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                       (_iso(_now()), email, endpoint, question, outcome, int(latency_ms),
                        json.dumps(list(sources)), error, trace_id))

    def recent(self, *, limit: int = 100, email: str | None = None, outcome: str | None = None) -> list[dict]:
        where, args = [], []
        if email:
            where.append("email = ?")
            args.append(email)
        if outcome:
            where.append("outcome = ?")
            args.append(outcome)
        sql = "SELECT * FROM requests" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?"
        with closing(self._connect()) as db:
            rows = db.execute(sql, (*args, int(limit))).fetchall()
        return [{**dict(r), "sources": json.loads(r["sources"])} for r in rows]

    def emails(self) -> list[str]:
        with closing(self._connect()) as db:
            return [r[0] for r in db.execute("SELECT DISTINCT email FROM requests ORDER BY email")]

    def summary(self, *, hours: int = 24) -> dict:
        since = _iso(_now() - timedelta(hours=hours))
        with closing(self._connect()) as db:
            rows = db.execute("SELECT outcome, latency_ms FROM requests WHERE ts >= ?", (since,)).fetchall()
        counts = {outcome: 0 for outcome in OUTCOMES}
        for row in rows:
            counts[row["outcome"]] += 1
        latencies = sorted(row["latency_ms"] for row in rows)
        # Nearest rank: with a handful of requests a day, interpolating would invent a latency nobody saw.
        p95 = latencies[math.ceil(0.95 * len(latencies)) - 1] if latencies else None
        return {"total": len(rows), **counts, "p95_ms": p95}

    def prune(self, *, days: int = 90) -> int:
        with closing(self._connect()) as db, db:
            return db.execute("DELETE FROM requests WHERE ts < ?", (_iso(_now() - timedelta(days=days)),)).rowcount


def default() -> RequestLog:
    """REQUEST_DB, else next to the review memory, so both live on the same /state volume."""
    if os.getenv("REQUEST_DB"):
        return RequestLog(os.environ["REQUEST_DB"])
    if os.getenv("MEMORY_DB"):
        return RequestLog(str(Path(os.environ["MEMORY_DB"]).with_name("requests.sqlite")))
    root = Path(os.getenv("CORPUS_DIR") or Path(__file__).resolve().parents[2] / "use_case" / "data")
    return RequestLog(str(root / "requests.sqlite"))

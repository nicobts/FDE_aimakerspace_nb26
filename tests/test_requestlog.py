"""TC9 extra: the request log behind the monitor page."""

import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "01_Product_Engineering" / "challenge"))
from requestlog import RequestLog  # noqa: E402


@pytest.fixture
def log(tmp_path):
    return RequestLog(str(tmp_path / "requests.sqlite"))


def _age(log, row_id, days):
    old = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    with sqlite3.connect(log.path) as db:
        db.execute("UPDATE requests SET ts = ? WHERE id = ?", (old, row_id))


def _row(log, **kw):
    args = {"email": "carla@example.com", "endpoint": "ask_research_corpus", "question": "q",
            "outcome": "answered", "latency_ms": 100}
    log.record(**{**args, **kw})


def test_record_and_recent_newest_first(log):
    _row(log, question="first")
    _row(log, question="second", sources=["W1"], trace_id="abc")
    rows = log.recent()
    assert [r["question"] for r in rows] == ["second", "first"]
    assert rows[0]["sources"] == ["W1"] and rows[0]["trace_id"] == "abc"


def test_filters_by_email_and_outcome(log):
    _row(log)
    _row(log, email="marco@example.com", outcome="declined")
    assert [r["email"] for r in log.recent(email="marco@example.com")] == ["marco@example.com"]
    assert [r["outcome"] for r in log.recent(outcome="answered")] == ["answered"]
    assert log.emails() == ["carla@example.com", "marco@example.com"]


def test_summary_counts_and_p95(log):
    for ms in range(100, 2001, 100):
        _row(log, latency_ms=ms)
    _row(log, outcome="error", latency_ms=5)
    s = log.summary()
    assert s["total"] == 21 and s["answered"] == 20 and s["error"] == 1 and s["declined"] == 0
    assert s["p95_ms"] == 1900


def test_summary_empty_has_no_p95(log):
    assert log.summary()["p95_ms"] is None


def test_summary_window_excludes_old_rows(log):
    _row(log)
    _age(log, 1, days=2)
    _row(log)
    assert log.summary(hours=24)["total"] == 1


def test_prune_deletes_older_than_days(log):
    _row(log)
    _age(log, 1, days=91)
    _row(log)
    assert log.prune(days=90) == 1
    assert len(log.recent()) == 1


def test_unknown_outcome_rejected(log):
    with pytest.raises(ValueError):
        _row(log, outcome="maybe")

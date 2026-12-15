"""TC9 extra: the monitor page. Off without a password, the reviewer is the signed-in user."""

import base64
import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("rank_bm25")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "01_Product_Engineering" / "challenge"))
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import memory  # noqa: E402
import monitor  # noqa: E402
import requestlog  # noqa: E402
import retrieval  # noqa: E402

PAPER = "W9000000001"
CARLA = {"X-Dev-User-Email": "carla@example.com"}


def _auth(password="s3cret"):
    return {"Authorization": "Basic " + base64.b64encode(f"any:{password}".encode()).decode()}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("MEMORY_DB", str(tmp_path / "memory.sqlite"))
    monkeypatch.setenv("REQUEST_DB", str(tmp_path / "requests.sqlite"))
    monkeypatch.setenv("MONITOR_PASSWORD", "s3cret")
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("DEV_USER_EMAIL", raising=False)
    monkeypatch.setattr(monitor, "_phoenix_project_id", lambda: "UHJvamVjdDox")
    app = FastAPI()
    monitor.mount(app, version="0.1.0", model=lambda: "test-model")
    return TestClient(app)


def _flag():
    return memory.default().record_flag(question="Darker roast acrylamide?", flags=[f"{PAPER} suspicious"],
                                        retrieved=[PAPER, "W1234567"])


def test_unset_password_is_404(client, monkeypatch):
    monkeypatch.delenv("MONITOR_PASSWORD")
    for path in ("/monitor", "/monitor/api/status", "/monitor/api/requests"):
        assert client.get(path, headers=_auth()).status_code == 404


def test_wrong_password_401_right_200(client):
    response = client.get("/monitor/api/status", headers=_auth("nope"))
    assert response.status_code == 401 and response.headers["www-authenticate"].startswith("Basic")
    assert client.get("/monitor/api/status").status_code == 401
    assert client.get("/monitor/api/status", headers=_auth()).status_code == 200
    assert "<title>" in client.get("/monitor", headers=_auth()).text


def test_status_includes_summary(client):
    requestlog.default().record(email="carla@example.com", endpoint="ask_research_corpus", question="q",
                                outcome="answered", latency_ms=1200)
    body = client.get("/monitor/api/status", headers=_auth()).json()
    assert body["status"] == "ok" and body["model"] == "test-model" and body["version"] == "0.1.0"
    assert body["summary"]["total"] == 1 and body["summary"]["p95_ms"] == 1200


def test_requests_carry_trace_url_and_filters(client):
    log = requestlog.default()
    log.record(email="carla@example.com", endpoint="e", question="a", outcome="answered", latency_ms=1, trace_id="ab" * 16)
    log.record(email="marco@example.com", endpoint="e", question="b", outcome="declined", latency_ms=1)
    body = client.get("/monitor/api/requests?email=carla@example.com", headers=_auth()).json()
    assert [r["question"] for r in body["rows"]] == ["a"]
    assert body["rows"][0]["trace_url"].endswith("/projects/UHJvamVjdDox/traces/" + "ab" * 16)
    assert body["emails"] == ["carla@example.com", "marco@example.com"]


def test_queue_lists_open_flags_with_history(client):
    flag_id = _flag()
    (item,) = client.get("/monitor/api/queue", headers=_auth()).json()
    assert item["id"] == flag_id and set(item["history"]) == {PAPER, "W1234567"}


def test_verdict_uses_header_email_as_reviewer(client):
    flag_id = _flag()
    response = client.post("/monitor/api/verdict", headers={**_auth(), **CARLA},
                           json={"flag_id": flag_id, "verdict": "wrong", "paper": PAPER, "note": "misread the table"})
    assert response.json() == {"ok": True}
    last = memory.default().history(PAPER)[-1]
    assert (last["reviewer"], last["verdict"], last["note"]) == ("carla@example.com", "wrong", "misread the table")


def test_verdict_refused_without_email_in_production(client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    response = client.post("/monitor/api/verdict", headers=_auth(),
                           json={"flag_id": _flag(), "verdict": "wrong", "paper": PAPER, "note": ""})
    assert response.status_code == 403


def test_bad_verdict_is_400(client):
    response = client.post("/monitor/api/verdict", headers={**_auth(), **CARLA},
                           json={"flag_id": _flag(), "verdict": "maybe", "paper": PAPER, "note": ""})
    assert response.status_code == 400 and "verdict must be one of" in response.json()["detail"]


def test_poisoned_verdict_clears_exclusion_cache(client):
    flag_id = _flag()
    assert PAPER not in retrieval.excluded_papers()
    client.post("/monitor/api/verdict", headers={**_auth(), **CARLA},
                json={"flag_id": flag_id, "verdict": "poisoned", "paper": PAPER, "note": "hidden instructions"})
    assert PAPER in retrieval.excluded_papers()
    (live,) = client.get("/monitor/api/verdicts", headers=_auth()).json()
    assert live["paper"] == PAPER and live["flag_id"] == flag_id


def test_logs_endpoint_filters_errors(client):
    import logging

    import logtail

    logtail.reset()
    logtail.setup()
    logging.getLogger("t").info("fine")
    logging.getLogger("t").warning("bad")
    assert [line["message"] for line in client.get("/monitor/api/logs?errors=1", headers=_auth()).json()] == ["bad"]
    logtail.reset()


def test_app_mounts_the_monitor(monkeypatch, tmp_path):
    pytest.importorskip("gradio")
    import importlib

    monkeypatch.setenv("MEMORY_DB", str(tmp_path / "memory.sqlite"))
    monkeypatch.setenv("REQUEST_DB", str(tmp_path / "requests.sqlite"))
    monkeypatch.setenv("MONITOR_PASSWORD", "s3cret")
    import app as module

    module = importlib.reload(module)
    assert TestClient(module.app).get("/monitor/api/status", headers=_auth()).json()["version"] == module.VERSION

"""TC9 extra: every request logged once, with the user's email, without ever costing the answer."""

import importlib
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("gradio")
pytest.importorskip("nemoguardrails")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "01_Product_Engineering" / "challenge"))

from schema import CorpusAnswer, Response  # noqa: E402


class FakeRequest:
    def __init__(self, headers):
        self.headers = headers


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setenv("REQUEST_DB", str(tmp_path / "requests.sqlite"))
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MEMORY_DB", str(tmp_path / "memory.sqlite"))
    monkeypatch.delenv("PHOENIX_COLLECTOR_ENDPOINT", raising=False)
    import app as module

    return importlib.reload(module)


def _rows():
    import requestlog

    return requestlog.default().recent()


def _answer_with(monkeypatch, result=None, error=None):
    import ladder

    def guarded(question, answer_fn):
        if error:
            raise error
        return result

    monkeypatch.setattr(ladder, "guarded_answer", guarded)


CARLA = FakeRequest({"X-Dev-User-Email": "carla@example.com"})


def test_classify_each_outcome(app):
    cases = {
        "refused": CorpusAnswer(needs_human=True, needs_human_reason="Not sent to the model: too long."),
        "withheld": CorpusAnswer(needs_human=True, needs_human_reason="Blocked by guardrail (x): withheld.",
                                 flags=["answer withheld by regex check output"]),
        "flagged": CorpusAnswer(needs_human=False, answer="a [W1]", sources=["W1"], flags=["W1 suspicious"]),
        "declined": CorpusAnswer(needs_human=True, needs_human_reason="The papers do not answer this."),
        "answered": CorpusAnswer(needs_human=False, answer="a [W1]", sources=["W1"]),
    }
    for outcome, result in cases.items():
        assert app.classify(result.model_dump_json()) == (outcome, list(result.sources))
    assert app.classify(Response(needs_human=True, needs_human_reason="not a study").model_dump_json())[0] == "declined"


def test_ask_records_one_row_with_email(app, monkeypatch):
    _answer_with(monkeypatch, CorpusAnswer(needs_human=False, answer="a [W1]", sources=["W1"]))
    out = app.ask_research_corpus("Cold brew and caffeine?", 5, request=CARLA)
    assert json.loads(out)["answer"] == "a [W1]"
    (row,) = _rows()
    assert (row["email"], row["outcome"], row["question"], row["sources"]) == \
        ("carla@example.com", "answered", "Cold brew and caffeine?", ["W1"])
    assert row["endpoint"] == "ask_research_corpus"


def test_error_recorded_and_raised(app, monkeypatch):
    _answer_with(monkeypatch, error=TimeoutError("model took too long"))
    with pytest.raises(TimeoutError):
        app.ask_research_corpus("q", 5, request=CARLA)
    (row,) = _rows()
    assert row["outcome"] == "error" and row["error"].startswith("TimeoutError: model took too long")


def test_log_write_failure_keeps_answer(app, monkeypatch, tmp_path):
    folder = tmp_path / "not_a_file"
    folder.mkdir()
    monkeypatch.setenv("REQUEST_DB", str(folder))
    _answer_with(monkeypatch, CorpusAnswer(needs_human=False, answer="still here"))
    assert json.loads(app.ask_research_corpus("q", 5, request=CARLA))["answer"] == "still here"


def test_stream_records_once_after_last_chunk(app, monkeypatch):
    monkeypatch.setattr(app, "stream_reply", lambda prompt: iter(["{", "{}"]))
    monkeypatch.setattr(app, "parse_card", lambda raw, request: Response(needs_human=True, needs_human_reason="not a study"))
    chunks = app.summarize_research_paper("x" * 500, title="A paper", request=CARLA)
    first = next(chunks)
    assert _rows() == [] and first == "{"
    *_, last = chunks
    (row,) = _rows()
    assert row["question"] == "A paper" and row["outcome"] == "declined"
    assert json.loads(last)["needs_human"] is True


def test_api_info_unchanged(app):
    # Built the way gradio.Server.launch builds it, without opening a port.
    from gradio.blocks import Blocks
    from gradio.events import api as gr_api

    with Blocks(mode="server") as blocks:
        for fn, kwargs in app.app._deferred_apis:
            gr_api(fn=fn, **kwargs)
    info = blocks.get_api_info()
    for name in ("ask_research_corpus", "ask_research_corpus_agent"):
        assert [p["parameter_name"] for p in info["named_endpoints"][f"/{name}"]["parameters"]] == ["question", "k"]


def test_unparseable_final_is_logged_as_error_and_returned(app, monkeypatch):
    monkeypatch.setattr(app, "stream_reply", lambda prompt: iter(["not json"]))
    class _Broken:
        @staticmethod
        def model_dump_json(indent=None):
            return "still not json"

    monkeypatch.setattr(app, "parse_card", lambda raw, request: _Broken())
    *_, last = app.summarize_research_paper("x" * 500, title="T", request=CARLA)
    assert last == "still not json"
    assert _rows()[0]["outcome"] == "error"


def test_abandoned_stream_is_logged(app, monkeypatch):
    # A researcher who closes the tab, or Gradio's time limit, ends the generator with GeneratorExit.
    monkeypatch.setattr(app, "stream_reply", lambda prompt: iter(["{", "{\"a", "{\"ab"]))
    chunks = app.summarize_research_paper("x" * 500, title="Left halfway", request=CARLA)
    next(chunks)
    chunks.close()
    (row,) = _rows()
    assert row["question"] == "Left halfway" and row["outcome"] == "error" and row["error"] == "abandoned"


def test_stream_chunks_on_other_threads_stay_in_one_trace(app, monkeypatch, caplog):
    # Gradio runs each next() of a sync generator on a worker thread with a fresh context copy: the root
    # span must not rely on being "current" across chunks.
    import threading

    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    import tracing

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(tracing.RedactWithheld(SimpleSpanProcessor(exporter)))
    monkeypatch.setattr(tracing, "_tracer", provider.get_tracer("test"))

    def stream(prompt):
        yield "{"
        with tracing._tracer.start_as_current_span("llm"):
            pass
        yield "{}"

    monkeypatch.setattr(app, "stream_reply", stream)
    monkeypatch.setattr(app, "parse_card", lambda raw, request: Response(needs_human=True, needs_human_reason="not a study"))
    chunks = app.summarize_research_paper("x" * 500, title="T", request=CARLA)

    def step():
        try:
            next(chunks)
        except StopIteration:
            pass

    for _ in range(4):
        worker = threading.Thread(target=step)
        worker.start()
        worker.join()
    spans = {s.name: s for s in exporter.get_finished_spans()}
    assert spans["llm"].parent is not None and spans["llm"].parent.span_id == spans["summarize_research_paper"].context.span_id
    assert "Failed to detach context" not in caplog.text

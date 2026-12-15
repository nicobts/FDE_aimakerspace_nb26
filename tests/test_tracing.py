"""TC9 extra: traces to Phoenix, and a withheld answer never reaching them.

The LiteLLM instrumentor records the model's reply before the output rail runs, so without the
redaction the text the rail withheld would sit in Phoenix."""

import sys
from pathlib import Path

import pytest

pytest.importorskip("opentelemetry.sdk")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "01_Product_Engineering" / "challenge"))
from opentelemetry.sdk.trace import TracerProvider  # noqa: E402
from opentelemetry.sdk.trace.export import SimpleSpanProcessor  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter  # noqa: E402

import tracing  # noqa: E402


@pytest.fixture
def exported(monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(tracing.RedactWithheld(SimpleSpanProcessor(exporter)))
    monkeypatch.setattr(tracing, "_tracer", provider.get_tracer("test"))
    yield exporter
    provider.shutdown()


def _request(outcome, output):
    with tracing.request_span("ask_research_corpus", email="carla@example.com", question="q?") as root:
        with tracing._tracer.start_as_current_span("litellm") as child:
            child.set_attribute("llm.output_messages.0.message.content", "secret answer")
            child.set_attribute("llm.input_messages.0.message.content", "prompt with secret")
            child.set_attribute("output.value", "secret answer")
            child.set_attribute("llm.token_count.total", 42)
        root.finish(outcome=outcome, output=output)
    return root


def test_withheld_trace_strips_child_content(exported):
    _request("withheld", "secret answer")
    spans = {s.name: s for s in exported.get_finished_spans()}
    child = spans["litellm"].attributes
    assert not any(key.startswith(("llm.output_messages", "llm.input_messages")) for key in child)
    assert "output.value" not in child and child["llm.token_count.total"] == 42
    assert spans["ask_research_corpus"].attributes["output.value"] == "withheld"


def test_normal_trace_keeps_content(exported):
    root = _request("answered", "the answer")
    spans = {s.name: s for s in exported.get_finished_spans()}
    assert spans["litellm"].attributes["output.value"] == "secret answer"
    attrs = spans["ask_research_corpus"].attributes
    assert attrs["output.value"] == "the answer" and attrs["user.id"] == "carla@example.com"
    assert attrs["session.id"].startswith("carla@example.com:") and attrs["input.value"] == "q?"
    assert len(root.trace_id) == 32


def test_spans_outside_a_request_pass_through(exported):
    with tracing._tracer.start_as_current_span("startup-call") as span:
        span.set_attribute("output.value", "kept")
    assert exported.get_finished_spans()[0].attributes["output.value"] == "kept"


def test_setup_without_endpoint_is_noop(monkeypatch):
    monkeypatch.setattr(tracing, "_tracer", None)
    assert tracing.setup(env={}) is False
    with tracing.request_span("ask_research_corpus", email="a@example.com", question="q") as root:
        root.finish(outcome="answered", output="x")
    assert root.trace_id == ""


def test_dead_collector_does_not_raise(monkeypatch):
    monkeypatch.setattr(tracing, "_tracer", None)
    assert tracing.setup(env={"PHOENIX_COLLECTOR_ENDPOINT": "http://127.0.0.1:9/v1/traces"}, global_provider=False)
    with tracing.request_span("ask_research_corpus", email="a@example.com", question="q") as root:
        root.finish(outcome="answered", output="x")
    tracing._provider.force_flush(timeout_millis=2000)
    tracing._provider.shutdown()

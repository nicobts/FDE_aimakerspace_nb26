"""Traces to Phoenix: one trace per request, tagged with who asked, with the LiteLLM calls inside it.

Off unless PHOENIX_COLLECTOR_ENDPOINT is set, and never in the way of an answer: spans are exported in
the background, and a Phoenix that is down only loses spans.

One rule is enforced here rather than trusted to the instrumentation: the text of a withheld answer
never reaches Phoenix. The LiteLLM instrumentor records the model's reply on its span before the output
rail runs, so the redaction has to wait until the request's outcome is known.
"""

import logging
import os
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, nullcontext
from datetime import date

from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor

log = logging.getLogger("tracing")

ROOT_MARK = "research_digest.endpoint"
OUTCOME = "research_digest.outcome"
# Attributes that carry prompt or reply text. Token counts, model names and timings stay.
_CONTENT = ("input.value", "output.value")
_CONTENT_PREFIXES = ("llm.input_messages", "llm.output_messages")
_HOLD_S = 300
SAFE_OUTCOMES = ("answered", "declined", "flagged", "refused")

_tracer: trace.Tracer | None = None
_provider = None


def _strip(span: ReadableSpan) -> ReadableSpan:
    kept = {k: v for k, v in span.attributes.items() if k not in _CONTENT and not k.startswith(_CONTENT_PREFIXES)}
    # An ended span has no public way to change its attributes; replacing the private dict before export
    # is the only place left to do it, and the test suite pins this behaviour.
    span._attributes = kept
    return span


class RedactWithheld(SpanProcessor):
    """Holds a request's spans until its root span ends, then strips every span's content if the
    request was withheld. Spans of a trace that never gets a root are stripped after five minutes."""

    def __init__(self, inner: SpanProcessor):
        self.inner = inner
        self._held: dict[int, list[tuple[float, ReadableSpan]]] = {}
        self._lock = threading.Lock()

    def on_start(self, span, parent_context=None) -> None:
        self.inner.on_start(span, parent_context=parent_context)

    def on_end(self, span: ReadableSpan) -> None:
        trace_id = span.context.trace_id
        ready, stale = [], []
        with self._lock:
            now = time.monotonic()
            for other, held in list(self._held.items()):
                if other != trace_id and now - held[0][0] > _HOLD_S:
                    stale.extend(s for _, s in self._held.pop(other))
            if span.parent is None:
                ready = [s for _, s in self._held.pop(trace_id, [])] + [span]
            else:
                self._held.setdefault(trace_id, []).append((now, span))
        if ready:
            # Fail closed: only outcomes known to be safe keep the text. An error or an abandoned stream may
            # have been on its way to being withheld.
            strip = ROOT_MARK in span.attributes and span.attributes.get(OUTCOME) not in SAFE_OUTCOMES
            for s in ready:
                if strip and s is not span:
                    _strip(s)
                self.inner.on_end(s)
        for s in stale:
            self.inner.on_end(_strip(s))

    def shutdown(self) -> None:
        self.inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self.inner.force_flush(timeout_millis)


def setup(*, env: Mapping[str, str] = os.environ, global_provider: bool = True) -> bool:
    """Wire the app to Phoenix. False, and nothing traced, when no collector is configured."""
    global _tracer, _provider
    endpoint = env.get("PHOENIX_COLLECTOR_ENDPOINT")
    if not endpoint:
        return False
    from openinference.instrumentation.litellm import LiteLLMInstrumentor
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    if not endpoint.rstrip("/").endswith("/v1/traces"):
        endpoint = endpoint.rstrip("/") + "/v1/traces"
    project = env.get("PHOENIX_PROJECT_NAME", "research-digest")
    _provider = TracerProvider(resource=Resource.create({"openinference.project.name": project}))
    _provider.add_span_processor(RedactWithheld(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, timeout=5))))
    if global_provider:
        trace.set_tracer_provider(_provider)
        LiteLLMInstrumentor().instrument(tracer_provider=_provider)
    _tracer = _provider.get_tracer("research-digest")
    log.info(f"tracing to Phoenix at {endpoint}, project {project}")
    return True


def phoenix_url() -> str:
    return os.getenv("PHOENIX_PUBLIC_URL", "http://localhost:6006").rstrip("/")


class RootSpan:
    def __init__(self, span):
        self.span = span
        self.finished = False

    def active(self):
        """Make the root current for a block of work on THIS thread. A streaming endpoint runs each chunk
        on a different worker thread, so the span is never left current across a yield."""
        return trace.use_span(self.span, end_on_exit=False) if self.span is not None else nullcontext()

    @property
    def trace_id(self) -> str:
        return format(self.span.get_span_context().trace_id, "032x") if self.span is not None else ""

    def finish(self, *, outcome: str, output: str) -> None:
        self.finished = True
        if self.span is None:
            return
        self.span.set_attribute(OUTCOME, outcome)
        self.span.set_attribute("output.value", "withheld" if outcome == "withheld" else output)


@contextmanager
def request_span(endpoint: str, *, email: str, question: str) -> Iterator[RootSpan]:
    """The request's root span. user.id and session.id are the names Phoenix groups by; a session is
    one person's day, which is how a researcher's questions read as a sequence."""
    if _tracer is None:
        yield RootSpan(None)
        return
    attributes = {ROOT_MARK: endpoint, "openinference.span.kind": "CHAIN", "user.id": email,
                  "session.id": f"{email}:{date.today().isoformat()}", "input.value": question}
    # Started, not made current: see RootSpan.active.
    span = _tracer.start_span(endpoint, context=trace.set_span_in_context(trace.INVALID_SPAN), attributes=attributes)
    root = RootSpan(span)
    try:
        yield root
    except BaseException:
        if not root.finished:
            span.set_attribute(OUTCOME, "error")
        raise
    finally:
        span.end()

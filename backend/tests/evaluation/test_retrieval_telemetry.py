from contextlib import contextmanager
from hashlib import sha256

from artifex.rag.telemetry import RetrievalTelemetry


class _Span:
    def __init__(self, name: str, attributes: dict[str, object]) -> None:
        self.name = name
        self.attributes = dict(attributes)
        self.trace_id = 123

    def set_attribute(self, key: str, value: object) -> None:
        self.attributes[key] = value

    def set_attributes(self, values: dict[str, object]) -> None:
        self.attributes.update(values)

    def get_span_context(self):
        return type("Context", (), {"trace_id": self.trace_id})()


class _Tracer:
    def __init__(self) -> None:
        self.spans: list[_Span] = []

    @contextmanager
    def start_as_current_span(self, name: str, attributes: dict[str, object]):
        span = _Span(name, attributes)
        self.spans.append(span)
        yield span


def test_root_span_hashes_query_by_default() -> None:
    tracer = _Tracer()
    telemetry = RetrievalTelemetry(enabled=True, tracer=tracer)

    with telemetry.root(workspace_id="ws_a", retrieval_mode="hybrid", top_k=5, query="secret query"):
        pass

    span = tracer.spans[0]
    assert span.name == "evidence.search"
    assert span.attributes["query_hash"] == sha256(b"secret query").hexdigest()
    assert "query" not in span.attributes


def test_full_content_mode_includes_query_and_trace_id() -> None:
    tracer = _Tracer()
    telemetry = RetrievalTelemetry(enabled=True, content_mode="full", tracer=tracer)

    with telemetry.root(workspace_id="ws_a", retrieval_mode="hybrid", top_k=5, query="debug query") as span:
        trace_id = RetrievalTelemetry.trace_id(span)

    assert tracer.spans[0].attributes["query"] == "debug query"
    assert trace_id == "0000000000000000000000000000007b"

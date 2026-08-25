"""Optional OpenTelemetry adapter for Evidence Retrieval.

The retrieval domain only knows this small adapter.  Phoenix/OTLP setup is
kept here and all exporter failures are intentionally isolated from search.
"""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from hashlib import sha256
from typing import Any


@dataclass(frozen=True, slots=True)
class RetrievalTrace:
    trace_id: str | None


class RetrievalTelemetry:
    def __init__(self, *, enabled: bool, content_mode: str = "metadata", tracer: Any = None) -> None:
        self.enabled = enabled
        self.content_mode = content_mode
        self._tracer = tracer

    def span(self, name: str, attributes: dict[str, object] | None = None):
        if not self.enabled or self._tracer is None:
            return nullcontext(_NoopSpan())
        try:
            return self._tracer.start_as_current_span(name, attributes=attributes or {})
        except Exception:
            return nullcontext(_NoopSpan())

    def root(self, *, workspace_id: str, retrieval_mode: str, top_k: int, query: str):
        attrs: dict[str, object] = {
            "workspace_id": workspace_id,
            "retrieval_mode": retrieval_mode,
            "requested_top_k": top_k,
            "query_length": len(query),
            "query_hash": sha256(query.encode("utf-8")).hexdigest(),
        }
        if self.content_mode == "full":
            attrs["query"] = query
        return self.span("evidence.search", attrs)

    @staticmethod
    def trace_id(span: object) -> str | None:
        context = getattr(span, "get_span_context", lambda: None)()
        trace_id = getattr(context, "trace_id", 0)
        return f"{trace_id:032x}" if trace_id else None


class _NoopSpan:
    def set_attribute(self, *_args: object, **_kwargs: object) -> None:
        return None

    def set_attributes(self, *_args: object, **_kwargs: object) -> None:
        return None

    def record_exception(self, *_args: object, **_kwargs: object) -> None:
        return None

    def set_status(self, *_args: object, **_kwargs: object) -> None:
        return None


__all__ = ["RetrievalTelemetry", "RetrievalTrace"]

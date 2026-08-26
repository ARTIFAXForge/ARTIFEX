from __future__ import annotations

import asyncio

from artifex.rag.graphrag.models import GraphRAGContext
from artifex.rag.graphrag.selector import GraphRAGBackendSelector, GraphRAGBackendSettings


class _Backend:
    def __init__(self, result=None, error: Exception | None = None, delay: float = 0.0) -> None:
        self.result = result
        self.error = error
        self.delay = delay

    async def retrieve(self, *, workspace_id: str, query: str, top_k: int) -> GraphRAGContext:
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.result


def _selector(primary: _Backend, fallback: _Backend, **overrides) -> GraphRAGBackendSelector:
    settings = GraphRAGBackendSettings(
        primary="primary",
        fallback="fallback",
        timeout_seconds=overrides.pop("timeout_seconds", 0.01),
        **overrides,
    )
    return GraphRAGBackendSelector({"primary": primary, "fallback": fallback}, settings)


def test_selector_returns_primary_without_fallback() -> None:
    primary = GraphRAGContext(direct_evidence=({"evidence_id": "p"},))
    backend, context, metadata = asyncio.run(_selector(_Backend(primary), _Backend()).retrieve(workspace_id="ws", query="q", top_k=5))
    assert backend == "primary"
    assert context == primary
    assert metadata == {"fallback_used": False, "fallback_reason": None}


def test_selector_falls_back_on_timeout_and_records_reason() -> None:
    fallback = GraphRAGContext(direct_evidence=({"evidence_id": "f"},))
    backend, context, metadata = asyncio.run(_selector(_Backend(delay=1), _Backend(fallback)).retrieve(workspace_id="ws", query="q", top_k=5))
    assert backend == "fallback"
    assert context == fallback
    assert metadata == {"fallback_used": True, "fallback_reason": "timeout"}


def test_selector_falls_back_on_empty_and_error() -> None:
    fallback = GraphRAGContext(direct_evidence=({"evidence_id": "f"},))
    for primary in (_Backend(GraphRAGContext()), _Backend(error=RuntimeError("primary failed"))):
        backend, context, metadata = asyncio.run(_selector(primary, _Backend(fallback)).retrieve(workspace_id="ws", query="q", top_k=5))
        assert backend == "fallback"
        assert context == fallback
        assert metadata["fallback_used"] is True
        assert metadata["fallback_reason"] in {"empty", "error"}

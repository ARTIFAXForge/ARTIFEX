from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from artifex.rag.graphrag.workspace import GraphRAGWorkspace
from artifex.rag.workspace_retrieval_readiness import (
    BootstrapCode,
    EvidenceReadiness,
    GraphReadiness,
    ReadinessStatus,
    SQLReadiness,
    WorkspaceRetrievalBootstrapService,
    WorkspaceRetrievalReadiness,
    WorkspaceRetrievalReadinessService,
)


def _state(*, overall: str = "partial", evidence: EvidenceReadiness | None = None, graph: GraphReadiness | None = None) -> WorkspaceRetrievalReadiness:
    return WorkspaceRetrievalReadiness(
        "ws-1",
        SQLReadiness("ready", 1),
        evidence or EvidenceReadiness("empty"),
        graph or GraphReadiness("missing"),
        overall,
    )


class _Readiness:
    def __init__(self, *states: WorkspaceRetrievalReadiness) -> None:
        self.states = list(states)
        self.calls = 0

    async def check(self, **kwargs):
        state = self.states[min(self.calls, len(self.states) - 1)]
        self.calls += 1
        return state


class _Projector:
    def __init__(self) -> None:
        self.calls = 0

    async def project_workspace(self, **kwargs):
        self.calls += 1
        return SimpleNamespace(upserted=2, failed=0)


class _Indexer:
    def __init__(self) -> None:
        self.calls = 0

    async def build(self, workspace_id):
        self.calls += 1
        return SimpleNamespace(document_count=2)


class _Source:
    def __init__(self, documents):
        self.documents = documents

    async def list_documents(self, workspace_id):
        return self.documents


def test_bootstrap_skips_when_already_ready() -> None:
    state = _state(overall="ready", evidence=EvidenceReadiness("ready", 1, 1, sparse_ready=True, dense_ready=True, hybrid_ready=True), graph=GraphReadiness("ready", True, True, True, True))
    projector = _Projector()
    indexer = _Indexer()
    result = asyncio.run(WorkspaceRetrievalBootstrapService(_Readiness(state), evidence_projector=projector, graph_indexer=indexer, graph_source_provider=_Source([object()])).bootstrap(workspace_id="ws-1"))
    assert result.actions[0].code == BootstrapCode.ALREADY_READY
    assert projector.calls == 0
    assert indexer.calls == 0


def test_bootstrap_does_not_invent_missing_source_data() -> None:
    state = _state(evidence=EvidenceReadiness("empty"), graph=GraphReadiness("missing"))
    projector = _Projector()
    indexer = _Indexer()
    result = asyncio.run(WorkspaceRetrievalBootstrapService(_Readiness(state), evidence_projector=projector, graph_indexer=indexer, graph_source_provider=_Source([])).bootstrap(workspace_id="ws-1"))
    codes = {action.code for action in result.actions}
    assert BootstrapCode.EVIDENCE_SOURCE_DATA_MISSING in codes
    assert BootstrapCode.GRAPH_SOURCE_DATA_MISSING in codes
    assert projector.calls == 0
    assert indexer.calls == 0


def test_bootstrap_projects_and_indexes_only_when_needed() -> None:
    before = _state(evidence=EvidenceReadiness("partial", 2, 2, qdrant_expected_count=2, missing=("ev-1",)), graph=GraphReadiness("missing"))
    after = _state(overall="partial", evidence=EvidenceReadiness("ready", 2, 2, sparse_ready=True, dense_ready=True, hybrid_ready=True), graph=GraphReadiness("ready", True, True, True, True))
    projector = _Projector()
    indexer = _Indexer()
    result = asyncio.run(WorkspaceRetrievalBootstrapService(_Readiness(before, after), evidence_projector=projector, graph_indexer=indexer, graph_source_provider=_Source([object()])).bootstrap(workspace_id="ws-1"))
    assert projector.calls == 1
    assert indexer.calls == 1
    assert {action.code for action in result.actions} >= {"projection_missing", "graph_index"}


def test_bootstrap_is_idempotent_on_second_run() -> None:
    before = _state(evidence=EvidenceReadiness("partial", 1, 1, qdrant_expected_count=1, missing=("ev-1",)), graph=GraphReadiness("missing"))
    ready = _state(overall="ready", evidence=EvidenceReadiness("ready", 1, 1, sparse_ready=True, dense_ready=True, hybrid_ready=True), graph=GraphReadiness("ready", True, True, True, True))
    projector = _Projector()
    indexer = _Indexer()
    service = WorkspaceRetrievalBootstrapService(_Readiness(before, ready, ready), evidence_projector=projector, graph_indexer=indexer, graph_source_provider=_Source([object()]))
    first = asyncio.run(service.bootstrap(workspace_id="ws-1"))
    second = asyncio.run(service.bootstrap(workspace_id="ws-1"))
    assert first.after.overall == "ready"
    assert second.actions[0].code == BootstrapCode.ALREADY_READY
    assert projector.calls == 1
    assert indexer.calls == 1


def test_graph_readiness_reports_missing_workspace(tmp_path: Path) -> None:
    service = WorkspaceRetrievalReadinessService.__new__(WorkspaceRetrievalReadinessService)
    service._graph_workspace_factory = lambda workspace_id: GraphRAGWorkspace(tmp_path / workspace_id)
    service._graph_retriever = None
    result = asyncio.run(service._check_graph(workspace_id="ws-missing"))
    assert result.status == ReadinessStatus.MISSING
    assert result.workspace_exists is False


def test_graph_readiness_requires_input_index_and_search(tmp_path: Path) -> None:
    workspace = GraphRAGWorkspace(tmp_path / "ws-1")
    workspace.prepare()
    workspace.documents_path.write_text('{"id":"doc-1"}\n', encoding="utf-8")
    for name in ("entities.parquet", "relationships.parquet", "text_units.parquet"):
        (workspace.output_dir / name).write_bytes(b"artifact")

    class _Graph:
        async def local_search(self, workspace_id, query):
            return SimpleNamespace(answer="ok", context=None)

    service = WorkspaceRetrievalReadinessService.__new__(WorkspaceRetrievalReadinessService)
    service._graph_workspace_factory = lambda workspace_id: workspace
    service._graph_retriever = _Graph()
    result = asyncio.run(service._check_graph(workspace_id="ws-1"))
    assert result.status == ReadinessStatus.READY
    assert result.search_ready is True

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

import artifex.agent.tools.jobs as jobs_module
from artifex.agent.contracts import (
    DecisionSource,
    RiskLevel,
    SupervisionMode,
    ToolExecutionContext,
    VersionedRef,
)
from artifex.agent.tools.jobs import HybridJobSearchHandler, SearchJobsToolInput
from artifex.identity.permissions import Permission
from artifex.storage.neo4j.graph import GraphJobSearchCandidate
from artifex.storage.postgres.jobs import JobSearchCandidateRow
from artifex.storage.qdrant.catalog import CatalogHit, CatalogSemanticUnavailable


class _Session:
    def __init__(self) -> None:
        self.info: dict[str, object] = {}
        self.rollbacks = 0

    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def rollback(self) -> None:
        self.rollbacks += 1


class _SessionFactory:
    def __init__(self) -> None:
        self.sessions: list[_Session] = []

    def __call__(self) -> _Session:
        session = _Session()
        self.sessions.append(session)
        return session


class _Repository:
    def __init__(self, *, graph_complete: bool, mismatch: bool = False) -> None:
        self.graph_complete = graph_complete
        self.mismatch = mismatch
        self.search_candidate_pairs: list[object] = []

    async def published_graph_is_complete(self) -> bool:
        return self.graph_complete

    async def search_published_candidates(self, **kwargs: Any):
        candidate_pairs = kwargs.get("candidate_pairs")
        self.search_candidate_pairs.append(candidate_pairs)
        version_id = (
            "jobv_stale" if self.mismatch and candidate_pairs is not None else "jobv_1"
        )
        return [
            JobSearchCandidateRow(
                job_id="job_1",
                job_version_id=version_id,
                job_number="JOB-000001",
                job_name="AI 工程师",
                normalized_name="ai 工程师",
                field="artificial_intelligence",
                field_name="人工智能",
                level="senior",
                status="published",
                version=1,
                definition="负责 AI 平台",
                confidence=0.9,
                updated_at=datetime(2026, 8, 22, tzinfo=UTC),
            )
        ]


class _Handler(HybridJobSearchHandler):
    def __init__(
        self,
        factory: _SessionFactory,
        *,
        graph_error: bool = False,
        graph_empty: bool = False,
    ) -> None:
        super().__init__(factory, object())  # type: ignore[arg-type]
        self.graph_error = graph_error
        self.graph_empty = graph_empty

    async def _resolve_filters(self, *_args: object, **_kwargs: object):
        return _resolved(), True

    async def _search_graph(self, *_args: object, **_kwargs: object):
        if self.graph_error:
            raise OSError("neo4j unavailable")
        if self.graph_empty:
            return ()
        return (
            GraphJobSearchCandidate(
                job_id="job_1",
                job_version_id="jobv_1",
                projection_revision=1,
            ),
        )


@pytest.mark.parametrize(
    ("graph_complete", "mismatch", "expected_backend", "expected_calls"),
    [
        (True, False, "neo4j_postgres", 1),
        (False, False, "postgres", 1),
        (True, True, "postgres", 2),
    ],
)
def test_hybrid_search_revalidates_graph_before_returning(
    monkeypatch: pytest.MonkeyPatch,
    graph_complete: bool,
    mismatch: bool,
    expected_backend: str,
    expected_calls: int,
) -> None:
    factory = _SessionFactory()
    repository = _Repository(graph_complete=graph_complete, mismatch=mismatch)
    _install_fakes(monkeypatch, repository)

    output = asyncio.run(
        _Handler(factory).invoke(
            SearchJobsToolInput(name_query="AI 工程"),
            context=_context(),
        )
    )

    assert output.query_backend == expected_backend
    assert len(repository.search_candidate_pairs) == expected_calls
    assert all(session.rollbacks == 1 for session in factory.sessions)


def test_hybrid_search_falls_back_on_neo4j_driver_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _SessionFactory()
    repository = _Repository(graph_complete=True)
    _install_fakes(monkeypatch, repository)

    output = asyncio.run(
        _Handler(factory, graph_error=True).invoke(
            SearchJobsToolInput(name_query="AI 工程"),
            context=_context(),
        )
    )

    assert output.query_backend == "postgres"
    assert repository.search_candidate_pairs == [None]


def test_hybrid_search_retries_fuzzy_names_when_graph_has_no_literal_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _SessionFactory()
    repository = _Repository(graph_complete=True)
    _install_fakes(monkeypatch, repository)

    output = asyncio.run(
        _Handler(factory, graph_empty=True).invoke(
            SearchJobsToolInput(name_query="人工智能算法"),
            context=_context(),
        )
    )

    assert output.query_backend == "postgres"
    assert repository.search_candidate_pairs == [None]


class _SemanticIndex:
    def __init__(self, *, failure: bool = False) -> None:
        self.failure = failure
        self.queries: list[dict[str, object]] = []

    async def search(self, **kwargs: object):
        self.queries.append(kwargs)
        if self.failure:
            raise CatalogSemanticUnavailable("qdrant unavailable")
        return (
            CatalogHit(
                document_id="job_semantic",
                version_id="jobv_semantic",
                content_hash="hash-semantic",
                score=0.93,
                rank=1,
            ),
        )


class _SemanticRepository(_Repository):
    def __init__(self, *, stale_semantic: bool = False) -> None:
        super().__init__(graph_complete=False)
        self.stale_semantic = stale_semantic
        self.search_calls: list[dict[str, Any]] = []

    async def search_published_candidates(self, **kwargs: Any):
        self.search_calls.append(kwargs)
        candidate_pairs = kwargs.get("candidate_pairs")
        self.search_candidate_pairs.append(candidate_pairs)
        if candidate_pairs is not None:
            if self.stale_semantic:
                return []
            return [_row("job_semantic", "jobv_semantic", "智能检索工程师")]
        return [_row("job_lexical", "jobv_lexical", "AI 工程师")]


def test_semantic_job_search_revalidates_then_unions_lexical_recall(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _SessionFactory()
    repository = _SemanticRepository()
    index = _SemanticIndex()
    selected_rows: list[str] = []
    _install_fakes(monkeypatch, repository)

    async def build(_repository, rows, **_kwargs):
        selected_rows.extend(row.job_id for row in rows)
        return ()

    monkeypatch.setattr(jobs_module, "_build_items", build)
    output = asyncio.run(
        HybridJobSearchHandler(
            factory,
            semantic_index=index,  # type: ignore[arg-type]
            semantic_mode="active",
            semantic_candidate_k=50,
        ).invoke(
            SearchJobsToolInput(name_query="语义 AI 工程", limit=10),
            context=_context(),
        )
    )

    assert output.query_backend == "qdrant_postgres"
    assert selected_rows == ["job_semantic", "job_lexical"]
    assert repository.search_calls[0]["candidate_pairs"] == (
        ("job_semantic", "jobv_semantic"),
    )
    assert repository.search_calls[0]["normalized_name_query"] is None
    assert repository.search_calls[1].get("candidate_pairs") is None
    assert repository.search_calls[1]["normalized_name_query"] == "语义 ai 工程"


@pytest.mark.parametrize("failure", [False, True])
def test_semantic_job_search_degrades_to_postgres_when_index_is_unusable(
    monkeypatch: pytest.MonkeyPatch,
    failure: bool,
) -> None:
    factory = _SessionFactory()
    repository = _SemanticRepository(stale_semantic=not failure)
    _install_fakes(monkeypatch, repository)

    output = asyncio.run(
        HybridJobSearchHandler(
            factory,
            semantic_index=_SemanticIndex(failure=failure),  # type: ignore[arg-type]
            semantic_mode="active",
        ).invoke(
            SearchJobsToolInput(name_query="语义 AI 工程"),
            context=_context(),
        )
    )

    assert output.query_backend == "postgres"
    assert repository.search_candidate_pairs[-1] is None


def _install_fakes(
    monkeypatch: pytest.MonkeyPatch,
    repository: _Repository,
) -> None:
    monkeypatch.setattr(jobs_module, "JobRepository", lambda _session: repository)

    async def resolve(*_args: object, **_kwargs: object):
        return _resolved()

    async def build(*_args: object, **_kwargs: object):
        return ()

    monkeypatch.setattr(jobs_module, "_resolve_with_repository", resolve)
    monkeypatch.setattr(jobs_module, "_build_items", build)


def _resolved():
    return jobs_module._ResolvedFilters(  # noqa: SLF001
        skill_ids=(),
        field_codes=(),
        unresolved_skill_ids=(),
        unresolved_skill_names=(),
        unresolved_field_codes=(),
        unsatisfiable=False,
    )


def _context() -> ToolExecutionContext:
    return ToolExecutionContext(
        run_id="run_1",
        authorization_snapshot_ref=VersionedRef(id="authz_1", revision=1),
        workspace_id="workspace_1",
        actor_id="user_1",
        purpose="查询岗位信息",
        mode=SupervisionMode.ASK_ME,
        permissions=(Permission.AGENT_RUN, Permission.CATALOG_READ),
        enabled_decision_sources=(DecisionSource.HUMAN,),
        maximum_tool_risk=RiskLevel.R2,
    )


def _row(job_id: str, version_id: str, name: str) -> JobSearchCandidateRow:
    return JobSearchCandidateRow(
        job_id=job_id,
        job_version_id=version_id,
        job_number=f"JOB-{job_id}",
        job_name=name,
        normalized_name=name.casefold(),
        field="artificial_intelligence",
        field_name="人工智能",
        level="senior",
        status="published",
        version=1,
        definition="负责 AI 平台",
        confidence=0.9,
        updated_at=datetime(2026, 8, 22, tzinfo=UTC),
    )

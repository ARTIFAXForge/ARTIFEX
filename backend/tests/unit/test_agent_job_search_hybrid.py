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

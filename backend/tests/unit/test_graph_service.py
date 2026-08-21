from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from artifex.api.schemas.graph import SnapshotCreateRequest
from artifex.main import create_app
from artifex.models.graph_snapshot import GraphSnapshot
from artifex.ontology.graph_service import (
    FieldGraphNotFoundError,
    GraphService,
    GraphSnapshotNotFoundError,
    JobGraphNotFoundError,
)
from artifex.storage.neo4j.graph import (
    FieldGraphNotFoundError as RepoFieldGraphNotFoundError,
)
from artifex.storage.neo4j.graph import (
    JobGraphNotFoundError as RepoJobGraphNotFoundError,
)
from artifex.storage.neo4j.graph import Neo4jGraphRepository


class _FakeNeoResult:
    def __init__(
        self,
        records: list[dict[str, Any]] | None = None,
        single_record: dict[str, Any] | None = None,
    ) -> None:
        self._records = records or []
        self._single = single_record
        self.consumed = False

    async def single(self) -> dict[str, Any] | None:
        return self._single

    def __aiter__(self):
        return self

    async def __anext__(self) -> dict[str, Any]:
        if not self._records:
            raise StopAsyncIteration
        return self._records.pop(0)

    async def consume(self) -> None:
        self.consumed = True


def test_snapshot_create_request_rejects_obsolete_filter_shape() -> None:
    with pytest.raises(ValidationError):
        SnapshotCreateRequest.model_validate(
            {
                "field": "ai",
                "source_ids": ["src_1"],
            }
        )


def test_graph_routes_publish_typed_success_responses() -> None:
    openapi = create_app().openapi()
    expected = {
        ("/api/v1/graphs/jobs/{job_id}", "get", "200"): "JobGraphResponse",
        ("/api/v1/graphs/fields/{field}", "get", "200"): "FieldGraphResponse",
        ("/api/v1/graphs/snapshots", "post", "201"): "SnapshotBuildResponse",
        (
            "/api/v1/graphs/snapshots/{snapshot_id}/export",
            "get",
            "200",
        ): "SnapshotExportResponse",
    }

    for (path, method, status_code), schema_name in expected.items():
        schema = openapi["paths"][path][method]["responses"][status_code]["content"][
            "application/json"
        ]["schema"]
        assert schema == {"$ref": f"#/components/schemas/{schema_name}"}

    assert (
        openapi["paths"]["/api/v1/graphs/snapshots"]["post"]["operationId"]
        == "createGraphSnapshot"
    )


def test_graph_snapshot_model_matches_persisted_constraints() -> None:
    constraint_names = {
        constraint.name for constraint in GraphSnapshot.__table__.constraints
    }
    index_names = {index.name for index in GraphSnapshot.__table__.indexes}

    assert {
        "ck_graph_snapshots_status",
        "ck_graph_snapshots_job_count",
        "ck_graph_snapshots_skill_count",
        "ck_graph_snapshots_field_count",
        "ck_graph_snapshots_evidence_count",
        "ck_graph_snapshots_source_count",
        "ck_graph_snapshots_edge_count",
    } <= constraint_names
    assert "ix_graph_snapshots_created_at" in index_names


class _FakeNeoTransaction:
    def __init__(self) -> None:
        self.queries_run: list[tuple[str, dict[str, Any]]] = []
        self._scripted: list[_FakeNeoResult] = []

    def script_result(self, result: _FakeNeoResult) -> None:
        self._scripted.append(result)

    async def run(
        self,
        query: str,
        parameters: dict[str, Any] | None = None,
    ) -> _FakeNeoResult:
        self.queries_run.append((query, parameters or {}))
        if self._scripted:
            return self._scripted.pop(0)
        return _FakeNeoResult()


def _job_graph_result() -> dict[str, Any]:
    return {
        "job": {
            "job_id": "job_001",
            "name": "ML Engineer",
            "field": "ai",
            "status": "published",
            "projected_at": datetime(2026, 7, 27, tzinfo=UTC),
        },
        "field": {"code": "ai", "name": "AI"},
        "skills": [
            {
                "relationship": {
                    "type": "REQUIRES",
                    "edge_id": "e1",
                    "weight": 0.8,
                    "confidence": 0.9,
                },
                "skill": {
                    "skill_id": "py",
                    "name": "Python",
                    "category": "language",
                },
            }
        ],
        "evidences": [
            {
                "evidence": {"evidence_id": "ev1", "confidence": 0.95},
                "source": {"source_id": "s1", "name": "Indeed"},
            }
        ],
    }


def test_read_job_graph_returns_structured_data() -> None:
    transaction = _FakeNeoTransaction()
    transaction.script_result(_FakeNeoResult(single_record={
        "job": {"job_id": "job_001", "name": "ML Engineer"},
        "field": {"code": "ai", "name": "AI"},
    }))
    transaction.script_result(_FakeNeoResult(records=[
        {"relationship": {"edge_id": "e1", "weight": 0.8}, "skill": {"skill_id": "py"}, "rel_type": "REQUIRES"},
    ]))
    transaction.script_result(_FakeNeoResult(records=[
        {"evidence": {"evidence_id": "ev1"}, "source": {"source_id": "s1"}},
    ]))
    repository = Neo4jGraphRepository(transaction)  # type: ignore[arg-type]

    async def run() -> dict[str, Any]:
        return await repository.read_job_graph("job_001")

    result = asyncio.run(run())
    assert result["job"]["job_id"] == "job_001"
    assert result["field"]["code"] == "ai"
    assert len(result["skills"]) == 1
    assert result["skills"][0]["relationship"]["type"] == "REQUIRES"
    assert len(result["evidences"]) == 1
    assert result["evidences"][0]["source"]["source_id"] == "s1"


def test_read_job_graph_raises_when_missing() -> None:
    transaction = _FakeNeoTransaction()
    transaction.script_result(_FakeNeoResult(single_record=None))
    repository = Neo4jGraphRepository(transaction)  # type: ignore[arg-type]

    async def run() -> None:
        await repository.read_job_graph("missing")

    with pytest.raises(RepoJobGraphNotFoundError):
        asyncio.run(run())


def test_read_field_graph_returns_structured_data() -> None:
    transaction = _FakeNeoTransaction()
    transaction.script_result(_FakeNeoResult(single_record={
        "field": {"code": "ai", "name": "AI"},
    }))
    transaction.script_result(_FakeNeoResult(records=[
        {"job": {"job_id": "job_001", "name": "ML Engineer"}},
        {"job": {"job_id": "job_002", "name": "Data Scientist"}},
    ]))
    transaction.script_result(_FakeNeoResult(records=[
        {
            "relationship": {"edge_id": "e1", "weight": 0.8},
            "skill": {"skill_id": "py"},
            "rel_type": "REQUIRES",
            "job_id": "job_001",
        },
    ]))
    transaction.script_result(_FakeNeoResult(records=[
        {"evidence": {"evidence_id": "ev1"}, "source": {"source_id": "s1"}},
    ]))
    transaction.script_result(_FakeNeoResult(records=[]))
    repository = Neo4jGraphRepository(transaction)  # type: ignore[arg-type]

    async def run() -> dict[str, Any]:
        return await repository.read_field_graph("ai")

    result = asyncio.run(run())
    assert result["field"]["code"] == "ai"
    assert len(result["jobs"]) == 2
    assert len(result["skill_edges"]) == 1
    assert result["skill_edges"][0]["relationship"]["job_id"] == "job_001"
    assert "job_001" in result["evidences_by_job"]
    assert "job_002" in result["evidences_by_job"]


def test_read_field_graph_raises_when_missing() -> None:
    transaction = _FakeNeoTransaction()
    transaction.script_result(_FakeNeoResult(single_record=None))
    repository = Neo4jGraphRepository(transaction)  # type: ignore[arg-type]

    async def run() -> None:
        await repository.read_field_graph("missing")

    with pytest.raises(RepoFieldGraphNotFoundError):
        asyncio.run(run())


def test_read_full_graph_returns_nodes_edges_and_stats() -> None:
    transaction = _FakeNeoTransaction()
    transaction.script_result(_FakeNeoResult(records=[
        {
            "element_id": "4:xxx:1",
            "labels": ["Job"],
            "properties": {"job_id": "j1"},
        },
        {
            "element_id": "4:xxx:2",
            "labels": ["Skill"],
            "properties": {"skill_id": "s1"},
        },
    ]))
    transaction.script_result(_FakeNeoResult(records=[
        {
            "source_id": 1,
            "target_id": 2,
            "source_element_id": "4:xxx:1",
            "target_element_id": "4:xxx:2",
            "relationship_id": "5:xxx:99",
            "rel_type": "REQUIRES",
            "properties": {"weight": 0.8},
        },
    ]))
    transaction.script_result(_FakeNeoResult(single_record={
        "job_count": 1,
        "skill_count": 1,
        "field_count": 1,
        "evidence_count": 0,
        "source_count": 0,
    }))
    repository = Neo4jGraphRepository(transaction)  # type: ignore[arg-type]

    async def run() -> dict[str, Any]:
        return await repository.read_full_graph()

    result = asyncio.run(run())
    assert len(result["nodes"]) == 2
    assert result["nodes"][0]["labels"] == ["Job"]
    assert len(result["edges"]) == 1
    assert result["edges"][0]["rel_type"] == "REQUIRES"
    assert result["edges"][0]["properties"]["type"] == "REQUIRES"
    assert result["stats"]["job_count"] == 1

    # 每个节点必须带 element_id，否则边的两个端点无法关联回节点，导出图无法绘制。
    node_element_ids = {node["element_id"] for node in result["nodes"]}
    assert node_element_ids == {"4:xxx:1", "4:xxx:2"}
    edge = result["edges"][0]
    assert edge["source_element_id"] in node_element_ids
    assert edge["target_element_id"] in node_element_ids


def _make_service() -> tuple[GraphService, MagicMock, MagicMock]:
    pg_factory = MagicMock()
    neo_factory = MagicMock()
    service = GraphService(
        postgres_session_factory=pg_factory,
        neo4j_session_factory=neo_factory,
    )
    return service, pg_factory, neo_factory


def _mock_neo4j_session(
    neo_factory: MagicMock,
    transaction: _FakeNeoTransaction,
) -> MagicMock:
    session = MagicMock()
    session.begin_transaction = AsyncMock(return_value=transaction)
    session.close = AsyncMock()
    neo_factory.return_value.__aenter__ = AsyncMock(return_value=session)
    neo_factory.return_value.__aexit__ = AsyncMock(return_value=False)
    return session


def _mock_pg_session(pg_factory: MagicMock) -> MagicMock:
    session = MagicMock()
    session.commit = AsyncMock()
    session.flush = AsyncMock()
    session.close = AsyncMock()
    session.execute = AsyncMock()
    pg_factory.return_value.__aenter__ = AsyncMock(return_value=session)
    pg_factory.return_value.__aexit__ = AsyncMock(return_value=False)
    return session


def test_graph_service_get_job_graph_routes_not_found() -> None:
    service, _, neo_factory = _make_service()
    transaction = _FakeNeoTransaction()
    transaction.script_result(_FakeNeoResult(single_record=None))
    _mock_neo4j_session(neo_factory, transaction)

    async def run() -> None:
        await service.get_job_graph("missing")

    with pytest.raises(JobGraphNotFoundError):
        asyncio.run(run())


def test_graph_service_get_field_graph_routes_not_found() -> None:
    service, _, neo_factory = _make_service()
    transaction = _FakeNeoTransaction()
    transaction.script_result(_FakeNeoResult(single_record=None))
    _mock_neo4j_session(neo_factory, transaction)

    async def run() -> None:
        await service.get_field_graph("missing")

    with pytest.raises(FieldGraphNotFoundError):
        asyncio.run(run())


def test_graph_service_build_snapshot_persists_graph_payload() -> None:
    service, pg_factory, neo_factory = _make_service()
    neo_tx = _FakeNeoTransaction()
    neo_tx.script_result(_FakeNeoResult(records=[
        {
            "element_id": "4:xxx:1",
            "labels": ["Job"],
            "properties": {"job_id": "j1"},
        },
    ]))
    neo_tx.script_result(_FakeNeoResult(records=[]))
    neo_tx.script_result(_FakeNeoResult(single_record={
        "job_count": 1,
        "skill_count": 0,
        "field_count": 0,
        "evidence_count": 0,
        "source_count": 0,
    }))
    _mock_neo4j_session(neo_factory, neo_tx)

    pg_session = _mock_pg_session(pg_factory)

    async def run():
        return await service.build_snapshot(rebuild=False, label="test")

    result = asyncio.run(run())
    assert result.snapshot_id.startswith("snapshot_")
    assert result.job_count == 1
    assert result.rebuild_performed is False
    assert result.edge_count == 0
    pg_session.add.assert_called_once()
    added_snapshot = pg_session.add.call_args[0][0]
    assert isinstance(added_snapshot, GraphSnapshot)
    assert added_snapshot.job_count == 1
    assert added_snapshot.status == "ready"
    assert added_snapshot.payload["stats"]["job_count"] == 1
    pg_session.commit.assert_awaited_once()


def test_graph_service_export_snapshot_returns_payload() -> None:
    from artifex.storage.postgres.graph_snapshots import GraphSnapshotRepository

    service, pg_factory, _ = _make_service()
    snapshot = GraphSnapshot(
        snapshot_id="snap_001",
        label="test",
        job_count=1,
        skill_count=2,
        field_count=1,
        evidence_count=3,
        source_count=1,
        edge_count=2,
        payload={
            "nodes": [{"labels": ["Job"], "properties": {"job_id": "j1"}}],
            "edges": [],
            "stats": {"job_count": 1},
        },
        created_at=datetime(2026, 7, 27, tzinfo=UTC),
        status="ready",
    )

    async def fake_get(snapshot_id: str) -> GraphSnapshot:
        assert snapshot_id == "snap_001"
        return snapshot

    _mock_pg_session(pg_factory)
    repo = MagicMock(spec=GraphSnapshotRepository)
    repo.get = AsyncMock(side_effect=fake_get)

    with patch(
        "artifex.ontology.graph_service.GraphSnapshotRepository",
        return_value=repo,
    ):
        async def run():
            return await service.export_snapshot("snap_001")

        export = asyncio.run(run())

    assert export.snapshot_id == "snap_001"
    assert export.label == "test"
    assert export.stats["job_count"] == 1
    assert len(export.nodes) == 1


def test_graph_service_export_snapshot_not_found() -> None:
    from artifex.storage.postgres.graph_snapshots import GraphSnapshotRepository

    service, pg_factory, _ = _make_service()
    _mock_pg_session(pg_factory)
    repo = MagicMock(spec=GraphSnapshotRepository)
    repo.get = AsyncMock(side_effect=GraphSnapshotNotFoundError("not found"))

    with patch(
        "artifex.ontology.graph_service.GraphSnapshotRepository",
        return_value=repo,
    ):
        async def run() -> None:
            await service.export_snapshot("missing")

        with pytest.raises(GraphSnapshotNotFoundError):
            asyncio.run(run())

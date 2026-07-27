import asyncio
import base64
import json
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from artifex.api.routers.graphs import (
    create_graph_snapshot,
    export_graph_snapshot,
    get_field_graph,
    get_job_graph,
)
from artifex.api.schemas.graph import (
    CreateGraphSnapshotRequest,
    GraphExportFormat,
    GraphLevel,
    GraphView,
)
from artifex.graph.service import (
    GraphNotFoundError,
    GraphService,
    GraphSnapshotNotFoundError,
)
from artifex.main import create_app
from artifex.models.graph_snapshot import GraphSnapshot
from artifex.storage.neo4j.graph_queries import (
    GraphQueryResult,
    Neo4jGraphQueryRepository,
)


def query_result() -> GraphQueryResult:
    return GraphQueryResult(
        field="artificial_intelligence",
        graph_version="jobv_001",
        nodes=[
            {
                "node_id": "job_001",
                "node_type": "job",
                "label": "AI 应用工程师",
                "properties": {"status": "published"},
            },
            {
                "node_id": "skill_python",
                "node_type": "skill",
                "label": "Python",
                "properties": {"category": "programming_language"},
            },
        ],
        edges=[
            {
                "edge_id": "jobvskill_001",
                "source": "job_001",
                "target": "skill_python",
                "edge_type": "requires_skill",
                "properties": {
                    "weight": 0.9,
                    "confidence": 0.95,
                    "evidence_ids": ["ev_001"],
                },
            }
        ],
    )


def make_service() -> tuple[GraphService, MagicMock, MagicMock]:
    query_repository = MagicMock()
    query_repository.get_job_graph = AsyncMock(return_value=query_result())
    query_repository.get_field_graph = AsyncMock(return_value=query_result())
    snapshot_repository = MagicMock()
    snapshot_repository.add = MagicMock()
    snapshot_repository.flush = AsyncMock()
    snapshot_repository.get = AsyncMock()
    return (
        GraphService(query_repository, snapshot_repository),
        query_repository,
        snapshot_repository,
    )


def test_neo4j_query_repository_uses_checked_in_queries() -> None:
    job_record = {
        "job_node": query_result().nodes[0],
        "skill_nodes": query_result().nodes[1:],
        "skill_edges": query_result().edges,
        "field": "artificial_intelligence",
        "graph_version": "jobv_001",
    }
    field_record = {
        "nodes": query_result().nodes,
        "edges": query_result().edges,
        "field": "artificial_intelligence",
    }
    first_result = MagicMock()
    first_result.single = AsyncMock(return_value=job_record)
    second_result = MagicMock()
    second_result.single = AsyncMock(return_value=field_record)
    transaction = MagicMock()
    transaction.run = AsyncMock(side_effect=[first_result, second_result])
    repository = Neo4jGraphQueryRepository(transaction)

    job_graph = asyncio.run(repository.get_job_graph("job_001"))
    field_graph = asyncio.run(
        repository.get_field_graph(
            "artificial_intelligence",
            source_ids=["src_001"],
            include_statuses=["published"],
        )
    )

    assert job_graph == query_result()
    assert field_graph == GraphQueryResult(
        nodes=query_result().nodes,
        edges=query_result().edges,
        field="artificial_intelligence",
    )
    first_call, second_call = transaction.run.await_args_list
    assert "MATCH (job:Job {job_id: $job_id})" in first_call.args[0]
    assert first_call.kwargs["parameters"] == {"job_id": "job_001"}
    assert "MATCH (field:Field {code: $field})" in second_call.args[0]
    assert second_call.kwargs["parameters"] == {
        "field": "artificial_intelligence",
        "source_ids": ["src_001"],
        "include_statuses": ["published"],
    }


def test_graph_service_builds_job_and_field_graphs() -> None:
    service, query_repository, _ = make_service()

    job_graph = asyncio.run(
        service.get_job_graph("job_001", view="skill", level="skill_point")
    )
    field_graph = asyncio.run(
        service.get_field_graph(
            "artificial_intelligence",
            view="skill",
            level="skill",
        )
    )

    assert job_graph["graph_id"] == "graph_job_001"
    assert job_graph["graph_version"] == "jobv_001"
    assert job_graph["schema_version"] == "1.0.0"
    assert job_graph["nodes"] == query_result().nodes
    assert field_graph["field"] == "artificial_intelligence"
    assert field_graph["level"] == "skill"
    query_repository.get_field_graph.assert_awaited_once_with(
        "artificial_intelligence",
        source_ids=None,
        include_statuses=None,
    )


def test_graph_service_reports_missing_projection() -> None:
    service, query_repository, _ = make_service()
    query_repository.get_job_graph.return_value = None
    query_repository.get_field_graph.return_value = None

    with pytest.raises(GraphNotFoundError):
        asyncio.run(
            service.get_job_graph(
                "job_missing",
                view="skill",
                level="skill_point",
            )
        )
    with pytest.raises(GraphNotFoundError):
        asyncio.run(
            service.get_field_graph(
                "missing",
                view="skill",
                level="skill_point",
            )
        )


def test_graph_service_persists_snapshot_and_exports_all_formats() -> None:
    service, query_repository, snapshot_repository = make_service()

    snapshot_id = asyncio.run(
        service.create_snapshot(
            field="artificial_intelligence",
            source_ids=["src_001"],
            include_statuses=["published"],
            snapshot_note="演示快照",
        )
    )

    assert snapshot_id.startswith("snapshot_")
    query_repository.get_field_graph.assert_awaited_once_with(
        "artificial_intelligence",
        source_ids=["src_001"],
        include_statuses=["published"],
    )
    snapshot = snapshot_repository.add.call_args.args[0]
    assert isinstance(snapshot, GraphSnapshot)
    assert snapshot.snapshot_id == snapshot_id
    assert snapshot.graph_data["snapshot_id"] == snapshot_id
    assert snapshot.graph_data["graph_version"] == snapshot_id
    snapshot_repository.flush.assert_awaited_once_with()

    snapshot_repository.get.return_value = snapshot
    for export_format, expected_fragment in (
        ("json", '"nodes"'),
        ("graphml", "<graphml"),
        ("csv", "record_type,id,source,target,type,label"),
    ):
        result = asyncio.run(service.export_snapshot(snapshot_id, export_format))
        encoded = result.download_url.split(",", maxsplit=1)[1]
        content = base64.b64decode(encoded).decode("utf-8")
        assert expected_fragment in content
        assert result.snapshot_id == snapshot_id
        assert result.expires_at > datetime.now(result.expires_at.tzinfo)


def test_graph_service_rejects_missing_snapshot() -> None:
    service, _, snapshot_repository = make_service()
    snapshot_repository.get.return_value = None

    with pytest.raises(GraphSnapshotNotFoundError):
        asyncio.run(service.export_snapshot("snapshot_missing", "json"))


def test_graph_router_maps_results_and_not_found_errors() -> None:
    service = MagicMock(spec=GraphService)
    service.get_job_graph = AsyncMock(
        return_value={
            "job_id": "job_001",
            "view": "skill",
            "level": "skill_point",
            "nodes": query_result().nodes,
            "edges": query_result().edges,
        }
    )
    body = asyncio.run(
        get_job_graph(
            "job_001",
            service,
            GraphView.SKILL,
            GraphLevel.SKILL_POINT,
        )
    )
    assert body["success"] is True
    assert body["data"]["job_id"] == "job_001"

    service.get_field_graph = AsyncMock(side_effect=GraphNotFoundError)
    response = asyncio.run(
        get_field_graph(
            "artificial_intelligence",
            service,
            GraphView.SKILL,
            GraphLevel.SKILL_POINT,
        )
    )
    assert response.status_code == 404
    assert json.loads(response.body)["error"]["code"] == "GRAPH_NOT_FOUND"


def test_snapshot_router_returns_usable_snapshot_id() -> None:
    service = MagicMock(spec=GraphService)
    service.create_snapshot = AsyncMock(return_value="snapshot_001")
    body = asyncio.run(
        create_graph_snapshot(
            CreateGraphSnapshotRequest(
                field="artificial_intelligence",
                source_ids=["src_001"],
                include_statuses=["published"],
            ),
            service,
        )
    )
    assert body["data"] == {
        "snapshot_id": "snapshot_001",
        "status": "succeeded",
    }

    service.export_snapshot = AsyncMock(
        side_effect=GraphSnapshotNotFoundError
    )
    response = asyncio.run(
        export_graph_snapshot(
            "snapshot_missing",
            service,
            GraphExportFormat.JSON,
        )
    )
    assert response.status_code == 404


def test_generated_openapi_exposes_four_graph_operations() -> None:
    schema = TestClient(create_app()).get("/openapi.json").json()
    assert schema["paths"]["/api/v1/graphs/jobs/{job_id}"]["get"][
        "operationId"
    ] == "getJobGraph"
    assert schema["paths"]["/api/v1/graphs/fields/{field}"]["get"][
        "operationId"
    ] == "getFieldGraph"
    assert schema["paths"]["/api/v1/graphs/snapshots"]["post"][
        "operationId"
    ] == "createGraphSnapshot"
    assert (
        schema["paths"]["/api/v1/graphs/snapshots"]["post"]["responses"]["201"][
            "content"
        ]["application/json"]["schema"]["$ref"]
        == "#/components/schemas/GraphSnapshotCreatedResponse"
    )
    assert schema["paths"][
        "/api/v1/graphs/snapshots/{snapshot_id}/export"
    ]["get"]["operationId"] == "exportGraphSnapshot"

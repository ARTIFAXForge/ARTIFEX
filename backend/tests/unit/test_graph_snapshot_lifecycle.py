from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import yaml
from sqlalchemy.dialects import postgresql

from artifex.api.routers.graphs import (
    delete_graph_snapshot,
    get_graph_freshness,
    get_graph_snapshot,
    list_graph_snapshots,
)
from artifex.identity.permissions import Permission
from artifex.identity.types import Principal
from artifex.main import create_app
from artifex.models.graph_snapshot import GraphSnapshot
from artifex.ontology.graph_service import (
    GraphService,
    GraphSnapshotBuildingError,
    GraphSnapshotNotFoundError,
    ProjectionFailure,
    ProjectionFreshness,
    SnapshotCompositionEntry,
    SnapshotDetail,
    SnapshotPage,
    SnapshotRef,
    SnapshotSummary as SnapshotSummaryView,
    sanitize_error_text,
)
from artifex.storage.postgres.graph_projection import (
    GraphProjectionFailureRow,
    GraphProjectionFreshnessRepository,
    GraphProjectionFreshnessSummary,
)
from artifex.storage.postgres.graph_snapshots import (
    GraphSnapshotComposition,
    GraphSnapshotRepository,
)


def _snapshot(
    snapshot_id: str = "snap_001",
    *,
    status: str = "ready",
    rebuild_started_at: datetime | None = None,
    rebuild_completed_at: datetime | None = None,
) -> GraphSnapshot:
    return GraphSnapshot(
        snapshot_id=snapshot_id,
        label="每周基线",
        job_count=12,
        skill_count=34,
        field_count=5,
        evidence_count=67,
        source_count=8,
        edge_count=90,
        payload={"nodes": [], "edges": []},
        created_at=datetime(2026, 8, 20, 3, 0, tzinfo=UTC),
        rebuild_started_at=rebuild_started_at,
        rebuild_completed_at=rebuild_completed_at,
        status=status,
    )


class _ScalarResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)

    def scalar_one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None


class _CapturingSession:
    """只记录语句、不连库的假 Session，用于断言仓库层真正下发的 SQL。"""

    def __init__(self, *, total: int = 0, rows: list[Any] | None = None) -> None:
        self.total = total
        self.rows = rows or []
        self.statements: list[Any] = []
        self.deleted: list[Any] = []

    async def scalar(self, statement: Any) -> Any:
        self.statements.append(statement)
        return self.total

    async def scalars(self, statement: Any) -> _ScalarResult:
        self.statements.append(statement)
        return _ScalarResult(self.rows)

    async def execute(self, statement: Any) -> _ScalarResult:
        self.statements.append(statement)
        return _ScalarResult(self.rows)

    async def delete(self, instance: Any) -> None:
        self.deleted.append(instance)

    async def flush(self) -> None:
        return None


def _compile(statement: Any) -> Any:
    return statement.compile(dialect=postgresql.dialect())


def _make_service() -> tuple[GraphService, MagicMock]:
    pg_factory = MagicMock()
    session = MagicMock()
    session.commit = AsyncMock()
    session.flush = AsyncMock()
    session.close = AsyncMock()
    pg_factory.return_value.__aenter__ = AsyncMock(return_value=session)
    pg_factory.return_value.__aexit__ = AsyncMock(return_value=False)
    service = GraphService(
        postgres_session_factory=pg_factory,
        neo4j_session_factory=MagicMock(),
    )
    return service, session


def test_snapshot_list_query_defers_payload_and_honours_filters() -> None:
    session = _CapturingSession(total=41, rows=[_snapshot()])
    repository = GraphSnapshotRepository(session)  # type: ignore[arg-type]

    async def run() -> tuple[list[GraphSnapshot], int]:
        return await repository.list(
            page=2,
            page_size=20,
            status="ready",
            label_contains="week_1",
            order_by="job_count",
            order="asc",
        )

    snapshots, total = asyncio.run(run())

    assert total == 41
    assert len(snapshots) == 1
    compiled = _compile(session.statements[-1])
    sql = str(compiled).replace("\n", " ")
    # 列表端点绝不能把 JSONB payload 拉进内存。
    assert "graph_snapshots.payload" not in sql
    assert "ORDER BY graph_snapshots.job_count ASC" in sql
    # LIKE 通配符必须转义，否则 label_contains 会被当成模式注入。
    assert "%week\\_1%" in set(compiled.params.values())


def test_snapshot_detail_and_latest_queries_defer_payload() -> None:
    session = _CapturingSession(rows=[_snapshot()])
    repository = GraphSnapshotRepository(session)  # type: ignore[arg-type]

    async def run() -> None:
        await repository.get_metadata("snap_001")
        await repository.get_latest()

    asyncio.run(run())

    for statement in session.statements:
        assert "graph_snapshots.payload" not in str(statement.compile(
            dialect=postgresql.dialect()
        ))


def test_snapshot_repository_delete_reports_missing_snapshot() -> None:
    session = _CapturingSession(rows=[])
    repository = GraphSnapshotRepository(session)  # type: ignore[arg-type]

    async def run() -> None:
        await repository.delete("missing")

    with pytest.raises(GraphSnapshotNotFoundError):
        asyncio.run(run())
    assert session.deleted == []


def test_projection_freshness_summary_query_targets_freshness_index() -> None:
    session = _CapturingSession()
    repository = GraphProjectionFreshnessRepository(session)  # type: ignore[arg-type]

    async def run() -> None:
        try:
            await repository.summarize()
        except AttributeError:
            # 假 Session 不返回聚合行，这里只关心语句形状。
            pass

    asyncio.run(run())

    sql = str(_compile(session.statements[0])).replace("\n", " ")
    assert "FROM graph_projection_states" in sql
    assert "graph_projection_states.resource_type" in sql
    assert "FILTER (WHERE graph_projection_states.status" in sql


def test_list_snapshots_derives_rebuild_duration_and_pagination() -> None:
    service, _ = _make_service()
    snapshot = _snapshot(
        rebuild_started_at=datetime(2026, 8, 20, 2, 59, tzinfo=UTC),
        rebuild_completed_at=datetime(2026, 8, 20, 3, 0, tzinfo=UTC),
    )
    repository = MagicMock(spec=GraphSnapshotRepository)
    repository.list = AsyncMock(return_value=([snapshot], 41))

    with patch(
        "artifex.ontology.graph_service.GraphSnapshotRepository",
        return_value=repository,
    ):

        async def run():
            return await service.list_snapshots(page=2, page_size=20)

        page = asyncio.run(run())

    assert page.total == 41
    assert page.has_more is True
    item = page.items[0]
    assert item.rebuild_performed is True
    assert item.rebuild_duration_ms == 60_000
    assert item.stats["edge_count"] == 90
    assert item.created_by is None


def test_list_snapshots_marks_last_page_without_more() -> None:
    service, _ = _make_service()
    repository = MagicMock(spec=GraphSnapshotRepository)
    repository.list = AsyncMock(return_value=([_snapshot()], 21))

    with patch(
        "artifex.ontology.graph_service.GraphSnapshotRepository",
        return_value=repository,
    ):

        async def run():
            return await service.list_snapshots(page=2, page_size=20)

        page = asyncio.run(run())

    assert page.has_more is False
    # 未重建的快照两个时间戳均为空，时长必须是 null 而不是 0。
    assert page.items[0].rebuild_duration_ms is None
    assert page.items[0].rebuild_performed is False


def test_snapshot_detail_reports_composition_shares() -> None:
    service, _ = _make_service()
    repository = MagicMock(spec=GraphSnapshotRepository)
    repository.get_metadata = AsyncMock(return_value=_snapshot())
    repository.get_composition = AsyncMock(
        return_value=GraphSnapshotComposition(
            node_kinds=("Job", "Job", "Skill"),
            rel_types=("REQUIRES",),
            payload_bytes=4096,
        )
    )

    with patch(
        "artifex.ontology.graph_service.GraphSnapshotRepository",
        return_value=repository,
    ):

        async def run():
            return await service.get_snapshot_detail("snap_001")

        detail = asyncio.run(run())

    assert detail.payload_bytes == 4096
    assert detail.export_href == "/api/v1/graphs/snapshots/snap_001/export"
    assert [(entry.key, entry.count) for entry in detail.by_node_kind] == [
        ("Job", 2),
        ("Skill", 1),
    ]
    assert detail.by_node_kind[0].share == pytest.approx(0.6667)
    assert detail.by_rel_type[0].key == "REQUIRES"
    assert detail.failure_reason is None


def test_delete_snapshot_writes_audit_log_and_commits() -> None:
    service, session = _make_service()
    repository = MagicMock(spec=GraphSnapshotRepository)
    repository.get_metadata = AsyncMock(return_value=_snapshot())
    repository.delete = AsyncMock(return_value=_snapshot())
    audit_repository = MagicMock()

    with (
        patch(
            "artifex.ontology.graph_service.GraphSnapshotRepository",
            return_value=repository,
        ),
        patch(
            "artifex.ontology.graph_service.AuditLogRepository",
            return_value=audit_repository,
        ),
    ):

        async def run() -> None:
            await service.delete_snapshot(
                "snap_001",
                actor_type="user",
                actor_id="user_1",
                request_id="req_1",
            )

        asyncio.run(run())

    repository.delete.assert_awaited_once_with("snap_001")
    audit_repository.record_graph_snapshot_deleted.assert_called_once()
    call = audit_repository.record_graph_snapshot_deleted.call_args.kwargs
    assert call["snapshot_id"] == "snap_001"
    assert call["label"] == "每周基线"
    assert call["stats"]["job_count"] == 12
    assert call["actor_type"] == "user"
    assert call["actor_id"] == "user_1"
    assert call["request_id"] == "req_1"
    session.commit.assert_awaited_once()


def test_delete_snapshot_rejects_building_snapshot() -> None:
    service, session = _make_service()
    repository = MagicMock(spec=GraphSnapshotRepository)
    repository.get_metadata = AsyncMock(return_value=_snapshot(status="building"))
    repository.delete = AsyncMock()
    audit_repository = MagicMock()

    with (
        patch(
            "artifex.ontology.graph_service.GraphSnapshotRepository",
            return_value=repository,
        ),
        patch(
            "artifex.ontology.graph_service.AuditLogRepository",
            return_value=audit_repository,
        ),
    ):

        async def run() -> None:
            await service.delete_snapshot("snap_001")

        with pytest.raises(GraphSnapshotBuildingError):
            asyncio.run(run())

    repository.delete.assert_not_awaited()
    audit_repository.record_graph_snapshot_deleted.assert_not_called()
    session.commit.assert_not_awaited()


def _freshness_service(
    summary: GraphProjectionFreshnessSummary,
    failures: tuple[GraphProjectionFailureRow, ...] = (),
    latest: GraphSnapshot | None = None,
) -> tuple[GraphService, MagicMock, MagicMock]:
    service, _ = _make_service()
    freshness_repository = MagicMock(spec=GraphProjectionFreshnessRepository)
    freshness_repository.summarize = AsyncMock(return_value=summary)
    freshness_repository.list_failures = AsyncMock(return_value=failures)
    snapshot_repository = MagicMock(spec=GraphSnapshotRepository)
    snapshot_repository.get_latest = AsyncMock(return_value=latest)
    return service, freshness_repository, snapshot_repository


def _run_freshness(
    service: GraphService,
    freshness_repository: MagicMock,
    snapshot_repository: MagicMock,
    **kwargs: Any,
):
    with (
        patch(
            "artifex.ontology.graph_service.GraphProjectionFreshnessRepository",
            return_value=freshness_repository,
        ),
        patch(
            "artifex.ontology.graph_service.GraphSnapshotRepository",
            return_value=snapshot_repository,
        ),
    ):

        async def run():
            return await service.get_projection_freshness(**kwargs)

        return asyncio.run(run())


def test_freshness_is_fresh_when_nothing_pending_or_failed() -> None:
    service, freshness_repository, snapshot_repository = _freshness_service(
        GraphProjectionFreshnessSummary(
            synced_count=7,
            pending_count=0,
            failed_count=0,
            max_revision_lag=0,
            oldest_pending_since=None,
            last_synced_at=datetime(2026, 8, 20, 4, 0, tzinfo=UTC),
        ),
        latest=_snapshot(),
    )

    freshness = _run_freshness(service, freshness_repository, snapshot_repository)

    assert freshness.overall == "fresh"
    assert freshness.failures == ()
    assert freshness.latest_snapshot is not None
    assert freshness.latest_snapshot.snapshot_id == "snap_001"
    freshness_repository.list_failures.assert_not_awaited()


def test_freshness_is_lagging_when_only_pending() -> None:
    service, freshness_repository, snapshot_repository = _freshness_service(
        GraphProjectionFreshnessSummary(
            synced_count=7,
            pending_count=2,
            failed_count=0,
            max_revision_lag=3,
            oldest_pending_since=datetime(2026, 8, 20, 1, 0, tzinfo=UTC),
            last_synced_at=None,
        )
    )

    freshness = _run_freshness(service, freshness_repository, snapshot_repository)

    assert freshness.overall == "lagging"
    assert freshness.max_revision_lag == 3
    assert freshness.latest_snapshot is None


def test_freshness_is_degraded_and_sanitizes_failure_details() -> None:
    service, freshness_repository, snapshot_repository = _freshness_service(
        GraphProjectionFreshnessSummary(
            synced_count=1,
            pending_count=1,
            failed_count=1,
            max_revision_lag=5,
            oldest_pending_since=datetime(2026, 8, 20, 1, 0, tzinfo=UTC),
            last_synced_at=datetime(2026, 8, 20, 2, 0, tzinfo=UTC),
        ),
        failures=(
            GraphProjectionFailureRow(
                resource_id="job_1",
                desired_revision_no=9,
                synced_revision_no=4,
                retry_count=3,
                next_retry_at=None,
                updated_at=datetime(2026, 8, 20, 2, 30, tzinfo=UTC),
                last_error=(
                    "写入失败 C:\\srv\\artifex\\graph\\sync.py 崩溃 "
                    "[SQL: SELECT * FROM jobs]"
                ),
            ),
        ),
    )

    freshness = _run_freshness(
        service,
        freshness_repository,
        snapshot_repository,
        include_failures=True,
        failure_limit=5,
    )

    assert freshness.overall == "degraded"
    freshness_repository.list_failures.assert_awaited_once_with(5)
    failure = freshness.failures[0]
    assert failure.resource_id == "job_1"
    assert "sync.py" not in (failure.last_error or "")
    assert "SELECT" not in (failure.last_error or "")
    assert "<redacted-path>" in (failure.last_error or "")


def test_sanitize_error_text_drops_stack_paths_and_truncates() -> None:
    assert sanitize_error_text(None) is None
    assert sanitize_error_text("   ") is None

    traceback_text = (
        "投影失败\n"
        "Traceback (most recent call last):\n"
        '  File "/srv/artifex/graph/sync.py", line 42, in run\n'
        "    raise RuntimeError()\n"
    )
    assert sanitize_error_text(traceback_text) == "投影失败"

    sql_text = 'relation "jobs" does not exist [SQL: SELECT 1] [parameters: (1,)]'
    assert sanitize_error_text(sql_text) == 'relation "jobs" does not exist'

    long_text = "错" * 900
    sanitized = sanitize_error_text(long_text)
    assert sanitized is not None
    assert len(sanitized) == 500
    assert sanitized.endswith("…")


def test_snapshot_lifecycle_routes_publish_typed_responses() -> None:
    openapi = create_app().openapi()
    expected = {
        ("/api/v1/graphs/snapshots", "get", "200"): "SnapshotListResponse",
        (
            "/api/v1/graphs/snapshots/{snapshot_id}",
            "get",
            "200",
        ): "SnapshotDetailResponse",
        ("/api/v1/graphs/freshness", "get", "200"): "GraphFreshnessResponse",
    }

    for (path, method, status_code), schema_name in expected.items():
        schema = openapi["paths"][path][method]["responses"][status_code]["content"][
            "application/json"
        ]["schema"]
        assert schema == {"$ref": f"#/components/schemas/{schema_name}"}

    delete_operation = openapi["paths"]["/api/v1/graphs/snapshots/{snapshot_id}"][
        "delete"
    ]
    assert delete_operation["operationId"] == "deleteGraphSnapshot"
    assert "content" not in delete_operation["responses"]["204"]
    assert set(delete_operation["responses"]) >= {"204", "404", "409"}


def test_snapshot_metadata_schemas_never_expose_payload() -> None:
    schemas = create_app().openapi()["components"]["schemas"]

    for name in ("SnapshotSummary", "SnapshotListData", "SnapshotDetailData"):
        assert "payload" not in schemas[name]["properties"]
    assert "payload_bytes" in schemas["SnapshotDetailData"]["properties"]


def _summary_view(status: str = "ready") -> SnapshotSummaryView:
    return SnapshotSummaryView(
        snapshot_id="snap_001",
        label="每周基线",
        status=status,
        created_at=datetime(2026, 8, 20, 3, 0, tzinfo=UTC),
        rebuild_started_at=None,
        rebuild_completed_at=None,
        rebuild_duration_ms=None,
        rebuild_performed=False,
        stats={
            "job_count": 12,
            "skill_count": 34,
            "field_count": 5,
            "evidence_count": 67,
            "source_count": 8,
            "edge_count": 90,
        },
        created_by=None,
    )


def test_list_snapshots_endpoint_returns_envelope_without_payload() -> None:
    service = MagicMock()
    service.list_snapshots = AsyncMock(
        return_value=SnapshotPage(
            items=(_summary_view(),),
            page=1,
            page_size=20,
            total=1,
            has_more=False,
        )
    )

    async def run():
        return await list_graph_snapshots(service=service)

    body = asyncio.run(run())

    assert body["success"] is True
    item = body["data"]["items"][0]
    assert "payload" not in item
    assert item["stats"]["edge_count"] == 90
    assert body["data"]["has_more"] is False


def test_snapshot_detail_endpoint_sets_immutable_cache_headers_when_ready() -> None:
    service = MagicMock()
    service.get_snapshot_detail = AsyncMock(
        return_value=SnapshotDetail(
            summary=_summary_view(),
            failure_reason=None,
            by_node_kind=(SnapshotCompositionEntry(key="Job", count=2, share=0.5),),
            by_rel_type=(
                SnapshotCompositionEntry(key="REQUIRES", count=2, share=1.0),
            ),
            payload_bytes=4096,
            export_href="/api/v1/graphs/snapshots/snap_001/export",
        )
    )

    async def run():
        return await get_graph_snapshot("snap_001", service=service)

    response = asyncio.run(run())

    assert response.status_code == 200
    assert response.headers["etag"] == 'W/"snap_001"'
    assert response.headers["cache-control"] == "private, max-age=86400, immutable"
    assert b"payload_bytes" in response.body


def test_snapshot_detail_endpoint_skips_cache_headers_when_not_ready() -> None:
    service = MagicMock()
    service.get_snapshot_detail = AsyncMock(
        return_value=SnapshotDetail(
            summary=_summary_view(status="failed"),
            failure_reason="投影失败",
            by_node_kind=(),
            by_rel_type=(),
            payload_bytes=0,
            export_href="/api/v1/graphs/snapshots/snap_001/export",
        )
    )

    async def run():
        return await get_graph_snapshot("snap_001", service=service)

    response = asyncio.run(run())

    assert "etag" not in response.headers
    assert "cache-control" not in response.headers


def test_snapshot_detail_endpoint_maps_missing_snapshot_to_404() -> None:
    service = MagicMock()
    service.get_snapshot_detail = AsyncMock(
        side_effect=GraphSnapshotNotFoundError("missing")
    )

    async def run():
        return await get_graph_snapshot("missing", service=service)

    response = asyncio.run(run())

    assert response.status_code == 404
    assert b"SNAPSHOT_NOT_FOUND" in response.body


def test_delete_snapshot_endpoint_status_codes() -> None:
    request = MagicMock()
    request.state.principal = Principal(auth_kind="session", actor_id="user_1")

    service = MagicMock()
    service.delete_snapshot = AsyncMock(return_value=None)

    async def run_ok():
        return await delete_graph_snapshot("snap_001", request, service=service)

    assert asyncio.run(run_ok()).status_code == 204

    service.delete_snapshot = AsyncMock(
        side_effect=GraphSnapshotBuildingError("构建中")
    )

    async def run_conflict():
        return await delete_graph_snapshot("snap_001", request, service=service)

    conflict = asyncio.run(run_conflict())
    assert conflict.status_code == 409
    assert b"SNAPSHOT_BUILDING" in conflict.body

    service.delete_snapshot = AsyncMock(
        side_effect=GraphSnapshotNotFoundError("missing")
    )

    async def run_missing():
        return await delete_graph_snapshot("missing", request, service=service)

    assert asyncio.run(run_missing()).status_code == 404


def test_freshness_endpoint_serialises_failures_and_latest_snapshot() -> None:
    service = MagicMock()
    service.get_projection_freshness = AsyncMock(
        return_value=ProjectionFreshness(
            as_of=datetime(2026, 8, 20, 5, 0, tzinfo=UTC),
            overall="degraded",
            synced_count=1,
            pending_count=1,
            failed_count=1,
            max_revision_lag=5,
            oldest_pending_since=datetime(2026, 8, 20, 1, 0, tzinfo=UTC),
            last_synced_at=datetime(2026, 8, 20, 2, 0, tzinfo=UTC),
            failures=(
                ProjectionFailure(
                    resource_id="job_1",
                    desired_revision_no=9,
                    synced_revision_no=4,
                    retry_count=3,
                    next_retry_at=None,
                    updated_at=datetime(2026, 8, 20, 2, 30, tzinfo=UTC),
                    last_error="投影失败",
                ),
            ),
            latest_snapshot=SnapshotRef(
                snapshot_id="snap_001",
                created_at=datetime(2026, 8, 20, 3, 0, tzinfo=UTC),
                status="ready",
            ),
        )
    )

    async def run():
        return await get_graph_freshness(service=service, include_failures=True)

    body = asyncio.run(run())

    assert body["data"]["overall"] == "degraded"
    assert body["data"]["failures"][0]["resource_id"] == "job_1"
    assert body["data"]["latest_snapshot"]["snapshot_id"] == "snap_001"


def test_snapshot_lifecycle_static_contract_matches_runtime() -> None:
    root = Path(__file__).resolve().parents[3]
    static = yaml.safe_load(
        (root / "contracts/api/openapi.yaml").read_text(encoding="utf-8")
    )
    runtime = create_app().openapi()
    operations = (
        ("/graphs/snapshots", "get"),
        ("/graphs/snapshots/{snapshot_id}", "get"),
        ("/graphs/snapshots/{snapshot_id}", "delete"),
        ("/graphs/freshness", "get"),
    )

    for path, method in operations:
        static_operation = static["paths"][path][method]
        runtime_operation = runtime["paths"][f"/api/v1{path}"][method]

        assert static_operation["operationId"] == runtime_operation["operationId"]
        assert set(static_operation["responses"]) == set(
            runtime_operation["responses"]
        )

        static_parameters = set()
        for parameter in static_operation.get("parameters", []):
            if "$ref" in parameter:
                name = parameter["$ref"].rsplit("/", maxsplit=1)[-1]
                parameter = static["components"]["parameters"][name]
            static_parameters.add(parameter["name"])
        runtime_parameters = {
            parameter["name"] for parameter in runtime_operation.get("parameters", [])
        }
        assert static_parameters == runtime_parameters


def test_snapshot_lifecycle_endpoints_require_expected_permissions() -> None:
    read_endpoints = (list_graph_snapshots, get_graph_snapshot, get_graph_freshness)
    for endpoint in read_endpoints:
        requirement = getattr(endpoint, "__artifex_access_requirement__")
        assert requirement.permissions == frozenset({Permission.CATALOG_READ})

    delete_requirement = getattr(
        delete_graph_snapshot,
        "__artifex_access_requirement__",
    )
    assert delete_requirement.permissions == frozenset(
        {Permission.KNOWLEDGE_REBUILD}
    )

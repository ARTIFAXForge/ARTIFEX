"""快照导出的权限分级、脱敏回执与游标分页。

背景：整包拉取含 Evidence 原文与 source_url 的全量快照，过去只要 catalog.read
（全角色，viewer 即可），比创建快照本身（knowledge.rebuild）权限还低 —— 敏感的那条
路权限反而更低。这里锁死修复后的行为。
"""

from __future__ import annotations

import asyncio
import inspect
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from artifex.api.routers.graphs import (
    build_graph_snapshot,
    export_graph_snapshot,
)
from artifex.api.schemas.graph import SnapshotCreateRequest
from artifex.identity.permissions import Permission, WorkspaceRole
from artifex.models.graph_snapshot import GraphSnapshot
from artifex.ontology.graph_service import (
    SNAPSHOT_SENSITIVE_FIELDS,
    GraphService,
    GraphSnapshotCursorError,
    SnapshotBuildResult,
    SnapshotExport,
    SnapshotExportPage,
    decode_snapshot_cursor,
    encode_snapshot_cursor,
)


def _request(
    role: WorkspaceRole,
    *,
    headers: dict[str, str] | None = None,
) -> Any:
    return SimpleNamespace(
        headers=headers or {},
        state=SimpleNamespace(
            workspace_context=SimpleNamespace(
                workspace_id="ws_graph",
                role=role,
                reviewer_can_run_agent=False,
            )
        ),
    )


class _RecordingService:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def export_snapshot(
        self,
        snapshot_id: str,
        *,
        include: Any = (),
        part: str = "all",
        cursor: str | None = None,
        limit: int | None = None,
    ) -> SnapshotExport:
        self.calls.append(
            {
                "snapshot_id": snapshot_id,
                "include": tuple(include),
                "part": part,
                "cursor": cursor,
                "limit": limit,
            }
        )
        return SnapshotExport(
            snapshot_id=snapshot_id,
            label="每周基线",
            created_at=datetime(2026, 8, 20, 3, 0, tzinfo=UTC),
            nodes=[],
            edges=[],
            stats={
                "job_count": 1,
                "skill_count": 1,
                "field_count": 1,
                "evidence_count": 1,
                "source_count": 1,
                "edge_count": 1,
            },
            part=part,
            included=tuple(include),
            page=SnapshotExportPage(
                returned_node_count=0,
                returned_edge_count=0,
                total_node_count=0,
                total_edge_count=0,
                next_cursor=None,
                has_more=False,
            ),
        )


def _export(request: Any, service: Any, **kwargs: Any) -> Any:
    # 直接调用端点函数会绕过 FastAPI 的默认值解析，这里显式补齐声明的默认值。
    call: dict[str, Any] = {
        "include": None,
        "part": "all",
        "cursor": None,
        "limit": 5000,
    }
    call.update(kwargs)
    return asyncio.run(
        export_graph_snapshot(
            snapshot_id="snap_001",
            request=request,
            service=service,  # type: ignore[arg-type]
            **call,
        )
    )


def test_export_query_defaults_hide_every_sensitive_field() -> None:
    """默认值本身就是契约：不传新参数时，敏感字段一个都不带出。"""
    parameters = inspect.signature(export_graph_snapshot).parameters

    assert parameters["include"].default.default is None
    assert parameters["part"].default.default == "all"
    assert parameters["cursor"].default.default is None
    assert parameters["limit"].default.default == 5000


def test_viewer_include_is_redacted_not_silently_dropped() -> None:
    service = _RecordingService()

    body = _export(
        _request(WorkspaceRole.VIEWER),
        service,
        include=["evidence_text", "source_url"],
    )

    payload = body.body.decode("utf-8")
    assert service.calls[0]["include"] == ()
    assert '"redacted_fields":["evidence_text","source_url"]' in payload
    assert '"included":[]' in payload


def test_data_manager_may_read_the_sensitive_fields() -> None:
    service = _RecordingService()

    body = _export(
        _request(WorkspaceRole.DATA_MANAGER),
        service,
        include=["source_url"],
    )

    payload = body.body.decode("utf-8")
    assert service.calls[0]["include"] == ("source_url",)
    assert '"included":["source_url"]' in payload
    assert '"redacted_fields":[]' in payload


def _export_field_lists(
    role: WorkspaceRole,
    include: list[str] | None,
) -> tuple[list[str], list[str], list[str]]:
    body = _export(_request(role), _RecordingService(), include=include)
    data = json.loads(body.body.decode("utf-8"))["data"]
    return (data["included"], data["omitted"], data["redacted_fields"])


_ALL_SENSITIVE = list(SNAPSHOT_SENSITIVE_FIELDS)
_NO_ACCESS = (WorkspaceRole.VIEWER, WorkspaceRole.ANALYST)
_WITH_ACCESS = (WorkspaceRole.DATA_MANAGER, WorkspaceRole.OWNER)


@pytest.mark.parametrize("role", (*_NO_ACCESS, *_WITH_ACCESS))
@pytest.mark.parametrize(
    "include",
    (None, ["source_url"], ["evidence_text", "source_url", "job_definition"]),
)
def test_three_field_lists_are_disjoint_and_cover_every_sensitive_field(
    role: WorkspaceRole,
    include: list[str] | None,
) -> None:
    """三分清单是契约：互斥，且并集恰好等于全部敏感字段。"""
    included, omitted, redacted = _export_field_lists(role, include)

    buckets = [included, omitted, redacted]
    flat = [name for bucket in buckets for name in bucket]

    assert sorted(flat) == sorted(_ALL_SENSITIVE)
    assert len(flat) == len(set(flat))
    # 每份清单自身也按固定顺序去重，回执才可比对。
    for bucket in buckets:
        assert bucket == [name for name in _ALL_SENSITIVE if name in bucket]


@pytest.mark.parametrize("role", _NO_ACCESS)
def test_default_call_reports_omitted_not_an_all_empty_receipt(
    role: WorkspaceRole,
) -> None:
    """回归：不传 include 时曾经三份都空，前端会误判成「本来就没有」。"""
    included, omitted, redacted = _export_field_lists(role, None)

    assert included == []
    assert omitted == _ALL_SENSITIVE
    # 没请求就不算被扣：这时候要的是「未加载（点此加载）」，不是「需更高权限」。
    assert redacted == []


@pytest.mark.parametrize("role", _WITH_ACCESS)
def test_privileged_default_call_also_reports_omitted(
    role: WorkspaceRole,
) -> None:
    """有权限但没请求，同样归 omitted —— 补 include 就能拿到，不该提示升权。"""
    included, omitted, redacted = _export_field_lists(role, None)

    assert (included, omitted, redacted) == ([], _ALL_SENSITIVE, [])


@pytest.mark.parametrize("role", _NO_ACCESS)
def test_partial_include_without_permission_splits_omitted_and_redacted(
    role: WorkspaceRole,
) -> None:
    included, omitted, redacted = _export_field_lists(role, ["source_url"])

    assert included == []
    assert redacted == ["source_url"]
    assert omitted == ["evidence_text", "job_definition"]


@pytest.mark.parametrize("role", _WITH_ACCESS)
def test_partial_include_with_permission_splits_included_and_omitted(
    role: WorkspaceRole,
) -> None:
    included, omitted, redacted = _export_field_lists(role, ["source_url"])

    assert included == ["source_url"]
    assert omitted == ["evidence_text", "job_definition"]
    assert redacted == []


@pytest.mark.parametrize("role", _NO_ACCESS)
def test_full_include_without_permission_redacts_everything(
    role: WorkspaceRole,
) -> None:
    included, omitted, redacted = _export_field_lists(role, _ALL_SENSITIVE)

    assert (included, omitted, redacted) == ([], [], _ALL_SENSITIVE)


@pytest.mark.parametrize("role", _WITH_ACCESS)
def test_full_include_with_permission_includes_everything(
    role: WorkspaceRole,
) -> None:
    included, omitted, redacted = _export_field_lists(role, _ALL_SENSITIVE)

    assert (included, omitted, redacted) == (_ALL_SENSITIVE, [], [])


def test_export_without_workspace_context_redacts_what_was_requested() -> None:
    """拿不到 Workspace 上下文按最小权限处理，且仍要如实回执被扣了什么。"""
    request = SimpleNamespace(headers={}, state=SimpleNamespace())

    body = _export(request, _RecordingService(), include=["evidence_text"])
    data = json.loads(body.body.decode("utf-8"))["data"]

    assert data["included"] == []
    assert data["redacted_fields"] == ["evidence_text"]
    assert data["omitted"] == ["source_url", "job_definition"]


def test_default_request_carries_no_sensitive_field_at_all() -> None:
    service = _RecordingService()

    _export(_request(WorkspaceRole.OWNER), service)

    assert service.calls[0]["include"] == ()
    assert service.calls[0]["part"] == "all"
    assert service.calls[0]["limit"] == 5000


def test_export_is_cacheable_and_honours_if_none_match() -> None:
    service = _RecordingService()

    first = _export(_request(WorkspaceRole.VIEWER), service)
    etag = first.headers["etag"]

    assert first.headers["cache-control"] == "private, max-age=86400, immutable"
    assert etag.startswith('W/"snap_001:all:')

    conditional = _export(
        _request(WorkspaceRole.VIEWER, headers={"if-none-match": etag}),
        service,
    )

    assert conditional.status_code == 304
    assert conditional.headers["etag"] == etag
    # 304 不得再打一次库。
    assert len(service.calls) == 1


def test_etag_changes_with_the_granted_include_set() -> None:
    service = _RecordingService()

    without = _export(_request(WorkspaceRole.DATA_MANAGER), service)
    with_source = _export(
        _request(WorkspaceRole.DATA_MANAGER),
        service,
        include=["source_url"],
    )

    assert without.headers["etag"] != with_source.headers["etag"]


def test_snapshot_cursor_round_trips_and_rejects_garbage() -> None:
    cursor = encode_snapshot_cursor(120, 340)

    assert decode_snapshot_cursor(cursor) == (120, 340)
    assert decode_snapshot_cursor(None) == (0, 0)
    with pytest.raises(GraphSnapshotCursorError):
        decode_snapshot_cursor("not-a-cursor")


def _service_with_payload(payload: dict[str, Any]) -> GraphService:
    pg_factory = MagicMock()
    session = MagicMock()
    session.commit = AsyncMock()
    pg_factory.return_value.__aenter__ = AsyncMock(return_value=session)
    pg_factory.return_value.__aexit__ = AsyncMock(return_value=False)
    return GraphService(
        postgres_session_factory=pg_factory,
        neo4j_session_factory=MagicMock(),
    )


_SENSITIVE_PAYLOAD = {
    "nodes": [
        {
            "element_id": "4:demo:1",
            "labels": ["Job"],
            "properties": {"job_id": "job_1", "definition": "岗位定义正文"},
        },
        {
            "element_id": "4:demo:2",
            "labels": ["Evidence"],
            "properties": {
                "evidence_id": "ev_1",
                "source_text": "招聘原文片段",
                "text_span": "原文跨度",
            },
        },
        {
            "element_id": "4:demo:3",
            "labels": ["Source"],
            "properties": {"source_id": "src_1", "name": "某招聘站"},
        },
    ],
    "edges": [
        {
            "source_element_id": "4:demo:2",
            "target_element_id": "4:demo:3",
            "relationship_id": "5:demo:1",
            "rel_type": "FROM_SOURCE",
            "properties": {"source_url": "https://example.com/jd/1"},
        }
    ],
}


def _run_export(**kwargs: Any) -> SnapshotExport:
    snapshot = GraphSnapshot(
        snapshot_id="snap_001",
        label="每周基线",
        job_count=1,
        skill_count=1,
        field_count=1,
        evidence_count=1,
        source_count=1,
        edge_count=1,
        payload=_SENSITIVE_PAYLOAD,
        created_at=datetime(2026, 8, 20, 3, 0, tzinfo=UTC),
        status="ready",
    )
    repository = MagicMock()
    repository.get = AsyncMock(return_value=snapshot)
    service = _service_with_payload(_SENSITIVE_PAYLOAD)
    with (
        patch(
            "artifex.ontology.graph_service.GraphSnapshotRepository",
            return_value=repository,
        ),
        patch("artifex.ontology.graph_service.set_workspace_scope"),
    ):
        return asyncio.run(service.export_snapshot("snap_001", **kwargs))


def test_export_nulls_sensitive_properties_when_not_included() -> None:
    export = _run_export()

    job, evidence, _source = export.nodes
    assert job["properties"]["definition"] is None
    assert evidence["properties"]["source_text"] is None
    assert evidence["properties"]["text_span"] is None
    assert export.edges[0]["properties"]["source_url"] is None
    # 置 null 而不是删键：前端要能分辨「没有这个字段」和「有但看不到」。
    assert "definition" in job["properties"]
    assert "source_url" in export.edges[0]["properties"]


def test_export_returns_originals_once_the_field_is_granted() -> None:
    export = _run_export(include=("evidence_text", "source_url", "job_definition"))

    job, evidence, _source = export.nodes
    assert job["properties"]["definition"] == "岗位定义正文"
    assert evidence["properties"]["source_text"] == "招聘原文片段"
    assert export.edges[0]["properties"]["source_url"] == "https://example.com/jd/1"
    assert export.included == ("evidence_text", "source_url", "job_definition")


def test_export_pages_nodes_then_edges_and_hands_back_a_cursor() -> None:
    first = _run_export(limit=2)

    assert first.page is not None
    assert (first.page.returned_node_count, first.page.returned_edge_count) == (2, 0)
    assert first.page.total_node_count == 3
    assert first.page.total_edge_count == 1
    assert first.page.has_more is True

    second = _run_export(limit=2, cursor=first.page.next_cursor)

    assert second.page is not None
    assert (second.page.returned_node_count, second.page.returned_edge_count) == (1, 1)
    assert second.page.has_more is False
    assert second.page.next_cursor is None


def test_export_part_narrows_the_payload() -> None:
    export = _run_export(part="stats")

    assert export.nodes == []
    assert export.edges == []
    assert export.stats["job_count"] == 1


def test_snapshot_build_receipt_echoes_the_submitted_label() -> None:
    service = MagicMock()
    service.build_snapshot = AsyncMock(
        return_value=SnapshotBuildResult(
            snapshot_id="snap_001",
            label="每周基线",
            job_count=1,
            skill_count=1,
            field_count=1,
            evidence_count=1,
            source_count=1,
            edge_count=1,
            created_at=datetime(2026, 8, 20, 3, 0, tzinfo=UTC),
            rebuild_performed=False,
        )
    )

    body = asyncio.run(
        build_graph_snapshot(
            payload=SnapshotCreateRequest(rebuild=False, label="每周基线"),
            service=service,
        )
    )

    assert body["data"]["label"] == "每周基线"


def test_export_endpoint_base_permission_is_still_catalog_read() -> None:
    requirement = getattr(export_graph_snapshot, "__artifex_access_requirement__")

    assert requirement.permissions == frozenset({Permission.CATALOG_READ})

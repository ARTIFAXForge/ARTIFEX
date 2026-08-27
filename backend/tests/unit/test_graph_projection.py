from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.storage.postgres.graph_projection import (
    GraphProjectionNotPublishedError,
    GraphProjectionRepository,
)


class MappingResult:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self._rows = rows

    def mappings(self) -> MappingResult:
        return self

    def one_or_none(self) -> dict[str, object] | None:
        return self._rows[0] if self._rows else None

    def all(self) -> list[dict[str, object]]:
        return self._rows


class ScalarResult:
    def __init__(self, values: list[str]) -> None:
        self._values = values

    def all(self) -> list[str]:
        return self._values


def job_row(*, status: str = "published") -> dict[str, object]:
    return {
        "workspace_id": "ws_default",
        "job_id": "job_001",
        "normalized_name": "机器学习工程师",
        "field": "artificial_intelligence",
        "level": "senior",
        "job_version_id": "jobv_001",
        "version": 1,
        "job_name": "机器学习工程师",
        "definition": "负责机器学习系统研发。",
        "confidence": Decimal("0.9000"),
        "review_status": status,
        "published_at": datetime(2026, 7, 19, tzinfo=UTC),
    }


def test_repository_builds_traceable_projection_from_postgres_rows() -> None:
    relation_row = {
        "job_version_id": "jobv_001",
        "edge_id": "jobvs_001",
        "skill_id": "skill_python",
        "requirement_type": "required",
        "weight": Decimal("0.8000"),
        "relation_confidence": Decimal("0.9000"),
        "skill_name": "Python",
        "skill_normalized_name": "python",
        "skill_category": "software_development",
        "skill_description": None,
        "skill_status": "approved",
    }
    evidence_row = {
        "edge_id": "jobvs_001",
        "evidence_id": "ev_001",
        "segment_id": "seg_001",
        "text_span": "熟练掌握 Python",
        "source_text": "熟练掌握 Python",
        "source_order": 1,
        "evidence_confidence": Decimal("0.9500"),
        "extractor_version": "extractor-v1",
        "raw_posting_id": "raw_001",
        "external_id": "external-001",
        "source_url": "https://example.com/jobs/1",
        "source_id": "src_001",
        "source_name": "测试来源",
        "source_type": "manual",
        "trust_level": "high",
        "source_status": "active",
    }
    session = MagicMock()
    session.execute = AsyncMock(
        side_effect=[
            MappingResult([job_row()]),
            MappingResult([relation_row]),
            MappingResult([evidence_row]),
        ]
    )

    projection = asyncio.run(
        GraphProjectionRepository(session).get_published_job_projection("jobv_001")
    )

    assert projection.job_id == "job_001"
    assert projection.status == "published"
    assert projection.skills[0].skill_id == "skill_python"
    assert projection.skills[0].evidences[0].evidence_id == "ev_001"
    assert projection.skills[0].evidences[0].source.source_id == "src_001"
    payload = projection.to_cypher_parameters()
    assert payload["skills"][0]["evidence_ids"] == ["ev_001"]  # type: ignore[index]


def test_repository_loads_latest_projections_with_constant_query_count() -> None:
    second_job = {
        **job_row(),
        "job_id": "job_002",
        "job_version_id": "jobv_002",
        "version": 2,
        "normalized_name": "数据工程师",
        "job_name": "数据工程师",
    }
    relation_row = {
        "job_version_id": "jobv_001",
        "edge_id": "jobvs_001",
        "skill_id": "skill_python",
        "requirement_type": "required",
        "weight": Decimal("0.8000"),
        "relation_confidence": Decimal("0.9000"),
        "skill_name": "Python",
        "skill_normalized_name": "python",
        "skill_category": "software_development",
        "skill_description": None,
        "skill_status": "approved",
    }
    session = MagicMock()
    session.scalars = AsyncMock(return_value=ScalarResult(["jobv_001", "jobv_002"]))
    session.execute = AsyncMock(
        side_effect=[
            MappingResult([job_row(), second_job]),
            MappingResult([relation_row]),
            MappingResult([]),
        ]
    )

    projections = asyncio.run(
        GraphProjectionRepository(session).list_latest_published_job_projections()
    )

    assert tuple(item.job_version_id for item in projections) == (
        "jobv_001",
        "jobv_002",
    )
    assert projections[0].skills[0].skill_id == "skill_python"
    assert projections[1].skills == ()
    assert session.scalars.await_count == 1
    assert session.execute.await_count == 3


def test_repository_chunks_large_projection_loads() -> None:
    rows = [
        {
            **job_row(),
            "job_id": f"job_{index:04d}",
            "job_version_id": f"jobv_{index:04d}",
            "version": index + 1,
        }
        for index in range(1001)
    ]
    version_ids = [str(row["job_version_id"]) for row in rows]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=ScalarResult(version_ids))
    session.execute = AsyncMock(
        side_effect=[
            MappingResult(rows[:1000]),
            MappingResult(rows[1000:]),
            MappingResult([]),
            MappingResult([]),
        ]
    )

    projections = asyncio.run(
        GraphProjectionRepository(session).list_latest_published_job_projections()
    )

    assert len(projections) == 1001
    assert projections[-1].job_version_id == "jobv_1000"
    assert session.execute.await_count == 4


def test_repository_loads_current_projections_with_constant_query_count() -> None:
    second_job = {
        **job_row(),
        "job_id": "job_002",
        "job_version_id": "jobv_002",
        "version": 2,
        "normalized_name": "数据工程师",
        "job_name": "数据工程师",
    }
    current_rows = [
        {
            "job_id": "job_001",
            "current_extraction_revision_id": "rev_001",
            "extraction_revision_no": 7,
            "job_version_id": "jobv_001",
        },
        {
            "job_id": "job_002",
            "current_extraction_revision_id": "rev_002",
            "extraction_revision_no": 8,
            "job_version_id": "jobv_002",
        },
    ]
    session = MagicMock()
    session.execute = AsyncMock(
        side_effect=[
            MappingResult(current_rows),
            MappingResult([job_row(), second_job]),
            MappingResult([]),
        ]
    )

    projections = asyncio.run(
        GraphProjectionRepository(session).get_current_job_projections(
            ("job_001", "job_002")
        )
    )

    assert tuple(item.job_id for item in projections) == ("job_001", "job_002")
    assert tuple(item.projection_revision for item in projections) == (7, 8)
    assert session.execute.await_count == 3


def test_repository_rejects_unpublished_job_versions() -> None:
    session = MagicMock()
    session.execute = AsyncMock(return_value=MappingResult([job_row(status="draft")]))

    with pytest.raises(GraphProjectionNotPublishedError, match="尚未发布"):
        asyncio.run(
            GraphProjectionRepository(session).get_published_job_projection("jobv_001")
        )


def test_skill_merge_rebuilds_only_latest_published_version_per_job() -> None:
    session = MagicMock()
    session.scalars = AsyncMock(
        return_value=ScalarResult(["jobv_latest_001", "jobv_latest_002"])
    )

    result = asyncio.run(
        GraphProjectionRepository(session).list_published_job_version_ids_for_skill(
            "skill_python"
        )
    )

    assert result == ("jobv_latest_001", "jobv_latest_002")
    statement = session.scalars.await_args.args[0]
    compiled = " ".join(
        str(statement.compile(compile_kwargs={"literal_binds": True})).split()
    )
    assert "row_number() OVER" in compiled
    assert "PARTITION BY job_versions.job_id" in compiled
    assert "anon_1.position = 1" in compiled

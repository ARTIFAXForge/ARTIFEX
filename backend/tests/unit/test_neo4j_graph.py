from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from artifex.graph.projection import (
    GraphEvidence,
    GraphSkillRelation,
    GraphSource,
    JobGraphProjection,
)
from artifex.storage.neo4j.graph import Neo4jGraphRepository
from artifex.storage.neo4j.queries import load_cypher_query


class FakeResult:
    def __init__(self, records: tuple[dict[str, Any], ...] = ()) -> None:
        self.consumed = False
        self._records = records

    async def consume(self) -> None:
        self.consumed = True

    def __aiter__(self):
        async def iterate():
            for record in self._records:
                yield record

        return iterate()


class FakeTransaction:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.results: list[FakeResult] = []
        self.search_records: tuple[dict[str, Any], ...] = ()

    async def run(
        self,
        query: str,
        parameters: dict[str, Any],
    ) -> FakeResult:
        self.calls.append((query, parameters))
        result = FakeResult(self.search_records)
        self.results.append(result)
        return result


def projection() -> JobGraphProjection:
    source = GraphSource(
        source_id="src_001",
        name="测试来源",
        source_type="manual",
        trust_level="high",
        status="active",
        raw_posting_id="raw_001",
        external_id="external-001",
        source_url="https://example.com/jobs/1",
    )
    evidence = GraphEvidence(
        evidence_id="ev_001",
        segment_id="seg_001",
        text_span="熟练掌握 Python",
        source_text="熟练掌握 Python",
        source_order=1,
        confidence=0.95,
        extractor_version="extractor-v1",
        source=source,
    )
    relation = GraphSkillRelation(
        edge_id="jobvs_001",
        skill_id="skill_python",
        name="Python",
        normalized_name="python",
        category="software_development",
        description=None,
        status="approved",
        requirement_type="required",
        weight=0.8,
        confidence=0.9,
        evidences=(evidence,),
    )
    return JobGraphProjection(
        job_id="job_001",
        job_version_id="jobv_001",
        version=1,
        normalized_name="机器学习工程师",
        job_name="机器学习工程师",
        definition="负责机器学习系统研发。",
        field="artificial_intelligence",
        level="senior",
        status="published",
        confidence=0.9,
        published_at=datetime(2026, 7, 19, tzinfo=UTC),
        skills=(relation,),
    )


def test_graph_repository_uses_checked_in_idempotent_query_and_parameters() -> None:
    transaction = FakeTransaction()

    asyncio.run(
        Neo4jGraphRepository(  # type: ignore[arg-type]
            transaction
        ).replace_job_projection(projection())
    )

    query, parameters = transaction.calls[0]
    assert "MERGE (job:Job" in query
    assert (
        "MERGE (field:Field {workspace_id: $workspace_id, code: $job.field})" in query
    )
    assert "MERGE (skill:Skill" in query
    assert "MERGE (evidence:Evidence" in query
    assert parameters["job"]["job_id"] == "job_001"
    assert parameters["workspace_id"] == "ws_default"
    assert parameters["skills"][0]["evidence_ids"] == ["ev_001"]
    assert transaction.results[0].consumed is True


def test_graph_repository_writes_revision_guarded_batches() -> None:
    transaction = FakeTransaction()
    batch_projection = replace(projection(), projection_revision=7)

    asyncio.run(
        Neo4jGraphRepository(transaction).replace_job_projections_batch(
            (batch_projection,)
        )
    )

    query, parameters = transaction.calls[0]
    assert "UNWIND $jobs AS job_data" in query
    assert "projection_revision" in query
    assert "job.projected_at = datetime()\nWITH job, job_data\nCALL (job)" in query
    assert (
        "SET field_relationship.job_version_id = job_data.job_version_id\n"
        "WITH job,\n"
        "     job_data,\n"
        "     old_evidence_ids,\n"
        "     old_field_codes,\n"
        "     old_source_ids,\n"
        "     removed_relationship_count\n"
        "CALL (job, job_data)"
    ) in query
    assert parameters["jobs"][0]["workspace_id"] == "ws_default"
    assert parameters["jobs"][0]["projection_revision"] == 7
    assert parameters["jobs"][0]["skills"][0]["skill_id"] == "skill_python"


def test_graph_repository_anchors_job_search_on_requested_skills() -> None:
    transaction = FakeTransaction()
    transaction.search_records = (
        {
            "job_id": "job_001",
            "job_version_id": "jobv_001",
            "projection_revision": 7,
        },
    )

    candidates = asyncio.run(
        Neo4jGraphRepository(transaction).search_published_jobs(
            workspace_id="workspace_1",
            job_ids=(),
            normalized_name_query="机器学习",
            field_codes=("artificial_intelligence",),
            levels=("senior",),
            skill_ids=("skill_python", "skill_pytorch"),
            skill_match="all",
            skill_requirement="required",
            candidate_limit=11,
        )
    )

    query, parameters = transaction.calls[0]
    assert "UNWIND $skill_ids AS requested_skill_id" in query
    assert "MATCH (skill:Skill" in query
    assert "BELONGS_TO_FIELD" in query
    assert parameters["workspace_id"] == "workspace_1"
    assert parameters["skill_ids"] == ["skill_python", "skill_pytorch"]
    assert parameters["candidate_limit"] == 11
    assert candidates[0].job_version_id == "jobv_001"
    assert candidates[0].projection_revision == 7


@pytest.mark.parametrize(
    ("job_ids", "field_codes", "name_query", "expected_fragment"),
    [
        ((), ("data_ai",), None, "UNWIND $field_codes"),
        (("job_001",), (), None, "UNWIND $job_ids"),
        ((), (), "ai 工程", "normalized_name CONTAINS"),
    ],
)
def test_graph_repository_selects_the_most_selective_non_skill_anchor(
    job_ids: tuple[str, ...],
    field_codes: tuple[str, ...],
    name_query: str | None,
    expected_fragment: str,
) -> None:
    transaction = FakeTransaction()

    asyncio.run(
        Neo4jGraphRepository(transaction).search_published_jobs(
            workspace_id="workspace_1",
            job_ids=job_ids,
            normalized_name_query=name_query,
            field_codes=field_codes,
            levels=(),
            skill_ids=(),
            skill_match="all",
            skill_requirement="required",
            candidate_limit=11,
        )
    )

    assert expected_fragment in transaction.calls[0][0]


def test_graph_repository_can_delete_job_and_skills_and_clear_graph() -> None:
    transaction = FakeTransaction()
    repository = Neo4jGraphRepository(transaction)  # type: ignore[arg-type]

    async def exercise() -> None:
        await repository.delete_job_projection("job_001", "jobv_001")
        await repository.delete_merged_skills(["skill_old", "skill_old"])
        await repository.clear_business_graph()

    asyncio.run(exercise())

    assert transaction.calls[0][1] == {
        "job_id": "job_001",
        "job_version_id": "jobv_001",
        "workspace_id": "ws_default",
    }
    assert "job_version_id: $job_version_id" in transaction.calls[0][0]
    assert transaction.calls[1][1] == {
        "skill_ids": ["skill_old"],
        "workspace_id": "ws_default",
    }
    assert transaction.calls[2][1] == {
        "migration_label": "ArtifexMigration",
        "workspace_id": "ws_default",
    }


def test_query_loader_rejects_path_traversal_and_empty_queries(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Invalid"):
        load_cypher_query("../secret", tmp_path)

    (tmp_path / "empty.cypher").write_text("\n", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        load_cypher_query("empty", tmp_path)

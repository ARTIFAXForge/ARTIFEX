from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.responses import JSONResponse
import yaml

from artifex.api.routers.ecosystem_trends import (
    get_ecosystem_trend_evidence,
    get_latest_ecosystem_trends,
)
from artifex.evolution.ecosystem_discovery import discover_topics
from artifex.evolution.ecosystem_schema import (
    EcosystemEvidence,
    TrendTopicSignal,
)
from artifex.evolution.errors import JobOptimizationNotFoundError
from artifex.evolution.ecosystem_topics import resolve_role_family
from artifex.evolution.job_optimizer import JobTrendMatchResult, match_job_trends
from artifex.main import create_app


NOW = datetime(2026, 8, 25, tzinfo=UTC)


def _evidence() -> EcosystemEvidence:
    return EcosystemEvidence(
        source_type="github",
        source_role="project_discovery",
        source_item_id="vllm",
        url="https://github.com/vllm-project/vllm",
        title="vLLM inference serving",
        raw_text="High-throughput LLM inference serving",
        published_at=NOW - timedelta(days=1),
        collected_at=NOW,
        time_window="weekly",
        rank=1,
        metrics={"stars": 1000},
        canonical_entity="vllm-project/vllm",
        entity_type="project",
        tags=("llm", "inference"),
        source_weight=0.9,
    )


def _signal(evidence_id: str) -> TrendTopicSignal:
    return TrendTopicSignal(
        topic_id="llm_inference_infrastructure",
        topic_name="LLM Inference Infrastructure",
        capability_id="cap_llm_inference_serving",
        capability_name="LLM 推理服务",
        lifecycle_state="rising",
        weekly_score=0.7,
        monthly_score=0.6,
        quarterly_score=0.5,
        momentum=0.2,
        confidence=0.8,
        independent_event_count=3,
        source_count=3,
        source_role_count=3,
        practice_source_count=1,
        entity_count=3,
        evidence_ids=(evidence_id,),
        event_ids=("event_1",),
        source_types=("github", "devto", "stackoverflow"),
        source_roles=(
            "project_discovery",
            "practitioner_adoption",
            "usage_confirmation",
        ),
        entities=("vllm", "sglang", "tensorrt-llm"),
        first_seen_at=NOW - timedelta(days=60),
        last_seen_at=NOW,
        reason_codes=("multi_window_cross_source_growth",),
    )


class _Repository:
    def __init__(self) -> None:
        self.evidence = _evidence()
        self.signal = _signal(self.evidence.evidence_id)
        self.run = SimpleNamespace(
            scan_run_id="ecoscan_test",
            status="succeeded",
            previous_scan_run_id=None,
            taxonomy_version="ecosystem-topics/1.1",
            source_policy_version="ecosystem-sources/1.2",
            requested_sources=["github"],
            source_results=[],
            evidence_count=1,
            matched_evidence_count=1,
            topic_count=1,
            fetch_request_count=1,
            web_request_count=1,
            cache_hit_count=0,
            llm_request_count=0,
            llm_tokens=0,
            duration_ms=20,
            stage_timings_ms={"collection": 15},
            started_at=NOW - timedelta(seconds=1),
            finished_at=NOW,
        )

    async def latest_scan_run(self):
        return self.run

    async def load_latest_signals(self):
        return (self.signal,)

    async def get_evidence(self, evidence_id: str):
        return self.evidence if evidence_id == self.evidence.evidence_id else None

    async def get_evidence_semantic(self, evidence_id: str):
        if evidence_id != self.evidence.evidence_id:
            return None
        return discover_topics((self.evidence,), now=NOW).analyses[0]


class _OptimizationService:
    def __init__(self, repository: _Repository) -> None:
        self.repository = repository

    async def get_relevant_trend_match(self, *, job_id: str, signals):
        if job_id == "missing":
            raise JobOptimizationNotFoundError(job_id)
        if job_id == "job_embedded":
            role_name = "嵌入式软件工程师"
            definition = "负责汽车电子控制器的嵌入式软件开发"
            skills = ["C/C++", "CAN 总线", "嵌入式开发"]
        else:
            role_name = "Java开发工程师"
            definition = "负责 Java 大模型推理服务集成和稳定性治理"
            skills = ["Java", "LLM 服务集成"]
        matches = match_job_trends(
            role_name=role_name,
            role_field="software_development",
            payload={
                "definition": {"text": definition},
                "skills": [{"name": item} for item in skills],
                "responsibilities": [{"text": definition}],
                "application_scenarios": [{"text": definition}],
            },
            signals=signals,
        )
        grounded = tuple(
            replace(
                item,
                evidence=(
                    {
                        "evidence_id": self.repository.evidence.evidence_id,
                        "source_type": self.repository.evidence.source_type,
                        "source_role": self.repository.evidence.source_role,
                        "title": self.repository.evidence.title,
                        "raw_text": self.repository.evidence.raw_text,
                        "url": self.repository.evidence.url,
                        "published_at": (
                            self.repository.evidence.published_at.isoformat()
                            if self.repository.evidence.published_at is not None
                            else None
                        ),
                    },
                ),
            )
            for item in matches
        )
        role_family = resolve_role_family(role_name, "software_development")
        return JobTrendMatchResult(
            status="matched" if grounded else "no_relevant_topics",
            role_family=role_family,
            trends=grounded,
        )


def test_latest_and_evidence_handlers_return_auditable_payloads() -> None:
    repository = _Repository()

    latest = asyncio.run(
        get_latest_ecosystem_trends(  # type: ignore[arg-type]
            repository,
            _OptimizationService(repository),
        )
    )
    evidence = asyncio.run(
        get_ecosystem_trend_evidence(
            repository.evidence.evidence_id,
            repository,  # type: ignore[arg-type]
        )
    )

    assert latest["data"]["topics"][0]["evidence_ids"] == [
        repository.evidence.evidence_id
    ]
    assert latest["data"]["web_request_count"] == 1
    assert latest["data"]["novel_evidence_count"] == 0
    assert latest["data"]["topic_modeling_error"] is None
    assert latest["data"]["topics"][0]["score_breakdown"] is not None
    assert evidence["data"]["raw_text"] == repository.evidence.raw_text
    assert evidence["data"]["content_digest"] == repository.evidence.content_digest
    analysis = evidence["data"]["semantic_analysis"]
    assert analysis["evidence_id"] == repository.evidence.evidence_id
    assert analysis["resolution_state"] == "existing_topic"
    assert analysis["matched_topic_ids"] == ["llm_inference_infrastructure"]
    assert "embedding" not in analysis


def test_latest_snapshot_exposes_model_degradation_separately_from_sources() -> None:
    repository = _Repository()
    repository.run.status = "partial"
    repository.run.error_code = "ECOSYSTEM_TOPIC_MODELING_TIMEOUT"
    repository.run.error_message = "TimeoutError: provider timeout"

    latest = asyncio.run(
        get_latest_ecosystem_trends(  # type: ignore[arg-type]
            repository,
            _OptimizationService(repository),
        )
    )

    assert latest["data"]["status"] == "partial"
    assert latest["data"]["topic_modeling_error"] == "TimeoutError: provider timeout"
    assert latest["data"]["source_results"] == []


def test_latest_snapshot_filters_topics_against_the_requested_job_profile() -> None:
    repository = _Repository()
    service = _OptimizationService(repository)

    embedded = asyncio.run(
        get_latest_ecosystem_trends(  # type: ignore[arg-type]
            repository,
            service,
            job_id="job_embedded",
        )
    )
    java = asyncio.run(
        get_latest_ecosystem_trends(  # type: ignore[arg-type]
            repository,
            service,
            job_id="job_java",
        )
    )

    assert embedded["data"]["topics"] == []
    assert embedded["data"]["job_match"] == {
        "status": "no_relevant_topics",
        "role_family": "embedded",
        "matched_topic_count": 0,
    }
    match = java["data"]["topics"][0]["job_relevance"]
    assert match["role_family"] == "backend"
    assert match["role_relation"] == "ADJACENT"
    assert match["capability_name"] == "LLM 服务集成"
    assert match["matched_skills"] == ["LLM 服务集成"]
    assert match["evidence"][0]["raw_text"] == repository.evidence.raw_text
    assert java["data"]["job_match"] == {
        "status": "matched",
        "role_family": "backend",
        "matched_topic_count": 1,
    }


def test_job_filtered_snapshot_returns_404_for_an_unknown_job() -> None:
    repository = _Repository()
    response = asyncio.run(
        get_latest_ecosystem_trends(  # type: ignore[arg-type]
            repository,
            _OptimizationService(repository),
            job_id="missing",
        )
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 404
    assert json.loads(response.body)["error"]["code"] == "JOB_NOT_FOUND"


def test_missing_evidence_returns_stable_404_code() -> None:
    response = asyncio.run(
        get_ecosystem_trend_evidence(
            "missing",
            _Repository(),  # type: ignore[arg-type]
        )
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 404
    assert json.loads(response.body)["error"]["code"] == (
        "ECOSYSTEM_TREND_EVIDENCE_NOT_FOUND"
    )


def test_runtime_and_static_ecosystem_contracts_match() -> None:
    root = Path(__file__).resolve().parents[3]
    static = yaml.safe_load(
        (root / "contracts/api/openapi.yaml").read_text(encoding="utf-8")
    )
    runtime = create_app().openapi()

    operations = (
        (
            "/ecosystem-trends/latest",
            "getLatestEcosystemTrends",
            "EcosystemTrendLatestResponse",
        ),
        (
            "/ecosystem-trends/evidence/{evidence_id}",
            "getEcosystemTrendEvidence",
            "EcosystemTrendEvidenceResponse",
        ),
    )
    for path, operation_id, response_schema in operations:
        static_operation = static["paths"][path]["get"]
        runtime_operation = runtime["paths"][f"/api/v1{path}"]["get"]
        expected = {"$ref": f"#/components/schemas/{response_schema}"}
        assert static_operation["operationId"] == operation_id
        assert runtime_operation["operationId"] == operation_id
        assert (
            static_operation["responses"]["200"]["content"]["application/json"][
                "schema"
            ]
            == expected
        )
        assert (
            runtime_operation["responses"]["200"]["content"]["application/json"][
                "schema"
            ]
            == expected
        )

    static_latest = static["paths"]["/ecosystem-trends/latest"]["get"]
    runtime_latest = runtime["paths"]["/api/v1/ecosystem-trends/latest"]["get"]
    assert [item["name"] for item in static_latest["parameters"]] == ["job_id"]
    assert [item["name"] for item in runtime_latest["parameters"]] == ["job_id"]
    assert (
        "job_relevance"
        in static["components"]["schemas"]["EcosystemTopicData"]["properties"]
    )
    assert (
        "job_relevance"
        in runtime["components"]["schemas"]["EcosystemTopicData"]["properties"]
    )
    for name in (
        "EcosystemTopicData",
        "EcosystemTrendLatestData",
        "EcosystemTrendEvidenceData",
        "EcosystemEvidenceSemanticData",
        "EcosystemTrendScoreBreakdownData",
        "EcosystemEvidenceEntityData",
        "EcosystemJobMatchData",
    ):
        static_schema = static["components"]["schemas"][name]
        runtime_schema = runtime["components"]["schemas"][name]
        assert set(static_schema["properties"]) == set(runtime_schema["properties"])
        assert set(static_schema.get("required", ())) == set(
            runtime_schema.get("required", ())
        )
    static_topic = static["components"]["schemas"]["EcosystemTopicData"]
    runtime_topic = runtime["components"]["schemas"]["EcosystemTopicData"]
    assert (
        static_topic["properties"]["lifecycle_state"]["enum"]
        == runtime_topic["properties"]["lifecycle_state"]["enum"]
    )
    static_semantic = static["components"]["schemas"]["EcosystemEvidenceSemanticData"]
    runtime_semantic = runtime["components"]["schemas"]["EcosystemEvidenceSemanticData"]
    assert (
        static_semantic["properties"]["resolution_state"]["enum"]
        == runtime_semantic["properties"]["resolution_state"]["enum"]
    )
    static_optimization = static["components"]["schemas"]["OptimizeJobRequest"]
    runtime_optimization = runtime["components"]["schemas"]["OptimizeJobRequest"]
    assert static_optimization["properties"] == {}
    assert runtime_optimization["properties"] == {}
    assert static_optimization["additionalProperties"] is False
    assert runtime_optimization["additionalProperties"] is False

"""Directed generation API must expose honest publication and failure states."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from artifex.api.routers.emerging_jobs import generate_emerging_role
from artifex.api.schemas.emerging_job import EmergingRoleGenerateRequest
from artifex.discovery.job_generator import (
    DirectedJobGenerationService,
    DirectedJobPublishResult,
    JobGenerationConflictError,
    JobGenerationEvidenceInsufficientError,
    JobGenerationLLMUnavailableError,
)
from artifex.identity.permissions import Permission
from artifex.evaluation.generated_job_quality import (
    GeneratedJobQualitySkillInput,
    evaluate_generated_job_quality,
    summarize_generated_job_quality,
)


def _body() -> EmergingRoleGenerateRequest:
    return EmergingRoleGenerateRequest(
        direction="生成企业知识库检索与智能体编排岗位",
        field="artificial_intelligence",
        level="senior",
    )


def _result() -> DirectedJobPublishResult:
    assessment = evaluate_generated_job_quality(
        direction="生成企业知识库检索与智能体编排岗位",
        job_name="企业知识智能体工程师",
        definition="构建可靠的企业知识智能体。",
        responsibilities=("设计检索链路。",),
        application_scenarios=("企业知识库。",),
        skills=(
            GeneratedJobQualitySkillInput(
                name="Python",
                category="software_development",
                requirement_type="required",
            ),
        ),
    )
    return DirectedJobPublishResult(
        job_id="job_generated",
        job_number="JOB-20260826-0001",
        job_name="企业知识智能体工程师",
        field="artificial_intelligence",
        level="senior",
        status="published",
        source_id="src_ai_job_discovery_test",
        source_name="AI 新岗位发现",
        job_version_id="jv_generated",
        version=1,
        extraction_revision_id="revision_generated",
        extraction_revision_no=1,
        definition="构建可靠的企业知识智能体。",
        responsibilities=("设计检索链路。",),
        application_scenarios=("企业知识库。",),
        skills=(
            {
                "skill_id": "skill_python",
                "name": "Python",
                "category": "software_development",
                "requirement_type": "required",
                "weight": 0.9,
                "confidence": 0.95,
                "evidence_ids": ["evidence_python"],
                "source_job_version_ids": ["jv_reference"],
                "source_topic_ids": [],
                "reason": "参考岗位真实要求。",
            },
        ),
        direction="生成企业知识库检索与智能体编排岗位",
        generation_summary="参考真实岗位生成并发布。",
        generated_quality=summarize_generated_job_quality(
            evaluation_id="gjqe_generated",
            assessment=assessment,
        ),
        reference_jobs=(
            {
                "job_id": "job_reference",
                "job_version_id": "jv_reference",
                "name": "AI 应用工程师",
                "field": "artificial_intelligence",
            },
        ),
        matched_topics=(
            {
                "topic_id": "agent_interoperability",
                "topic_name": "Agent orchestration",
                "capability_name": "智能体编排",
                "robust_cross_source": True,
                "evidence_count": 2,
            },
        ),
        web_sources=(),
        discovery_candidate_count=0,
        model_name="qwen3.8-27b",
        prompt_version="directed-job-generation/1.0.0",
        llm_requests=1,
        input_tokens=500,
        output_tokens=200,
        latency_ms=800,
        estimated_cost_cny=0.001,
    )


def test_generation_endpoint_returns_the_directly_published_first_version() -> None:
    service = MagicMock(spec=DirectedJobGenerationService)
    service.generate_and_publish = AsyncMock(return_value=_result())

    response = asyncio.run(generate_emerging_role(_body(), service, "generation_1"))

    assert response["data"]["status"] == "published"
    assert response["data"]["version"] == 1
    assert response["data"]["source_name"] == "AI 新岗位发现"
    assert response["data"]["skills"][0]["evidence_ids"] == ["evidence_python"]
    assert response["data"]["generated_quality"]["excluded_dimensions"] == [
        "temporal",
        "extraction_evidence",
    ]
    assert service.generate_and_publish.await_args.kwargs["idempotency_key"] == (
        "generation_1"
    )


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (
            JobGenerationEvidenceInsufficientError("真实岗位证据不足"),
            409,
            "JOB_GENERATION_EVIDENCE_INSUFFICIENT",
        ),
        (
            JobGenerationConflictError("来源岗位发生变化"),
            409,
            "JOB_GENERATION_CONFLICT",
        ),
        (
            JobGenerationLLMUnavailableError("模型不可用，未创建岗位"),
            503,
            "JOB_GENERATION_LLM_UNAVAILABLE",
        ),
    ],
)
def test_generation_endpoint_fails_closed_with_structured_errors(
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    service = MagicMock(spec=DirectedJobGenerationService)
    service.generate_and_publish = AsyncMock(side_effect=error)

    response = asyncio.run(generate_emerging_role(_body(), service, "generation_1"))

    assert isinstance(response, JSONResponse)
    assert response.status_code == status_code
    assert json.loads(response.body)["error"]["code"] == code


def test_generation_request_rejects_blank_direction_and_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        EmergingRoleGenerateRequest(direction="        ")
    with pytest.raises(ValidationError):
        EmergingRoleGenerateRequest(
            direction="生成企业知识库检索与智能体编排岗位",
            invented_market_demand=True,
        )


def test_generation_endpoint_requires_workspace_catalog_edit_permission() -> None:
    requirement = getattr(generate_emerging_role, "__artifex_access_requirement__")

    assert requirement.permissions == frozenset({Permission.CATALOG_EDIT})
    assert requirement.workspace_source is not None


def test_generation_static_openapi_matches_runtime_operation_and_schemas() -> None:
    from artifex.main import create_app

    root = Path(__file__).resolve().parents[3]
    static = yaml.safe_load(
        (root / "contracts/api/openapi.yaml").read_text(encoding="utf-8")
    )
    runtime = create_app().openapi()
    static_operation = static["paths"]["/emerging-jobs/generate"]["post"]
    runtime_operation = runtime["paths"]["/api/v1/emerging-jobs/generate"]["post"]

    assert static_operation["operationId"] == runtime_operation["operationId"]
    assert set(static_operation["responses"]) == set(runtime_operation["responses"])
    assert static_operation["security"] == runtime_operation["security"]
    for name in (
        "EmergingRoleGenerateRequest",
        "EmergingRoleGenerateResponse",
        "EmergingRoleGenerateData",
        "GeneratedJobSkill",
        "GeneratedJobReference",
        "GeneratedJobTopic",
        "GeneratedJobWebSource",
        "GeneratedJobQualityScores",
        "GeneratedJobQualityMetrics",
        "GeneratedJobQualityWeights",
    ):
        static_schema = static["components"]["schemas"][name]
        runtime_schema = runtime["components"]["schemas"][name]
        assert set(static_schema.get("properties", {})) == set(
            runtime_schema.get("properties", {})
        )
        assert set(static_schema.get("required", ())) == set(
            runtime_schema.get("required", ())
        )

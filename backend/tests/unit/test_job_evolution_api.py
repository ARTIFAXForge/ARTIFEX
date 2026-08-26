"""岗位演化 API 的同步状态码、错误 envelope 与请求边界。"""

from __future__ import annotations

import asyncio
from datetime import date
import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from artifex.api.routers.evolution import (
    analyze_job_evolution,
    approve_job_evolution,
    get_latest_job_evolution,
    optimize_job,
)
from artifex.api.schemas.evolution import (
    AnalyzeEvolutionRequest,
    ApproveEvolutionRequest,
    OptimizeJobRequest,
    TimeWindow,
)
from artifex.evolution.errors import (
    JobEvolutionApprovalConflictError,
    JobEvolutionAnalysisConflictError,
    JobEvolutionNotReadyError,
    JobEvolutionRunNotFoundError,
    JobEvolutionSemanticReviewUnavailableError,
    JobOptimizationLLMUnavailableError,
    JobOptimizationNoRelevantTrendsError,
)
from artifex.evolution.job_optimizer import (
    JobOptimizationPublishResult,
    JobOptimizationService,
)
from artifex.evolution.service import JobEvolutionService
from artifex.evolution.service_types import (
    EvolutionReadiness,
    WindowDiagnostics,
)


def _analyze_body() -> AnalyzeEvolutionRequest:
    return AnalyzeEvolutionRequest(
        baseline_window=TimeWindow(
            start=date(2025, 1, 1),
            end=date(2025, 1, 31),
        ),
        current_window=TimeWindow(
            start=date(2025, 2, 1),
            end=date(2025, 2, 28),
        ),
        source_ids=[],
    )


def _not_ready() -> EvolutionReadiness:
    empty = WindowDiagnostics()
    return EvolutionReadiness(
        ready=False,
        reason_codes=(
            "no_common_extraction_cohort",
            "published_at_coverage_low",
        ),
        selected_cohort=None,
        baseline=empty,
        current=empty,
        linked_posting_count=1,
        missing_published_at_count=1,
    )


def test_analyze_endpoint_returns_diagnostic_409_when_data_not_ready() -> None:
    service = MagicMock(spec=JobEvolutionService)
    service.analyze = AsyncMock(side_effect=JobEvolutionNotReadyError(_not_ready()))
    response = asyncio.run(analyze_job_evolution("job_1", _analyze_body(), service))
    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    payload = json.loads(response.body)
    assert payload["error"]["code"] == "EVOLUTION_NOT_READY"
    readiness = payload["error"]["details"][0]["readiness"]
    assert readiness["published_at_coverage"] == 0
    assert readiness["missing_published_at_count"] == 1


def test_analyze_endpoint_returns_409_when_input_changes_during_analysis() -> None:
    service = MagicMock(spec=JobEvolutionService)
    service.analyze = AsyncMock(
        side_effect=JobEvolutionAnalysisConflictError("岗位版本已变化")
    )

    response = asyncio.run(analyze_job_evolution("job_1", _analyze_body(), service))

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    assert json.loads(response.body)["error"]["code"] == "EVOLUTION_INPUT_CHANGED"


def test_latest_endpoint_returns_404_instead_of_fabricated_empty_result() -> None:
    service = MagicMock(spec=JobEvolutionService)
    service.get_latest = AsyncMock(side_effect=JobEvolutionRunNotFoundError("job_1"))
    response = asyncio.run(get_latest_job_evolution("job_1", service))
    assert isinstance(response, JSONResponse)
    assert response.status_code == 404
    assert json.loads(response.body)["error"]["code"] == "EVOLUTION_NOT_FOUND"


def test_analyze_endpoint_rejects_unreviewed_results_when_llm_is_unavailable() -> None:
    service = MagicMock(spec=JobEvolutionService)
    service.analyze = AsyncMock(
        side_effect=JobEvolutionSemanticReviewUnavailableError("LLM 语义审核不可用")
    )

    response = asyncio.run(analyze_job_evolution("job_1", _analyze_body(), service))

    assert isinstance(response, JSONResponse)
    assert response.status_code == 503
    assert (
        json.loads(response.body)["error"]["code"]
        == "EVOLUTION_SEMANTIC_REVIEW_UNAVAILABLE"
    )


def test_optimize_endpoint_fails_closed_when_llm_is_unavailable() -> None:
    service = MagicMock(spec=JobOptimizationService)
    service.optimize_and_publish = AsyncMock(
        side_effect=JobOptimizationLLMUnavailableError("LLM 不可用，未发布")
    )

    response = asyncio.run(
        optimize_job(
            "job_1",
            OptimizeJobRequest(),
            service,
            "job-opt-1",
        )
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 503
    assert (
        json.loads(response.body)["error"]["code"] == "JOB_OPTIMIZATION_LLM_UNAVAILABLE"
    )


def test_optimize_endpoint_returns_directly_published_version() -> None:
    service = MagicMock(spec=JobOptimizationService)
    service.optimize_and_publish = AsyncMock(
        return_value=JobOptimizationPublishResult(
            changed=True,
            job_id="job_1",
            job_name="Java开发工程师",
            previous_job_version_id="jobv_1",
            previous_version=1,
            job_version_id="jobv_2",
            version=2,
            extraction_revision_id="exrev_2",
            extraction_revision_no=2,
            definition="负责 Java AI Agent 系统开发。",
            responsibilities=("设计 Agent 工作流。",),
            application_scenarios=("企业知识 Agent。",),
            skills=(
                {
                    "skill_id": "skill_agent",
                    "name": "Agent 系统设计",
                    "category": "data_ai",
                    "requirement_type": "required",
                    "weight": 0.9,
                    "confidence": 0.95,
                    "action": "add",
                    "reason": "核心能力",
                },
            ),
            removed_skills=(),
            direction="升级为 AI 原生岗位",
            change_summary="增加 Agent 能力。",
            model_name="qwen3.8-27b",
            prompt_version="job-optimization/1.1.0",
            llm_requests=1,
            input_tokens=100,
            output_tokens=100,
            latency_ms=1000,
        )
    )

    response = asyncio.run(
        optimize_job(
            "job_1",
            OptimizeJobRequest(),
            service,
            "job-opt-1",
        )
    )

    assert response["data"]["status"] == "published"
    assert response["data"]["human_review_required"] is False
    assert response["data"]["version"] == 2
    service.optimize_and_publish.assert_awaited_once_with(
        job_id="job_1",
        idempotency_key="job-opt-1",
        request_id=None,
    )


def test_optimize_endpoint_rejects_jobs_without_relevant_trends() -> None:
    service = MagicMock(spec=JobOptimizationService)
    service.optimize_and_publish = AsyncMock(
        side_effect=JobOptimizationNoRelevantTrendsError(
            "当前岗位没有已验证的相关技术趋势，未发布任何变更"
        )
    )

    response = asyncio.run(
        optimize_job(
            "job_embedded",
            OptimizeJobRequest(),
            service,
            "job-opt-negative",
        )
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    assert json.loads(response.body)["error"]["code"] == "JOB_OPTIMIZATION_INVALID"


def test_optimize_request_rejects_manual_direction_and_topic_selection() -> None:
    assert OptimizeJobRequest.model_validate({}).model_dump() == {}
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        OptimizeJobRequest.model_validate({"direction": "添加检索增强"})
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        OptimizeJobRequest.model_validate({"topic_ids": ["edge_ai"]})


def test_approve_endpoint_maps_transaction_conflict_to_409() -> None:
    service = MagicMock(spec=JobEvolutionService)
    service.approve = AsyncMock(
        side_effect=JobEvolutionApprovalConflictError("运行已审批")
    )
    response = asyncio.run(
        approve_job_evolution(
            "job_1",
            "evol_1",
            ApproveEvolutionRequest(
                reviewer="reviewer",
                approved_change_ids=["change_1"],
                rejected_change_ids=[],
            ),
            service,
        )
    )
    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    assert json.loads(response.body)["error"]["code"] == "EVOLUTION_APPROVAL_CONFLICT"


def test_request_rejects_overlapping_windows_and_duplicate_decisions() -> None:
    with pytest.raises(ValidationError, match="不得重叠"):
        AnalyzeEvolutionRequest(
            baseline_window=TimeWindow(
                start=date(2025, 1, 1),
                end=date(2025, 2, 1),
            ),
            current_window=TimeWindow(
                start=date(2025, 2, 1),
                end=date(2025, 3, 1),
            ),
            source_ids=[],
        )
    with pytest.raises(ValidationError, match="不得超过 366 天"):
        TimeWindow(start=date(2025, 1, 1), end=date(2026, 1, 2))
    with pytest.raises(ValidationError, match="不得超过 1096 天"):
        AnalyzeEvolutionRequest(
            baseline_window=TimeWindow(
                start=date(2022, 1, 1),
                end=date(2022, 6, 1),
            ),
            current_window=TimeWindow(
                start=date(2025, 1, 1),
                end=date(2025, 6, 1),
            ),
            source_ids=[],
        )
    with pytest.raises(ValidationError, match="同时通过和拒绝"):
        ApproveEvolutionRequest(
            reviewer="reviewer",
            approved_change_ids=["change_1"],
            rejected_change_ids=["change_1"],
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("reviewer", " "),
        ("reviewer", "r" * 201),
        ("approved_change_ids", ["c" * 65]),
        ("rejected_change_ids", [" "]),
        ("review_note", "n" * 10_001),
    ],
)
def test_approve_request_rejects_unbounded_or_blank_text(
    field: str,
    value: object,
) -> None:
    payload: dict[str, object] = {
        "reviewer": "reviewer",
        "approved_change_ids": [],
        "rejected_change_ids": [],
    }
    payload[field] = value
    with pytest.raises(ValidationError):
        ApproveEvolutionRequest.model_validate(payload)


def test_analyze_request_rejects_unbounded_or_blank_source_ids() -> None:
    payload = _analyze_body().model_dump()
    for source_ids in ([" "], ["s" * 201], [f"source_{i}" for i in range(101)]):
        payload["source_ids"] = source_ids
        with pytest.raises(ValidationError):
            AnalyzeEvolutionRequest.model_validate(payload)

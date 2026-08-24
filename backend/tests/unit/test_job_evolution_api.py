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
)
from artifex.api.schemas.evolution import (
    AnalyzeEvolutionRequest,
    ApproveEvolutionRequest,
    TimeWindow,
)
from artifex.evolution.errors import (
    JobEvolutionApprovalConflictError,
    JobEvolutionNotReadyError,
    JobEvolutionRunNotFoundError,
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


def test_latest_endpoint_returns_404_instead_of_fabricated_empty_result() -> None:
    service = MagicMock(spec=JobEvolutionService)
    service.get_latest = AsyncMock(side_effect=JobEvolutionRunNotFoundError("job_1"))
    response = asyncio.run(get_latest_job_evolution("job_1", service))
    assert isinstance(response, JSONResponse)
    assert response.status_code == 404
    assert json.loads(response.body)["error"]["code"] == "EVOLUTION_NOT_FOUND"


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

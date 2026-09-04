from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi.responses import JSONResponse
import pytest
from pydantic import ValidationError

from artifex.api.routers.evaluation import (
    create_evaluation_acceptance_run,
    get_evaluation_acceptance_capabilities,
    get_evaluation_acceptance_run,
    list_evaluation_acceptance_runs,
)
from artifex.api.schemas.evaluation import CreateEvaluationAcceptanceRunRequest
from artifex.evaluation.acceptance.service import (
    AcceptanceCapabilities,
    AcceptanceConcurrencyError,
    AcceptanceModelNotAllowedError,
    AcceptanceModelOption,
    AcceptancePhaseCapability,
    AcceptanceRunActiveError,
    AcceptanceRunNotFoundError,
    AcceptanceSampleLimitError,
    EvaluationAcceptanceService,
)
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.types import WorkspaceContext
from artifex.models.evaluation import (
    EvaluationAcceptancePhase,
    EvaluationAcceptanceRun,
)
from artifex.storage.postgres.evaluation_acceptance import (
    EvaluationAcceptanceRunPage,
)


NOW = datetime(2026, 9, 4, 10, 0, tzinfo=UTC)


def _request() -> MagicMock:
    request = MagicMock()
    request.state.workspace_context = WorkspaceContext(
        workspace_id="ws_eval",
        organization_id="org_eval",
        role=WorkspaceRole.OWNER,
        reviewer_can_run_agent=True,
    )
    request.state.principal = SimpleNamespace(user_id="user_1")
    return request


def _run(**overrides: object) -> EvaluationAcceptanceRun:
    values: dict[str, object] = {
        "workspace_id": "ws_eval",
        "run_id": "eval_acc_1",
        "phase": "matching",
        "status": "succeeded",
        "sample_limit": 10,
        "concurrency": 12,
        "is_sampled": True,
        "total_cases": 20,
        "completed_cases": 20,
        "failed_cases": 1,
        "progress": {
            "resume": {"finished": 10, "total": 10, "succeeded": 9, "failed": 1},
            "matching": {"finished": 10, "total": 10, "succeeded": 10, "failed": 0},
        },
        "profile_scenario": "resume_extraction",
        "requested_model": "resume/large",
        "effective_model": "resume/large",
        "dataset_id": "xh-202621-acceptance-v1",
        "dataset_version": "1.0.2",
        "taxonomy_sha256": "c" * 64,
        "run_dir": "/srv/runs/eval_acc_1",
        "primary_metric": "matching_accuracy",
        "metric_policy_version": "xh-202621-semantic-acceptance/1.3.0",
        "metrics": {"matching_accuracy": 0.9, "macro_f1": 0.88, "ignored": "x"},
        "thresholds": {"matching_accuracy": 0.9},
        "passed": True,
        "report": {
            "accuracy": 0.9,
            "failures": [
                {
                    "case_id": "match_007",
                    "score": 0.2,
                    "components": {"match_level": 0.0, "overall_score": 1.0},
                    "missing_prediction": False,
                    "error_type": "MissingResumePrediction",
                    "error": "no resume",
                },
                "not-a-dict",
            ],
            "unmapped_diagnostics": [{"case_id": "match_007", "surface_form": "x"}],
        },
        "prediction_sha256": {"matching": "d" * 64},
        "llm_profile": {"model": "resume/large"},
        "error_message": None,
        "attempt_count": 1,
        "requested_by": "user_1",
        "started_at": NOW,
        "finished_at": NOW,
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(overrides)
    return EvaluationAcceptanceRun(**values)


def _service() -> MagicMock:
    service = MagicMock(spec=EvaluationAcceptanceService)
    service.limitations.return_value = ("合成数据不能单独证明真实市场业务准确率达到90%",)
    return service


def _body(response: object) -> dict:
    assert isinstance(response, JSONResponse)
    return json.loads(bytes(response.body))


def test_capabilities_are_projected_into_the_response_contract() -> None:
    service = _service()
    service.capabilities = AsyncMock(
        return_value=AcceptanceCapabilities(
            dataset_available=True,
            dataset_id="xh-202621-acceptance-v1",
            dataset_version="1.0.2",
            data_nature="deterministic_synthetic_anonymized",
            policy_version="xh-202621-semantic-acceptance/1.3.0",
            sample_limits=(10, 20, 50),
            max_concurrency=40,
            limitations=("合成数据不能单独证明真实市场业务准确率达到90%",),
            unavailable_reason=None,
            phases=(
                AcceptancePhaseCapability(
                    phase="jd",
                    label="JD 解析",
                    description="desc",
                    total_cases=120,
                    metric_name="jd_semantic_accuracy",
                    threshold=0.9,
                    profile_scenario="job_extraction",
                    default_model="jd/default",
                    default_concurrency=4,
                    available_models=(AcceptanceModelOption(id="jd/default", label="JD"),),
                    active_run_id=None,
                    dataset_id="xh-202621-acceptance-v1",
                    dataset_version="1.0.2",
                ),
            ),
        )
    )

    payload = asyncio.run(get_evaluation_acceptance_capabilities(_request(), service))

    assert payload["success"] is True
    data = payload["data"]
    assert data["dataset_available"] is True
    assert data["sample_limits"] == [10, 20, 50]
    assert data["max_concurrency"] == 40
    assert data["phases"][0]["default_concurrency"] == 4
    assert data["phases"][0]["available_models"] == [{"id": "jd/default", "label": "JD"}]
    assert data["phases"][0]["threshold"] == 0.9
    assert data["phases"][0]["dataset_id"] == "xh-202621-acceptance-v1"
    assert data["phases"][0]["dataset_version"] == "1.0.2"


def test_create_run_returns_the_queued_run_with_202() -> None:
    service = _service()
    service.create_run = AsyncMock(
        return_value=_run(status="pending", passed=None, report=None, metrics={})
    )

    response = asyncio.run(
        create_evaluation_acceptance_run(
            _request(),
            CreateEvaluationAcceptanceRunRequest(
                phase="matching",
                sample_limit=10,
                model="resume/large",
                concurrency=40,
            ),
            service,
        )
    )

    assert response.status_code == 202
    body = _body(response)
    assert body["data"]["run_id"] == "eval_acc_1"
    assert body["data"]["status"] == "pending"
    assert body["data"]["is_sampled"] is True
    assert body["data"]["concurrency"] == 12
    assert body["data"]["progress"] == [
        {"phase": "resume", "finished": 10, "total": 10, "succeeded": 9, "failed": 1},
        {"phase": "matching", "finished": 10, "total": 10, "succeeded": 10, "failed": 0},
    ]
    command = service.create_run.await_args.args[0]
    assert (command.phase, command.sample_limit, command.model, command.concurrency) == (
        "matching",
        10,
        "resume/large",
        40,
    )
    assert command.requested_by == "user_1"
    assert command.workspace.workspace_id == "ws_eval"


def test_create_run_maps_service_errors_to_status_codes() -> None:
    cases = (
        (AcceptanceSampleLimitError("bad"), 400, "INVALID_EVALUATION_ACCEPTANCE_REQUEST"),
        (AcceptanceConcurrencyError("bad concurrency"), 400, "INVALID_EVALUATION_ACCEPTANCE_REQUEST"),
        (
            AcceptanceModelNotAllowedError("job_extraction", "x"),
            409,
            "EVALUATION_ACCEPTANCE_MODEL_NOT_ALLOWED",
        ),
        (AcceptanceRunActiveError("jd", "eval_acc_busy"), 409, "EVALUATION_ACCEPTANCE_RUN_ACTIVE"),
    )
    for error, status_code, code in cases:
        service = _service()
        service.create_run = AsyncMock(side_effect=error)
        response = asyncio.run(
            create_evaluation_acceptance_run(
                _request(),
                CreateEvaluationAcceptanceRunRequest(phase="jd"),
                service,
            )
        )
        assert response.status_code == status_code, code
        assert _body(response)["error"]["code"] == code
    assert _body(response)["error"]["details"] == [
        {"run_id": "eval_acc_busy", "phase": "jd"}
    ]


def test_create_run_request_rejects_concurrency_above_40() -> None:
    with pytest.raises(ValidationError):
        CreateEvaluationAcceptanceRunRequest(phase="jd", concurrency=41)


def test_list_runs_pages_and_filters_by_phase() -> None:
    service = _service()
    service.list_runs = AsyncMock(
        return_value=EvaluationAcceptanceRunPage(
            items=[_run()], page=2, page_size=1, total=3
        )
    )

    payload = asyncio.run(
        list_evaluation_acceptance_runs(
            _request(),
            service,
            page=2,
            page_size=1,
            phase=EvaluationAcceptancePhase.MATCHING,
        )
    )

    query = service.list_runs.await_args.args[0]
    assert (query.page, query.page_size, query.phase) == (2, 1, "matching")
    data = payload["data"]
    assert (data["page"], data["page_size"], data["total"], data["has_next"]) == (2, 1, 3, True)
    item = data["items"][0]
    # Non-numeric junk never reaches the typed metrics map.
    assert item["metrics"] == {"matching_accuracy": 0.9, "macro_f1": 0.88}
    assert "report" not in item


def test_run_detail_projects_failures_and_diagnostics() -> None:
    service = _service()
    service.get_run = AsyncMock(return_value=_run())

    payload = asyncio.run(get_evaluation_acceptance_run(_request(), "eval_acc_1", service))

    data = payload["data"]
    assert data["failures"] == [
        {
            "case_id": "match_007",
            "score": 0.2,
            "components": {"match_level": 0.0, "overall_score": 1.0},
            "missing_prediction": False,
            "error_type": "MissingResumePrediction",
            "error": "no resume",
        }
    ]
    assert data["unmapped_diagnostics"] == [{"case_id": "match_007", "surface_form": "x"}]
    assert data["prediction_sha256"] == {"matching": "d" * 64}
    assert data["llm_profile"] == {"model": "resume/large"}
    assert data["limitations"] == ["合成数据不能单独证明真实市场业务准确率达到90%"]
    assert data["report"]["accuracy"] == 0.9
    assert "run_dir" not in data


def test_run_detail_404_for_unknown_runs() -> None:
    service = _service()
    service.get_run = AsyncMock(side_effect=AcceptanceRunNotFoundError("nope"))

    response = asyncio.run(get_evaluation_acceptance_run(_request(), "nope", service))

    assert response.status_code == 404
    assert _body(response)["error"]["code"] == "EVALUATION_ACCEPTANCE_RUN_NOT_FOUND"

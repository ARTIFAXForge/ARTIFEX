from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from artifex.api.routers.evaluation import (
    create_evaluation_dataset,
    create_evaluation_run,
)
from artifex.api.schemas.evaluation import (
    CreateEvaluationDatasetRequest,
    CreateEvaluationRunRequest,
    EvaluationCaseInput,
)
from artifex.evaluation.input_limits import (
    MAX_EVALUATION_CASE_JSON_BYTES,
    MAX_EVALUATION_JSON_DEPTH,
    MAX_EVALUATION_THRESHOLDS,
)
from artifex.evaluation.service import (
    CreateEvaluationDatasetCommand,
    CreateEvaluationRunCommand,
    DuplicateEvaluationCaseError,
    DuplicateEvaluationDatasetError,
    EvaluationCaseInputData,
    InvalidEvaluationContentError,
    EvaluationModelVersionMismatchError,
    EvaluationService,
    METRIC_POLICY_VERSION,
)
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.types import WorkspaceContext
from artifex.models.evaluation import (
    EvaluationCase,
    EvaluationDataset,
    EvaluationDatasetStatus,
    EvaluationRunStatus,
)
from artifex.storage.postgres.evaluation import EvaluationRepository


NOW = datetime(2026, 8, 25, tzinfo=UTC)


def _workspace() -> WorkspaceContext:
    return WorkspaceContext(
        workspace_id="ws_eval",
        organization_id="org_eval",
        role=WorkspaceRole.OWNER,
        reviewer_can_run_agent=True,
    )


def _repository() -> MagicMock:
    repository = MagicMock(spec=EvaluationRepository)
    repository.flush = AsyncMock()
    repository.find_dataset_by_identity = AsyncMock(return_value=None)
    return repository


def _dataset() -> EvaluationDataset:
    dataset = EvaluationDataset(
        workspace_id="ws_eval",
        dataset_id="eval_ds_1",
        dataset_name="JD 人工真值",
        evaluation_type="jd_parsing",
        dataset_version="v1",
        prediction_model_version="extractor-v1",
        description=None,
        sample_count=2,
        status=EvaluationDatasetStatus.READY.value,
        content_sha256="a" * 64,
        created_at=NOW,
    )
    dataset.cases = [
        EvaluationCase(
            workspace_id="ws_eval",
            case_id="case_internal_1",
            dataset_id=dataset.dataset_id,
            external_case_id="case_1",
            input_summary="AI 工程师 JD",
            expected={"skills": ["Python", "RAG"]},
            actual={"skills": ["python"]},
            case_metadata={
                "repeat_actuals": [
                    {"skills": ["python"]},
                    {"skills": ["Python", "RAG"]},
                ]
            },
            created_at=NOW,
        ),
        EvaluationCase(
            workspace_id="ws_eval",
            case_id="case_internal_2",
            dataset_id=dataset.dataset_id,
            external_case_id="case_2",
            input_summary="数据工程师 JD",
            expected={"skills": ["SQL"]},
            actual={"skills": ["sql"]},
            case_metadata={},
            created_at=NOW,
        ),
    ]
    return dataset


def test_dataset_registration_is_immutable_hashed_and_order_stable() -> None:
    repository = _repository()
    service = EvaluationService(repository)
    cases = (
        EvaluationCaseInputData(
            case_id="b",
            input_summary="B",
            expected={"skills": ["SQL"]},
            actual={"skills": ["sql"]},
        ),
        EvaluationCaseInputData(
            case_id="a",
            input_summary="A",
            expected={"skills": ["Python"]},
            actual={"skills": ["python"]},
        ),
    )

    dataset = asyncio.run(
        service.create_dataset(
            CreateEvaluationDatasetCommand(
                workspace=_workspace(),
                dataset_name="人工真值",
                evaluation_type="jd_parsing",
                dataset_version="v1",
                prediction_model_version="extractor-v1",
                description=None,
                cases=cases,
            )
        )
    )

    assert dataset.sample_count == 2
    assert len(dataset.content_sha256) == 64
    added_cases = repository.add_cases.call_args.args[0]
    assert [case.external_case_id for case in added_cases] == ["a", "b"]
    repository.flush.assert_awaited_once_with()


def test_dataset_registration_rejects_duplicate_external_case_ids() -> None:
    repository = _repository()
    service = EvaluationService(repository)
    case = EvaluationCaseInputData(
        case_id="same",
        input_summary="same",
        expected={},
        actual={},
    )

    with pytest.raises(DuplicateEvaluationCaseError):
        asyncio.run(
            service.create_dataset(
                CreateEvaluationDatasetCommand(
                    workspace=_workspace(),
                    dataset_name="重复 Case",
                    evaluation_type="jd_parsing",
                    dataset_version="v1",
                    prediction_model_version="extractor-v1",
                    description=None,
                    cases=(case, case),
                )
            )
        )
    repository.add_dataset.assert_not_called()


def test_evaluation_case_request_rejects_oversized_json() -> None:
    with pytest.raises(ValueError, match="不得超过"):
        EvaluationCaseInput(
            case_id="case_large",
            input_summary="超大 case",
            expected={"content": "x" * MAX_EVALUATION_CASE_JSON_BYTES},
            actual={},
        )


def test_evaluation_case_request_rejects_excessive_json_depth() -> None:
    nested: dict[str, object] = {}
    current = nested
    for _ in range(MAX_EVALUATION_JSON_DEPTH + 1):
        child: dict[str, object] = {}
        current["child"] = child
        current = child

    with pytest.raises(ValueError, match="嵌套"):
        EvaluationCaseInput(
            case_id="case_deep",
            input_summary="深层 case",
            expected=nested,
            actual={},
        )


def test_dataset_service_rejects_oversized_case_before_repository_read() -> None:
    repository = _repository()
    service = EvaluationService(repository)

    with pytest.raises(InvalidEvaluationContentError, match="不得超过"):
        asyncio.run(
            service.create_dataset(
                CreateEvaluationDatasetCommand(
                    workspace=_workspace(),
                    dataset_name="超大数据集",
                    evaluation_type="jd_parsing",
                    dataset_version="v1",
                    prediction_model_version="extractor-v1",
                    description=None,
                    cases=(
                        EvaluationCaseInputData(
                            case_id="case_large",
                            input_summary="超大 case",
                            expected={
                                "content": "x" * MAX_EVALUATION_CASE_JSON_BYTES
                            },
                            actual={},
                        ),
                    ),
                )
            )
        )

    repository.find_dataset_by_identity.assert_not_awaited()
    repository.add_dataset.assert_not_called()


def test_dataset_service_rejects_oversized_total_before_repository_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "artifex.evaluation.service.MAX_EVALUATION_DATASET_JSON_BYTES",
        64,
    )
    repository = _repository()
    service = EvaluationService(repository)

    with pytest.raises(InvalidEvaluationContentError, match="数据集"):
        asyncio.run(
            service.create_dataset(
                CreateEvaluationDatasetCommand(
                    workspace=_workspace(),
                    dataset_name="总量超限数据集",
                    evaluation_type="jd_parsing",
                    dataset_version="v1",
                    prediction_model_version="extractor-v1",
                    description=None,
                    cases=(
                        EvaluationCaseInputData(
                            case_id="case_1",
                            input_summary="case",
                            expected={"content": "x" * 64},
                            actual={},
                        ),
                    ),
                )
            )
        )

    repository.find_dataset_by_identity.assert_not_awaited()


def test_evaluation_run_request_rejects_too_many_thresholds() -> None:
    with pytest.raises(ValueError, match="thresholds"):
        CreateEvaluationRunRequest(
            dataset_id="eval_ds_1",
            evaluation_type="jd_parsing",
            model_version="extractor-v1",
            thresholds={
                f"metric_{index}": 0.5
                for index in range(MAX_EVALUATION_THRESHOLDS + 1)
            },
        )


def test_evaluation_run_service_rejects_too_many_thresholds_before_read() -> None:
    repository = _repository()
    repository.get_dataset = AsyncMock()

    with pytest.raises(InvalidEvaluationContentError, match="thresholds"):
        asyncio.run(
            EvaluationService(repository).create_run(
                CreateEvaluationRunCommand(
                    workspace=_workspace(),
                    dataset_id="eval_ds_1",
                    evaluation_type="jd_parsing",
                    model_version="extractor-v1",
                    thresholds={
                        f"metric_{index}": 0.5
                        for index in range(MAX_EVALUATION_THRESHOLDS + 1)
                    },
                )
            )
        )

    repository.get_dataset.assert_not_awaited()


def test_run_computes_traceable_fact_metrics_failures_and_repeat_consistency() -> None:
    repository = _repository()
    repository.get_dataset = AsyncMock(return_value=_dataset())
    service = EvaluationService(repository)

    run = asyncio.run(
        service.create_run(
            CreateEvaluationRunCommand(
                workspace=_workspace(),
                dataset_id="eval_ds_1",
                evaluation_type="jd_parsing",
                model_version="extractor-v1",
            )
        )
    )

    assert run.status == EvaluationRunStatus.SUCCEEDED.value
    assert run.metric_policy_version == METRIC_POLICY_VERSION
    assert run.metrics["accuracy"] == 0.5
    assert run.metrics["precision"] == 1.0
    assert run.metrics["recall"] == 0.666667
    assert run.metrics["f1"] == 0.8
    assert run.metrics["f1_numerator"] == 4
    assert run.metrics["f1_denominator"] == 5
    assert run.metrics["repeat_extraction_consistency"] == 0.5
    assert run.thresholds == {"f1": 0.9}
    assert run.passed is False
    failures = repository.add_failures.call_args.args[0]
    assert len(failures) == 1
    assert failures[0].case_id == "case_internal_1"
    assert "missing=1" in failures[0].note


def test_run_normalizes_nested_values_and_always_checks_primary_metric() -> None:
    repository = _repository()
    dataset = _dataset()
    dataset.sample_count = 1
    dataset.cases = [
        EvaluationCase(
            workspace_id="ws_eval",
            case_id="case_nested",
            dataset_id=dataset.dataset_id,
            external_case_id="nested",
            input_summary="嵌套结构",
            expected={"skills": [{"name": " Python ", "tags": ["RAG", "LLM"]}]},
            actual={"skills": [{"tags": ["llm", "rag"], "name": "python"}]},
            case_metadata={
                "repeat_actuals": [
                    {"skills": [{"name": "PYTHON", "tags": ["rag", "llm"]}]}
                ]
            },
            created_at=NOW,
        )
    ]
    repository.get_dataset = AsyncMock(return_value=dataset)
    service = EvaluationService(repository)

    run = asyncio.run(
        service.create_run(
            CreateEvaluationRunCommand(
                workspace=_workspace(),
                dataset_id=dataset.dataset_id,
                evaluation_type="jd_parsing",
                model_version="extractor-v1",
                thresholds={"repeat_extraction_consistency": 0.8},
            )
        )
    )

    assert run.metrics["accuracy"] == 1.0
    assert run.metrics["f1"] == 1.0
    assert run.metrics["repeat_extraction_consistency"] == 1.0
    assert run.thresholds == {
        "f1": 0.9,
        "repeat_extraction_consistency": 0.8,
    }
    assert run.passed is True


def test_dataset_registration_rejects_non_finite_json_content() -> None:
    repository = _repository()
    service = EvaluationService(repository)

    with pytest.raises(InvalidEvaluationContentError, match="NaN"):
        asyncio.run(
            service.create_dataset(
                CreateEvaluationDatasetCommand(
                    workspace=_workspace(),
                    dataset_name="非法内容",
                    evaluation_type="jd_parsing",
                    dataset_version="v1",
                    prediction_model_version="extractor-v1",
                    description=None,
                    cases=(
                        EvaluationCaseInputData(
                            case_id="nan",
                            input_summary="非法浮点值",
                            expected={"score": float("nan")},
                            actual={"score": 1.0},
                        ),
                    ),
                )
            )
        )
    repository.add_dataset.assert_not_called()


def test_dataset_registration_maps_concurrent_identity_conflict() -> None:
    repository = _repository()
    existing = _dataset()
    repository.find_dataset_by_identity = AsyncMock(side_effect=[None, existing])
    repository.flush = AsyncMock(
        side_effect=IntegrityError("insert", {}, RuntimeError("duplicate"))
    )
    repository.rollback = AsyncMock()
    service = EvaluationService(repository)

    with pytest.raises(DuplicateEvaluationDatasetError) as caught:
        asyncio.run(
            service.create_dataset(
                CreateEvaluationDatasetCommand(
                    workspace=_workspace(),
                    dataset_name="并发数据集",
                    evaluation_type="jd_parsing",
                    dataset_version="v1",
                    prediction_model_version="extractor-v1",
                    description=None,
                    cases=(
                        EvaluationCaseInputData(
                            case_id="case_1",
                            input_summary="并发写入",
                            expected={"skill": "Python"},
                            actual={"skill": "python"},
                        ),
                    ),
                )
            )
        )

    assert caught.value.dataset_id == existing.dataset_id
    repository.rollback.assert_awaited_once_with()


def test_run_rejects_model_version_that_did_not_produce_actual_outputs() -> None:
    repository = _repository()
    repository.get_dataset = AsyncMock(return_value=_dataset())
    service = EvaluationService(repository)

    with pytest.raises(EvaluationModelVersionMismatchError):
        asyncio.run(
            service.create_run(
                CreateEvaluationRunCommand(
                    workspace=_workspace(),
                    dataset_id="eval_ds_1",
                    evaluation_type="jd_parsing",
                    model_version="extractor-v2",
                )
            )
        )
    repository.add_run.assert_not_called()


def test_evaluation_routes_map_content_and_version_errors() -> None:
    request = MagicMock()
    request.state.workspace_context = _workspace()
    service = MagicMock(spec=EvaluationService)
    service.create_dataset = AsyncMock(
        side_effect=InvalidEvaluationContentError("评测内容必须是合法 JSON")
    )

    dataset_response = asyncio.run(
        create_evaluation_dataset(
            request,
            CreateEvaluationDatasetRequest(
                dataset_name="非法数据集",
                evaluation_type="jd_parsing",
                dataset_version="v1",
                prediction_model_version="extractor-v1",
                cases=[
                    EvaluationCaseInput(
                        case_id="case_1",
                        input_summary="内容",
                        expected={},
                        actual={},
                    )
                ],
            ),
            service,
        )
    )
    assert isinstance(dataset_response, JSONResponse)
    assert dataset_response.status_code == 400
    assert json.loads(dataset_response.body)["error"]["code"] == (
        "INVALID_EVALUATION_CONTENT"
    )

    service.create_run = AsyncMock(
        side_effect=EvaluationModelVersionMismatchError("模型版本不一致")
    )
    run_response = asyncio.run(
        create_evaluation_run(
            request,
            CreateEvaluationRunRequest(
                dataset_id="eval_ds_1",
                evaluation_type="jd_parsing",
                model_version="extractor-v2",
            ),
            service,
        )
    )
    assert isinstance(run_response, JSONResponse)
    assert run_response.status_code == 409
    assert json.loads(run_response.body)["error"]["code"] == (
        "EVALUATION_DATASET_MISMATCH"
    )


def test_evaluation_models_are_registered_in_metadata() -> None:
    from artifex.models import Base

    assert {
        "evaluation_datasets",
        "evaluation_cases",
        "evaluation_runs",
        "evaluation_failures",
    } <= set(Base.metadata.tables)

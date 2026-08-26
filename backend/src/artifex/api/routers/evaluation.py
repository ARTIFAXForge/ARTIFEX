from __future__ import annotations

from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.evaluation import (
    CreateEvaluationDatasetRequest,
    CreateEvaluationRunRequest,
    EvaluationDataset,
    EvaluationDatasetListResponse,
    EvaluationDatasetPage,
    EvaluationDatasetResponse,
    EvaluationFailure,
    EvaluationFailureListResponse,
    EvaluationFailurePage,
    EvaluationRun,
    EvaluationRunResponse,
)
from artifex.api.schemas.evolution import TaskAcceptedResponse
from artifex.evaluation.service import (
    CreateEvaluationDatasetCommand,
    CreateEvaluationRunCommand,
    DuplicateEvaluationCaseError,
    DuplicateEvaluationDatasetError,
    EvaluationCaseInputData,
    EvaluationDatasetArchivedError,
    EvaluationDatasetNotFoundError,
    InvalidEvaluationContentError,
    EvaluationModelVersionMismatchError,
    EvaluationRunNotFoundError,
    EvaluationService,
    EvaluationTypeMismatchError,
    GetEvaluationRunQuery,
    ListEvaluationDatasetsQuery,
    ListEvaluationFailuresQuery,
    UnknownEvaluationMetricError,
)
from artifex.identity.permissions import Permission
from artifex.models.evaluation import EvaluationType


router = APIRouter(
    prefix="/evaluation",
    tags=["evaluation"],
    route_class=AccessControlledRoute,
)

validation_error_response = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorResponse,
        "description": "请求参数或评测内容不合法",
    }
}


def _dataset_model(dataset: Any) -> EvaluationDataset:
    return EvaluationDataset.model_validate(dataset)


def _run_model(run: Any) -> EvaluationRun:
    return EvaluationRun(
        run_id=run.run_id,
        evaluation_type=run.evaluation_type,
        dataset_id=run.dataset_id,
        model_version=run.model_version,
        status=run.status,
        metrics=dict(run.metrics or {}),
        thresholds=dict(run.thresholds or {}),
        primary_metric=run.primary_metric,
        metric_policy_version=run.metric_policy_version,
        sample_count=run.sample_count,
        passed=run.passed,
        error_message=run.error_message,
        failed_cases_url=f"/api/v1/evaluation/runs/{run.run_id}/failures",
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_at=run.created_at,
    )


@router.post(
    "/datasets",
    operation_id="createEvaluationDataset",
    status_code=status.HTTP_201_CREATED,
    response_model=EvaluationDatasetResponse,
    responses={
        **validation_error_response,
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "相同不可变数据集已经注册",
        },
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def create_evaluation_dataset(
    request: Request,
    payload: CreateEvaluationDatasetRequest,
    service: FromDishka[EvaluationService],
) -> Any:
    workspace = request.state.workspace_context
    try:
        dataset = await service.create_dataset(
            CreateEvaluationDatasetCommand(
                workspace=workspace,
                dataset_name=payload.dataset_name,
                evaluation_type=payload.evaluation_type.value,
                dataset_version=payload.dataset_version,
                prediction_model_version=payload.prediction_model_version,
                description=payload.description,
                cases=tuple(
                    EvaluationCaseInputData(
                        case_id=case.case_id,
                        input_summary=case.input_summary,
                        expected=case.expected,
                        actual=case.actual,
                        metadata=case.metadata,
                    )
                    for case in payload.cases
                ),
            )
        )
    except DuplicateEvaluationCaseError as exc:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("DUPLICATE_EVALUATION_CASE", str(exc)),
        )
    except InvalidEvaluationContentError as exc:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_EVALUATION_CONTENT", str(exc)),
        )
    except DuplicateEvaluationDatasetError as exc:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(
                "EVALUATION_DATASET_EXISTS",
                "相同不可变评测数据集已经注册",
                details=[{"dataset_id": exc.dataset_id}],
            ),
        )
    return api_success(_dataset_model(dataset).model_dump(mode="json"))


@router.get(
    "/datasets",
    operation_id="listEvaluationDatasets",
    response_model=EvaluationDatasetListResponse,
    responses=validation_error_response,
)
@require_workspace(Permission.CATALOG_READ)
async def list_evaluation_datasets(
    request: Request,
    service: FromDishka[EvaluationService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    dataset_type: EvaluationType | None = Query(default=None),
) -> Any:
    result = await service.list_datasets(
        ListEvaluationDatasetsQuery(
            workspace=request.state.workspace_context,
            page=page,
            page_size=page_size,
            evaluation_type=dataset_type.value if dataset_type is not None else None,
        )
    )
    data = EvaluationDatasetPage(
        items=[_dataset_model(item) for item in result.items],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.page * result.page_size < result.total,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/runs",
    operation_id="createEvaluationRun",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=TaskAcceptedResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "评测数据集不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "数据集状态、类型或模型版本不匹配",
        },
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def create_evaluation_run(
    request: Request,
    payload: CreateEvaluationRunRequest,
    service: FromDishka[EvaluationService],
) -> Any:
    try:
        run = await service.create_run(
            CreateEvaluationRunCommand(
                workspace=request.state.workspace_context,
                dataset_id=payload.dataset_id,
                evaluation_type=payload.evaluation_type.value,
                model_version=payload.model_version,
                thresholds=payload.thresholds,
                notes=payload.notes,
            )
        )
    except EvaluationDatasetNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("EVALUATION_DATASET_NOT_FOUND", "评测数据集不存在"),
        )
    except UnknownEvaluationMetricError as exc:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("UNKNOWN_EVALUATION_METRIC", str(exc)),
        )
    except InvalidEvaluationContentError as exc:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_EVALUATION_CONTENT", str(exc)),
        )
    except (
        EvaluationDatasetArchivedError,
        EvaluationTypeMismatchError,
        EvaluationModelVersionMismatchError,
    ) as exc:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("EVALUATION_DATASET_MISMATCH", str(exc)),
        )
    return api_success({"task_id": run.run_id, "status": run.status})


@router.get(
    "/runs/{run_id}",
    operation_id="getEvaluationRun",
    response_model=EvaluationRunResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "评测运行不存在",
        }
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_evaluation_run(
    request: Request,
    run_id: str,
    service: FromDishka[EvaluationService],
) -> Any:
    run = await service.get_run(
        GetEvaluationRunQuery(
            workspace=request.state.workspace_context,
            run_id=run_id,
        )
    )
    if run is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("EVALUATION_RUN_NOT_FOUND", "评测运行不存在"),
        )
    return api_success(_run_model(run).model_dump(mode="json"))


@router.get(
    "/runs/{run_id}/failures",
    operation_id="listEvaluationFailures",
    response_model=EvaluationFailureListResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "评测运行不存在",
        },
    },
)
@require_workspace(Permission.CATALOG_READ)
async def list_evaluation_failures(
    request: Request,
    run_id: str,
    service: FromDishka[EvaluationService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> Any:
    try:
        result = await service.list_failures(
            ListEvaluationFailuresQuery(
                workspace=request.state.workspace_context,
                run_id=run_id,
                page=page,
                page_size=page_size,
            )
        )
    except EvaluationRunNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("EVALUATION_RUN_NOT_FOUND", "评测运行不存在"),
        )
    data = EvaluationFailurePage(
        items=[
            EvaluationFailure(
                failure_id=item.failure.failure_id,
                run_id=item.failure.run_id,
                case_id=item.external_case_id,
                input_summary=item.failure.input_summary,
                expected=item.failure.expected,
                actual=item.failure.actual,
                error_type=item.failure.error_type,
                note=item.failure.note,
                created_at=item.failure.created_at,
            )
            for item in result.items
        ],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.page * result.page_size < result.total,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = [
    "create_evaluation_dataset",
    "create_evaluation_run",
    "get_evaluation_run",
    "list_evaluation_datasets",
    "list_evaluation_failures",
    "router",
]

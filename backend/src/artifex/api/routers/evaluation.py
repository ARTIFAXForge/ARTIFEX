from __future__ import annotations

from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.evaluation import (
    CreateEvaluationAcceptanceRunRequest,
    CreateEvaluationDatasetRequest,
    CreateEvaluationRunRequest,
    EvaluationAcceptanceCapabilities,
    EvaluationAcceptanceCapabilitiesResponse,
    EvaluationAcceptanceFailureCase,
    EvaluationAcceptanceModelOption,
    EvaluationAcceptancePhaseCapability,
    EvaluationAcceptancePhaseProgress,
    EvaluationAcceptanceRun,
    EvaluationAcceptanceRunDetail,
    EvaluationAcceptanceRunDetailResponse,
    EvaluationAcceptanceRunListResponse,
    EvaluationAcceptanceRunPage,
    EvaluationAcceptanceRunResponse,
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
from artifex.evaluation.acceptance.service import (
    AcceptanceDatasetUnavailableError,
    AcceptanceConcurrencyError,
    AcceptanceModelNotAllowedError,
    AcceptanceRunActiveError,
    AcceptanceRunNotFoundError,
    AcceptanceSampleLimitError,
    CreateAcceptanceRunCommand,
    EvaluationAcceptanceService,
    GetAcceptanceRunQuery,
    ListAcceptanceRunsQuery,
)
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
from artifex.models.evaluation import EvaluationAcceptancePhase, EvaluationType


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


# ---------------------------------------------------------------------------
# 真实验收管线（XH-202621）。三个按钮：jd / resume / matching，每次运行可抽样、可选模型，
# 由 EvaluationAcceptanceWorker 在请求之外执行，这里只创建与读取运行记录。
# ---------------------------------------------------------------------------


def _acceptance_progress(run: Any) -> list[EvaluationAcceptancePhaseProgress]:
    raw = run.progress if isinstance(run.progress, dict) else {}
    entries: list[EvaluationAcceptancePhaseProgress] = []
    for phase in EvaluationAcceptancePhase:
        item = raw.get(phase.value)
        if not isinstance(item, dict):
            continue
        entries.append(
            EvaluationAcceptancePhaseProgress(
                phase=phase,
                finished=int(item.get("finished") or 0),
                total=int(item.get("total") or 0),
                succeeded=int(item.get("succeeded") or 0),
                failed=int(item.get("failed") or 0),
            )
        )
    return entries


def _acceptance_run_fields(run: Any) -> dict[str, Any]:
    return {
        "run_id": run.run_id,
        "phase": run.phase,
        "status": run.status,
        "sample_limit": run.sample_limit,
        "concurrency": run.concurrency,
        "is_sampled": bool(run.is_sampled),
        "total_cases": int(run.total_cases or 0),
        "completed_cases": int(run.completed_cases or 0),
        "failed_cases": int(run.failed_cases or 0),
        "progress": _acceptance_progress(run),
        "profile_scenario": run.profile_scenario,
        "requested_model": run.requested_model,
        "effective_model": run.effective_model,
        "dataset_id": run.dataset_id,
        "dataset_version": run.dataset_version,
        "taxonomy_sha256": run.taxonomy_sha256,
        "primary_metric": run.primary_metric,
        "metric_policy_version": run.metric_policy_version,
        "metrics": {
            str(key): float(value)
            for key, value in dict(run.metrics or {}).items()
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        },
        "thresholds": {
            str(key): float(value) for key, value in dict(run.thresholds or {}).items()
        },
        "passed": run.passed,
        "error_message": run.error_message,
        "attempt_count": int(run.attempt_count or 0),
        "requested_by": run.requested_by,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
    }


def _acceptance_run_model(run: Any) -> EvaluationAcceptanceRun:
    return EvaluationAcceptanceRun(**_acceptance_run_fields(run))


def _acceptance_failure_cases(report: dict[str, Any]) -> list[EvaluationAcceptanceFailureCase]:
    cases: list[EvaluationAcceptanceFailureCase] = []
    for item in report.get("failures") or []:
        if not isinstance(item, dict):
            continue
        score = item.get("score")
        components = item.get("components")
        cases.append(
            EvaluationAcceptanceFailureCase(
                case_id=str(item.get("case_id") or ""),
                score=(
                    float(score)
                    if isinstance(score, (int, float)) and not isinstance(score, bool)
                    else None
                ),
                components={
                    str(key): float(value)
                    for key, value in (components or {}).items()
                    if isinstance(value, (int, float)) and not isinstance(value, bool)
                }
                if isinstance(components, dict)
                else {},
                missing_prediction=bool(item.get("missing_prediction")),
                error_type=(
                    str(item["error_type"]) if item.get("error_type") else None
                ),
                error=str(item["error"]) if item.get("error") else None,
            )
        )
    return cases


def _acceptance_run_detail_model(
    run: Any,
    *,
    limitations: tuple[str, ...],
) -> EvaluationAcceptanceRunDetail:
    report = dict(run.report) if isinstance(run.report, dict) else None
    diagnostics: list[dict[str, str]] = []
    if report is not None:
        for item in report.get("unmapped_diagnostics") or []:
            if isinstance(item, dict):
                diagnostics.append({str(key): str(value) for key, value in item.items()})
    return EvaluationAcceptanceRunDetail(
        **_acceptance_run_fields(run),
        report=report,
        failures=_acceptance_failure_cases(report) if report is not None else [],
        unmapped_diagnostics=diagnostics,
        prediction_sha256={
            str(key): str(value) for key, value in dict(run.prediction_sha256 or {}).items()
        },
        llm_profile=dict(run.llm_profile or {}),
        limitations=list(limitations),
    )


@router.get(
    "/acceptance/capabilities",
    operation_id="getEvaluationAcceptanceCapabilities",
    response_model=EvaluationAcceptanceCapabilitiesResponse,
)
@require_workspace(Permission.CATALOG_READ)
async def get_evaluation_acceptance_capabilities(
    request: Request,
    service: FromDishka[EvaluationAcceptanceService],
) -> Any:
    capabilities = await service.capabilities(request.state.workspace_context)
    data = EvaluationAcceptanceCapabilities(
        dataset_available=capabilities.dataset_available,
        dataset_id=capabilities.dataset_id,
        dataset_version=capabilities.dataset_version,
        data_nature=capabilities.data_nature,
        policy_version=capabilities.policy_version,
        sample_limits=list(capabilities.sample_limits),
        max_concurrency=capabilities.max_concurrency,
        limitations=list(capabilities.limitations),
        unavailable_reason=capabilities.unavailable_reason,
        phases=[
            EvaluationAcceptancePhaseCapability(
                phase=item.phase,
                label=item.label,
                description=item.description,
                total_cases=item.total_cases,
                metric_name=item.metric_name,
                threshold=item.threshold,
                profile_scenario=item.profile_scenario,
                default_model=item.default_model,
                default_concurrency=item.default_concurrency,
                available_models=[
                    EvaluationAcceptanceModelOption(id=option.id, label=option.label)
                    for option in item.available_models
                ],
                active_run_id=item.active_run_id,
                dataset_id=item.dataset_id,
                dataset_version=item.dataset_version,
            )
            for item in capabilities.phases
        ],
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/acceptance/runs",
    operation_id="createEvaluationAcceptanceRun",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=EvaluationAcceptanceRunResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "冻结验收数据集不可用",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "当前工作空间已有评测在排队或进行中，或模型不在允许列表内",
        },
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def create_evaluation_acceptance_run(
    request: Request,
    payload: CreateEvaluationAcceptanceRunRequest,
    service: FromDishka[EvaluationAcceptanceService],
) -> Any:
    principal = getattr(request.state, "principal", None)
    try:
        run = await service.create_run(
            CreateAcceptanceRunCommand(
                workspace=request.state.workspace_context,
                phase=payload.phase.value,
                sample_limit=payload.sample_limit,
                model=payload.model,
                concurrency=payload.concurrency,
                requested_by=getattr(principal, "user_id", None),
            )
        )
    except (AcceptanceSampleLimitError, AcceptanceConcurrencyError) as exc:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_EVALUATION_ACCEPTANCE_REQUEST", str(exc)),
        )
    except AcceptanceDatasetUnavailableError as exc:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("EVALUATION_ACCEPTANCE_DATASET_UNAVAILABLE", str(exc)),
        )
    except AcceptanceModelNotAllowedError as exc:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(
                "EVALUATION_ACCEPTANCE_MODEL_NOT_ALLOWED",
                str(exc),
                details=[{"model": exc.model, "scenario": exc.scenario}],
            ),
        )
    except AcceptanceRunActiveError as exc:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(
                "EVALUATION_ACCEPTANCE_RUN_ACTIVE",
                str(exc),
                details=[{"run_id": exc.run_id, "phase": exc.phase}],
            ),
        )
    return JSONResponse(
        status_code=status.HTTP_202_ACCEPTED,
        content=api_success(_acceptance_run_model(run).model_dump(mode="json")),
    )


@router.get(
    "/acceptance/runs",
    operation_id="listEvaluationAcceptanceRuns",
    response_model=EvaluationAcceptanceRunListResponse,
    responses=validation_error_response,
)
@require_workspace(Permission.CATALOG_READ)
async def list_evaluation_acceptance_runs(
    request: Request,
    service: FromDishka[EvaluationAcceptanceService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    phase: EvaluationAcceptancePhase | None = Query(default=None),
) -> Any:
    result = await service.list_runs(
        ListAcceptanceRunsQuery(
            workspace=request.state.workspace_context,
            page=page,
            page_size=page_size,
            phase=phase.value if phase is not None else None,
        )
    )
    data = EvaluationAcceptanceRunPage(
        items=[_acceptance_run_model(item) for item in result.items],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.page * result.page_size < result.total,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/acceptance/runs/{run_id}",
    operation_id="getEvaluationAcceptanceRun",
    response_model=EvaluationAcceptanceRunDetailResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "验收评测运行不存在",
        }
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_evaluation_acceptance_run(
    request: Request,
    run_id: str,
    service: FromDishka[EvaluationAcceptanceService],
) -> Any:
    try:
        run = await service.get_run(
            GetAcceptanceRunQuery(
                workspace=request.state.workspace_context,
                run_id=run_id,
            )
        )
    except AcceptanceRunNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("EVALUATION_ACCEPTANCE_RUN_NOT_FOUND", "验收评测运行不存在"),
        )
    detail = _acceptance_run_detail_model(
        run,
        limitations=service.limitations(run.phase),
    )
    return api_success(detail.model_dump(mode="json"))


__all__ = [
    "create_evaluation_acceptance_run",
    "create_evaluation_dataset",
    "create_evaluation_run",
    "get_evaluation_acceptance_capabilities",
    "get_evaluation_acceptance_run",
    "get_evaluation_run",
    "list_evaluation_acceptance_runs",
    "list_evaluation_datasets",
    "list_evaluation_failures",
    "router",
]

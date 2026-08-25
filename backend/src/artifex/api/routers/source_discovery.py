from datetime import datetime
from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import (
    DataSourceNotFoundErrorResponse,
    ErrorResponse,
    QueryValidationErrorResponse,
)
from artifex.api.schemas.source_discovery import (
    CrawlRunAccepted,
    CrawlRunAcceptedResponse,
    CrawlRunRead,
    CrawlRunResponse,
    DiscoveredJobPreviewRead,
    DiscoveryRecordListResponse,
    DiscoveryRecordPage,
    DiscoveryRecordRead,
    DiscoveryRunRecordListResponse,
    DiscoveryRunRecordPage,
    DiscoveryRunRecordRead,
    JobLocatorList,
    JobLocatorListResponse,
    JobLocatorRead,
    ResolveLocatorRequest,
    ResolveLocatorResponse,
    ResolvedJobLocatorRead,
    StartDiscoveryRunRequest,
)
from artifex.identity.permissions import Permission
from artifex.models.source_discovery import (
    CandidateStatus,
    CrawlRunStatus,
    CrawlRunType,
    CrawlTriggerType,
)
from artifex.ingestion.source_discovery.locator import (
    JobBindingNotFoundError,
    JobLocatorService,
)
from artifex.ingestion.source_discovery.service import (
    DiscoveryBindingNotFoundError,
    DiscoveryEndpointNotFoundError,
    DiscoveryRunAccepted,
    DiscoveryRunNotFoundError,
    DiscoverySourceNotFoundError,
    DiscoverySourceNotReadyError,
    DiscoveryTimeRangeInvalidError,
    SourceDiscoveryService,
    StartDiscoveryRunCommand,
)


router = APIRouter(
    tags=["source-discovery"],
    route_class=AccessControlledRoute,
)

_CONTROL_ERROR_RESPONSES = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorResponse,
        "description": "请求或数据源状态不允许执行",
    },
    status.HTTP_404_NOT_FOUND: {
        "model": ErrorResponse,
        "description": "数据源、运行或岗位来源绑定不存在",
    },
}

_NOT_FOUND_RESPONSES = {
    status.HTTP_404_NOT_FOUND: {
        "model": ErrorResponse,
        "description": "数据源、运行或岗位来源绑定不存在",
    },
}

_LIST_ERROR_RESPONSES = {
    status.HTTP_400_BAD_REQUEST: {
        "model": QueryValidationErrorResponse,
        "description": "时间范围无效",
    },
    status.HTTP_404_NOT_FOUND: {
        "model": DataSourceNotFoundErrorResponse,
        "description": "指定的数据源不存在",
    },
}


@router.post(
    "/data-sources/{source_id}/probe",
    operation_id="probeDataSource",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=CrawlRunAcceptedResponse,
    responses=_CONTROL_ERROR_RESPONSES,
)
@require_workspace(Permission.DATA_MANAGE)
async def probe_data_source(
    source_id: str,
    service: FromDishka[SourceDiscoveryService],
) -> Any:
    try:
        result = await service.start_probe(source_id)
    except (DiscoverySourceNotFoundError, DiscoverySourceNotReadyError) as error:
        return _source_error(error)
    return _accepted(result)


@router.post(
    "/data-sources/{source_id}/discovery-runs",
    operation_id="startSourceDiscoveryRun",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=CrawlRunAcceptedResponse,
    responses=_CONTROL_ERROR_RESPONSES,
)
@require_workspace(Permission.DATA_MANAGE)
async def start_source_discovery_run(
    source_id: str,
    payload: StartDiscoveryRunRequest,
    service: FromDishka[SourceDiscoveryService],
) -> Any:
    try:
        result = await service.start_discovery(
            StartDiscoveryRunCommand(
                source_id=source_id,
                run_type=payload.run_type,
                endpoint_ids=(
                    tuple(payload.endpoint_ids)
                    if payload.endpoint_ids is not None
                    else None
                ),
                reason=payload.reason,
            )
        )
    except (
        DiscoverySourceNotFoundError,
        DiscoverySourceNotReadyError,
        DiscoveryEndpointNotFoundError,
    ) as error:
        return _source_error(error)
    return _accepted(result)


@router.post(
    "/data-sources/{source_id}/reprofile",
    operation_id="reprofileDataSource",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=CrawlRunAcceptedResponse,
    responses=_CONTROL_ERROR_RESPONSES,
)
@require_workspace(Permission.DATA_MANAGE)
async def reprofile_data_source(
    source_id: str,
    service: FromDishka[SourceDiscoveryService],
) -> Any:
    try:
        result = await service.start_reprofile(source_id)
    except (DiscoverySourceNotFoundError, DiscoverySourceNotReadyError) as error:
        return _source_error(error)
    return _accepted(result)


@router.get(
    "/discovery-runs",
    operation_id="listSourceDiscoveryRuns",
    response_model=DiscoveryRunRecordListResponse,
    responses=_LIST_ERROR_RESPONSES,
)
@require_workspace(Permission.DATA_READ)
async def list_source_discovery_runs(
    service: FromDishka[SourceDiscoveryService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    run_status: CrawlRunStatus | None = Query(default=None, alias="status"),
    source_id: str | None = Query(default=None, min_length=1, max_length=200),
    run_type: CrawlRunType | None = Query(default=None),
    trigger_type: CrawlTriggerType | None = Query(default=None),
    keyword: str | None = Query(default=None, min_length=1, max_length=200),
    created_from: datetime | None = Query(
        default=None,
        description=(
            "按 CrawlRun.created_at 过滤的包含下界；与 created_to 共同组成 "
            "[from, to)； RFC 3339 时间必须包含时区偏移。"
        ),
    ),
    created_to: datetime | None = Query(
        default=None,
        description=(
            "按 CrawlRun.created_at 过滤的不包含上界；必须晚于 created_from；"
            " RFC 3339 时间必须包含时区偏移。"
        ),
    ),
) -> Any:
    try:
        result = await service.list_discovery_runs(
            page=page,
            page_size=page_size,
            status=run_status,
            source_id=source_id,
            run_type=run_type,
            trigger_type=trigger_type,
            keyword=keyword,
            created_from=created_from,
            created_to=created_to,
        )
    except (
        DiscoverySourceNotFoundError,
        DiscoveryTimeRangeInvalidError,
    ) as error:
        return _list_error(error)
    data = DiscoveryRunRecordPage(
        items=[
            DiscoveryRunRecordRead(
                source_name=item.source_name,
                run_type=item.run_type,
                trigger_type=item.trigger_type,
                status=item.status,
                reason=item.reason,
                pages_fetched=item.pages_fetched,
                items_discovered=item.items_discovered,
                known_items=item.known_items,
                new_jobs=item.new_jobs,
                imported_jobs=item.imported_jobs,
                locator_updates=item.locator_updates,
                failed_items=item.failed_items,
                error_summary=item.error_summary,
                duration_ms=item.duration_ms,
                input_tokens=item.input_tokens,
                output_tokens=item.output_tokens,
                total_tokens=item.total_tokens,
                token_usage_available=item.token_usage_available,
                new_job_previews=[
                    DiscoveredJobPreviewRead(
                        title=preview.title,
                        location=preview.location,
                    )
                    for preview in item.new_job_previews
                ],
                started_at=item.started_at,
                finished_at=item.finished_at,
                created_at=item.created_at,
                updated_at=item.updated_at,
            )
            for item in result.items
        ],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/discovery-runs/{run_id}",
    operation_id="getSourceDiscoveryRun",
    response_model=CrawlRunResponse,
    responses=_NOT_FOUND_RESPONSES,
)
@require_workspace(Permission.DATA_READ)
async def get_source_discovery_run(
    run_id: str,
    service: FromDishka[SourceDiscoveryService],
) -> Any:
    try:
        run = await service.get_run(run_id)
    except DiscoveryRunNotFoundError as error:
        return _not_found("DISCOVERY_RUN_NOT_FOUND", str(error))
    data = _crawl_run_read(run)
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/discovery-records",
    operation_id="listDiscoveryRecords",
    response_model=DiscoveryRecordListResponse,
    responses=_LIST_ERROR_RESPONSES,
)
@require_workspace(Permission.DATA_READ)
async def list_discovery_records(
    service: FromDishka[SourceDiscoveryService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    record_status: CandidateStatus | None = Query(default=None, alias="status"),
    source_id: str | None = Query(default=None, min_length=1, max_length=200),
    discovery_run_id: str | None = Query(
        default=None,
        min_length=1,
        max_length=200,
    ),
    keyword: str | None = Query(default=None, min_length=1, max_length=200),
    first_discovered_from: datetime | None = Query(
        default=None,
        description=(
            "按 first_discovered_at 过滤的包含下界；"
            "RFC 3339 时间必须包含时区偏移。"
        ),
    ),
    first_discovered_to: datetime | None = Query(
        default=None,
        description=(
            "按 first_discovered_at 过滤的不包含上界；"
            "必须晚于 first_discovered_from； RFC 3339 时间必须包含时区偏移。"
        ),
    ),
) -> Any:
    try:
        result = await service.list_discovery_records(
            page=page,
            page_size=page_size,
            status=record_status,
            source_id=source_id,
            discovery_run_id=discovery_run_id,
            keyword=keyword,
            first_discovered_from=first_discovered_from,
            first_discovered_to=first_discovered_to,
        )
    except (
        DiscoverySourceNotFoundError,
        DiscoveryTimeRangeInvalidError,
    ) as error:
        return _list_error(error)
    data = DiscoveryRecordPage(
        items=[
            DiscoveryRecordRead.model_validate(item, from_attributes=True)
            for item in result.items
        ],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/job-source-bindings/{binding_id}/locators",
    operation_id="listJobSourceLocators",
    response_model=JobLocatorListResponse,
    responses=_NOT_FOUND_RESPONSES,
)
@require_workspace(Permission.DATA_READ)
async def list_job_source_locators(
    binding_id: str,
    service: FromDishka[SourceDiscoveryService],
) -> Any:
    try:
        locators = await service.list_locators(binding_id)
    except DiscoveryBindingNotFoundError as error:
        return _not_found("JOB_SOURCE_BINDING_NOT_FOUND", str(error))
    data = JobLocatorList(
        binding_id=binding_id,
        items=[
            JobLocatorRead(
                locator_id=item.locator_id,
                locator_type=item.locator_type,
                locator=item.locator_json,
                priority=item.priority,
                health_score=item.health_score,
                status=item.locator_status,
                profile_id=item.profile_id,
                last_success_at=item.last_success_at,
                last_failure_at=item.last_failure_at,
                consecutive_failures=item.consecutive_failures,
            )
            for item in locators
        ],
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/job-source-bindings/{binding_id}/resolve-locator",
    operation_id="resolveJobSourceLocator",
    response_model=ResolveLocatorResponse,
    responses=_NOT_FOUND_RESPONSES,
)
@require_workspace(Permission.DATA_MANAGE)
async def resolve_job_source_locator(
    binding_id: str,
    payload: ResolveLocatorRequest,
    service: FromDishka[JobLocatorService],
) -> Any:
    try:
        result = await service.resolve(
            binding_id,
            allow_browser=payload.allow_browser,
            repair=payload.repair,
        )
    except JobBindingNotFoundError as error:
        return _not_found("JOB_SOURCE_BINDING_NOT_FOUND", str(error))
    data = ResolvedJobLocatorRead(
        binding_id=result.binding_id,
        resolved=result.resolved,
        locator_id=result.locator_id,
        locator_type=result.locator_type,
        url=result.url,
        external_job_id=result.external_job_id,
        confidence=result.confidence,
        resolution_path=list(result.resolution_path),
        reason=result.reason,
        retryable=result.retryable,
        source_status=result.source_status,
        repair_run_id=result.repair_run_id,
    )
    return api_success(data.model_dump(mode="json"))


def _accepted(result: DiscoveryRunAccepted) -> dict[str, object]:
    data = CrawlRunAccepted(run_id=result.run_id, status=result.status)
    return api_success(data.model_dump(mode="json"))


def _crawl_run_read(run: Any) -> CrawlRunRead:
    return CrawlRunRead(
        run_id=run.run_id,
        source_id=run.source_id,
        endpoint_id=run.endpoint_id,
        profile_id=run.profile_id,
        run_type=run.run_type,
        trigger_type=run.trigger_type,
        status=run.status,
        reason=run.reason,
        pages_fetched=run.pages_fetched,
        items_discovered=run.items_discovered,
        known_items=run.known_items,
        new_candidates=run.new_candidates,
        new_jobs_created=run.new_jobs_created,
        locator_updates=run.locator_updates,
        failed_items=run.failed_items,
        error_summary=run.error_summary,
        stats=run.stats_json,
        candidate_status_counts=run.candidate_status_counts,
        candidate_processing_complete=run.candidate_processing_complete,
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_at=run.created_at,
        updated_at=run.updated_at,
    )


def _list_error(error: Exception) -> JSONResponse:
    if isinstance(error, DiscoverySourceNotFoundError):
        return _not_found("DATA_SOURCE_NOT_FOUND", "数据源不存在")
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content=api_error("VALIDATION_ERROR", str(error)),
    )


def _source_error(error: Exception) -> JSONResponse:
    if isinstance(error, DiscoverySourceNotFoundError):
        return _not_found("DATA_SOURCE_NOT_FOUND", str(error))
    code = (
        "DISCOVERY_ENDPOINT_NOT_FOUND"
        if isinstance(error, DiscoveryEndpointNotFoundError)
        else "DATA_SOURCE_NOT_READY"
    )
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content=api_error(code, str(error)),
    )


def _not_found(code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=api_error(code, message),
    )


__all__ = ["router"]

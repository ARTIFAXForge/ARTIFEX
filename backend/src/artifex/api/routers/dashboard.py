"""Read-only Dashboard API routes."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.dashboard import (
    DashboardAttentionItemListResponse,
    DashboardAttentionPage,
    DashboardCleaningValidationData,
    DashboardCleaningValidationResponse,
    DashboardDynamicsData,
    DashboardDynamicsResponse,
    DashboardEvaluationSummaryData,
    DashboardEvaluationSummaryResponse,
    DashboardPostingTrendData,
    DashboardPostingTrendResponse,
    DashboardQualitySummaryData,
    DashboardQualitySummaryResponse,
    DashboardRoleGrowthBySourceData,
    DashboardRoleGrowthBySourceResponse,
    DashboardRoleGrowthData,
    DashboardRoleGrowthResponse,
)
from artifex.api.schemas.data_source import (
    DataSourceNotFoundErrorResponse,
    QueryValidationErrorResponse,
)
from artifex.api.schemas.field import FieldCode
from artifex.dashboard.schema import (
    CURRENT_RUBRIC_VERSION,
    DashboardAttentionKind,
    DashboardTimeBucket,
    DashboardSourceNotFoundError,
    DashboardValidationError,
    PostingTimeBasis,
    QualityFindingSeverity,
    ROLE_GROWTH_BY_SOURCE_DEFAULT_JOB_LIMIT,
    ROLE_GROWTH_BY_SOURCE_MAX_JOB_LIMIT,
)
from artifex.dashboard.service import DashboardService
from artifex.identity.permissions import Permission
from artifex.models.enums import JobLevel, ReviewStatus


router = APIRouter(
    prefix="/dashboard",
    tags=["dashboard"],
    route_class=AccessControlledRoute,
)

_QUERY_ERRORS = {
    status.HTTP_400_BAD_REQUEST: {
        "model": QueryValidationErrorResponse,
        "description": "Dashboard 查询参数无效",
    },
    status.HTTP_404_NOT_FOUND: {
        "model": DataSourceNotFoundErrorResponse,
        "description": "指定的数据源不存在",
    },
}


@router.get(
    "/dynamics",
    operation_id="getDashboardDynamics",
    response_model=DashboardDynamicsResponse,
    responses=_QUERY_ERRORS,
)
@require_workspace(Permission.DATA_READ)
async def get_dashboard_dynamics(
    service: FromDishka[DashboardService],
    from_: datetime = Query(alias="from"),
    to: datetime = Query(),
    bucket: DashboardTimeBucket = Query(default=DashboardTimeBucket.DAY),
    timezone_name: str = Query(
        default="UTC", alias="timezone", min_length=1, max_length=100
    ),
    source_id: str | None = Query(default=None, min_length=1, max_length=200),
    include_maintenance: bool = Query(default=False),
) -> Any:
    """Calendar-bucketed discovery runs and first-discovered records."""
    try:
        view = await service.dynamics(
            from_=from_,
            to=to,
            bucket=bucket,
            timezone_name=timezone_name,
            source_id=source_id,
            include_maintenance=include_maintenance,
        )
    except DashboardValidationError as error:
        return _error(status.HTTP_400_BAD_REQUEST, "VALIDATION_ERROR", str(error))
    except DashboardSourceNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "DATA_SOURCE_NOT_FOUND",
            "指定的数据源不存在",
        )
    data = DashboardDynamicsData.model_validate(asdict(view))
    return api_success(data.model_dump(mode="json", by_alias=True))


@router.get(
    "/quality-summary",
    operation_id="getDashboardQualitySummary",
    response_model=DashboardQualitySummaryResponse,
    responses={status.HTTP_400_BAD_REQUEST: _QUERY_ERRORS[status.HTTP_400_BAD_REQUEST]},
)
@require_workspace(Permission.CATALOG_READ)
async def get_dashboard_quality_summary(
    service: FromDishka[DashboardService],
    field: FieldCode | None = Query(default=None),
    level: JobLevel | None = Query(default=None),
    job_status: ReviewStatus | None = Query(default=None),
    rubric_version: str = Query(
        default=CURRENT_RUBRIC_VERSION, min_length=1, max_length=100
    ),
) -> dict[str, object]:
    """Quality of the current published PostgreSQL Panorama population."""
    view = await service.quality_summary(
        field=field,
        level=(level.value if level is not None else None),
        job_status=(job_status.value if job_status is not None else None),
        rubric_version=rubric_version,
    )
    data = DashboardQualitySummaryData.model_validate(asdict(view))
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/attention-items",
    operation_id="listDashboardAttentionItems",
    response_model=DashboardAttentionItemListResponse,
    responses=_QUERY_ERRORS,
)
@require_workspace(Permission.DATA_READ, Permission.CATALOG_READ)
async def list_dashboard_attention_items(
    service: FromDishka[DashboardService],
    kind: DashboardAttentionKind | None = Query(default=None),
    min_severity: QualityFindingSeverity = Query(default=QualityFindingSeverity.INFO),
    source_id: str | None = Query(default=None, min_length=1, max_length=200),
    field: FieldCode | None = Query(default=None),
    level: JobLevel | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> Any:
    """Derived, paginated attention items without persistent acknowledgement state."""
    try:
        view = await service.attention_items(
            kind=kind,
            min_severity=min_severity,
            source_id=source_id,
            field=field,
            level=(level.value if level is not None else None),
            page=page,
            page_size=page_size,
        )
    except DashboardSourceNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "DATA_SOURCE_NOT_FOUND",
            "指定的数据源不存在",
        )
    data = DashboardAttentionPage.model_validate(asdict(view))
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/evaluation-summary",
    operation_id="getDashboardEvaluationSummary",
    response_model=DashboardEvaluationSummaryResponse,
)
@require_workspace(Permission.CATALOG_READ)
async def get_dashboard_evaluation_summary(
    service: FromDishka[DashboardService],
) -> dict[str, object]:
    view = await service.evaluation_summary()
    data = DashboardEvaluationSummaryData.model_validate(asdict(view))
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/role-growth",
    operation_id="getDashboardRoleGrowth",
    response_model=DashboardRoleGrowthResponse,
    responses={status.HTTP_400_BAD_REQUEST: _QUERY_ERRORS[status.HTTP_400_BAD_REQUEST]},
)
@require_workspace(Permission.CATALOG_READ)
async def get_dashboard_role_growth(
    service: FromDishka[DashboardService],
    from_: datetime = Query(alias="from"),
    to: datetime = Query(),
    field: FieldCode | None = Query(default=None),
    level: JobLevel | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> Any:
    try:
        view = await service.role_growth(
            from_=from_,
            to=to,
            field=field,
            level=level.value if level is not None else None,
            page=page,
            page_size=page_size,
        )
    except DashboardValidationError as error:
        return _error(status.HTTP_400_BAD_REQUEST, "VALIDATION_ERROR", str(error))
    data = DashboardRoleGrowthData.model_validate(asdict(view))
    return api_success(data.model_dump(mode="json", by_alias=True))


@router.get(
    "/role-growth-by-source",
    operation_id="getDashboardRoleGrowthBySource",
    response_model=DashboardRoleGrowthBySourceResponse,
    responses={status.HTTP_400_BAD_REQUEST: _QUERY_ERRORS[status.HTTP_400_BAD_REQUEST]},
)
@require_workspace(Permission.CATALOG_READ)
async def get_dashboard_role_growth_by_source(
    service: FromDishka[DashboardService],
    from_: datetime = Query(alias="from"),
    to: datetime = Query(),
    field: FieldCode | None = Query(default=None),
    level: JobLevel | None = Query(default=None),
    job_limit: int = Query(
        default=ROLE_GROWTH_BY_SOURCE_DEFAULT_JOB_LIMIT,
        ge=1,
        le=ROLE_GROWTH_BY_SOURCE_MAX_JOB_LIMIT,
    ),
) -> Any:
    """按来源拆开的招聘份额变化。

    这是一张透视表（岗位 × 来源），不分页：把一个岗位的部分来源分到下一页去，
    读者没有办法把它拼回来。岗位数按跨来源合计的份额变化排序后截断到
    ``job_limit``，截断了就在 ``truncated`` 里说明。

    去重口径与 ``/dashboard/role-growth`` **不同**，见响应里的 ``dedupe_basis``。
    """

    try:
        view = await service.role_growth_by_source(
            from_=from_,
            to=to,
            field=field,
            level=level.value if level is not None else None,
            job_limit=job_limit,
        )
    except DashboardValidationError as error:
        return _error(status.HTTP_400_BAD_REQUEST, "VALIDATION_ERROR", str(error))
    data = DashboardRoleGrowthBySourceData.model_validate(asdict(view))
    return api_success(data.model_dump(mode="json", by_alias=True))


@router.get(
    "/posting-trend",
    operation_id="getDashboardPostingTrend",
    response_model=DashboardPostingTrendResponse,
    responses={status.HTTP_400_BAD_REQUEST: _QUERY_ERRORS[status.HTTP_400_BAD_REQUEST]},
)
@require_workspace(Permission.CATALOG_READ)
async def get_dashboard_posting_trend(
    service: FromDishka[DashboardService],
    from_: datetime = Query(alias="from"),
    to: datetime = Query(),
    bucket: DashboardTimeBucket = Query(default=DashboardTimeBucket.DAY),
    timezone_name: str = Query(
        default="UTC",
        alias="timezone",
        min_length=1,
        max_length=100,
    ),
    field: FieldCode | None = Query(default=None),
    level: JobLevel | None = Query(default=None),
    time_basis: PostingTimeBasis = Query(default=PostingTimeBasis.PUBLISHED),
) -> Any:
    """招聘帖到达量的时间序列，按来源分组。

    ``time_basis`` 决定时间轴的含义，也决定它走哪条索引：``published`` 只统计
    站点给了发布时间的帖子（走 ``ix_raw_job_postings_workspace_published_source``），
    ``collected`` 按我们的采集时间统计（走 ``ix_raw_job_postings_workspace_collected``）。
    两条路都不做 COALESCE，因此都不会退化成全表扫描。
    ``published_at_coverage`` 告诉读者 ``published`` 这条轴丢掉了多少帖子。
    """

    try:
        view = await service.posting_trend(
            from_=from_,
            to=to,
            bucket=bucket,
            timezone_name=timezone_name,
            field=field,
            level=level.value if level is not None else None,
            published_only=time_basis is PostingTimeBasis.PUBLISHED,
        )
    except DashboardValidationError as error:
        return _error(status.HTTP_400_BAD_REQUEST, "VALIDATION_ERROR", str(error))
    data = DashboardPostingTrendData.model_validate(asdict(view))
    return api_success(data.model_dump(mode="json", by_alias=True))


@router.get(
    "/cleaning-validation",
    operation_id="getDashboardCleaningValidation",
    response_model=DashboardCleaningValidationResponse,
    responses=_QUERY_ERRORS,
)
@require_workspace(Permission.DATA_READ, Permission.CATALOG_READ)
async def get_dashboard_cleaning_validation(
    service: FromDishka[DashboardService],
    from_: datetime = Query(alias="from"),
    to: datetime = Query(),
    source_id: str | None = Query(default=None, min_length=1, max_length=200),
) -> Any:
    try:
        view = await service.cleaning_validation(
            from_=from_,
            to=to,
            source_id=source_id,
        )
    except DashboardValidationError as error:
        return _error(status.HTTP_400_BAD_REQUEST, "VALIDATION_ERROR", str(error))
    except DashboardSourceNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "DATA_SOURCE_NOT_FOUND",
            "指定的数据源不存在",
        )
    data = DashboardCleaningValidationData.model_validate(asdict(view))
    return api_success(data.model_dump(mode="json", by_alias=True))


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=api_error(code, message),
    )


__all__ = [
    "get_dashboard_cleaning_validation",
    "get_dashboard_dynamics",
    "get_dashboard_evaluation_summary",
    "get_dashboard_quality_summary",
    "get_dashboard_role_growth",
    "list_dashboard_attention_items",
    "router",
]

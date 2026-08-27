from __future__ import annotations

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Response, status

from artifex.api.access import AccessControlledRoute, require_access
from artifex.api.responses import api_success
from artifex.api.schemas.health import (
    DependencyHealthResponse,
    HealthResponse,
)
from artifex.core.health import HealthCheckService


router = APIRouter(
    prefix="/health",
    tags=["health"],
    route_class=AccessControlledRoute,
)


@router.get(
    "",
    operation_id="getHealth",
    response_model=HealthResponse,
)
async def health_check() -> dict[str, object]:
    """检查 API 进程是否正常运行。"""
    return api_success(
        {
            "status": "ok",
            "service": "artifex-api",
            "version": "0.1.0",
        }
    )


@router.get(
    "/dependencies",
    operation_id="getDependencyHealth",
    response_model=DependencyHealthResponse,
    response_model_exclude_none=True,
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": DependencyHealthResponse,
            "description": "至少一个依赖不可用",
        }
    },
)
@require_access(allow_development=True)
async def dependency_health_check(
    response: Response,
    health_service: FromDishka[HealthCheckService],
) -> dict[str, object]:
    """检查外部依赖是否正常。"""
    report = await health_service.check_dependencies()

    if report["status"] != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return api_success(
        {
            "status": report["status"],
            "dependencies": report["dependencies"],
        }
    )

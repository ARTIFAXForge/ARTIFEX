"""新兴岗位发现 API 路由（定向生成并发布）。

工作区隔离由 ``require_workspace`` 鉴权 + 会话级 Workspace 作用域共同保证；
服务方法不显式接收 workspace_id。
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Header, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.emerging_job import (
    EmergingRoleGenerateData,
    EmergingRoleGenerateRequest,
    EmergingRoleGenerateResponse,
)
from artifex.core.middleware import request_id_var
from artifex.discovery.job_generator import (
    DirectedJobGenerationService,
    JobGenerationConflictError,
    JobGenerationEvidenceInsufficientError,
    JobGenerationLLMUnavailableError,
)
from artifex.identity.permissions import Permission
from artifex.ontology.extraction_revision import (
    ExtractionRevisionConflictError,
    ExtractionRevisionIdempotencyConflictError,
    ExtractionValidationError,
)
from artifex.ontology.job_service import (
    EvidenceNotFoundError,
    JobConflictError,
    JobFieldNotFoundError,
    SkillNotFoundError,
)


router = APIRouter(
    prefix="/emerging-jobs",
    tags=["emerging-jobs"],
    route_class=AccessControlledRoute,
)

validation_error_response = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorResponse,
        "description": "请求参数不合法",
    }
}


@router.post(
    "/generate",
    operation_id="generateAndPublishEmergingRole",
    status_code=status.HTTP_201_CREATED,
    response_model=EmergingRoleGenerateResponse,
    responses={
        **validation_error_response,
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "参考岗位证据不足、岗位已存在或生成请求发生冲突",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "LLM 不可用或输出未通过真实技能与证据校验",
        },
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def generate_emerging_role(
    body: EmergingRoleGenerateRequest,
    service: FromDishka[DirectedJobGenerationService],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=180),
    ],
) -> dict[str, object] | JSONResponse:
    try:
        result = await service.generate_and_publish(
            direction=body.direction,
            field=body.field,
            level=body.level,
            allow_web_search=body.allow_web_search,
            idempotency_key=idempotency_key,
            request_id=request_id_var.get() or None,
        )
    except JobGenerationEvidenceInsufficientError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("JOB_GENERATION_EVIDENCE_INSUFFICIENT", str(error)),
        )
    except JobGenerationLLMUnavailableError as error:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=api_error("JOB_GENERATION_LLM_UNAVAILABLE", str(error)),
        )
    except (
        JobGenerationConflictError,
        JobConflictError,
        ExtractionRevisionConflictError,
        ExtractionRevisionIdempotencyConflictError,
    ) as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("JOB_GENERATION_CONFLICT", str(error)),
        )
    except (
        JobFieldNotFoundError,
        SkillNotFoundError,
        EvidenceNotFoundError,
        ExtractionValidationError,
    ) as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("JOB_GENERATION_INVALID_EVIDENCE", str(error)),
        )
    data = EmergingRoleGenerateData.model_validate(asdict(result))
    return api_success(data.model_dump(mode="json"))


__all__ = ["router"]

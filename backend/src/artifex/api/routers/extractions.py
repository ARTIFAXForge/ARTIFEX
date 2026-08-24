from __future__ import annotations

import re
from typing import Any, Annotated

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Body, Header, Query, Request, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.extraction import (
    ExtractionCurrentResponse,
    ExtractionMutationData,
    ExtractionMutationRequest,
    ExtractionMutationResponse,
    ExtractionRestoreRequest,
    ExtractionRevisionData,
    ExtractionRevisionListResponse,
    ExtractionRevisionMetadata,
    ExtractionRevisionPage,
    ExtractionRevisionResponse,
    VisibleEvidenceData,
    VisibleEvidenceResponse,
)
from artifex.core.middleware import request_id_var
from artifex.extraction.revisions import diff_summary as summarize_extraction_diff
from artifex.identity.permissions import Permission
from artifex.ontology.extraction_revision import (
    ExtractionNotFoundError,
    ExtractionRevisionConflictError,
    ExtractionRevisionIdempotencyConflictError,
    ExtractionRevisionNotFoundError,
    ExtractionRevisionService,
    ExtractionSourceChangedError,
    ExtractionValidationError,
)


router = APIRouter(
    prefix="/jobs/{job_id}/extraction",
    tags=["extraction"],
    route_class=AccessControlledRoute,
)

_IF_MATCH_PATTERN = re.compile(
    r'^(?:(?P<bare>0|[1-9][0-9]*)|(?:W/)?"(?P<quoted>0|[1-9][0-9]*)")$'
)

_validation_response = {
    "model": ErrorResponse,
    "description": "请求参数或 If-Match 不合法",
}
_not_found_response = {
    "model": ErrorResponse,
    "description": "岗位或抽取版本不存在",
}
_conflict_response = {
    "model": ErrorResponse,
    "description": "抽取版本冲突、源数据变化或幂等键冲突",
}
_mutation_responses = {
    status.HTTP_400_BAD_REQUEST: {
        **_validation_response,
    },
    status.HTTP_404_NOT_FOUND: {
        **_not_found_response,
    },
    status.HTTP_409_CONFLICT: {
        **_conflict_response,
    },
}


@router.get(
    "",
    operation_id="getCurrentExtraction",
    response_model=ExtractionCurrentResponse,
    responses={status.HTTP_404_NOT_FOUND: _not_found_response},
)
@require_workspace(Permission.CATALOG_READ)
async def get_current_extraction(
    job_id: str,
    service: FromDishka[ExtractionRevisionService],
) -> Any:
    try:
        revision = await service.get_current(job_id)
    except ExtractionNotFoundError:
        return _error(status.HTTP_404_NOT_FOUND, "EXTRACTION_NOT_FOUND", "当前抽取结果不存在")
    return _revision_response(revision)


@router.get(
    "/evidence",
    operation_id="getCurrentExtractionEvidence",
    response_model=VisibleEvidenceResponse,
    responses={status.HTTP_404_NOT_FOUND: _not_found_response},
)
@require_workspace(Permission.CATALOG_READ)
async def get_current_extraction_evidence(
    job_id: str,
    service: FromDishka[ExtractionRevisionService],
) -> Any:
    try:
        claims = await service.get_current_evidence_claims(job_id)
    except ExtractionNotFoundError:
        return _error(status.HTTP_404_NOT_FOUND, "EXTRACTION_NOT_FOUND", "当前抽取结果不存在")
    data = VisibleEvidenceData.model_validate({"claims": claims})
    return api_success(data.model_dump(mode="json"))


@router.put(
    "",
    operation_id="updateCurrentExtraction",
    response_model=ExtractionMutationResponse,
    responses={
        **_mutation_responses,
        status.HTTP_428_PRECONDITION_REQUIRED: {
            "model": ErrorResponse,
            "description": "必须提供 If-Match",
        },
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def update_current_extraction(
    job_id: str,
    request: Request,
    payload: ExtractionMutationRequest,
    service: FromDishka[ExtractionRevisionService],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=200),
    ],
    if_match: Annotated[
        str | None,
        Header(alias="If-Match", max_length=100),
    ] = None,
) -> Any:
    expected_revision_no = _parse_if_match(if_match)
    if expected_revision_no is None:
        return _error(
            status.HTTP_428_PRECONDITION_REQUIRED,
            "EXTRACTION_REVISION_REQUIRED",
            "人工修改必须提供 If-Match 当前版本号",
        )
    principal = request.state.principal
    try:
        result = await service.create_human_revision(
            job_id=job_id,
            payload=payload.payload.model_dump(mode="json"),
            expected_revision_no=expected_revision_no,
            idempotency_key=idempotency_key,
            change_reason=payload.reason,
            actor_id=principal.actor_id,
            request_id=request_id_var.get() or None,
        )
    except ExtractionNotFoundError:
        return _error(status.HTTP_404_NOT_FOUND, "EXTRACTION_NOT_FOUND", "当前抽取结果不存在")
    except ExtractionRevisionConflictError as error:
        return _error(status.HTTP_409_CONFLICT, "EXTRACTION_REVISION_CONFLICT", str(error))
    except ExtractionRevisionIdempotencyConflictError as error:
        return _error(status.HTTP_409_CONFLICT, "EXTRACTION_IDEMPOTENCY_CONFLICT", str(error))
    except ExtractionValidationError as error:
        return _error(status.HTTP_400_BAD_REQUEST, "EXTRACTION_VALIDATION_FAILED", str(error))
    return _mutation_response(result)


@router.get(
    "/revisions",
    operation_id="listExtractionRevisions",
    response_model=ExtractionRevisionListResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: _validation_response,
        status.HTTP_404_NOT_FOUND: _not_found_response,
    },
)
@require_workspace(Permission.CATALOG_READ)
async def list_extraction_revisions(
    job_id: str,
    service: FromDishka[ExtractionRevisionService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> Any:
    try:
        result = await service.list_history(
            job_id=job_id,
            page=page,
            page_size=page_size,
        )
    except ExtractionNotFoundError:
        return _error(status.HTTP_404_NOT_FOUND, "EXTRACTION_NOT_FOUND", "抽取历史不存在")
    data = ExtractionRevisionPage(
        items=[_revision_metadata(item) for item in result.items],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/revisions/{revision_no}",
    operation_id="getExtractionRevision",
    response_model=ExtractionRevisionResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: _validation_response,
        status.HTTP_404_NOT_FOUND: _not_found_response,
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_extraction_revision(
    job_id: str,
    revision_no: int,
    service: FromDishka[ExtractionRevisionService],
) -> Any:
    try:
        revision = await service.get_revision(job_id=job_id, revision_no=revision_no)
    except ExtractionRevisionNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "EXTRACTION_REVISION_NOT_FOUND",
            "抽取版本不存在",
        )
    return _revision_response(revision)


@router.post(
    "/revisions/{revision_no}/restore",
    operation_id="restoreExtractionRevision",
    response_model=ExtractionMutationResponse,
    responses={
        **_mutation_responses,
        status.HTTP_428_PRECONDITION_REQUIRED: {
            "model": ErrorResponse,
            "description": "必须提供 If-Match",
        },
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def restore_extraction_revision(
    job_id: str,
    revision_no: int,
    request: Request,
    service: FromDishka[ExtractionRevisionService],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=200),
    ],
    payload: Annotated[ExtractionRestoreRequest | None, Body()] = None,
    if_match: Annotated[
        str | None,
        Header(alias="If-Match", max_length=100),
    ] = None,
) -> Any:
    expected_revision_no = _parse_if_match(if_match)
    if expected_revision_no is None:
        return _error(
            status.HTTP_428_PRECONDITION_REQUIRED,
            "EXTRACTION_REVISION_REQUIRED",
            "恢复抽取版本必须提供 If-Match 当前版本号",
        )
    principal = request.state.principal
    try:
        result = await service.restore_revision(
            job_id=job_id,
            target_revision_no=revision_no,
            expected_revision_no=expected_revision_no,
            idempotency_key=idempotency_key,
            change_reason=payload.reason if payload is not None else None,
            actor_id=principal.actor_id,
            request_id=request_id_var.get() or None,
        )
    except ExtractionNotFoundError:
        return _error(status.HTTP_404_NOT_FOUND, "EXTRACTION_NOT_FOUND", "当前抽取结果不存在")
    except ExtractionRevisionNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "EXTRACTION_REVISION_NOT_FOUND",
            "目标抽取版本不存在",
        )
    except ExtractionRevisionConflictError as error:
        return _error(status.HTTP_409_CONFLICT, "EXTRACTION_REVISION_CONFLICT", str(error))
    except ExtractionSourceChangedError:
        return _error(
            status.HTTP_409_CONFLICT,
            "EXTRACTION_SOURCE_CHANGED",
            "原始岗位内容已经变化，不能直接恢复旧抽取结果",
        )
    except ExtractionRevisionIdempotencyConflictError as error:
        return _error(status.HTTP_409_CONFLICT, "EXTRACTION_IDEMPOTENCY_CONFLICT", str(error))
    except ExtractionValidationError as error:
        return _error(status.HTTP_400_BAD_REQUEST, "EXTRACTION_VALIDATION_FAILED", str(error))
    return _mutation_response(result)


def _parse_if_match(value: str | None) -> int | None:
    if value is None:
        return None
    match = _IF_MATCH_PATTERN.fullmatch(value.strip())
    if match is None:
        return None
    return int(match.group("bare") or match.group("quoted"))


def _revision_metadata(revision: Any) -> ExtractionRevisionMetadata:
    revision_diff = revision.diff_from_parent
    summary = revision.diff_summary
    if isinstance(revision_diff, dict) and (
        "changes" in revision_diff or "skills" in revision_diff
    ):
        summary = summarize_extraction_diff(revision_diff)
    return ExtractionRevisionMetadata(
        job_id=revision.job_id,
        revision_id=revision.revision_id,
        revision_no=revision.revision_no,
        source=revision.source,
        parent_revision_id=revision.parent_revision_id,
        restored_from_revision_id=revision.restored_from_revision_id,
        run_id=revision.run_id,
        created_by=revision.created_by,
        created_at=revision.created_at,
        change_reason=revision.change_reason,
        schema_version=revision.schema_version,
        normalizer_version=revision.normalizer_version,
        diff_version=revision.diff_version,
        payload_digest=revision.payload_digest,
        source_revision_id=revision.source_revision_id,
        source_content_digest=revision.source_content_digest,
        diff_from_previous=revision_diff,
        diff_summary=summary,
    )


def _revision_data(revision: Any) -> ExtractionRevisionData:
    return ExtractionRevisionData(
        **_revision_metadata(revision).model_dump(),
        payload=revision.payload,
    )


def _revision_response(revision: Any) -> JSONResponse:
    data = _revision_data(revision)
    return JSONResponse(
        content=api_success(data.model_dump(mode="json")),
        headers={"ETag": f'"{revision.revision_no}"'},
    )


def _mutation_response(result: Any) -> JSONResponse:
    if result.current is None:
        raise RuntimeError("抽取修改结果缺少 current revision")
    data = ExtractionMutationData(
        changed=result.changed,
        current=_revision_data(result.current),
        revision=_revision_data(result.revision) if result.revision is not None else None,
    )
    return JSONResponse(
        content=api_success(data.model_dump(mode="json")),
        headers={"ETag": f'"{result.current.revision_no}"'},
    )


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=api_error(code, message))


__all__ = ["router"]

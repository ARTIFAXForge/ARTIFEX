from typing import Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.archive import (
    ArchiveData,
    ArchiveResponse,
    UnarchiveData,
    UnarchiveResponse,
)
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.field import (
    CreateOccupationFieldRequest,
    FieldCode,
    OccupationField,
    OccupationFieldListResponse,
    OccupationFieldPage,
    OccupationFieldResponse,
    UpdateOccupationFieldRequest,
)
from artifex.models.enums import ReviewStatus
from artifex.identity.permissions import Permission
from artifex.ontology.field_service import (
    CreateOccupationFieldCommand,
    OccupationFieldAlreadyExistsError,
    OccupationFieldNotFoundError,
    OccupationFieldService,
    OccupationFieldTransitionError,
    OccupationFieldValidationError,
    UpdateOccupationFieldCommand,
)


router = APIRouter(
    prefix="/fields",
    tags=["fields"],
    route_class=AccessControlledRoute,
)

validation_error_response = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorResponse,
        "description": "请求参数不合法",
    }
}


def _not_found() -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=api_error("FIELD_NOT_FOUND", "领域不存在"),
    )


def _transition_conflict(error: OccupationFieldTransitionError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=api_error("FIELD_INVALID_TRANSITION", str(error)),
    )


@router.get(
    "",
    operation_id="listOccupationFields",
    response_model=OccupationFieldListResponse,
    responses=validation_error_response,
)
@require_workspace(Permission.CATALOG_READ)
async def list_occupation_fields(
    service: FromDishka[OccupationFieldService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    field_status: ReviewStatus | None = Query(default=None, alias="status"),
) -> dict[str, object]:
    result = await service.list(
        page=page,
        page_size=page_size,
        status=field_status,
    )
    data = OccupationFieldPage(
        items=[OccupationField.model_validate(item) for item in result.items],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        has_next=result.has_next,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "",
    operation_id="createOccupationField",
    status_code=status.HTTP_201_CREATED,
    response_model=OccupationFieldResponse,
    responses={
        **validation_error_response,
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "领域代码已存在",
        },
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def create_occupation_field(
    payload: CreateOccupationFieldRequest,
    service: FromDishka[OccupationFieldService],
) -> Any:
    try:
        result = await service.create(
            CreateOccupationFieldCommand(
                code=payload.code,
                display_name=payload.display_name,
                description=payload.description,
            )
        )
    except OccupationFieldAlreadyExistsError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("FIELD_CODE_CONFLICT", "领域代码已存在"),
        )
    except OccupationFieldValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("FIELD_VALIDATION_FAILED", str(error)),
        )
    data = OccupationField.model_validate(result)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{code}/archive",
    operation_id="archiveOccupationField",
    response_model=ArchiveResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.CATALOG_EDIT)
async def archive_occupation_field(
    code: FieldCode,
    service: FromDishka[OccupationFieldService],
) -> Any:
    try:
        result = await service.archive(code)
    except OccupationFieldNotFoundError:
        return _not_found()
    data = ArchiveData(
        resource_type="occupation_field",
        resource_id=result.code,
        status="archived",
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/{code}/unarchive",
    operation_id="unarchiveOccupationField",
    response_model=UnarchiveResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def unarchive_occupation_field(
    code: FieldCode,
    service: FromDishka[OccupationFieldService],
) -> Any:
    try:
        result = await service.unarchive(code)
    except OccupationFieldNotFoundError:
        return _not_found()
    except OccupationFieldTransitionError as error:
        return _transition_conflict(error)
    data = UnarchiveData(
        resource_type="occupation_field",
        resource_id=result.code,
        status="published",
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/{code}",
    operation_id="getOccupationField",
    response_model=OccupationFieldResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "领域不存在",
        }
    },
)
@require_workspace(Permission.CATALOG_READ)
async def get_occupation_field(
    code: FieldCode,
    service: FromDishka[OccupationFieldService],
) -> Any:
    try:
        result = await service.get(code)
    except OccupationFieldNotFoundError:
        return _not_found()
    data = OccupationField.model_validate(result)
    return api_success(data.model_dump(mode="json"))


@router.patch(
    "/{code}",
    operation_id="updateOccupationField",
    response_model=OccupationFieldResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "领域不存在",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "领域当前不能修改",
        },
    },
)
@require_workspace(Permission.CATALOG_EDIT)
async def update_occupation_field(
    code: FieldCode,
    payload: UpdateOccupationFieldRequest,
    service: FromDishka[OccupationFieldService],
) -> Any:
    try:
        result = await service.update(
            code,
            UpdateOccupationFieldCommand(
                display_name=payload.display_name,
                description=payload.description,
                description_provided="description" in payload.model_fields_set,
            ),
        )
    except OccupationFieldNotFoundError:
        return _not_found()
    except OccupationFieldTransitionError as error:
        return _transition_conflict(error)
    except OccupationFieldValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("FIELD_VALIDATION_FAILED", str(error)),
        )
    data = OccupationField.model_validate(result)
    return api_success(data.model_dump(mode="json"))


__all__ = ["archive_occupation_field", "router", "unarchive_occupation_field"]

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.enums import ReviewStatus
from artifex.models.occupation_field import OccupationField
from artifex.ontology.field_limits import (
    MAX_FIELD_CODE_CHARS,
    MAX_FIELD_DESCRIPTION_CHARS,
    MAX_FIELD_DISPLAY_NAME_CHARS,
)
from artifex.storage.postgres.fields import OccupationFieldRepository


class OccupationFieldAlreadyExistsError(Exception):
    pass


class OccupationFieldNotFoundError(LookupError):
    pass


class OccupationFieldTransitionError(ValueError):
    pass


class OccupationFieldValidationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CreateOccupationFieldCommand:
    code: str
    display_name: str
    description: str | None


@dataclass(frozen=True, slots=True)
class UpdateOccupationFieldCommand:
    display_name: str | None
    description: str | None
    description_provided: bool


@dataclass(frozen=True, slots=True)
class OccupationFieldResult:
    code: str
    display_name: str
    description: str | None
    status: str


@dataclass(frozen=True, slots=True)
class OccupationFieldArchiveResult:
    code: str
    status: str


@dataclass(frozen=True, slots=True)
class OccupationFieldUnarchiveResult:
    code: str
    status: str


@dataclass(frozen=True, slots=True)
class OccupationFieldPageResult:
    items: list[OccupationFieldResult]
    page: int
    page_size: int
    total: int
    has_next: bool


class OccupationFieldService:
    def __init__(
        self,
        repository: OccupationFieldRepository,
        session: AsyncSession,
    ) -> None:
        self._repository = repository
        self._session = session

    @staticmethod
    def _result(field: OccupationField) -> OccupationFieldResult:
        return OccupationFieldResult(
            code=field.code,
            display_name=field.display_name,
            description=field.description,
            status=field.status,
        )

    async def create(
        self, command: CreateOccupationFieldCommand
    ) -> OccupationFieldResult:
        _validate_create_command(command)
        field = OccupationField(
            code=command.code,
            display_name=command.display_name,
            description=command.description,
            status=ReviewStatus.PUBLISHED.value,
        )
        try:
            self._repository.add(field)
            await self._repository.flush()
        except IntegrityError as error:
            await self._session.rollback()
            raise OccupationFieldAlreadyExistsError(command.code) from error
        return self._result(field)

    async def get(self, code: str) -> OccupationFieldResult:
        field = await self._repository.get(code)
        if field is None:
            raise OccupationFieldNotFoundError(code)
        return self._result(field)

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        status: ReviewStatus | None,
        keyword: str | None = None,
    ) -> OccupationFieldPageResult:
        if keyword is None:
            fields, total = await self._repository.list(
                page=page,
                page_size=page_size,
                status=status,
            )
        else:
            fields, total = await self._repository.list(
                page=page,
                page_size=page_size,
                status=status,
                keyword=keyword,
            )
        return OccupationFieldPageResult(
            items=[self._result(field) for field in fields],
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def update(
        self,
        code: str,
        command: UpdateOccupationFieldCommand,
    ) -> OccupationFieldResult:
        _validate_update_command(command)
        field = await self._repository.get_for_update(code)
        if field is None:
            raise OccupationFieldNotFoundError(code)
        if field.status == ReviewStatus.ARCHIVED.value:
            raise OccupationFieldTransitionError(
                f"状态为 {field.status!r} 的领域不能修改"
            )
        if command.display_name is not None:
            field.display_name = command.display_name
        if command.description_provided:
            field.description = command.description
        field.status = ReviewStatus.PUBLISHED.value
        await self._repository.flush()
        return self._result(field)

    async def archive(self, code: str) -> OccupationFieldArchiveResult:
        field = await self._repository.get_for_update(code)
        if field is None:
            raise OccupationFieldNotFoundError(code)
        field.status = ReviewStatus.ARCHIVED.value
        await self._repository.flush()
        return OccupationFieldArchiveResult(code=field.code, status=field.status)

    async def unarchive(self, code: str) -> OccupationFieldUnarchiveResult:
        field = await self._repository.get_for_update(code)
        if field is None:
            raise OccupationFieldNotFoundError(code)
        if field.status == ReviewStatus.PUBLISHED.value:
            return OccupationFieldUnarchiveResult(
                code=field.code,
                status=field.status,
            )
        if field.status != ReviewStatus.ARCHIVED.value:
            raise OccupationFieldTransitionError(
                f"状态为 {field.status!r} 的领域不能取消归档"
            )
        field.status = ReviewStatus.PUBLISHED.value
        await self._repository.flush()
        return OccupationFieldUnarchiveResult(
            code=field.code,
            status=field.status,
        )


def _require_bounded_text(
    value: str | None,
    *,
    field_name: str,
    max_length: int,
    allow_none: bool = False,
) -> None:
    if value is None and allow_none:
        return
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.strip()) > max_length
    ):
        raise OccupationFieldValidationError(
            f"{field_name} 必须为 1-{max_length} 个字符"
        )


def _validate_create_command(command: CreateOccupationFieldCommand) -> None:
    _require_bounded_text(
        command.code,
        field_name="code",
        max_length=MAX_FIELD_CODE_CHARS,
    )
    _require_bounded_text(
        command.display_name,
        field_name="display_name",
        max_length=MAX_FIELD_DISPLAY_NAME_CHARS,
    )
    _require_bounded_text(
        command.description,
        field_name="description",
        max_length=MAX_FIELD_DESCRIPTION_CHARS,
        allow_none=True,
    )


def _validate_update_command(command: UpdateOccupationFieldCommand) -> None:
    if command.display_name is None and not command.description_provided:
        raise OccupationFieldValidationError("至少提供一个要修改的字段")
    if command.display_name is not None:
        _require_bounded_text(
            command.display_name,
            field_name="display_name",
            max_length=MAX_FIELD_DISPLAY_NAME_CHARS,
        )
    if command.description_provided and command.description is not None:
        _require_bounded_text(
            command.description,
            field_name="description",
            max_length=MAX_FIELD_DESCRIPTION_CHARS,
        )

__all__ = [
    "CreateOccupationFieldCommand",
    "OccupationFieldAlreadyExistsError",
    "OccupationFieldArchiveResult",
    "OccupationFieldNotFoundError",
    "OccupationFieldPageResult",
    "OccupationFieldResult",
    "OccupationFieldService",
    "OccupationFieldTransitionError",
    "OccupationFieldUnarchiveResult",
    "OccupationFieldValidationError",
    "UpdateOccupationFieldCommand",
]

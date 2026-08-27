from dataclasses import dataclass

from artifex.core.query_limits import (
    MAX_AUDIT_RESOURCE_TYPE_CHARS,
    MAX_QUERY_TEXT_CHARS,
    normalize_optional_query_text,
)
from artifex.models.audit import AuditLog
from artifex.storage.postgres.audit import AuditLogRepository


@dataclass(frozen=True, slots=True)
class AuditLogPageResult:
    items: tuple[AuditLog, ...]
    page: int
    page_size: int
    total: int
    has_next: bool


class AuditLogService:
    def __init__(self, repository: AuditLogRepository) -> None:
        self._repository = repository

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        resource_type: str | None,
        resource_id: str | None,
    ) -> AuditLogPageResult:
        resource_type = normalize_optional_query_text(
            resource_type,
            field_name="resource_type",
            max_length=MAX_AUDIT_RESOURCE_TYPE_CHARS,
        )
        resource_id = normalize_optional_query_text(
            resource_id,
            field_name="resource_id",
            max_length=MAX_QUERY_TEXT_CHARS,
        )
        rows, total = await self._repository.list(
            page=page,
            page_size=page_size,
            resource_type=resource_type,
            resource_id=resource_id,
        )
        return AuditLogPageResult(
            items=tuple(rows),
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )


__all__ = ["AuditLogPageResult", "AuditLogService"]

from dataclasses import dataclass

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

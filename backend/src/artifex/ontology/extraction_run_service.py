from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from artifex.models.extraction import ExtractionStatus
from artifex.storage.postgres.extractions import (
    ExtractionRepository,
    ExtractionRunRecord,
)


@dataclass(frozen=True, slots=True)
class ExtractionRunPageResult:
    items: tuple[ExtractionRunRecord, ...]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class ExtractionRunClearResult:
    deleted_count: int
    deleted_at: datetime


class ExtractionRunQueryService:
    def __init__(self, repository: ExtractionRepository) -> None:
        self._repository = repository

    async def list_runs(
        self,
        *,
        page: int,
        page_size: int,
        status: ExtractionStatus | None,
        keyword: str | None,
    ) -> ExtractionRunPageResult:
        normalized_keyword = keyword.strip() if keyword is not None else None
        if normalized_keyword == "":
            normalized_keyword = None
        items, total = await self._repository.list_runs(
            page=page,
            page_size=page_size,
            status=status.value if status is not None else None,
            keyword=normalized_keyword,
        )
        return ExtractionRunPageResult(
            items=tuple(items),
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def clear_runs(self) -> ExtractionRunClearResult:
        deleted_at = datetime.now(UTC)
        deleted_count = await self._repository.soft_delete_runs(
            deleted_at=deleted_at,
        )
        return ExtractionRunClearResult(
            deleted_count=deleted_count,
            deleted_at=deleted_at,
        )


__all__ = [
    "ExtractionRunClearResult",
    "ExtractionRunPageResult",
    "ExtractionRunQueryService",
]

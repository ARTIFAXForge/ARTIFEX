from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Sequence

from artifex.models.data_source import DataSourceStatus
from artifex.models.source_discovery import (
    CandidateStatus,
    CrawlRunType,
    CrawlTriggerType,
)
from artifex.models.outbox import OutboxEventType
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.source_discovery import (
    CrawlRunRecord,
    DiscoveryImportReviewConflictError,
    DiscoveryImportReviewOutcome,
    DiscoveryRecord,
    DiscoveryRunRecord,
    DiscoveryImportSelectionError,
    LocatorRecord,
    SourceDiscoveryRepository,
)


class DiscoverySourceNotFoundError(Exception):
    pass


class DiscoveryRunNotFoundError(Exception):
    pass


class DiscoveryBindingNotFoundError(Exception):
    pass


class DiscoverySourceNotReadyError(Exception):
    pass


class DiscoveryEndpointNotFoundError(Exception):
    pass


class DiscoveryImportTaskNotFoundError(Exception):
    pass


class DiscoveryImportTaskNotReviewableError(Exception):
    pass


class DiscoveryImportSelectionInvalidError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class StartDiscoveryRunCommand:
    source_id: str
    run_type: CrawlRunType
    endpoint_ids: tuple[str, ...] | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class DiscoveryRunAccepted:
    run_id: str
    status: str


@dataclass(frozen=True, slots=True)
class DiscoveryRecordPageResult:
    items: tuple[DiscoveryRecord, ...]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class DiscoveryRunRecordPageResult:
    items: tuple[DiscoveryRunRecord, ...]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class ReviewDiscoveryImportCommand:
    task_id: str
    decision: str
    selected_item_ids: tuple[int, ...]
    actor_id: str


class SourceDiscoveryService:
    def __init__(
        self,
        repository: SourceDiscoveryRepository,
        outbox_repository: OutboxRepository | None = None,
    ) -> None:
        self._repository = repository
        self._outbox_repository = outbox_repository

    async def start_probe(self, source_id: str) -> DiscoveryRunAccepted:
        return await self._start_control_run(
            source_id,
            run_type=CrawlRunType.PROBE,
            reason="manual_probe",
        )

    async def start_reprofile(self, source_id: str) -> DiscoveryRunAccepted:
        return await self._start_control_run(
            source_id,
            run_type=CrawlRunType.REPROFILE,
            reason="manual_reprofile",
        )

    async def start_discovery(
        self, command: StartDiscoveryRunCommand
    ) -> DiscoveryRunAccepted:
        if command.run_type not in {
            CrawlRunType.INCREMENTAL,
            CrawlRunType.EXTENDED,
            CrawlRunType.FULL,
        }:
            raise ValueError("HTTP 发现接口只接受 incremental、extended 或 full")
        source = await self._repository.get_source(command.source_id)
        if source is None:
            raise DiscoverySourceNotFoundError(command.source_id)
        if not source.crawl_enabled:
            raise DiscoverySourceNotReadyError("数据源未启用采集")
        if source.active_profile_id is None:
            raise DiscoverySourceNotReadyError("数据源尚无已激活 Crawl Profile")
        if source.status in {
            DataSourceStatus.PAUSED.value,
            DataSourceStatus.AUTHORIZATION_REQUIRED.value,
            DataSourceStatus.UNSUPPORTED.value,
            DataSourceStatus.INACTIVE.value,
            DataSourceStatus.ARCHIVED.value,
        }:
            raise DiscoverySourceNotReadyError(f"数据源当前状态为 {source.status}")
        await self._validate_endpoint_ids(command.source_id, command.endpoint_ids)
        run = await self._repository.create_run(
            workspace_id=source.workspace_id,
            source_id=source.source_id,
            run_type=command.run_type,
            trigger_type=CrawlTriggerType.MANUAL,
            endpoint_ids=command.endpoint_ids,
            reason=command.reason or "manual",
            profile_id=source.active_profile_id,
        )
        return DiscoveryRunAccepted(run_id=run.run_id, status=run.status)

    async def get_run(self, run_id: str) -> CrawlRunRecord:
        run = await self._repository.get_run(run_id)
        if run is None:
            raise DiscoveryRunNotFoundError(run_id)
        return run

    async def list_discovery_runs(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None,
        source_id: str | None,
        keyword: str | None,
    ) -> DiscoveryRunRecordPageResult:
        normalized_keyword = keyword.strip() if keyword is not None else None
        if normalized_keyword == "":
            normalized_keyword = None
        items, total = await self._repository.list_discovery_runs(
            page=page,
            page_size=page_size,
            status=status,
            source_id=source_id,
            keyword=normalized_keyword,
        )
        return DiscoveryRunRecordPageResult(
            items=tuple(items),
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def list_discovery_records(
        self,
        *,
        page: int,
        page_size: int,
        status: CandidateStatus | None,
        source_id: str | None,
        keyword: str | None,
    ) -> DiscoveryRecordPageResult:
        normalized_keyword = keyword.strip() if keyword is not None else None
        if normalized_keyword == "":
            normalized_keyword = None
        items, total = await self._repository.list_discovery_records(
            page=page,
            page_size=page_size,
            status=status.value if status is not None else None,
            source_id=source_id,
            keyword=normalized_keyword,
        )
        return DiscoveryRecordPageResult(
            items=tuple(items),
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def list_locators(self, binding_id: str) -> tuple[LocatorRecord, ...]:
        context = await self._repository.get_binding_context(binding_id)
        if context is None:
            raise DiscoveryBindingNotFoundError(binding_id)
        return context.locators

    async def review_import_task(
        self,
        command: ReviewDiscoveryImportCommand,
    ) -> DiscoveryImportReviewOutcome:
        try:
            result = await self._repository.review_candidate_import_task(
                task_id=command.task_id,
                approve=command.decision == "approve",
                selected_item_ids=command.selected_item_ids,
                actor_id=command.actor_id,
                now=datetime.now(UTC),
            )
        except DiscoveryImportReviewConflictError as error:
            raise DiscoveryImportTaskNotReviewableError(str(error)) from error
        except DiscoveryImportSelectionError as error:
            raise DiscoveryImportSelectionInvalidError(str(error)) from error
        if result is None:
            raise DiscoveryImportTaskNotFoundError(command.task_id)
        return result

    async def _start_control_run(
        self,
        source_id: str,
        *,
        run_type: CrawlRunType,
        reason: str,
    ) -> DiscoveryRunAccepted:
        source = await self._repository.get_source(source_id)
        if source is None:
            raise DiscoverySourceNotFoundError(source_id)
        if source.status == DataSourceStatus.ARCHIVED.value:
            raise DiscoverySourceNotReadyError("已归档的数据源不能执行探测或识别")
        endpoints = await self._repository.list_endpoints(source_id)
        if not any(endpoint.enabled for endpoint in endpoints):
            raise DiscoverySourceNotReadyError("数据源没有启用的招聘入口")
        run = await self._repository.create_run(
            workspace_id=source.workspace_id,
            source_id=source.source_id,
            run_type=run_type,
            trigger_type=CrawlTriggerType.MANUAL,
            endpoint_ids=[
                endpoint.endpoint_id for endpoint in endpoints if endpoint.enabled
            ],
            reason=reason,
            profile_id=(
                source.active_profile_id
                if run_type == CrawlRunType.REPROFILE
                else None
            ),
        )
        source.status = DataSourceStatus.PENDING_PROBE.value
        if (
            run_type == CrawlRunType.REPROFILE
            and self._outbox_repository is not None
        ):
            self._outbox_repository.enqueue(
                event_type=OutboxEventType.SOURCE_REPROFILE_REQUESTED,
                aggregate_type="data_source",
                aggregate_id=source.source_id,
                payload={
                    "source_id": source.source_id,
                    "crawl_run_id": run.run_id,
                    "reason": reason,
                },
            )
        return DiscoveryRunAccepted(run_id=run.run_id, status=run.status)

    async def _validate_endpoint_ids(
        self,
        source_id: str,
        endpoint_ids: Sequence[str] | None,
    ) -> None:
        if endpoint_ids is None:
            return
        available = {
            endpoint.endpoint_id
            for endpoint in await self._repository.list_endpoints(source_id)
            if endpoint.enabled
        }
        missing = set(endpoint_ids) - available
        if missing:
            raise DiscoveryEndpointNotFoundError(",".join(sorted(missing)))


__all__ = [
    "DiscoveryBindingNotFoundError",
    "DiscoveryEndpointNotFoundError",
    "DiscoveryImportSelectionInvalidError",
    "DiscoveryImportTaskNotFoundError",
    "DiscoveryImportTaskNotReviewableError",
    "DiscoveryRunAccepted",
    "DiscoveryRunRecordPageResult",
    "DiscoveryRecordPageResult",
    "DiscoveryRunNotFoundError",
    "DiscoverySourceNotFoundError",
    "DiscoverySourceNotReadyError",
    "SourceDiscoveryService",
    "StartDiscoveryRunCommand",
    "ReviewDiscoveryImportCommand",
]

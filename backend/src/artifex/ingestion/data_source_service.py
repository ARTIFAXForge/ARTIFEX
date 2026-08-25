from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.data_source import (
    DataSource,
    DataSourceJobArchiveState,
    DataSourceStatus,
    SourceType,
    TrustLevel,
)
from artifex.models.enums import ReviewStatus
from artifex.storage.postgres.data_sources import DataSourceRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.source_discovery import (
    EndpointInput,
    SourceDiscoveryRepository,
)
from artifex.models.source_discovery import (
    CrawlRunType,
    CrawlTriggerType,
    EndpointStatus,
    EndpointType,
    FetchMode,
)
from artifex.ingestion.source_discovery.identity import (
    normalize_allowed_domains,
    validate_allowed_url,
)


class DataSourceAlreadyExistsError(Exception):
    pass


class DataSourceNotFoundError(Exception):
    pass


class DataSourceTransitionError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class CreateDataSourceCommand:
    name: str
    source_type: SourceType
    base_url: str | None
    license: str | None
    trust_level: TrustLevel
    description: str | None
    allowed_domains: tuple[str, ...] = ()
    crawl_enabled: bool = False
    crawl_interval_seconds: int = 3600
    endpoints: tuple[CreateDataSourceEndpointCommand, ...] = ()


@dataclass(frozen=True, slots=True)
class CreateDataSourceEndpointCommand:
    name: str
    url: str
    endpoint_type: EndpointType = EndpointType.AUTO
    fetch_mode: FetchMode = FetchMode.AUTO
    scope_json: dict[str, Any] | None = None
    priority: int = 100
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class UpdateDataSourceEndpointCommand:
    endpoint_id: str | None
    name: str
    url: str
    endpoint_type: EndpointType
    fetch_mode: FetchMode
    scope_json: dict[str, Any]
    priority: int
    enabled: bool


@dataclass(frozen=True, slots=True)
class UpdateDataSourceCommand:
    name: str
    source_type: SourceType
    base_url: str | None
    license: str | None
    trust_level: TrustLevel
    description: str | None
    allowed_domains: tuple[str, ...]
    crawl_enabled: bool
    crawl_interval_seconds: int
    endpoints: tuple[UpdateDataSourceEndpointCommand, ...]


@dataclass(frozen=True, slots=True)
class DataSourceEndpointResult:
    endpoint_id: str
    name: str
    url: str
    endpoint_type: str
    fetch_mode: str
    scope_json: dict[str, Any]
    priority: int
    enabled: bool
    endpoint_status: str


@dataclass(frozen=True, slots=True)
class DataSourceResult:
    source_id: str
    name: str
    source_type: str
    base_url: str | None
    license: str | None
    trust_level: str
    description: str | None
    status: str
    allowed_domains: tuple[str, ...] = ()
    crawl_enabled: bool = False
    crawl_interval_seconds: int = 3600
    active_profile_id: str | None = None
    health_score: float = 1.0
    consecutive_failures: int = 0
    last_probe_at: datetime | None = None
    last_discovery_at: datetime | None = None
    last_success_at: datetime | None = None
    next_discovery_at: datetime | None = None
    archived_at: datetime | None = None
    endpoints: tuple[DataSourceEndpointResult, ...] = ()
    probe_run_id: str | None = None


@dataclass(frozen=True, slots=True)
class DataSourcePageResult:
    items: list[DataSourceResult]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class DataSourceLifecycleResult:
    source_id: str
    status: str
    affected_job_count: int
    shared_job_count: int


class DataSourceService:
    def __init__(
        self,
        repository: DataSourceRepository,
        session: AsyncSession,
        discovery_repository: SourceDiscoveryRepository | None = None,
        outbox_repository: OutboxRepository | None = None,
    ) -> None:
        self._repository = repository
        self._session = session
        self._discovery_repository = discovery_repository
        self._outbox_repository = outbox_repository or OutboxRepository(session)

    @staticmethod
    def _result(
        item: DataSource,
        *,
        endpoints: tuple[DataSourceEndpointResult, ...] = (),
        probe_run_id: str | None = None,
    ) -> DataSourceResult:
        return DataSourceResult(
            source_id=item.source_id,
            name=item.name,
            source_type=item.source_type,
            base_url=item.base_url,
            license=item.license,
            trust_level=item.trust_level,
            description=item.description,
            status=item.status,
            allowed_domains=tuple(item.allowed_domains or ()),
            crawl_enabled=bool(item.crawl_enabled),
            crawl_interval_seconds=item.crawl_interval_seconds or 3600,
            active_profile_id=item.active_profile_id,
            health_score=(
                float(item.health_score) if item.health_score is not None else 1.0
            ),
            consecutive_failures=item.consecutive_failures or 0,
            last_probe_at=item.last_probe_at,
            last_discovery_at=item.last_discovery_at,
            last_success_at=item.last_success_at,
            next_discovery_at=item.next_discovery_at,
            archived_at=item.archived_at,
            endpoints=endpoints,
            probe_run_id=probe_run_id,
        )

    async def create(self, command: CreateDataSourceCommand) -> DataSourceResult:
        try:
            return await self.create_in_transaction(command)
        except IntegrityError as error:
            await self._session.rollback()
            raise DataSourceAlreadyExistsError from error

    async def create_in_transaction(
        self,
        command: CreateDataSourceCommand,
        *,
        source_id: str | None = None,
    ) -> DataSourceResult:
        """Create without owning rollback so a caller can compose one transaction."""

        allowed_domains = self._validated_domains(command)
        endpoint_inputs = self._endpoint_inputs(command, allowed_domains)
        enabled_endpoint_ids = tuple(
            endpoint.endpoint_id for endpoint in endpoint_inputs if endpoint.enabled
        )
        crawl_enabled = command.crawl_enabled
        if crawl_enabled and not enabled_endpoint_ids:
            raise ValueError("启用采集时必须至少配置一个已启用的 endpoint")
        item = DataSource(
            source_id=source_id or f"src_{uuid4().hex}",
            name=command.name,
            source_type=command.source_type.value,
            base_url=command.base_url,
            allowed_domains=list(allowed_domains),
            crawl_enabled=crawl_enabled,
            crawl_interval_seconds=command.crawl_interval_seconds,
            license=command.license,
            trust_level=command.trust_level.value,
            description=command.description,
            status=(
                DataSourceStatus.PENDING_PROBE.value
                if crawl_enabled
                else DataSourceStatus.ACTIVE.value
            ),
        )
        self._repository.add(item)
        await self._repository.flush()
        endpoint_results: tuple[DataSourceEndpointResult, ...] = ()
        probe_run_id: str | None = None
        if endpoint_inputs:
            if self._discovery_repository is None:
                raise RuntimeError("SourceDiscoveryRepository 未配置")
            self._discovery_repository.add_endpoints(
                workspace_id=item.workspace_id,
                source_id=item.source_id,
                endpoints=endpoint_inputs,
            )
            await self._repository.flush()
            endpoint_results = tuple(
                DataSourceEndpointResult(
                    endpoint_id=endpoint.endpoint_id,
                    name=endpoint.name,
                    url=endpoint.url,
                    endpoint_type=endpoint.endpoint_type,
                    fetch_mode=endpoint.fetch_mode,
                    scope_json=endpoint.scope_json,
                    priority=endpoint.priority,
                    enabled=endpoint.enabled,
                    endpoint_status=(
                        EndpointStatus.PENDING.value
                        if endpoint.enabled
                        else EndpointStatus.DISABLED.value
                    ),
                )
                for endpoint in endpoint_inputs
            )
            if crawl_enabled:
                run = await self._discovery_repository.create_run(
                    workspace_id=item.workspace_id,
                    source_id=item.source_id,
                    run_type=CrawlRunType.PROBE,
                    trigger_type=CrawlTriggerType.SYSTEM,
                    endpoint_ids=enabled_endpoint_ids,
                    reason="data_source_created",
                )
                probe_run_id = run.run_id
                item.next_discovery_at = datetime.now(UTC)
        return self._result(
            item,
            endpoints=endpoint_results,
            probe_run_id=probe_run_id,
        )

    async def ensure_available_in_transaction(
        self,
        command: CreateDataSourceCommand,
        *,
        source_id: str,
    ) -> DataSourceResult:
        """Reuse a reserved source, creating or unarchiving it when necessary.

        The caller owns the surrounding transaction and must serialize concurrent
        creation attempts for the reserved identity.
        """

        source = await self._repository.get_by_id(source_id, for_update=True)
        if source is not None and (
            source.name != command.name
            or source.source_type != command.source_type.value
        ):
            raise DataSourceAlreadyExistsError(
                f"保留数据源标识 {source_id!r} 已被其他数据源占用"
            )
        if source is None:
            source = await self._repository.get_by_name_and_type(
                name=command.name,
                source_type=command.source_type,
                for_update=True,
            )
        if source is None:
            return await self.create_in_transaction(command, source_id=source_id)
        if source.status == DataSourceStatus.ARCHIVED.value:
            await self.unarchive(source.source_id)
        return self._result(source)

    @staticmethod
    def _validated_domains(command: CreateDataSourceCommand) -> tuple[str, ...]:
        domains = command.allowed_domains
        if not domains and command.base_url:
            hostname = urlsplit(command.base_url).hostname
            domains = (hostname,) if hostname else ()
        if command.crawl_enabled or command.endpoints:
            return normalize_allowed_domains(list(domains))
        return tuple(domain.strip().casefold().rstrip(".") for domain in domains)

    @staticmethod
    def _endpoint_inputs(
        command: CreateDataSourceCommand,
        allowed_domains: tuple[str, ...],
    ) -> tuple[EndpointInput, ...]:
        inputs: list[EndpointInput] = []
        for endpoint in command.endpoints:
            normalized_url = validate_allowed_url(
                endpoint.url,
                allowed_domains,
                preserve_fragment=True,
            )
            inputs.append(
                EndpointInput(
                    endpoint_id=f"endpoint_{uuid4().hex}",
                    name=endpoint.name,
                    url=normalized_url,
                    endpoint_type=endpoint.endpoint_type.value,
                    fetch_mode=endpoint.fetch_mode.value,
                    scope_json=dict(endpoint.scope_json or {}),
                    priority=endpoint.priority,
                    enabled=endpoint.enabled,
                )
            )
        return tuple(inputs)

    async def update(
        self,
        source_id: str,
        command: UpdateDataSourceCommand,
    ) -> DataSourceResult:
        try:
            return await self.update_in_transaction(source_id, command)
        except IntegrityError as error:
            await self._session.rollback()
            raise DataSourceAlreadyExistsError from error
        except ValueError:
            # The full-replacement path mutates locked endpoint models before
            # all cross-field checks have completed. A handled 400 response
            # must not leave those partial mutations eligible for commit.
            await self._session.rollback()
            raise

    async def update_in_transaction(
        self,
        source_id: str,
        command: UpdateDataSourceCommand,
    ) -> DataSourceResult:
        if self._discovery_repository is None:
            raise RuntimeError("SourceDiscoveryRepository 未配置")
        source = await self._repository.get_by_id(source_id, for_update=True)
        if source is None:
            raise DataSourceNotFoundError(source_id)

        allowed_domains = self._validated_update_domains(command)
        current_endpoints = (
            await self._discovery_repository.list_endpoint_models_for_update(source_id)
        )
        endpoints_by_id = {
            endpoint.endpoint_id: endpoint for endpoint in current_endpoints
        }
        seen_endpoint_ids: set[str] = set()
        seen_urls: set[str] = set()
        config_changed = (
            source.base_url != command.base_url
            or tuple(source.allowed_domains or ()) != allowed_domains
        )
        new_endpoint_inputs: list[EndpointInput] = []

        for requested in command.endpoints:
            normalized_url = validate_allowed_url(
                requested.url,
                allowed_domains,
                preserve_fragment=True,
            )
            if normalized_url in seen_urls:
                raise ValueError("同一数据源不能登记重复的 endpoint URL")
            seen_urls.add(normalized_url)

            if requested.endpoint_id is None:
                new_endpoint_inputs.append(
                    EndpointInput(
                        endpoint_id=f"endpoint_{uuid4().hex}",
                        name=requested.name,
                        url=normalized_url,
                        endpoint_type=requested.endpoint_type.value,
                        fetch_mode=requested.fetch_mode.value,
                        scope_json=dict(requested.scope_json),
                        priority=requested.priority,
                        enabled=requested.enabled,
                    )
                )
                config_changed = True
                continue

            if requested.endpoint_id in seen_endpoint_ids:
                raise ValueError("endpoints 中存在重复的 endpoint_id")
            seen_endpoint_ids.add(requested.endpoint_id)
            endpoint = endpoints_by_id.get(requested.endpoint_id)
            if endpoint is None:
                raise ValueError(f"endpoint {requested.endpoint_id!r} 不属于该数据源")

            profile_fields_changed = (
                endpoint.url != normalized_url
                or endpoint.endpoint_type != requested.endpoint_type.value
                or endpoint.fetch_mode != requested.fetch_mode.value
                or endpoint.scope_json != requested.scope_json
                or endpoint.enabled != requested.enabled
            )
            endpoint.name = requested.name
            endpoint.url = normalized_url
            endpoint.endpoint_type = requested.endpoint_type.value
            endpoint.fetch_mode = requested.fetch_mode.value
            endpoint.scope_json = dict(requested.scope_json)
            endpoint.priority = requested.priority
            endpoint.enabled = requested.enabled
            if not requested.enabled:
                endpoint.endpoint_status = EndpointStatus.DISABLED.value
            elif profile_fields_changed:
                endpoint.endpoint_status = EndpointStatus.PENDING.value
            config_changed = config_changed or profile_fields_changed

        for endpoint in current_endpoints:
            if endpoint.endpoint_id in seen_endpoint_ids:
                continue
            if endpoint.enabled:
                config_changed = True
            endpoint.enabled = False
            endpoint.endpoint_status = EndpointStatus.DISABLED.value

        if new_endpoint_inputs:
            self._discovery_repository.add_endpoints(
                workspace_id=source.workspace_id,
                source_id=source.source_id,
                endpoints=tuple(new_endpoint_inputs),
            )
        await self._repository.flush()

        final_endpoints = (
            await self._discovery_repository.list_endpoint_models_for_update(source_id)
        )
        enabled_endpoints = tuple(
            endpoint for endpoint in final_endpoints if endpoint.enabled
        )
        if command.crawl_enabled and not enabled_endpoints:
            raise ValueError("启用采集时必须至少配置一个已启用的 endpoint")

        source.name = command.name
        source.source_type = command.source_type.value
        source.base_url = command.base_url
        source.license = command.license
        source.trust_level = command.trust_level.value
        source.description = command.description
        source.allowed_domains = list(allowed_domains)
        source.crawl_enabled = command.crawl_enabled
        source.crawl_interval_seconds = command.crawl_interval_seconds

        probe_run_id: str | None = None
        requires_probe = command.crawl_enabled and (
            config_changed
            or source.active_profile_id is None
            or any(
                endpoint.endpoint_status == EndpointStatus.PENDING.value
                for endpoint in enabled_endpoints
            )
        )
        if config_changed:
            source.active_profile_id = None
            for endpoint in enabled_endpoints:
                endpoint.endpoint_status = EndpointStatus.PENDING.value

        if source.status == DataSourceStatus.ARCHIVED.value:
            if requires_probe:
                source.status_before_archive = DataSourceStatus.PENDING_PROBE.value
            elif (
                not command.crawl_enabled
                and source.status_before_archive == DataSourceStatus.PENDING_PROBE.value
            ):
                source.status_before_archive = DataSourceStatus.ACTIVE.value
                source.next_discovery_at = None
        elif requires_probe:
            run = await self._discovery_repository.create_run(
                workspace_id=source.workspace_id,
                source_id=source.source_id,
                run_type=CrawlRunType.PROBE,
                trigger_type=CrawlTriggerType.SYSTEM,
                endpoint_ids=[endpoint.endpoint_id for endpoint in enabled_endpoints],
                reason="data_source_updated",
            )
            probe_run_id = run.run_id
            source.status = DataSourceStatus.PENDING_PROBE.value
            source.next_discovery_at = datetime.now(UTC)
        elif not command.crawl_enabled:
            if source.status == DataSourceStatus.PENDING_PROBE.value:
                source.status = DataSourceStatus.ACTIVE.value
            if source.status_before_archive == DataSourceStatus.PENDING_PROBE.value:
                source.status_before_archive = DataSourceStatus.ACTIVE.value
            source.next_discovery_at = None
        await self._repository.flush()
        return self._result(
            source,
            endpoints=self._endpoint_results(final_endpoints),
            probe_run_id=probe_run_id,
        )

    @staticmethod
    def _validated_update_domains(
        command: UpdateDataSourceCommand,
    ) -> tuple[str, ...]:
        domains = command.allowed_domains
        if not domains and command.base_url:
            hostname = urlsplit(command.base_url).hostname
            domains = (hostname,) if hostname else ()
        if command.crawl_enabled or command.endpoints:
            return normalize_allowed_domains(list(domains))
        return tuple(domain.strip().casefold().rstrip(".") for domain in domains)

    @staticmethod
    def _endpoint_results(
        endpoints: tuple[Any, ...],
    ) -> tuple[DataSourceEndpointResult, ...]:
        return tuple(
            DataSourceEndpointResult(
                endpoint_id=endpoint.endpoint_id,
                name=endpoint.name,
                url=endpoint.url,
                endpoint_type=endpoint.endpoint_type,
                fetch_mode=endpoint.fetch_mode,
                scope_json=dict(endpoint.scope_json or {}),
                priority=endpoint.priority,
                enabled=endpoint.enabled,
                endpoint_status=endpoint.endpoint_status,
            )
            for endpoint in endpoints
        )

    async def _suspend_discovery_then_lock_source(
        self,
        source_id: str,
    ) -> DataSource:
        source = await self._repository.get_by_id(source_id)
        if source is None:
            raise DataSourceNotFoundError(source_id)
        if self._discovery_repository is not None:
            # Discovery workers lock their run before the source. Keep the same
            # lock order here so lifecycle actions cannot deadlock a worker
            # that is finishing a probe or discovery run.
            await self._discovery_repository.suspend_source_work(
                source.source_id,
                now=datetime.now(UTC),
            )
        locked = await self._repository.get_by_id(source_id, for_update=True)
        if locked is None:
            raise DataSourceNotFoundError(source_id)
        return locked

    async def archive(self, source_id: str) -> DataSourceLifecycleResult:
        source = await self._suspend_discovery_then_lock_source(source_id)
        partition = await self._repository.partition_source_jobs(
            workspace_id=source.workspace_id,
            source_id=source.source_id,
        )
        already_archived = source.status == DataSourceStatus.ARCHIVED.value
        if not already_archived:
            await self._repository.delete_job_archive_states(source_id)
        if not already_archived:
            source.status_before_archive = source.status
            source.status = DataSourceStatus.ARCHIVED.value
            source.archived_at = datetime.now(UTC)
        states = await self._repository.list_job_archive_states_for_update(source_id)
        states_by_job_id = {state.job_id: state for state in states}
        current_jobs = await self._repository.list_current_jobs_for_update(
            partition.exclusive_job_ids
        )
        for job, version in current_jobs:
            fully_archived = (
                job.status == ReviewStatus.ARCHIVED.value
                and version.review_status == ReviewStatus.ARCHIVED.value
            )
            if fully_archived:
                continue
            if job.job_id not in states_by_job_id:
                state = DataSourceJobArchiveState(
                    workspace_id=source.workspace_id,
                    source_id=source.source_id,
                    job_id=job.job_id,
                    job_version_id=version.job_version_id,
                    job_status=job.status,
                    published_version=job.published_version,
                    version_review_status=version.review_status,
                )
                self._repository.add_job_archive_state(state)
                states_by_job_id[job.job_id] = state
            job.status = ReviewStatus.ARCHIVED.value
            job.published_version = None
            version.review_status = ReviewStatus.ARCHIVED.value
            self._outbox_repository.enqueue_job_archived(
                job_id=job.job_id,
                job_version_id=version.job_version_id,
            )
        await self._repository.flush()
        return DataSourceLifecycleResult(
            source_id=source.source_id,
            status=source.status,
            affected_job_count=len(states_by_job_id),
            shared_job_count=len(partition.shared_job_ids),
        )

    async def unarchive(self, source_id: str) -> DataSourceLifecycleResult:
        source = await self._repository.get_by_id(source_id, for_update=True)
        if source is None:
            raise DataSourceNotFoundError(source_id)
        if source.status != DataSourceStatus.ARCHIVED.value:
            raise DataSourceTransitionError("只有已归档的数据源可以取消归档")
        partition = await self._repository.partition_source_jobs(
            workspace_id=source.workspace_id,
            source_id=source.source_id,
        )
        states = await self._repository.list_job_archive_states_for_update(
            source.source_id
        )
        current_jobs = await self._repository.list_current_jobs_for_update(
            tuple(state.job_id for state in states)
        )
        jobs_by_id = {job.job_id: (job, version) for job, version in current_jobs}
        affected = 0
        for state in states:
            current = jobs_by_id.get(state.job_id)
            if current is None:
                continue
            job, version = current
            if (
                version.job_version_id != state.job_version_id
                or job.status != ReviewStatus.ARCHIVED.value
                or version.review_status != ReviewStatus.ARCHIVED.value
            ):
                continue
            job.status = state.job_status
            job.published_version = state.published_version
            version.review_status = state.version_review_status
            if (
                state.job_status == ReviewStatus.PUBLISHED.value
                and state.version_review_status == ReviewStatus.PUBLISHED.value
                and state.published_version == version.version
            ):
                self._outbox_repository.enqueue_job_published(
                    job_id=job.job_id,
                    job_version_id=version.job_version_id,
                )
            affected += 1
        await self._repository.delete_job_archive_states(source.source_id)
        source.status = source.status_before_archive or DataSourceStatus.ACTIVE.value
        source.status_before_archive = None
        source.archived_at = None

        if (
            source.status == DataSourceStatus.PENDING_PROBE.value
            and source.crawl_enabled
            and self._discovery_repository is not None
        ):
            endpoints = await self._discovery_repository.list_endpoints(
                source.source_id
            )
            enabled_endpoint_ids = [
                endpoint.endpoint_id for endpoint in endpoints if endpoint.enabled
            ]
            if enabled_endpoint_ids:
                await self._discovery_repository.create_run(
                    workspace_id=source.workspace_id,
                    source_id=source.source_id,
                    run_type=CrawlRunType.PROBE,
                    trigger_type=CrawlTriggerType.SYSTEM,
                    endpoint_ids=enabled_endpoint_ids,
                    reason="data_source_unarchived",
                )
        await self._repository.flush()
        return DataSourceLifecycleResult(
            source_id=source.source_id,
            status=source.status,
            affected_job_count=affected,
            shared_job_count=len(partition.shared_job_ids),
        )

    async def delete(self, source_id: str) -> DataSourceLifecycleResult:
        source = await self._suspend_discovery_then_lock_source(source_id)
        partition = await self._repository.partition_source_jobs(
            workspace_id=source.workspace_id,
            source_id=source.source_id,
        )
        current_jobs = await self._repository.list_current_jobs_for_update(
            partition.exclusive_job_ids
        )
        for job, version in current_jobs:
            self._outbox_repository.enqueue_job_archived(
                job_id=job.job_id,
                job_version_id=version.job_version_id,
            )
        await self._repository.delete_source_records(
            source=source,
            exclusive_job_ids=partition.exclusive_job_ids,
        )
        await self._repository.flush()
        return DataSourceLifecycleResult(
            source_id=source_id,
            status="deleted",
            affected_job_count=len(partition.exclusive_job_ids),
            shared_job_count=len(partition.shared_job_ids),
        )

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        source_type: SourceType | None,
    ) -> DataSourcePageResult:
        items, total = await self._repository.list(
            page=page,
            page_size=page_size,
            source_type=source_type,
        )
        endpoints_by_source = (
            await self._discovery_repository.list_endpoints_for_sources(
                [item.source_id for item in items]
            )
            if self._discovery_repository is not None
            else {}
        )
        return DataSourcePageResult(
            items=[
                self._result(
                    item,
                    endpoints=tuple(
                        DataSourceEndpointResult(
                            endpoint_id=endpoint.endpoint_id,
                            name=endpoint.name,
                            url=endpoint.url,
                            endpoint_type=endpoint.endpoint_type,
                            fetch_mode=endpoint.fetch_mode,
                            scope_json=endpoint.scope_json,
                            priority=endpoint.priority,
                            enabled=endpoint.enabled,
                            endpoint_status=endpoint.endpoint_status,
                        )
                        for endpoint in endpoints_by_source.get(item.source_id, ())
                    ),
                )
                for item in items
            ],
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

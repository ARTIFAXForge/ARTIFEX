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
    DataSourceStatus,
    SourceType,
    TrustLevel,
)
from artifex.storage.postgres.data_sources import DataSourceRepository
from artifex.storage.postgres.source_discovery import (
    EndpointInput,
    SourceDiscoveryRepository,
)
from artifex.models.source_discovery import (
    CrawlRunType,
    CrawlTriggerType,
    EndpointType,
    FetchMode,
)
from artifex.ingestion.source_discovery.identity import (
    normalize_allowed_domains,
    validate_allowed_url,
)


class DataSourceAlreadyExistsError(Exception):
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
    endpoints: tuple[DataSourceEndpointResult, ...] = ()
    probe_run_id: str | None = None


@dataclass(frozen=True, slots=True)
class DataSourcePageResult:
    items: list[DataSourceResult]
    page: int
    page_size: int
    total: int
    has_next: bool


class DataSourceService:
    def __init__(
        self,
        repository: DataSourceRepository,
        session: AsyncSession,
        discovery_repository: SourceDiscoveryRepository | None = None,
    ) -> None:
        self._repository = repository
        self._session = session
        self._discovery_repository = discovery_repository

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
    ) -> DataSourceResult:
        """Create without owning rollback so a caller can compose one transaction."""

        allowed_domains = self._validated_domains(command)
        endpoint_inputs = self._endpoint_inputs(command, allowed_domains)
        enabled_endpoint_ids = tuple(
            endpoint.endpoint_id for endpoint in endpoint_inputs if endpoint.enabled
        )
        crawl_enabled = command.crawl_enabled or bool(enabled_endpoint_ids)
        if crawl_enabled and not enabled_endpoint_ids:
            raise ValueError("启用采集时必须至少配置一个已启用的 endpoint")
        item = DataSource(
            source_id=f"src_{uuid4().hex}",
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
                    endpoint_status="pending",
                )
                for endpoint in endpoint_inputs
            )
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
            normalized_url = validate_allowed_url(endpoint.url, allowed_domains)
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

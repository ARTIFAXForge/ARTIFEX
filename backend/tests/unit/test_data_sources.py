import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.data_sources import (
    create_data_source,
    list_data_sources,
)
from artifex.api.schemas.data_source import (
    CreateDataSourceRequest,
    UpdateDataSourceRequest,
)
from artifex.ingestion.data_source_service import (
    CreateDataSourceCommand,
    CreateDataSourceEndpointCommand,
    DataSourceAlreadyExistsError,
    DataSourcePageResult,
    DataSourceResult,
    DataSourceService,
    UpdateDataSourceCommand,
    UpdateDataSourceEndpointCommand,
)
from artifex.main import create_app
from artifex.models.data_source import DataSource, SourceType, TrustLevel
from artifex.models.job import Job, JobVersion
from artifex.models.source_discovery import (
    DataSourceEndpoint,
    EndpointType,
    FetchMode,
)
from artifex.storage.postgres.data_sources import (
    DataSourceRepository,
    SourceJobPartition,
)
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.source_discovery import SourceDiscoveryRepository


def make_data_source(**overrides: str) -> DataSource:
    values = {
        "source_id": "src_test_001",
        "name": "Example Jobs",
        "source_type": "job_board",
        "base_url": "https://example.com/",
        "license": "public",
        "trust_level": "medium",
        "description": "Test source",
        "status": "active",
        "allowed_domains": [],
        "crawl_enabled": False,
        "crawl_interval_seconds": 3600,
        "active_profile_id": None,
        "health_score": 1.0,
        "consecutive_failures": 0,
        "last_probe_at": None,
        "last_discovery_at": None,
        "last_success_at": None,
        "next_discovery_at": None,
    }
    values.update(overrides)
    return DataSource(**values)


def make_data_source_result(**overrides: str) -> DataSourceResult:
    item = make_data_source(**overrides)
    return DataSourceResult(
        source_id=item.source_id,
        name=item.name,
        source_type=item.source_type,
        base_url=item.base_url,
        license=item.license,
        trust_level=item.trust_level,
        description=item.description,
        status=item.status,
    )


def test_create_data_source_request_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        CreateDataSourceRequest.model_validate(
            {
                "name": "Example Jobs",
                "source_type": "job_board",
                "trust_level": "medium",
                "status": "active",
            }
        )


def test_update_data_source_request_requires_full_editable_shape() -> None:
    with pytest.raises(ValidationError, match="Field required"):
        UpdateDataSourceRequest.model_validate(
            {
                "name": "Example Jobs",
                "source_type": "job_board",
                "trust_level": "medium",
            }
        )


def test_service_creates_active_data_source() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=DataSourceRepository)
    repository.flush = AsyncMock()
    command = CreateDataSourceCommand(
        name="Example Jobs",
        source_type=SourceType.JOB_BOARD,
        base_url="https://example.com/",
        license="public",
        trust_level=TrustLevel.MEDIUM,
        description="Test source",
    )

    item = asyncio.run(DataSourceService(repository, session).create(command))

    assert item.source_id.startswith("src_")
    assert item.name == "Example Jobs"
    assert item.source_type == "job_board"
    assert item.base_url == "https://example.com/"
    assert item.status == "active"
    persisted = repository.add.call_args.args[0]
    assert isinstance(persisted, DataSource)
    assert persisted.source_id == item.source_id
    repository.flush.assert_awaited_once_with()


def test_service_creates_reserved_source_once_and_reuses_existing_identity() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=DataSourceRepository)
    repository.get_by_id = AsyncMock(return_value=None)
    repository.get_by_name_and_type = AsyncMock(return_value=None)
    repository.flush = AsyncMock()
    service = DataSourceService(repository, session)
    command = CreateDataSourceCommand(
        name="AI 新岗位发现",
        source_type=SourceType.MANUAL,
        base_url=None,
        license=None,
        trust_level=TrustLevel.MEDIUM,
        description="生成岗位专用来源",
    )

    created = asyncio.run(
        service.ensure_available_in_transaction(
            command,
            source_id="src_ai_job_discovery_reserved",
        )
    )

    assert created.source_id == "src_ai_job_discovery_reserved"
    persisted = repository.add.call_args.args[0]
    assert persisted.source_type == "manual"
    assert persisted.status == "active"

    repository.reset_mock()
    repository.get_by_id = AsyncMock(return_value=persisted)
    reused = asyncio.run(
        service.ensure_available_in_transaction(
            command,
            source_id="src_ai_job_discovery_reserved",
        )
    )

    assert reused.source_id == created.source_id
    repository.add.assert_not_called()


def test_service_unarchives_a_reserved_source_before_reuse() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=DataSourceRepository)
    source = make_data_source(
        source_id="src_ai_job_discovery_reserved",
        name="AI 新岗位发现",
        source_type="manual",
        status="archived",
    )
    repository.get_by_id = AsyncMock(return_value=source)
    service = DataSourceService(repository, session)
    service.unarchive = AsyncMock()
    command = CreateDataSourceCommand(
        name="AI 新岗位发现",
        source_type=SourceType.MANUAL,
        base_url=None,
        license=None,
        trust_level=TrustLevel.MEDIUM,
        description="生成岗位专用来源",
    )

    asyncio.run(
        service.ensure_available_in_transaction(
            command,
            source_id=source.source_id,
        )
    )

    service.unarchive.assert_awaited_once_with(source.source_id)


def test_service_queues_probe_for_enabled_endpoints_only() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=DataSourceRepository)
    repository.flush = AsyncMock()
    discovery = MagicMock(spec=SourceDiscoveryRepository)
    discovery.create_run = AsyncMock(
        return_value=SimpleNamespace(run_id="crawl_probe_1")
    )
    command = CreateDataSourceCommand(
        name="Example Crawl",
        source_type=SourceType.JOB_BOARD,
        base_url="https://jobs.example.com/",
        license="public",
        trust_level=TrustLevel.MEDIUM,
        description=None,
        allowed_domains=("example.com",),
        crawl_enabled=True,
        endpoints=(
            CreateDataSourceEndpointCommand(
                name="Open roles",
                url="https://jobs.example.com/openings",
                endpoint_type=EndpointType.LISTING,
                fetch_mode=FetchMode.BROWSER,
            ),
            CreateDataSourceEndpointCommand(
                name="Disabled archive",
                url="https://jobs.example.com/archive",
                enabled=False,
            ),
        ),
    )

    result = asyncio.run(
        DataSourceService(repository, session, discovery).create(command)
    )

    endpoint_inputs = discovery.add_endpoints.call_args.kwargs["endpoints"]
    enabled_ids = tuple(item.endpoint_id for item in endpoint_inputs if item.enabled)
    assert len(endpoint_inputs) == 2
    assert result.crawl_enabled is True
    assert result.status == "pending_probe"
    assert result.probe_run_id == "crawl_probe_1"
    assert discovery.create_run.await_args.kwargs["endpoint_ids"] == enabled_ids


def test_service_rejects_crawl_source_without_enabled_endpoint() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=DataSourceRepository)
    repository.flush = AsyncMock()
    discovery = MagicMock(spec=SourceDiscoveryRepository)
    command = CreateDataSourceCommand(
        name="Disabled Crawl",
        source_type=SourceType.JOB_BOARD,
        base_url="https://jobs.example.com/",
        license=None,
        trust_level=TrustLevel.MEDIUM,
        description=None,
        crawl_enabled=True,
        endpoints=(
            CreateDataSourceEndpointCommand(
                name="Disabled",
                url="https://jobs.example.com/archive",
                enabled=False,
            ),
        ),
    )

    with pytest.raises(ValueError, match="已启用的 endpoint"):
        asyncio.run(DataSourceService(repository, session, discovery).create(command))


def test_data_source_result_preserves_zero_health_score() -> None:
    result = DataSourceService._result(make_data_source(health_score=0))

    assert result.health_score == 0.0


def test_update_can_enable_existing_profile_without_reprobe() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=DataSourceRepository)
    repository.flush = AsyncMock()
    source = make_data_source(
        source_id="src_tencent",
        name="腾讯招聘",
        base_url="https://careers.tencent.com/home.html",
        allowed_domains=["careers.tencent.com"],
        crawl_enabled=False,
        active_profile_id="profile_tencent",
    )
    source.workspace_id = "ws_default"
    repository.get_by_id = AsyncMock(return_value=source)
    endpoint = DataSourceEndpoint(
        workspace_id="ws_default",
        endpoint_id="endpoint_tencent",
        source_id=source.source_id,
        name="岗位入口",
        url="https://careers.tencent.com/home.html",
        endpoint_type="auto",
        fetch_mode="auto",
        scope_json={},
        priority=100,
        enabled=True,
        endpoint_status="active",
    )
    discovery = MagicMock(spec=SourceDiscoveryRepository)
    discovery.list_endpoint_models_for_update = AsyncMock(
        side_effect=[(endpoint,), (endpoint,)]
    )
    discovery.create_run = AsyncMock()
    command = UpdateDataSourceCommand(
        name=source.name,
        source_type=SourceType.COMPANY_SITE,
        base_url=source.base_url,
        license=source.license,
        trust_level=TrustLevel.HIGH,
        description=source.description,
        allowed_domains=("careers.tencent.com",),
        crawl_enabled=True,
        crawl_interval_seconds=3600,
        endpoints=(
            UpdateDataSourceEndpointCommand(
                endpoint_id=endpoint.endpoint_id,
                name=endpoint.name,
                url=endpoint.url,
                endpoint_type=EndpointType.AUTO,
                fetch_mode=FetchMode.AUTO,
                scope_json={},
                priority=100,
                enabled=True,
            ),
        ),
    )

    result = asyncio.run(
        DataSourceService(repository, session, discovery).update(
            source.source_id,
            command,
        )
    )

    assert result.crawl_enabled is True
    assert result.status == "active"
    assert result.active_profile_id == "profile_tencent"
    discovery.create_run.assert_not_awaited()


def test_update_rolls_back_cross_field_validation_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()
    repository = MagicMock(spec=DataSourceRepository)
    service = DataSourceService(repository, session)
    monkeypatch.setattr(
        service,
        "update_in_transaction",
        AsyncMock(side_effect=ValueError("invalid replacement")),
    )
    command = UpdateDataSourceCommand(
        name="Example Jobs",
        source_type=SourceType.JOB_BOARD,
        base_url=None,
        license=None,
        trust_level=TrustLevel.MEDIUM,
        description=None,
        allowed_domains=(),
        crawl_enabled=False,
        crawl_interval_seconds=3600,
        endpoints=(),
    )

    with pytest.raises(ValueError, match="invalid replacement"):
        asyncio.run(service.update("src_test_001", command))

    session.rollback.assert_awaited_once_with()


def test_archive_and_unarchive_restore_original_job_state() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=DataSourceRepository)
    repository.flush = AsyncMock()
    repository.delete_job_archive_states = AsyncMock()
    source = make_data_source(source_id="src_archive")
    source.workspace_id = "ws_default"
    repository.get_by_id = AsyncMock(return_value=source)
    repository.partition_source_jobs = AsyncMock(
        return_value=SourceJobPartition(("job_1",), ("job_shared",))
    )
    job = Job(
        workspace_id="ws_default",
        job_id="job_1",
        job_number="JOB-000001",
        identity_type="source_posting",
        normalized_name="测试岗位",
        field="software_development",
        level="intern",
        status="published",
        current_version=1,
        published_version=1,
    )
    version = JobVersion(
        workspace_id="ws_default",
        job_version_id="jobv_1",
        job_id=job.job_id,
        version=1,
        job_name="测试岗位",
        definition="测试",
        confidence=1,
        review_status="published",
    )
    repository.list_current_jobs_for_update = AsyncMock(return_value=[(job, version)])
    repository.list_job_archive_states_for_update = AsyncMock(return_value=[])
    discovery = MagicMock(spec=SourceDiscoveryRepository)
    discovery.suspend_source_work = AsyncMock(return_value=(1, 2))
    outbox = MagicMock(spec=OutboxRepository)
    service = DataSourceService(
        repository,
        session,
        discovery,
        outbox,
    )

    archived = asyncio.run(service.archive(source.source_id))

    assert archived.status == "archived"
    assert archived.affected_job_count == 1
    assert archived.shared_job_count == 1
    assert job.status == "archived"
    assert version.review_status == "archived"
    state = repository.add_job_archive_state.call_args.args[0]
    assert state.job_status == "published"
    outbox.enqueue_job_archived.assert_called_once_with(
        job_id=job.job_id,
        job_version_id=version.job_version_id,
    )

    repository.list_job_archive_states_for_update = AsyncMock(return_value=[state])
    repository.list_current_jobs_for_update = AsyncMock(return_value=[(job, version)])
    restored = asyncio.run(service.unarchive(source.source_id))

    assert restored.status == "active"
    assert restored.affected_job_count == 1
    assert job.status == "published"
    assert job.published_version == 1
    assert version.review_status == "published"
    outbox.enqueue_job_published.assert_called_once_with(
        job_id=job.job_id,
        job_version_id=version.job_version_id,
    )


def test_service_translates_duplicate_constraint_and_rolls_back() -> None:
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()
    repository = MagicMock(spec=DataSourceRepository)
    repository.flush = AsyncMock(
        side_effect=IntegrityError("INSERT", {}, Exception("duplicate"))
    )
    command = CreateDataSourceCommand(
        name="Example Jobs",
        source_type=SourceType.JOB_BOARD,
        base_url=None,
        license=None,
        trust_level=TrustLevel.MEDIUM,
        description=None,
    )

    with pytest.raises(DataSourceAlreadyExistsError):
        asyncio.run(DataSourceService(repository, session).create(command))

    session.rollback.assert_awaited_once_with()


def test_repository_lists_filtered_page_and_total() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=3)
    scalar_result = MagicMock()
    scalar_result.all.return_value = [make_data_source()]
    session.scalars = AsyncMock(return_value=scalar_result)

    items, total = asyncio.run(
        DataSourceRepository(session).list(
            page=2,
            page_size=1,
            source_type=SourceType.JOB_BOARD,
        )
    )

    assert items[0].source_id == "src_test_001"
    assert total == 3
    count_query = session.scalar.await_args.args[0]
    page_query = session.scalars.await_args.args[0]
    assert "data_sources.source_type" in str(count_query)
    assert page_query._offset_clause.value == 1
    assert page_query._limit_clause.value == 1


def test_repository_data_source_name_search_escapes_literal_wildcards() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=0)
    scalar_result = MagicMock()
    scalar_result.all.return_value = []
    session.scalars = AsyncMock(return_value=scalar_result)

    items, total = asyncio.run(
        DataSourceRepository(session).list(
            page=1,
            page_size=5,
            keyword="校园%_",
        )
    )

    assert items == []
    assert total == 0
    statement = session.scalars.await_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    assert "data_sources.name ILIKE" in str(compiled)
    assert "%校园\\%\\_%" in {str(value) for value in compiled.params.values()}


def test_list_endpoint_returns_contract_pagination() -> None:
    service = MagicMock(spec=DataSourceService)
    service.list = AsyncMock(
        return_value=DataSourcePageResult(
            items=[
                make_data_source_result(),
                make_data_source_result(source_id="src_test_002"),
            ],
            page=1,
            page_size=2,
            total=3,
            has_next=True,
        )
    )

    result = asyncio.run(
        list_data_sources(
            service=service,
            page=1,
            page_size=2,
            source_type=SourceType.JOB_BOARD,
        )
    )

    assert result["success"] is True
    assert result["data"]["total"] == 3
    assert result["data"]["has_next"] is True
    assert [item["source_id"] for item in result["data"]["items"]] == [
        "src_test_001",
        "src_test_002",
    ]


def test_create_endpoint_returns_created_data_source() -> None:
    service = MagicMock(spec=DataSourceService)
    service.create = AsyncMock(return_value=make_data_source_result())
    payload = CreateDataSourceRequest(
        name="Example Jobs",
        source_type="job_board",
        trust_level="medium",
    )

    result = asyncio.run(create_data_source(payload, service))

    assert not isinstance(result, JSONResponse)
    assert result["success"] is True
    assert result["data"] == {
        "source_id": "src_test_001",
        "name": "Example Jobs",
        "source_type": "job_board",
        "base_url": "https://example.com/",
        "license": "public",
        "trust_level": "medium",
        "description": "Test source",
        "status": "active",
        "allowed_domains": [],
        "crawl_enabled": False,
        "crawl_interval_seconds": 3600,
        "active_profile_id": None,
        "health_score": 1.0,
        "consecutive_failures": 0,
        "last_probe_at": None,
        "last_discovery_at": None,
        "last_success_at": None,
        "next_discovery_at": None,
        "archived_at": None,
        "endpoints": [],
        "probe_run_id": None,
    }


def test_create_endpoint_rejects_duplicate_data_source() -> None:
    service = MagicMock(spec=DataSourceService)
    service.create = AsyncMock(side_effect=DataSourceAlreadyExistsError())
    payload = CreateDataSourceRequest(
        name="Example Jobs",
        source_type="job_board",
        trust_level="medium",
    )

    result = asyncio.run(create_data_source(payload, service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 409
    assert json.loads(result.body)["error"]["code"] == "DATA_SOURCE_ALREADY_EXISTS"


def test_unauthenticated_create_is_rejected_before_validation() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/data-sources",
        json={
            "name": "",
            "source_type": "unknown",
            "trust_level": "medium",
        },
    )

    assert response.status_code == 401
    body = response.json()
    assert body["success"] is False
    assert body["data"] is None
    assert body["error"]["code"] == "HTTP_401"


def test_local_dev_auto_login_reaches_request_validation_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ARTIFEX_ENV", "development")
    monkeypatch.setenv("ARTIFEX_AUTH_MODE", "dev_auto_login")
    monkeypatch.setenv("ARTIFEX_AUTH_DEV_WORKSPACE_ID", "ws_default")
    monkeypatch.setenv("ARTIFEX_AUTH_DEV_ORGANIZATION_ID", "org_default")
    client = TestClient(
        create_app(),
        client=("127.0.0.1", 50000),
    )

    response = client.post(
        "/api/v1/data-sources",
        json={
            "name": "",
            "source_type": "unknown",
            "trust_level": "medium",
        },
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_unauthenticated_list_is_rejected_before_validation() -> None:
    client = TestClient(create_app())

    response = client.get("/api/v1/data-sources?page=0&page_size=101")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "HTTP_401"


def test_openapi_declares_data_source_response_models() -> None:
    schema = create_app().openapi()
    operations = schema["paths"]["/api/v1/data-sources"]

    assert operations["get"]["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/DataSourceListResponse"}
    assert operations["post"]["responses"]["201"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/DataSourceResponse"}
    item_operations = schema["paths"]["/api/v1/data-sources/{source_id}"]
    assert item_operations["put"]["operationId"] == "updateDataSource"
    assert item_operations["delete"]["responses"]["204"]["description"]
    assert (
        schema["paths"]["/api/v1/data-sources/{source_id}/archive"]["post"][
            "operationId"
        ]
        == "archiveDataSource"
    )


def test_openapi_documents_validation_as_400_instead_of_422() -> None:
    schema = create_app().openapi()
    operations = schema["paths"]["/api/v1/data-sources"]

    for method in ("get", "post"):
        responses = operations[method]["responses"]
        assert "422" not in responses
        assert responses["400"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ErrorResponse"
        }

    assert "HTTPValidationError" not in schema["components"]["schemas"]
    assert "ValidationError" not in schema["components"]["schemas"]

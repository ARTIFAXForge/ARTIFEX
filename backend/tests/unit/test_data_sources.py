import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.data_sources import (
    create_data_source,
    list_data_sources,
)
from artifex.api.schemas.data_source import CreateDataSourceRequest
from artifex.ingestion.data_source_service import (
    CreateDataSourceCommand,
    DataSourceAlreadyExistsError,
    DataSourcePageResult,
    DataSourceResult,
    DataSourceService,
)
from artifex.main import create_app
from artifex.models.data_source import DataSource, SourceType, TrustLevel
from artifex.storage.postgres.data_sources import DataSourceRepository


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
    }


def test_create_endpoint_rejects_duplicate_data_source() -> None:
    service = MagicMock(spec=DataSourceService)
    service.create = AsyncMock(
        side_effect=DataSourceAlreadyExistsError()
    )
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

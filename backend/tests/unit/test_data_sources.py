import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.data_sources import (
    create_data_source,
    list_data_sources,
)
from artifex.api.schemas.data_source import CreateDataSourceRequest
from artifex.main import create_app
from artifex.models.data_source import DataSource, SourceType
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


def test_repository_creates_active_data_source() -> None:
    session = MagicMock(spec=AsyncSession)
    session.flush = AsyncMock()
    payload = CreateDataSourceRequest(
        name="  Example Jobs  ",
        source_type="job_board",
        base_url="https://example.com",
        license="public",
        trust_level="medium",
        description="Test source",
    )

    item = asyncio.run(DataSourceRepository(session).create(payload))

    assert item.source_id.startswith("src_")
    assert item.name == "Example Jobs"
    assert item.source_type == "job_board"
    assert item.base_url == "https://example.com/"
    assert item.status == "active"
    session.add.assert_called_once_with(item)
    session.flush.assert_awaited_once_with()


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
    repository = MagicMock()
    repository.list = AsyncMock(
        return_value=([make_data_source(), make_data_source(source_id="src_test_002")], 3)
    )

    with patch(
        "artifex.api.routers.data_sources.DataSourceRepository",
        return_value=repository,
    ):
        result = asyncio.run(
            list_data_sources(
                session=MagicMock(spec=AsyncSession),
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
    repository = MagicMock()
    repository.create = AsyncMock(return_value=make_data_source())
    payload = CreateDataSourceRequest(
        name="Example Jobs",
        source_type="job_board",
        trust_level="medium",
    )

    with patch(
        "artifex.api.routers.data_sources.DataSourceRepository",
        return_value=repository,
    ):
        result = asyncio.run(
            create_data_source(payload, MagicMock(spec=AsyncSession))
        )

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
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()
    repository = MagicMock()
    repository.create = AsyncMock(
        side_effect=IntegrityError("INSERT", {}, Exception("duplicate"))
    )
    payload = CreateDataSourceRequest(
        name="Example Jobs",
        source_type="job_board",
        trust_level="medium",
    )

    with patch(
        "artifex.api.routers.data_sources.DataSourceRepository",
        return_value=repository,
    ):
        result = asyncio.run(create_data_source(payload, session))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 409
    assert json.loads(result.body)["error"]["code"] == "DATA_SOURCE_ALREADY_EXISTS"
    session.rollback.assert_awaited_once_with()


def test_invalid_create_request_uses_contract_error_envelope() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/data-sources",
        json={
            "name": "",
            "source_type": "unknown",
            "trust_level": "medium",
        },
    )

    assert response.status_code == 400
    body = response.json()
    assert body["success"] is False
    assert body["data"] is None
    assert body["error"]["code"] == "VALIDATION_ERROR"
    fields = {detail["field"] for detail in body["error"]["details"]}
    assert fields == {"name", "source_type"}


def test_invalid_list_pagination_uses_contract_error_envelope() -> None:
    client = TestClient(create_app())

    response = client.get("/api/v1/data-sources?page=0&page_size=101")

    assert response.status_code == 400
    fields = {detail["field"] for detail in response.json()["error"]["details"]}
    assert fields == {"page", "page_size"}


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

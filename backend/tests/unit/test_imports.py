import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.imports import get_import_task, import_job_postings
from artifex.api.schemas.data_source import ImportJobPostingsRequest
from artifex.main import create_app
from artifex.models.data_source import DataSource
from artifex.models.import_task import ImportTask, ImportTaskItem, RawJobPosting
from artifex.storage.postgres.import_tasks import (
    ImportTaskRepository,
    SourceNotFoundError,
)


def import_payload() -> ImportJobPostingsRequest:
    return ImportJobPostingsRequest(
        source_id="src_test_001",
        items=[
            {
                "external_id": "job_new",
                "title": "AI Engineer",
                "company": "Example",
                "raw_text": "Build reliable AI systems.",
                "url": "https://example.com/jobs/1",
            },
            {
                "external_id": "job_existing",
                "title": "Data Engineer",
                "raw_text": "Build data pipelines.",
            },
            {
                "external_id": "job_new",
                "title": "Repeated AI Engineer",
                "raw_text": "Duplicate in the same request.",
            },
        ],
    )


def make_import_task(**overrides: object) -> ImportTask:
    now = datetime.now(UTC)
    values = {
        "task_id": "task_import_001",
        "source_id": "src_test_001",
        "status": "pending",
        "accepted_count": 1,
        "rejected_count": 2,
        "processed_count": 0,
        "failed_count": 0,
        "progress": Decimal("0"),
        "message": "岗位数据已接收，等待处理",
        "created_at": now,
        "updated_at": now,
    }
    values.update(overrides)
    return ImportTask(**values)


def test_repository_creates_import_task_and_rejects_duplicates() -> None:
    session = MagicMock(spec=AsyncSession)
    session.get = AsyncMock(return_value=DataSource(source_id="src_test_001"))
    existing_result = MagicMock()
    existing_result.all.return_value = ["job_existing"]
    session.scalars = AsyncMock(return_value=existing_result)
    session.flush = AsyncMock()

    task = asyncio.run(
        ImportTaskRepository(session).create_job_postings_import(import_payload())
    )

    assert task.task_id.startswith("task_import_")
    assert task.status == "pending"
    assert task.accepted_count == 1
    assert task.rejected_count == 2
    records = session.add_all.call_args.args[0]
    raw_postings = [record for record in records if isinstance(record, RawJobPosting)]
    task_items = [record for record in records if isinstance(record, ImportTaskItem)]
    assert len(raw_postings) == 1
    assert raw_postings[0].external_id == "job_new"
    assert len(raw_postings[0].content_hash) == 64
    assert {item.status for item in task_items} == {"accepted", "rejected"}
    session.flush.assert_awaited_once_with()


def test_repository_rejects_unknown_data_source() -> None:
    session = MagicMock(spec=AsyncSession)
    session.get = AsyncMock(return_value=None)

    with pytest.raises(SourceNotFoundError):
        asyncio.run(
            ImportTaskRepository(session).create_job_postings_import(import_payload())
        )

    session.add.assert_not_called()


def test_import_endpoint_returns_accepted_task() -> None:
    repository = MagicMock()
    repository.create_job_postings_import = AsyncMock(return_value=make_import_task())

    with patch(
        "artifex.api.routers.imports.ImportTaskRepository", return_value=repository
    ):
        result = asyncio.run(
            import_job_postings(import_payload(), MagicMock(spec=AsyncSession))
        )

    assert result["success"] is True
    assert result["data"] == {
        "task_id": "task_import_001",
        "status": "pending",
        "accepted_count": 1,
        "rejected_count": 2,
    }


def test_import_endpoint_returns_404_for_unknown_source() -> None:
    repository = MagicMock()
    repository.create_job_postings_import = AsyncMock(
        side_effect=SourceNotFoundError("src_missing")
    )

    with patch(
        "artifex.api.routers.imports.ImportTaskRepository", return_value=repository
    ):
        result = asyncio.run(
            import_job_postings(import_payload(), MagicMock(spec=AsyncSession))
        )

    assert isinstance(result, JSONResponse)
    assert result.status_code == 404
    assert json.loads(result.body)["error"]["code"] == "DATA_SOURCE_NOT_FOUND"


def test_get_import_task_returns_contract_task() -> None:
    repository = MagicMock()
    repository.get = AsyncMock(return_value=make_import_task())

    with patch(
        "artifex.api.routers.imports.ImportTaskRepository", return_value=repository
    ):
        result = asyncio.run(
            get_import_task("task_import_001", MagicMock(spec=AsyncSession))
        )

    assert result["success"] is True
    assert result["data"]["task_id"] == "task_import_001"
    assert result["data"]["task_type"] == "import_job_postings"
    assert result["data"]["progress"] == 0.0
    assert result["data"]["result"] == {
        "accepted_count": 1,
        "rejected_count": 2,
        "processed_count": 0,
        "failed_count": 0,
    }


def test_get_import_task_returns_404_when_missing() -> None:
    repository = MagicMock()
    repository.get = AsyncMock(return_value=None)

    with patch(
        "artifex.api.routers.imports.ImportTaskRepository", return_value=repository
    ):
        result = asyncio.run(
            get_import_task("task_missing", MagicMock(spec=AsyncSession))
        )

    assert isinstance(result, JSONResponse)
    assert result.status_code == 404
    assert json.loads(result.body)["error"]["code"] == "IMPORT_TASK_NOT_FOUND"


def test_import_request_validation_uses_400_error_envelope() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/imports/job-postings",
        json={"source_id": "src_test_001", "items": []},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert response.json()["error"]["details"][0]["field"] == "items"


def test_import_openapi_matches_contract_response_models() -> None:
    schema = create_app().openapi()
    create_operation = schema["paths"]["/api/v1/imports/job-postings"]["post"]
    get_operation = schema["paths"]["/api/v1/imports/{task_id}"]["get"]

    assert create_operation["responses"]["202"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ImportTaskAcceptedResponse"}
    assert get_operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/TaskResponse"}
    assert "422" not in create_operation["responses"]
    assert "422" not in get_operation["responses"]

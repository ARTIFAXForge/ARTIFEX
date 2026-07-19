from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
import yaml

from artifex.api.routers.jobs import publish_job
from artifex.api.schemas.job import PublishJobRequest
from artifex.main import create_app
from artifex.models.job import Job, JobVersion
from artifex.ontology.job_publication import (
    JobPublicationConflictError,
    JobPublicationService,
    PublishJobCommand,
    PublishJobResult,
)
from artifex.storage.postgres.job_publication import JobPublicationRepository


ROOT = Path(__file__).resolve().parents[3]


def make_job() -> Job:
    return Job(
        job_id="job_001",
        normalized_name="机器学习工程师",
        field="artificial_intelligence",
        level="senior",
        status="draft",
        current_version=2,
    )


def make_version(*, status: str = "needs_review", version: int = 2) -> JobVersion:
    return JobVersion(
        job_version_id=f"jobv_{version:03d}",
        job_id="job_001",
        version=version,
        job_name="机器学习工程师",
        definition="负责机器学习系统研发。",
        confidence=0.9,
        review_status=status,
    )


def command(*, version: int = 2) -> PublishJobCommand:
    return PublishJobCommand(
        job_id="job_001",
        version=version,
        reviewer="reviewer@example.com",
        review_note="证据完整，可以发布",
    )


def test_publication_updates_postgres_and_enqueues_outbox_before_commit() -> None:
    job = make_job()
    version = make_version()
    repository = MagicMock()
    repository.get_job_for_update = AsyncMock(return_value=job)
    repository.get_version_for_update = AsyncMock(return_value=version)
    repository.archive_other_published_versions = AsyncMock()
    repository.flush = AsyncMock()
    outbox_repository = MagicMock()

    result = asyncio.run(
        JobPublicationService(repository, outbox_repository).publish(command())
    )

    assert result.job_id == "job_001"
    assert result.status == "published"
    assert result.published_version == 2
    assert job.status == "published"
    assert version.review_status == "published"
    assert version.reviewer == "reviewer@example.com"
    assert version.published_at is not None
    repository.archive_other_published_versions.assert_awaited_once_with(
        job_id="job_001",
        published_job_version_id="jobv_002",
    )
    outbox_repository.enqueue_job_published.assert_called_once_with("jobv_002")
    repository.flush.assert_awaited_once_with()
    repository.commit.assert_not_called()


def test_publication_is_idempotent_for_an_already_published_version() -> None:
    job = make_job()
    job.status = "published"
    version = make_version(status="published")
    repository = MagicMock()
    repository.get_job_for_update = AsyncMock(return_value=job)
    repository.get_version_for_update = AsyncMock(return_value=version)
    outbox_repository = MagicMock()

    result = asyncio.run(
        JobPublicationService(repository, outbox_repository).publish(command())
    )

    assert result.status == "published"
    outbox_repository.enqueue_job_published.assert_not_called()


def test_publication_rejects_a_non_current_or_rejected_version() -> None:
    job = make_job()
    repository = MagicMock()
    repository.get_job_for_update = AsyncMock(return_value=job)
    repository.get_version_for_update = AsyncMock(return_value=make_version(version=1))
    service = JobPublicationService(repository, MagicMock())

    with pytest.raises(JobPublicationConflictError, match="最新版本"):
        asyncio.run(service.publish(command(version=1)))

    repository.get_version_for_update = AsyncMock(
        return_value=make_version(status="rejected")
    )
    with pytest.raises(JobPublicationConflictError, match="不能发布"):
        asyncio.run(service.publish(command()))


def test_publication_repository_archives_prior_published_versions() -> None:
    session = MagicMock()
    session.execute = AsyncMock()

    asyncio.run(
        JobPublicationRepository(session).archive_other_published_versions(
            job_id="job_001",
            published_job_version_id="jobv_002",
        )
    )

    statement = session.execute.await_args.args[0]
    compiled = " ".join(
        str(statement.compile(compile_kwargs={"literal_binds": True})).split()
    )
    assert "UPDATE job_versions SET review_status='archived'" in compiled
    assert "job_versions.job_id = 'job_001'" in compiled
    assert "job_versions.job_version_id != 'jobv_002'" in compiled
    assert "job_versions.review_status = 'published'" in compiled


def test_publish_endpoint_returns_contract_response() -> None:
    service = MagicMock(spec=JobPublicationService)
    service.publish = AsyncMock(
        return_value=PublishJobResult(
            job_id="job_001",
            status="published",
            published_version=2,
        )
    )

    response = asyncio.run(
        publish_job(
            "job_001",
            PublishJobRequest(
                version=2,
                reviewer="reviewer@example.com",
                review_note="可以发布",
            ),
            service,
        )
    )

    assert response["success"] is True
    assert response["data"] == {
        "job_id": "job_001",
        "status": "published",
        "published_version": 2,
    }
    service.publish.assert_awaited_once_with(
        PublishJobCommand(
            job_id="job_001",
            version=2,
            reviewer="reviewer@example.com",
            review_note="可以发布",
        )
    )


def test_publish_endpoint_maps_conflicts_and_validation_to_contract_errors() -> None:
    service = MagicMock(spec=JobPublicationService)
    service.publish = AsyncMock(
        side_effect=JobPublicationConflictError(
            "只能发布岗位当前的最新版本"
        )
    )

    response = asyncio.run(
        publish_job(
            "job_001",
            PublishJobRequest(version=2, reviewer="reviewer@example.com"),
            service,
        )
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    assert json.loads(response.body)["error"]["code"] == (
        "JOB_PUBLICATION_CONFLICT"
    )

    invalid = TestClient(create_app()).post(
        "/api/v1/jobs/job_001/publish",
        json={"version": 0, "reviewer": ""},
    )
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "VALIDATION_ERROR"


def test_publish_openapi_keeps_static_and_runtime_contract_aligned() -> None:
    runtime = create_app().openapi()["paths"]["/api/v1/jobs/{job_id}/publish"][
        "post"
    ]
    static = yaml.safe_load(
        (ROOT / "contracts/api/openapi.yaml").read_text(encoding="utf-8")
    )["paths"]["/jobs/{job_id}/publish"]["post"]

    assert runtime["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/PublishJobResponse"}
    assert runtime["operationId"] == static["operationId"] == "publishJob"
    assert set(runtime["responses"]) == {"200", "400", "404", "409"}
    assert set(static["responses"]) == {"200", "400", "404", "409"}

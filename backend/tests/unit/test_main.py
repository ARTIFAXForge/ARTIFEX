import asyncio
import re
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import Response
from fastapi.testclient import TestClient

from artifex.api.routers.health import dependency_health_check
from artifex.core.health import HealthCheckService
from artifex.graph.sync_worker import GraphSyncWorker
from artifex.ingestion.import_worker import ImportWorker
from artifex.ingestion.resume_worker import ResumeWorker
from artifex.ontology.skill_resolution_worker import SkillResolutionWorker
from artifex.main import create_app, lifespan


REQUEST_ID_PATTERN = re.compile(r"^req_[0-9a-f]{32}$")


def assert_response_meta(meta: object) -> None:
    assert isinstance(meta, dict)
    assert REQUEST_ID_PATTERN.fullmatch(str(meta["request_id"]))
    datetime.fromisoformat(str(meta["timestamp"]))


def test_health_endpoint_matches_api_contract() -> None:
    client = TestClient(create_app())

    response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "success": True,
        "data": {"status": "ok", "service": "artifex-api", "version": "0.1.0"},
        "error": None,
        "meta": body["meta"],
    }
    assert_response_meta(body["meta"])


def test_dependency_health_endpoint_matches_api_contract() -> None:
    service = MagicMock(spec=HealthCheckService)
    service.check_dependencies = AsyncMock(
        return_value={
            "status": "ok",
            "dependencies": {
                "postgres": {"status": "ok", "latency_ms": 8},
                "neo4j": {"status": "ok", "latency_ms": 12},
                "vector_store": {
                    "status": "ok",
                    "latency_ms": 3,
                    "collections": 0,
                    "transport": "http",
                },
                "llm": {
                    "status": "ok",
                    "latency_ms": 800,
                    "model": "example-model",
                },
            },
        }
    )
    response = Response()

    body = asyncio.run(dependency_health_check(response, service))

    assert response.status_code == 200
    assert body == {
        "success": True,
        "data": {
            "status": "ok",
            "dependencies": {
                "postgres": {"status": "ok", "latency_ms": 8},
                "neo4j": {"status": "ok", "latency_ms": 12},
                "vector_store": {
                    "status": "ok",
                    "latency_ms": 3,
                    "collections": 0,
                    "transport": "http",
                },
                "llm": {
                    "status": "ok",
                    "latency_ms": 800,
                    "model": "example-model",
                },
            },
        },
        "error": None,
        "meta": body["meta"],
    }
    assert_response_meta(body["meta"])
    service.check_dependencies.assert_awaited_once_with()


def test_dependency_health_endpoint_returns_503_when_unhealthy() -> None:
    service = MagicMock(spec=HealthCheckService)
    service.check_dependencies = AsyncMock(
        return_value={
            "status": "unhealthy",
            "dependencies": {
                "postgres": {
                    "status": "error",
                    "latency_ms": 5,
                    "error": "ConnectionError",
                }
            },
        }
    )
    response = Response()

    body = asyncio.run(dependency_health_check(response, service))

    assert response.status_code == 503
    assert body["data"]["status"] == "unhealthy"
    assert body["data"]["dependencies"]["postgres"]["status"] == "error"


def test_unknown_route_uses_common_error_envelope_and_request_id() -> None:
    client = TestClient(create_app())

    response = client.get(
        "/api/v1/missing",
        headers={"X-Request-ID": "review_request_123"},
    )

    assert response.status_code == 404
    assert response.headers["X-Request-ID"] == "review_request_123"
    assert response.json() == {
        "success": False,
        "data": None,
        "error": {
            "code": "HTTP_404",
            "message": "Not Found",
        },
        "meta": {
            "request_id": "review_request_123",
            "timestamp": response.json()["meta"]["timestamp"],
        },
    }


def test_unhandled_error_preserves_request_id_in_header_and_body() -> None:
    app = create_app()

    @app.get("/__test/boom")
    async def boom() -> None:
        raise RuntimeError("boom")

    client = TestClient(app, raise_server_exceptions=False)

    response = client.get(
        "/__test/boom",
        headers={"X-Request-ID": "review_request_500"},
    )

    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "review_request_500"
    assert response.json()["error"] == {
        "code": "INTERNAL_ERROR",
        "message": "服务器内部错误，请稍后重试",
    }
    assert response.json()["meta"]["request_id"] == "review_request_500"


def test_lifespan_starts_and_stops_background_workers() -> None:
    health_service = MagicMock(spec=HealthCheckService)
    health_service.check_dependencies = AsyncMock(
        return_value={
            "status": "ok",
            "dependencies": {
                "postgres": {"status": "ok", "latency_ms": 1},
                "neo4j": {"status": "ok", "latency_ms": 1},
                "vector_store": {
                    "status": "ok",
                    "latency_ms": 1,
                    "collections": 0,
                    "transport": "http",
                },
                "llm": {"status": "ok", "latency_ms": 1},
            },
        }
    )
    import_worker = MagicMock(spec=ImportWorker)
    import_worker.run = AsyncMock()
    skill_resolution_worker = MagicMock(spec=SkillResolutionWorker)
    skill_resolution_worker.run = AsyncMock()
    graph_sync_worker = MagicMock(spec=GraphSyncWorker)
    graph_sync_worker.run = AsyncMock()
    resume_worker = MagicMock(spec=ResumeWorker)
    resume_worker.run = AsyncMock()
    container = MagicMock()
    container.get = AsyncMock(
        side_effect=[
            health_service,
            import_worker,
            skill_resolution_worker,
            graph_sync_worker,
            resume_worker,
        ]
    )
    container.close = AsyncMock()
    app = MagicMock()
    app.state.dishka_container = container

    async def run_lifespan() -> None:
        async with lifespan(app):
            await asyncio.sleep(0)

    with patch(
        "artifex.main.logger.complete",
        new_callable=AsyncMock,
    ) as complete:
        asyncio.run(run_lifespan())

    import_worker.run.assert_awaited_once_with()
    import_worker.stop.assert_called_once_with()
    skill_resolution_worker.run.assert_awaited_once_with()
    skill_resolution_worker.stop.assert_called_once_with()
    graph_sync_worker.run.assert_awaited_once_with()
    graph_sync_worker.stop.assert_called_once_with()
    resume_worker.run.assert_awaited_once_with()
    resume_worker.stop.assert_called_once_with()
    container.close.assert_awaited_once_with()
    complete.assert_awaited_once_with()


def test_generated_openapi_uses_versioned_api_paths() -> None:
    client = TestClient(create_app())

    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert sorted(response.json()["paths"]) == [
        "/api/v1/audit-logs",
        "/api/v1/data-sources",
        "/api/v1/fields",
        "/api/v1/fields/{code}",
        "/api/v1/graphs/fields/{field}",
        "/api/v1/graphs/jobs/{job_id}",
        "/api/v1/graphs/snapshots",
        "/api/v1/graphs/snapshots/{snapshot_id}/export",
        "/api/v1/health",
        "/api/v1/health/dependencies",
        "/api/v1/imports",
        "/api/v1/imports/job-postings",
        "/api/v1/imports/{task_id}",
        "/api/v1/imports/{task_id}/items",
        "/api/v1/imports/{task_id}/rerun",
        "/api/v1/imports/{task_id}/retry-failed",
        "/api/v1/jobs",
        "/api/v1/jobs/{job_id}",
        "/api/v1/resume-skill-candidates",
        "/api/v1/resume-skill-candidates/{candidate_id}/approve",
        "/api/v1/resume-skill-candidates/{candidate_id}/reject",
        "/api/v1/resumes/parse",
        "/api/v1/resumes/{resume_id}",
        "/api/v1/review-items",
        "/api/v1/review-items/{resource_type}/{resource_id}/transitions",
        "/api/v1/skills",
        "/api/v1/skills/merge",
    ]
    dependency_responses = response.json()["paths"]["/api/v1/health/dependencies"][
        "get"
    ]["responses"]
    assert set(dependency_responses) == {"200", "503"}

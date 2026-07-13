import asyncio
import re
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

from fastapi import Response
from fastapi.testclient import TestClient

from artifex.api.routers.health import dependency_health_check
from artifex.core.health import HealthCheckService
from artifex.main import create_app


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
                    "status": "not_configured",
                    "latency_ms": None,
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
            "postgres": {"status": "ok", "latency_ms": 8},
            "neo4j": {"status": "ok", "latency_ms": 12},
            "vector_store": {
                "status": "not_configured",
                "latency_ms": None,
            },
            "llm": {
                "status": "ok",
                "latency_ms": 800,
                "model": "example-model",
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
    assert body["data"]["postgres"]["status"] == "error"


def test_generated_openapi_uses_versioned_api_paths() -> None:
    client = TestClient(create_app())

    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert sorted(response.json()["paths"]) == [
        "/api/v1/data-sources",
        "/api/v1/health",
        "/api/v1/health/dependencies",
        "/api/v1/imports",
        "/api/v1/imports/job-postings",
        "/api/v1/imports/{task_id}",
    ]

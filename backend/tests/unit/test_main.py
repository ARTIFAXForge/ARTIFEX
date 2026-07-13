import re
from datetime import datetime

from fastapi.testclient import TestClient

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
    client = TestClient(create_app())

    response = client.get("/api/v1/health/dependencies")

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "success": True,
        "data": {
            "postgres": {"status": "unknown", "latency_ms": None},
            "neo4j": {"status": "unknown", "latency_ms": None},
            "vector_store": {"status": "unknown", "latency_ms": None},
            "llm": {"status": "unknown", "latency_ms": None},
        },
        "error": None,
        "meta": body["meta"],
    }
    assert_response_meta(body["meta"])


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

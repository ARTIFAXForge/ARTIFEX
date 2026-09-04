import asyncio
import logging
import re
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import Response
from fastapi.testclient import TestClient

from artifex.api.errors import ApiException
from artifex.api.routers.health import dependency_health_check
from artifex.agent.checkpoint_postgres import AgentCheckpointSaverResource
from artifex.agent.control import AgentRuntimeReadiness
from artifex.agent.worker import AgentWorker
from artifex.core.health import HealthCheckService
from artifex.core.logging import redact_log_message
from artifex.core.settings import Settings
from artifex.graph.projection_worker import GraphProjectionWorker
from artifex.graph.sync_worker import GraphSyncWorker
from artifex.identity.bootstrap import (
    BootstrapCredentials,
    BootstrapCredentialsLogHandler,
    OwnerBootstrapService,
)
from artifex.evaluation.acceptance.worker import EvaluationAcceptanceWorker
from artifex.ingestion.import_worker import ImportWorker
from artifex.ingestion.job_quality_worker import JobQualityScoringWorker
from artifex.ingestion.resume_worker import ResumeWorker
from artifex.ingestion.source_discovery.worker import SourceDiscoveryWorker
from artifex.ingestion.status_refresh_worker import StatusRefreshWorker
from artifex.ontology.skill_resolution_worker import SkillResolutionWorker
from artifex.main import _await_worker_shutdown, create_app, lifespan


REQUEST_ID_PATTERN = re.compile(r"^req_[0-9a-f]{32}$")


def test_failed_worker_task_is_observed_without_aborting_cleanup() -> None:
    async def exercise() -> None:
        async def fail() -> None:
            raise RuntimeError("worker crashed")

        task = asyncio.create_task(fail(), name="failed-worker")
        await asyncio.sleep(0)
        await _await_worker_shutdown(task)
        assert task.done()
        assert isinstance(task.exception(), RuntimeError)

    asyncio.run(exercise())


def test_oauth_query_credentials_are_redacted_from_logs() -> None:
    message = (
        "GET /callback?state=state-secret&code=authorization-code "
        "https://api.weixin.qq.com/token?secret=app-secret&access_token=token"
    )

    redacted = redact_log_message(message)

    assert "state-secret" not in redacted
    assert "authorization-code" not in redacted
    assert "app-secret" not in redacted
    assert "access_token=token" not in redacted
    assert redacted.count("<redacted>") == 4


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


def test_dependency_health_endpoint_requires_authentication() -> None:
    client = TestClient(create_app())

    response = client.get("/api/v1/health/dependencies")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "HTTP_401"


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
                    "profiles": {
                        "agent": {
                            "status": "ok",
                            "latency_ms": 800,
                            "model": "agent-model",
                        },
                        "job": {
                            "status": "ok",
                            "latency_ms": 620,
                            "model": "job-model",
                        },
                        "resume": {
                            "status": "ok",
                            "latency_ms": 710,
                            "model": "resume-model",
                        },
                    },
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
                    "profiles": {
                        "agent": {
                            "status": "ok",
                            "latency_ms": 800,
                            "model": "agent-model",
                        },
                        "job": {
                            "status": "ok",
                            "latency_ms": 620,
                            "model": "job-model",
                        },
                        "resume": {
                            "status": "ok",
                            "latency_ms": 710,
                            "model": "resume-model",
                        },
                    },
                },
            },
        },
        "error": None,
        "meta": body["meta"],
    }
    assert_response_meta(body["meta"])
    service.check_dependencies.assert_awaited_once_with()


def test_auth_methods_endpoint_defaults_to_password_only() -> None:
    client = TestClient(create_app())

    response = client.get("/api/v1/auth/methods")
    removed = client.get("/api/v1/auth/providers")

    assert response.status_code == 200
    assert response.json()["data"] == {
        "methods": [
            {
                "id": "password",
                "type": "local",
                "display_name": "密码登录",
            }
        ]
    }
    assert removed.status_code == 404
    assert removed.json()["error"]["code"] == "HTTP_404"


def test_auth_methods_endpoint_uses_configured_sso_order(monkeypatch) -> None:
    monkeypatch.setenv(
        "ARTIFEX_AUTH_ENABLED_METHODS",
        "password,feishu,dingtalk,wechat",
    )
    monkeypatch.setenv("ARTIFEX_FEISHU_APP_ID", "feishu-app")
    monkeypatch.setenv("ARTIFEX_FEISHU_APP_SECRET", "feishu-secret")
    monkeypatch.setenv(
        "ARTIFEX_FEISHU_REDIRECT_URI",
        "https://api.example.com/feishu/callback",
    )
    monkeypatch.setenv("ARTIFEX_DINGTALK_APP_KEY", "dingtalk-key")
    monkeypatch.setenv("ARTIFEX_DINGTALK_APP_SECRET", "dingtalk-secret")
    monkeypatch.setenv(
        "ARTIFEX_DINGTALK_REDIRECT_URI",
        "https://api.example.com/dingtalk/callback",
    )
    monkeypatch.setenv("ARTIFEX_WECHAT_APP_ID", "wechat-app")
    monkeypatch.setenv("ARTIFEX_WECHAT_APP_SECRET", "wechat-secret")
    monkeypatch.setenv(
        "ARTIFEX_WECHAT_REDIRECT_URI",
        "https://api.example.com/wechat/callback",
    )
    client = TestClient(create_app())

    response = client.get("/api/v1/auth/methods")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["data"]["methods"]] == [
        "password",
        "feishu",
        "dingtalk",
        "wechat",
    ]


def test_local_dev_auto_login_exposes_frontend_identity_only(
    monkeypatch,
) -> None:
    monkeypatch.setenv("ARTIFEX_ENV", "development")
    monkeypatch.setenv("ARTIFEX_AUTH_MODE", "dev_auto_login")
    monkeypatch.setenv("ARTIFEX_AUTH_DEV_WORKSPACE_ID", "ws_default")
    monkeypatch.setenv("ARTIFEX_AUTH_DEV_ORGANIZATION_ID", "org_default")
    client = TestClient(
        create_app(),
        client=("127.0.0.1", 50000),
    )

    response = client.get("/api/v1/auth/me")

    assert response.status_code == 200
    assert response.json()["data"] == {
        "auth_kind": "development",
        "user_id": "dev:local",
        "email": None,
        "display_name": "本地开发者",
        "avatar_url": None,
        "bootstrap_restricted": False,
        "workspaces": [
            {
                "organization_id": "org_default",
                "organization_name": "org_default",
                "workspace_id": "ws_default",
                "workspace_name": "ws_default",
                "role": "owner",
                "reviewer_can_run_agent": False,
            }
        ],
    }
    assert client.get("/api/v1/users/me/sso-identities").status_code == 401


def test_auth_providers_endpoint_is_removed() -> None:
    client = TestClient(create_app())

    response = client.get("/api/v1/auth/providers")

    assert response.status_code == 404
    assert response.json()["error"] == {
        "code": "HTTP_404",
        "message": "Not Found",
    }


def test_sso_identity_management_endpoints_require_login() -> None:
    client = TestClient(create_app())

    responses = [
        client.post("/api/v1/users/me/sso-identities/feishu/authorize"),
        client.get("/api/v1/users/me/sso-identities"),
        client.delete("/api/v1/users/me/sso-identities/feishu"),
    ]

    assert [response.status_code for response in responses] == [401, 401, 401]
    assert all(response.json()["error"]["code"] == "HTTP_401" for response in responses)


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


def test_auth_business_error_uses_common_error_envelope() -> None:
    app = create_app()

    @app.get("/__test/auth-disabled")
    async def auth_disabled() -> None:
        raise ApiException(
            status_code=403,
            code="AUTH_METHOD_DISABLED",
            message="登录方式当前未启用",
        )

    response = TestClient(app).get(
        "/__test/auth-disabled",
        headers={"X-Request-ID": "auth_error_request"},
    )

    assert response.status_code == 403
    assert response.json()["error"] == {
        "code": "AUTH_METHOD_DISABLED",
        "message": "登录方式当前未启用",
    }
    assert response.json()["meta"]["request_id"] == "auth_error_request"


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
    job_quality_scoring_worker = MagicMock(spec=JobQualityScoringWorker)
    job_quality_scoring_worker.run = AsyncMock()
    skill_resolution_worker = MagicMock(spec=SkillResolutionWorker)
    skill_resolution_worker.run = AsyncMock()
    graph_sync_worker = MagicMock(spec=GraphSyncWorker)
    graph_sync_worker.run = AsyncMock()
    graph_projection_worker = MagicMock(spec=GraphProjectionWorker)
    graph_projection_worker.run = AsyncMock()
    resume_worker = MagicMock(spec=ResumeWorker)
    resume_worker.run = AsyncMock()
    status_refresh_worker = MagicMock(spec=StatusRefreshWorker)
    status_refresh_worker.run = AsyncMock()
    source_discovery_worker = MagicMock(spec=SourceDiscoveryWorker)
    source_discovery_worker.run = AsyncMock()
    evaluation_acceptance_worker = MagicMock(spec=EvaluationAcceptanceWorker)
    evaluation_acceptance_worker.run = AsyncMock()
    bootstrap_credentials = MagicMock(spec=BootstrapCredentials)
    owner_bootstrap = MagicMock(spec=OwnerBootstrapService)
    owner_bootstrap.ensure_initial_owner = AsyncMock(return_value=bootstrap_credentials)
    runtime_settings = MagicMock(spec=Settings)
    runtime_settings.embedded_workers_enabled = True
    runtime_settings.agent_worker_enabled = False
    runtime_settings.agent_notification_delivery_enabled = False
    agent_readiness = AgentRuntimeReadiness()
    container = MagicMock()
    container.get = AsyncMock(
        side_effect=[
            health_service,
            owner_bootstrap,
            runtime_settings,
            agent_readiness,
            import_worker,
            job_quality_scoring_worker,
            skill_resolution_worker,
            graph_sync_worker,
            graph_projection_worker,
            resume_worker,
            status_refresh_worker,
            source_discovery_worker,
            evaluation_acceptance_worker,
        ]
    )
    container.close = AsyncMock()
    app = MagicMock()
    app.state.dishka_container = container
    root_logger = logging.getLogger()
    handlers_before = set(root_logger.handlers)
    installed_handler: BootstrapCredentialsLogHandler | None = None

    async def run_lifespan() -> None:
        nonlocal installed_handler
        async with lifespan(app):
            added_handlers = set(root_logger.handlers) - handlers_before
            assert len(added_handlers) == 1
            installed_handler = added_handlers.pop()
            await asyncio.sleep(0)

    with patch(
        "artifex.main.logger.complete",
        new_callable=AsyncMock,
    ) as complete:
        asyncio.run(run_lifespan())

    import_worker.run.assert_awaited_once_with()
    job_quality_scoring_worker.run.assert_awaited_once_with()
    owner_bootstrap.ensure_initial_owner.assert_awaited_once_with()
    assert isinstance(installed_handler, BootstrapCredentialsLogHandler)
    assert installed_handler not in root_logger.handlers
    import_worker.stop.assert_called_once_with()
    job_quality_scoring_worker.stop.assert_called_once_with()
    skill_resolution_worker.run.assert_awaited_once_with()
    skill_resolution_worker.stop.assert_called_once_with()
    graph_sync_worker.run.assert_awaited_once_with()
    graph_sync_worker.stop.assert_called_once_with()
    graph_projection_worker.run.assert_awaited_once_with()
    graph_projection_worker.stop.assert_called_once_with()
    resume_worker.run.assert_awaited_once_with()
    resume_worker.stop.assert_called_once_with()
    status_refresh_worker.run.assert_awaited_once_with()
    status_refresh_worker.stop.assert_called_once_with()
    source_discovery_worker.run.assert_awaited_once_with()
    source_discovery_worker.stop.assert_called_once_with()
    evaluation_acceptance_worker.run.assert_awaited_once_with()
    evaluation_acceptance_worker.stop.assert_called_once_with()
    container.close.assert_awaited_once_with()
    complete.assert_awaited_once_with()


def test_lifespan_can_run_as_api_only_without_resolving_workers() -> None:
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
    owner_bootstrap = MagicMock(spec=OwnerBootstrapService)
    owner_bootstrap.ensure_initial_owner = AsyncMock(return_value=None)
    runtime_settings = MagicMock(spec=Settings)
    runtime_settings.embedded_workers_enabled = False
    runtime_settings.agent_worker_enabled = False
    runtime_settings.agent_notification_delivery_enabled = False
    agent_readiness = AgentRuntimeReadiness()
    container = MagicMock()
    container.get = AsyncMock(
        side_effect=[
            health_service,
            owner_bootstrap,
            runtime_settings,
            agent_readiness,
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

    assert [call.args[0] for call in container.get.await_args_list] == [
        HealthCheckService,
        OwnerBootstrapService,
        Settings,
        AgentRuntimeReadiness,
    ]
    container.close.assert_awaited_once_with()
    complete.assert_awaited_once_with()


def test_lifespan_enables_agent_runs_only_after_all_live_probes() -> None:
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
    owner_bootstrap = MagicMock(spec=OwnerBootstrapService)
    owner_bootstrap.ensure_initial_owner = AsyncMock(return_value=None)
    settings = MagicMock(spec=Settings)
    settings.agent_worker_enabled = True
    settings.embedded_workers_enabled = False
    settings.agent_notification_delivery_enabled = False
    readiness = AgentRuntimeReadiness()
    checkpoint = MagicMock(spec=AgentCheckpointSaverResource)
    checkpoint.start = AsyncMock()
    agent_worker = MagicMock(spec=AgentWorker)
    agent_worker.probe_run_lease_readiness = AsyncMock(return_value=True)
    stop = asyncio.Event()

    async def run_worker() -> None:
        await stop.wait()

    agent_worker.run = AsyncMock(side_effect=run_worker)
    agent_worker.stop.side_effect = stop.set
    container = MagicMock()
    container.get = AsyncMock(
        side_effect=[
            health_service,
            owner_bootstrap,
            settings,
            readiness,
            checkpoint,
            agent_worker,
        ]
    )
    container.close = AsyncMock()
    app = MagicMock()
    app.state.dishka_container = container

    async def exercise() -> None:
        async with lifespan(app):
            assert readiness.accepts_runs is True
            checkpoint.start.assert_awaited_once_with()
            agent_worker.probe_run_lease_readiness.assert_awaited_once_with()
        assert readiness.accepts_runs is False

    with patch("artifex.main.logger.complete", new_callable=AsyncMock):
        asyncio.run(exercise())

    agent_worker.stop.assert_called_once_with()
    container.close.assert_awaited_once_with()


def test_lifespan_closes_app_resources_after_agent_worker_crash() -> None:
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
    owner_bootstrap = MagicMock(spec=OwnerBootstrapService)
    owner_bootstrap.ensure_initial_owner = AsyncMock(return_value=None)
    settings = MagicMock(spec=Settings)
    settings.agent_worker_enabled = True
    settings.embedded_workers_enabled = False
    settings.agent_notification_delivery_enabled = False
    readiness = AgentRuntimeReadiness()
    checkpoint = MagicMock(spec=AgentCheckpointSaverResource)
    checkpoint.start = AsyncMock()
    agent_worker = MagicMock(spec=AgentWorker)
    agent_worker.probe_run_lease_readiness = AsyncMock(return_value=True)
    crash = asyncio.Event()

    async def run_worker() -> None:
        await crash.wait()
        raise RuntimeError("agent worker crashed")

    agent_worker.run = AsyncMock(side_effect=run_worker)
    container = MagicMock()
    container.get = AsyncMock(
        side_effect=[
            health_service,
            owner_bootstrap,
            settings,
            readiness,
            checkpoint,
            agent_worker,
        ]
    )
    container.close = AsyncMock()
    app = MagicMock()
    app.state.dishka_container = container

    async def exercise() -> None:
        async with lifespan(app):
            assert readiness.accepts_runs is True
            crash.set()
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            assert readiness.accepts_runs is False

    with patch("artifex.main.logger.complete", new_callable=AsyncMock):
        asyncio.run(exercise())

    container.close.assert_awaited_once_with()


def test_generated_openapi_uses_versioned_api_paths() -> None:
    client = TestClient(create_app())

    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert sorted(response.json()["paths"]) == [
        "/api/v1/agent/actions/{action_id}",
        "/api/v1/agent/actions/{action_id}/decision",
            "/api/v1/agent/configuration",
            "/api/v1/agent/events",
            "/api/v1/agent/notification-delivery-capabilities",
            "/api/v1/agent/notifications",
            "/api/v1/agent/notifications/{notification_id}/read",
            "/api/v1/agent/operations/observation",
            "/api/v1/agent/operations/readiness",
            "/api/v1/agent/operations/rollout",
            "/api/v1/agent/preferences",
            "/api/v1/agent/push-subscription",
            "/api/v1/agent/push-subscription/disable",
        "/api/v1/agent/runs/{run_id}",
        "/api/v1/agent/runs/{run_id}/artifacts",
        "/api/v1/agent/runs/{run_id}/cancel",
        "/api/v1/agent/runs/{run_id}/events",
        "/api/v1/agent/runs/{run_id}/messages",
        "/api/v1/agent/runs/{run_id}/pause",
        "/api/v1/agent/runs/{run_id}/resume",
        "/api/v1/agent/sessions",
        "/api/v1/agent/sessions/{session_id}/archive",
        "/api/v1/agent/sessions/{session_id}/configuration",
        "/api/v1/agent/sessions/{session_id}/messages",
        "/api/v1/agent/sessions/{session_id}/pin",
        "/api/v1/agent/sessions/{session_id}/runs",
        "/api/v1/agent/sessions/{session_id}/unarchive",
        "/api/v1/agent/sessions/{session_id}/unpin",
        "/api/v1/audit-logs",
        "/api/v1/auth/bootstrap/complete",
        "/api/v1/auth/invitations/accept",
        "/api/v1/auth/invite-links/join",
        "/api/v1/auth/invite-links/preview",
        "/api/v1/auth/login",
        "/api/v1/auth/logout",
        "/api/v1/auth/me",
        "/api/v1/auth/me/avatar",
        "/api/v1/auth/methods",
        "/api/v1/auth/sso/{provider}/authorize",
        "/api/v1/auth/sso/{provider}/callback",
        "/api/v1/dashboard/attention-items",
        "/api/v1/dashboard/cleaning-validation",
        "/api/v1/dashboard/dynamics",
        "/api/v1/dashboard/evaluation-summary",
        "/api/v1/dashboard/posting-trend",
        "/api/v1/dashboard/quality-summary",
        "/api/v1/dashboard/role-growth",
        "/api/v1/dashboard/role-growth-by-source",
        "/api/v1/data-sources",
        "/api/v1/data-sources/{source_id}",
        "/api/v1/data-sources/{source_id}/archive",
        "/api/v1/data-sources/{source_id}/discovery-runs",
        "/api/v1/data-sources/{source_id}/probe",
        "/api/v1/data-sources/{source_id}/reprofile",
        "/api/v1/data-sources/{source_id}/unarchive",
        "/api/v1/dev/evidence/{workspace_id}/{evidence_id}",
        "/api/v1/dev/graphrag/{workspace_id}/entities/{entity_id}",
        "/api/v1/dev/graphrag/{workspace_id}/entities/{entity_id}/provenance",
        "/api/v1/dev/graphrag/{workspace_id}/graph",
        "/api/v1/dev/graphrag/{workspace_id}/query",
        "/api/v1/dev/graphrag/{workspace_id}/relationships/{relationship_id}",
        "/api/v1/dev/graphrag/{workspace_id}/relationships/{relationship_id}/provenance",
        "/api/v1/discovery-records",
        "/api/v1/discovery-runs",
        "/api/v1/discovery-runs/{run_id}",
        "/api/v1/ecosystem-trends/evidence/{evidence_id}",
        "/api/v1/ecosystem-trends/latest",
        "/api/v1/emerging-jobs/analyze",
        "/api/v1/emerging-jobs/candidates",
        "/api/v1/emerging-jobs/candidates/{candidate_id}",
        "/api/v1/emerging-jobs/generate",
        "/api/v1/evaluation/acceptance/capabilities",
        "/api/v1/evaluation/acceptance/runs",
        "/api/v1/evaluation/acceptance/runs/{run_id}",
        "/api/v1/evaluation/datasets",
        "/api/v1/evaluation/runs",
        "/api/v1/evaluation/runs/{run_id}",
        "/api/v1/evaluation/runs/{run_id}/failures",
        "/api/v1/evidence/search",
        "/api/v1/evidence/{evidence_id}",
        "/api/v1/extraction-runs",
        "/api/v1/fields",
        "/api/v1/fields/{code}",
        "/api/v1/fields/{code}/archive",
        "/api/v1/fields/{code}/unarchive",
        "/api/v1/graphs/dashboard",
        "/api/v1/graphs/facets",
        "/api/v1/graphs/fields/{field}",
        "/api/v1/graphs/freshness",
        "/api/v1/graphs/jobs/{job_id}",
        "/api/v1/graphs/nodes",
        "/api/v1/graphs/nodes/{node_id}/neighbors",
        "/api/v1/graphs/skills/{skill_id}",
        "/api/v1/graphs/snapshots",
        "/api/v1/graphs/snapshots/{snapshot_id}",
        "/api/v1/graphs/snapshots/{snapshot_id}/export",
        "/api/v1/health",
        "/api/v1/health/dependencies",
        "/api/v1/imports",
        "/api/v1/imports/cancel",
        "/api/v1/imports/job-postings",
        "/api/v1/imports/{task_id}",
        "/api/v1/imports/{task_id}/cancel",
        "/api/v1/imports/{task_id}/items",
        "/api/v1/imports/{task_id}/rerun",
        "/api/v1/imports/{task_id}/retry-failed",
        "/api/v1/imports/{task_id}/review",
        "/api/v1/internal/evidence/debug/search",
        "/api/v1/job-source-bindings/{binding_id}/locators",
        "/api/v1/job-source-bindings/{binding_id}/resolve-locator",
        "/api/v1/jobs",
        "/api/v1/jobs/{job_id}",
        "/api/v1/jobs/{job_id}/archive",
        "/api/v1/jobs/{job_id}/evidence-quality",
        "/api/v1/jobs/{job_id}/evolution/analyze",
        "/api/v1/jobs/{job_id}/evolution/latest",
        "/api/v1/jobs/{job_id}/evolution/optimize",
        "/api/v1/jobs/{job_id}/evolution/profile",
        "/api/v1/jobs/{job_id}/evolution/supplements/{supplement_run_id}",
        "/api/v1/jobs/{job_id}/evolution/{evolution_id}/approve",
        "/api/v1/jobs/{job_id}/extraction",
        "/api/v1/jobs/{job_id}/extraction/evidence",
        "/api/v1/jobs/{job_id}/extraction/revisions",
        "/api/v1/jobs/{job_id}/extraction/revisions/{revision_no}",
        "/api/v1/jobs/{job_id}/extraction/revisions/{revision_no}/restore",
        "/api/v1/jobs/{job_id}/quality-reasons",
        "/api/v1/jobs/{job_id}/unarchive",
        "/api/v1/learning-paths",
        "/api/v1/learning-paths/{learning_path_id}",
        "/api/v1/learning-paths/{learning_path_id}/progress",
        "/api/v1/learning-paths/{learning_path_id}/progress-events",
        "/api/v1/matches",
        "/api/v1/matches/{match_id}",
        "/api/v1/matches/{match_id}/archive",
        "/api/v1/matches/{match_id}/learning-path",
        "/api/v1/matches/{match_id}/recommendation",
        "/api/v1/matches/{match_id}/unarchive",
        "/api/v1/organizations",
        "/api/v1/organizations/{organization_id}",
        "/api/v1/organizations/{organization_id}/workspaces",
        "/api/v1/panorama/jobs",
        "/api/v1/panorama/overview",
        "/api/v1/panorama/skills",
        "/api/v1/recommendations",
        "/api/v1/recommendations/{recommendation_id}",
        "/api/v1/resume-skills/{resume_skill_id}/archive",
        "/api/v1/resume-skills/{resume_skill_id}/unarchive",
        "/api/v1/resume-workbench/jobs",
        "/api/v1/resume-workbench/learning-paths",
        "/api/v1/resume-workbench/match",
        "/api/v1/resume-workbench/match/reports/{report_id}",
        "/api/v1/resume-workbench/queue",
        "/api/v1/resume-workbench/stats/today",
        "/api/v1/resume-workbench/talents",
        "/api/v1/resume-workbench/talents/{talent_id}",
        "/api/v1/resumes",
        "/api/v1/resumes/parse",
        "/api/v1/resumes/{resume_id}",
        "/api/v1/resumes/{resume_id}/archive",
        "/api/v1/resumes/{resume_id}/cancel",
        "/api/v1/resumes/{resume_id}/confirm",
        "/api/v1/resumes/{resume_id}/fields",
        "/api/v1/resumes/{resume_id}/ignore",
        "/api/v1/resumes/{resume_id}/manual-entry",
        "/api/v1/resumes/{resume_id}/pages/{page_no}/image",
        "/api/v1/resumes/{resume_id}/profile-items",
        "/api/v1/resumes/{resume_id}/progress",
        "/api/v1/resumes/{resume_id}/reparse",
        "/api/v1/resumes/{resume_id}/retry",
        "/api/v1/resumes/{resume_id}/skills",
        "/api/v1/resumes/{resume_id}/unarchive",
        "/api/v1/resumes/{resume_id}/versions",
        "/api/v1/resumes/{resume_id}/versions/{run_no}",
        "/api/v1/resumes/{resume_id}/versions/{run_no}/restore",
        "/api/v1/skills",
        "/api/v1/skills/merge",
        "/api/v1/skills/{skill_id}/archive",
        "/api/v1/skills/{skill_id}/unarchive",
        "/api/v1/users/me/sso-identities",
        "/api/v1/users/me/sso-identities/{provider}",
        "/api/v1/users/me/sso-identities/{provider}/authorize",
        "/api/v1/workspaces/{workspace_id}",
        "/api/v1/workspaces/{workspace_id}/api-keys",
        "/api/v1/workspaces/{workspace_id}/api-keys/{api_key_id}",
        "/api/v1/workspaces/{workspace_id}/invitations",
        "/api/v1/workspaces/{workspace_id}/invitations/batch",
        "/api/v1/workspaces/{workspace_id}/invitations/{invitation_id}",
        "/api/v1/workspaces/{workspace_id}/invitations/{invitation_id}/resend",
        "/api/v1/workspaces/{workspace_id}/invite-links",
        "/api/v1/workspaces/{workspace_id}/invite-links/{invite_link_id}",
        "/api/v1/workspaces/{workspace_id}/invite-links/{invite_link_id}/rotate",
        "/api/v1/workspaces/{workspace_id}/members",
        "/api/v1/workspaces/{workspace_id}/members/{user_id}",
        "/api/v1/workspaces/{workspace_id}/transfer",
    ]
    dependency_responses = response.json()["paths"]["/api/v1/health/dependencies"][
        "get"
    ]["responses"]
    assert set(dependency_responses) == {"200", "401", "403", "503"}
    dependency_operation = response.json()["paths"]["/api/v1/health/dependencies"][
        "get"
    ]
    assert dependency_operation["security"] == [{"SessionCookie": []}]
    assert response.json()["paths"]["/api/v1/health"]["get"].get("security", []) == []
    assert "/api/v1/retrieval/query" not in response.json()["paths"]


def test_removed_unified_retrieval_endpoint_returns_not_found() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/retrieval/query",
        json={"workspace_id": "ws_default", "query": "test"},
    )

    assert response.status_code == 404


def test_agent_workspace_event_websocket_is_registered() -> None:
    app = create_app()

    assert str(app.url_path_for("streamAgentWorkspaceEvents")) == (
        "/api/v1/agent/events"
    )


def test_sso_callback_contract_takes_operation_and_user_only_from_state() -> None:
    schema = create_app().openapi()
    callback = schema["paths"]["/api/v1/auth/sso/{provider}/callback"]["get"]
    parameter_names = {parameter["name"] for parameter in callback["parameters"]}

    assert parameter_names == {"provider", "state", "code", "authCode", "error"}
    assert "operation" not in parameter_names
    assert "user_id" not in parameter_names
    bind = schema["paths"]["/api/v1/users/me/sso-identities/{provider}/authorize"][
        "post"
    ]
    assert bind["security"] == [{"SessionCookie": []}]

import asyncio
import logging
import sys

from artifex.core.event_loop import ensure_selector_event_loop_policy
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextlib import suppress

if sys.platform == "win32":
    # 导入 artifex 包时已切过一次（core/event_loop.py）；这里再显式调用，
    # 让 uvicorn 直接加载本模块时不依赖导入顺序。
    ensure_selector_event_loop_policy()

from dishka import AsyncContainer
from dishka.integrations.fastapi import setup_dishka
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger
from pydantic.json_schema import models_json_schema
from starlette.exceptions import HTTPException

from artifex.api.errors import ApiException
from artifex.api.router import api_router
from artifex.api.responses import api_error
from artifex.api.schemas.agent import (
    AgentConnectionReadyFrame,
    AgentEventFrame,
    AgentHeartbeatFrame,
    AgentResyncRequiredFrame,
)
from artifex.agent.checkpoint_postgres import AgentCheckpointSaverResource
from artifex.agent.control import AgentRuntimeReadiness
from artifex.agent.notification_delivery import AgentNotificationDeliveryWorker
from artifex.agent.worker import AgentWorker
from artifex.core.health import (
    HealthCheckService,
    format_health_report,
)
from artifex.core.kafka_task_consumer import KafkaTaskEventConsumer
from artifex.core.logging import configure_logging
from artifex.core.middleware import (
    RequestIdMiddleware,
    RequestLoggingMiddleware,
)
from artifex.core.settings import Settings
from artifex.storage.postgres import AsyncSessionFactory
from artifex.evaluation.acceptance.worker import EvaluationAcceptanceWorker
from artifex.rag.reranker import RerankerProvider
from artifex.graph.projection_worker import GraphProjectionWorker
from artifex.evolution.supplement_worker import RoleCapabilitySupplementWorker
from artifex.evolution.ecosystem_worker import EcosystemTrendScanWorker
from artifex.identity import (
    BootstrapCredentialsLogHandler,
    OwnerBootstrapService,
)
from artifex.ioc.container import create_container
from artifex.ingestion.import_worker import ImportWorker
from artifex.ingestion.job_quality_worker import JobQualityScoringWorker
from artifex.ingestion.resume_worker import ResumeWorker
from artifex.ingestion.status_refresh_worker import StatusRefreshWorker
from artifex.ingestion.source_discovery.worker import SourceDiscoveryWorker
from artifex.ontology.skill_resolution_worker import SkillResolutionWorker
from artifex.rag.evidence_projection_worker import EvidenceProjectionWorker


@asynccontextmanager
async def lifespan(
    app: FastAPI,
) -> AsyncIterator[None]:
    container: AsyncContainer = app.state.dishka_container

    import_worker: ImportWorker | None = None
    job_quality_scoring_worker: JobQualityScoringWorker | None = None
    skill_resolution_worker: SkillResolutionWorker | None = None
    graph_projection_worker: GraphProjectionWorker | None = None
    evidence_projection_worker: EvidenceProjectionWorker | None = None
    kafka_task_consumer: KafkaTaskEventConsumer | None = None
    resume_worker: ResumeWorker | None = None
    status_refresh_worker: StatusRefreshWorker | None = None
    source_discovery_worker: SourceDiscoveryWorker | None = None
    evaluation_acceptance_worker: EvaluationAcceptanceWorker | None = None
    role_capability_supplement_worker: RoleCapabilitySupplementWorker | None = None
    ecosystem_trend_scan_worker: EcosystemTrendScanWorker | None = None
    agent_worker: AgentWorker | None = None
    agent_notification_delivery_worker: AgentNotificationDeliveryWorker | None = None
    agent_readiness: AgentRuntimeReadiness | None = None
    bootstrap_credentials_handler: BootstrapCredentialsLogHandler | None = None
    worker_tasks: list[asyncio.Task[None]] = []

    try:
        logger.info("Checking application dependencies...")

        health_service = await container.get(HealthCheckService)

        report = await health_service.check_dependencies()

        app.state.startup_health = report

        formatted_report = format_health_report(report)

        if report["status"] == "ok":
            logger.success(
                "Startup health check completed\n{}",
                formatted_report,
            )
        else:
            logger.warning(
                "Startup health check detected errors\n{}",
                formatted_report,
            )

        mysql_status = report["dependencies"].get("mysql") or report["dependencies"].get("postgres")

        if mysql_status is None or mysql_status["status"] != "ok":
            raise RuntimeError("MySQL is unavailable")

        owner_bootstrap = await container.get(OwnerBootstrapService)
        bootstrap_credentials = await owner_bootstrap.ensure_initial_owner()
        if bootstrap_credentials is not None:
            # configure_logging() makes Uvicorn records propagate through the root
            # interceptor. Appending this handler guarantees the normal startup
            # line is written before the credentials for the same log record.
            bootstrap_credentials_handler = BootstrapCredentialsLogHandler(
                bootstrap_credentials
            )
            logging.getLogger().addHandler(bootstrap_credentials_handler)

        neo4j_status = report["dependencies"]["neo4j"]

        if neo4j_status["status"] != "ok":
            logger.warning("Neo4j is unavailable; graph features will be disabled")

        qdrant_status = report["dependencies"]["vector_store"]

        if qdrant_status["status"] != "ok":
            logger.warning(
                "Qdrant vector store is unavailable; "
                "vector search features will be disabled"
            )

        llm_status = report["dependencies"]["llm"]

        if llm_status["status"] != "ok":
            logger.warning(
                "LLM is unavailable; application will start in degraded mode"
            )

        settings = await container.get(Settings)
        app.state.evidence_reranker_status = "DISABLED"
        if getattr(settings, "evidence_rerank_enabled", False):
            reranker_provider = await container.get(RerankerProvider)
            app.state.evidence_reranker_status = "INITIALIZING"
            logger.info(
                "event=evidence_reranker_initialization_started provider={} model={}",
                settings.evidence_rerank_provider,
                settings.evidence_rerank_model,
            )
            try:
                await reranker_provider.warmup()
            except Exception:
                app.state.evidence_reranker_status = "FAILED"
                logger.exception(
                    "event=evidence_reranker_warmup_failed diagnostics={}",
                    reranker_provider.diagnostics(),
                )
            else:
                app.state.evidence_reranker_status = "READY"
                logger.success(
                    "event=evidence_reranker_ready diagnostics={}",
                    reranker_provider.diagnostics(),
                )
        agent_readiness = await container.get(AgentRuntimeReadiness)
        agent_readiness.mark_not_ready(
            reason_code="startup_probe_pending",
            detail="Agent 运行时正在执行启动检测",
        )
        if settings.agent_worker_enabled:
            checkpoint_resource = await container.get(AgentCheckpointSaverResource)
            # This is a read-only readiness probe. The schema is installed only
            # by tools/setup_agent_checkpoints.py in a controlled deployment step.
            await checkpoint_resource.start()
            agent_readiness.mark_checkpointer_ready()
            agent_worker = await container.get(AgentWorker)
            if not await agent_worker.probe_run_lease_readiness():
                raise RuntimeError(
                    "Agent runtime schema is unavailable; apply Alembic migration 0031"
                )
            agent_readiness.mark_run_lease_ready()
            worker_task = asyncio.create_task(
                agent_worker.run(),
                name="artifex-agent-worker",
            )
            # Yield once so an immediate Worker startup failure cannot unlock
            # the API. Runtime failures after startup fail readiness in the
            # task callback before they are logged by shutdown handling.
            await asyncio.sleep(0)
            if worker_task.done():
                await worker_task
            worker_tasks.append(worker_task)
            agent_readiness.mark_worker_ready()
            worker_task.add_done_callback(
                lambda task: _fail_agent_readiness_on_worker_exit(
                    task,
                    agent_readiness,
                )
            )
            logger.success("Agent runtime is ready")
        else:
            agent_readiness.mark_not_ready(
                reason_code="worker_disabled",
                detail="部署配置未启用 Agent worker",
            )
            logger.info("Agent worker is disabled; durable Run API remains unavailable")
        if settings.agent_notification_delivery_enabled:
            agent_notification_delivery_worker = await container.get(
                AgentNotificationDeliveryWorker
            )
            worker_tasks.append(
                asyncio.create_task(
                    agent_notification_delivery_worker.run(),
                    name="artifex-agent-notification-delivery-worker",
                )
            )
        if settings.embedded_workers_enabled:
            import_worker = await container.get(ImportWorker)
            job_quality_scoring_worker = await container.get(JobQualityScoringWorker)
            skill_resolution_worker = await container.get(SkillResolutionWorker)
            graph_projection_worker = await container.get(GraphProjectionWorker)
            if getattr(settings, "embedding_enabled", False):
                evidence_projection_worker = await container.get(
                    EvidenceProjectionWorker
                )
            resume_worker = await container.get(ResumeWorker)
            status_refresh_worker = await container.get(StatusRefreshWorker)
            source_discovery_worker = await container.get(SourceDiscoveryWorker)
            evaluation_acceptance_worker = await container.get(
                EvaluationAcceptanceWorker
            )
            if getattr(
                settings,
                "role_capability_web_supplement_enabled",
                False,
            ):
                role_capability_supplement_worker = await container.get(
                    RoleCapabilitySupplementWorker
                )
            if getattr(settings, "ecosystem_trend_scanner_enabled", False):
                ecosystem_trend_scan_worker = await container.get(
                    EcosystemTrendScanWorker
                )
            worker_tasks.extend(
                (
                    asyncio.create_task(
                        import_worker.run(),
                        name="artifex-import-worker",
                    ),
                    asyncio.create_task(
                        job_quality_scoring_worker.run(),
                        name="artifex-job-quality-scoring-worker",
                    ),
                    asyncio.create_task(
                        skill_resolution_worker.run(),
                        name="artifex-skill-resolution-worker",
                    ),
                    asyncio.create_task(
                        graph_projection_worker.run(),
                        name="artifex-graph-projection-worker",
                    ),
                    asyncio.create_task(
                        resume_worker.run(),
                        name="artifex-resume-worker",
                    ),
                    asyncio.create_task(
                        status_refresh_worker.run(),
                        name="artifex-status-refresh-worker",
                    ),
                    asyncio.create_task(
                        source_discovery_worker.run(),
                        name="artifex-source-discovery-worker",
                    ),
                    asyncio.create_task(
                        evaluation_acceptance_worker.run(),
                        name="artifex-evaluation-acceptance-worker",
                    ),
                )
            )
            if evidence_projection_worker is not None:
                worker_tasks.append(
                    asyncio.create_task(
                        evidence_projection_worker.run(),
                        name="artifex-evidence-projection-worker",
                    )
                )
            if getattr(settings, "kafka_enabled", False):
                session_factory = await container.get(AsyncSessionFactory)
                kafka_task_consumer = KafkaTaskEventConsumer(
                    session_factory,
                    settings,
                    on_import_work=import_worker.notify_work_available,
                    on_resume_work=resume_worker.notify_work_available,
                    on_evaluation_work=evaluation_acceptance_worker.notify_work_available,
                )
                worker_tasks.append(
                    asyncio.create_task(
                        kafka_task_consumer.run(),
                        name="artifex-kafka-task-event-consumer",
                    )
                )
            if role_capability_supplement_worker is not None:
                worker_tasks.append(
                    asyncio.create_task(
                        role_capability_supplement_worker.run(),
                        name="artifex-role-capability-supplement-worker",
                    )
                )
            if ecosystem_trend_scan_worker is not None:
                worker_tasks.append(
                    asyncio.create_task(
                        ecosystem_trend_scan_worker.run(),
                        name="artifex-ecosystem-trend-scan-worker",
                    )
                )
        else:
            logger.info("Embedded background workers are disabled for this process")
        yield

    finally:
        try:
            if agent_readiness is not None:
                agent_readiness.mark_not_ready(
                    reason_code="application_stopping",
                    detail="应用正在停止 Agent 运行时",
                )
            if agent_worker is not None:
                agent_worker.stop()
            if agent_notification_delivery_worker is not None:
                agent_notification_delivery_worker.stop()
            if bootstrap_credentials_handler is not None:
                logging.getLogger().removeHandler(bootstrap_credentials_handler)
                bootstrap_credentials_handler.close()
            if import_worker is not None:
                import_worker.stop()
            if job_quality_scoring_worker is not None:
                job_quality_scoring_worker.stop()
            if skill_resolution_worker is not None:
                skill_resolution_worker.stop()
            if graph_projection_worker is not None:
                graph_projection_worker.stop()
            if evidence_projection_worker is not None:
                evidence_projection_worker.stop()
            if kafka_task_consumer is not None:
                kafka_task_consumer.stop()
            if resume_worker is not None:
                resume_worker.stop()
            if status_refresh_worker is not None:
                status_refresh_worker.stop()
            if source_discovery_worker is not None:
                source_discovery_worker.stop()
            if evaluation_acceptance_worker is not None:
                evaluation_acceptance_worker.stop()
            if role_capability_supplement_worker is not None:
                role_capability_supplement_worker.stop()
            if ecosystem_trend_scan_worker is not None:
                ecosystem_trend_scan_worker.stop()
            for worker_task in worker_tasks:
                await _await_worker_shutdown(worker_task)
        finally:
            # A failed Worker task must never bypass APP-scope cleanup.  Its
            # exception is observed and logged by _await_worker_shutdown while
            # the container still closes every database/client/pool resource.
            try:
                await container.close()
                logger.info("Dishka container closed")
            finally:
                await logger.complete()


async def _await_worker_shutdown(task: asyncio.Task[None]) -> None:
    try:
        await asyncio.wait_for(task, timeout=5)
    except TimeoutError:
        task.cancel()
        with suppress(asyncio.CancelledError):
            try:
                await task
            except Exception as error:
                logger.error(
                    "Worker failed while being cancelled: task={}, error_type={}",
                    task.get_name(),
                    type(error).__name__,
                )
    except asyncio.CancelledError:
        return
    except Exception as error:
        logger.error(
            "Worker exited with an error during shutdown: task={}, error_type={}",
            task.get_name(),
            type(error).__name__,
        )


def _fail_agent_readiness_on_worker_exit(
    task: asyncio.Task[None],
    readiness: AgentRuntimeReadiness,
) -> None:
    """A stopped AgentWorker can no longer justify accepting durable Runs."""

    error = None if task.cancelled() else task.exception()
    readiness.mark_not_ready(
        reason_code=("worker_cancelled" if task.cancelled() else "worker_exited"),
        detail=(
            "Agent worker 已停止"
            if error is None
            else f"Agent worker 异常退出：{type(error).__name__}"
        ),
    )
    if task.cancelled():
        return
    if error is not None:
        logger.error(
            "Agent worker exited unexpectedly: error_type={}",
            type(error).__name__,
        )


def create_app() -> FastAPI:
    configure_logging()

    app = FastAPI(
        title="ARTIFEX API",
        lifespan=lifespan,
    )

    container = create_container()

    setup_dishka(
        container=container,
        app=app,
    )

    app.add_middleware(RequestLoggingMiddleware)
    app.add_middleware(RequestIdMiddleware)

    @app.exception_handler(ApiException)
    async def api_exception_handler(
        request: Request,
        exception: ApiException,
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        headers = dict(exception.headers or {})
        if request_id:
            headers.setdefault("X-Request-ID", request_id)
        return JSONResponse(
            status_code=exception.status_code,
            content=api_error(
                exception.code,
                exception.message,
                request_id=request_id,
            ),
            headers=headers,
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(
        request: Request,
        exception: HTTPException,
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        headers = dict(exception.headers or {})
        if request_id:
            headers.setdefault("X-Request-ID", request_id)
        return JSONResponse(
            status_code=exception.status_code,
            content=api_error(
                f"HTTP_{exception.status_code}",
                exception.detail
                if isinstance(exception.detail, str)
                else str(exception.detail),
                request_id=request_id,
            ),
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation_error_handler(
        _request: object,
        exception: RequestValidationError,
    ) -> JSONResponse:
        details = [
            {
                "field": ".".join(
                    str(part)
                    for part in error["loc"]
                    if part not in {"body", "query", "path", "header", "cookie"}
                ),
                "reason": error["msg"],
            }
            for error in exception.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error(
                "VALIDATION_ERROR",
                "请求参数不合法",
                details,
            ),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request,
        exception: Exception,
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        logger.opt(exception=exception).error("Unhandled server error")
        headers = {"X-Request-ID": request_id} if request_id else None
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=api_error(
                "INTERNAL_ERROR",
                "服务器内部错误，请稍后重试",
                request_id=request_id,
            ),
            headers=headers,
        )

    app.include_router(api_router)

    default_openapi = app.openapi

    def openapi_with_contract_validation_errors() -> dict[str, object]:
        schema = default_openapi()
        components = schema.setdefault("components", {})
        security_schemes = components.setdefault("securitySchemes", {})
        security_schemes.update(
            {
                "SessionCookie": {
                    "type": "apiKey",
                    "in": "cookie",
                    "name": "artifex_session",
                    "description": "浏览器登录后签发的 HttpOnly 服务端会话 Cookie",
                },
                "ApiKeyBearer": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "ARTIFEX API Key",
                },
                "WorkspaceHeader": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "X-Workspace-ID",
                },
            }
        )
        for path in schema.get("paths", {}).values():
            for operation in path.values():
                if isinstance(operation, dict):
                    operation.get("responses", {}).pop("422", None)
        schemas = components.setdefault("schemas", {})
        websocket_models = (
            AgentConnectionReadyFrame,
            AgentEventFrame,
            AgentHeartbeatFrame,
            AgentResyncRequiredFrame,
        )
        _, websocket_schema_bundle = models_json_schema(
            [(model, "validation") for model in websocket_models],
            ref_template="#/components/schemas/{model}",
        )
        websocket_definitions = websocket_schema_bundle.get("$defs", {})
        for model in websocket_models:
            schemas[model.__name__] = websocket_definitions[model.__name__]
        agent_events_path = schema.get("paths", {}).get("/api/v1/agent/events")
        if isinstance(agent_events_path, dict):
            agent_events_path["x-websocket"] = _agent_events_websocket_contract()
        schemas.pop("HTTPValidationError", None)
        schemas.pop("ValidationError", None)
        return schema

    app.openapi = openapi_with_contract_validation_errors

    return app


def _agent_events_websocket_contract() -> dict[str, object]:
    return {
        "operationId": "streamAgentWorkspaceEvents",
        "summary": "订阅 Workspace Agent 实时事件",
        "description": (
            "只下行当前登录主体创建的 Run 事件。服务端会周期复核 Session、"
            "Origin、Workspace 成员关系和 AGENT_RUN 权限；失效后以 4401 或 "
            "4403 关闭。客户端业务写入仍使用 HTTP；首次加载和断线恢复使用 "
            "GET /agent/events。事件包含 run.progress、run.tool_called 和 "
            "run.tool_result 的安全摘要，不包含隐藏思维链、原始工具参数或工具结果正文。"
        ),
        "direction": "server-to-client",
        "security": [{"SessionCookie": []}],
        "parameters": [
            {
                "name": "workspace_id",
                "in": "query",
                "required": True,
                "description": "服务端会周期复核成员权限，不能作为可信授权信息",
                "schema": {"type": "string", "minLength": 1, "maxLength": 200},
            },
            {
                "name": "after_sequence",
                "in": "query",
                "required": False,
                "schema": {"type": "integer", "minimum": 0, "default": 0},
            },
        ],
        "messages": {
            "oneOf": [
                {"$ref": "#/components/schemas/AgentConnectionReadyFrame"},
                {"$ref": "#/components/schemas/AgentEventFrame"},
                {"$ref": "#/components/schemas/AgentHeartbeatFrame"},
                {"$ref": "#/components/schemas/AgentResyncRequiredFrame"},
            ],
            "examples": {
                "ready": {
                    "value": {
                        "type": "connection.ready",
                        "schema_version": "artifex-agent-stream/1.0",
                        "connection_id": "agconn_example",
                        "generation": 1,
                        "workspace_id": "ws_default",
                        "head_sequence": 1041,
                        "heartbeat_interval_ms": 30_000,
                    },
                },
                "event": {
                    "value": {
                        "type": "agent.event",
                        "schema_version": "artifex-agent-stream/1.0",
                        "event": {
                            "event_id": "agevt_example",
                            "stream_sequence": 1042,
                            "session_id": "agsess_example",
                            "run_id": "agrun_example",
                            "run_sequence": 13,
                            "event_type": "run.started",
                            "run": {
                                "run_id": "agrun_example",
                                "session_id": "agsess_example",
                                "status": "running",
                                "revision": 2,
                                "last_event_sequence": 13,
                            },
                            "message": None,
                            "payload": {"status": "running", "revision": 2},
                            "occurred_at": "2026-08-14T10:01:00Z",
                        },
                    },
                },
                "resyncRequired": {
                    "value": {
                        "type": "connection.resync_required",
                        "schema_version": "artifex-agent-stream/1.0",
                        "reason": "cursor_gap",
                        "requested_after_sequence": 1000,
                        "available_from_sequence": 1020,
                        "head_sequence": 1042,
                    },
                },
            },
        },
        "clientMessages": False,
        "closeCodes": {
            "1008": "客户端发送业务消息，或游标需要恢复",
            "1011": "服务端事件流暂时不可用",
            "4401": "登录会话无效或缺失",
            "4403": "Origin 或 Workspace 权限校验失败",
        },
    }


app = create_app()

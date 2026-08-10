import asyncio
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextlib import suppress

if sys.platform == "win32":
    asyncio.set_event_loop_policy(
        asyncio.WindowsSelectorEventLoopPolicy()
    )

from dishka import AsyncContainer
from dishka.integrations.fastapi import setup_dishka
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger
from starlette.exceptions import HTTPException

from artifex.api.errors import ApiException
from artifex.api.router import api_router
from artifex.api.responses import api_error
from artifex.core.health import (
    HealthCheckService,
    format_health_report,
)
from artifex.core.logging import configure_logging
from artifex.core.middleware import (
    RequestIdMiddleware,
    RequestLoggingMiddleware,
)
from artifex.core.settings import Settings
from artifex.graph.sync_worker import GraphSyncWorker
from artifex.identity import (
    BootstrapCredentialsLogHandler,
    OwnerBootstrapService,
)
from artifex.ioc.container import create_container
from artifex.ingestion.import_worker import ImportWorker
from artifex.ingestion.resume_worker import ResumeWorker
from artifex.ontology.skill_resolution_worker import SkillResolutionWorker


@asynccontextmanager
async def lifespan(
    app: FastAPI,
) -> AsyncIterator[None]:
    container: AsyncContainer = (
        app.state.dishka_container
    )

    import_worker: ImportWorker | None = None
    skill_resolution_worker: SkillResolutionWorker | None = None
    graph_sync_worker: GraphSyncWorker | None = None
    resume_worker: ResumeWorker | None = None
    bootstrap_credentials_handler: BootstrapCredentialsLogHandler | None = None
    worker_tasks: list[asyncio.Task[None]] = []

    try:
        logger.info(
            "Checking application dependencies..."
        )

        health_service = await container.get(
            HealthCheckService
        )

        report = (
            await health_service.check_dependencies()
        )

        app.state.startup_health = report

        formatted_report = format_health_report(
            report
        )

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

        postgres_status = report[
            "dependencies"
        ]["postgres"]

        if postgres_status["status"] != "ok":
            raise RuntimeError(
                "PostgreSQL is unavailable"
            )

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

        neo4j_status = report[
            "dependencies"
        ]["neo4j"]

        if neo4j_status["status"] != "ok":
            logger.warning(
                "Neo4j is unavailable; "
                "graph features will be disabled"
            )

        qdrant_status = report[
            "dependencies"
        ]["vector_store"]

        if qdrant_status["status"] != "ok":
            logger.warning(
                "Qdrant vector store is unavailable; "
                "vector search features will be disabled"
            )

        llm_status = report[
            "dependencies"
        ]["llm"]

        if llm_status["status"] != "ok":
            logger.warning(
                "LLM is unavailable; "
                "application will start "
                "in degraded mode"
            )

        settings = await container.get(Settings)
        if settings.embedded_workers_enabled:
            import_worker = await container.get(ImportWorker)
            skill_resolution_worker = await container.get(SkillResolutionWorker)
            graph_sync_worker = await container.get(GraphSyncWorker)
            resume_worker = await container.get(ResumeWorker)
            worker_tasks.extend(
                (
                    asyncio.create_task(
                        import_worker.run(),
                        name="artifex-import-worker",
                    ),
                    asyncio.create_task(
                        skill_resolution_worker.run(),
                        name="artifex-skill-resolution-worker",
                    ),
                    asyncio.create_task(
                        graph_sync_worker.run(),
                        name="artifex-graph-sync-worker",
                    ),
                    asyncio.create_task(
                        resume_worker.run(),
                        name="artifex-resume-worker",
                    ),
                )
            )
        else:
            logger.info("Embedded background workers are disabled for this process")
        yield

    finally:
        if bootstrap_credentials_handler is not None:
            logging.getLogger().removeHandler(bootstrap_credentials_handler)
            bootstrap_credentials_handler.close()
        if import_worker is not None:
            import_worker.stop()
        if skill_resolution_worker is not None:
            skill_resolution_worker.stop()
        if graph_sync_worker is not None:
            graph_sync_worker.stop()
        if resume_worker is not None:
            resume_worker.stop()
        for worker_task in worker_tasks:
            try:
                await asyncio.wait_for(worker_task, timeout=5)
            except TimeoutError:
                worker_task.cancel()
                with suppress(asyncio.CancelledError):
                    await worker_task
        await container.close()
        logger.info("Dishka container closed")
        await logger.complete()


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
                    if part
                    not in {"body", "query", "path", "header", "cookie"}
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
        logger.opt(exception=exception).error(
            "Unhandled server error"
        )
        headers = (
            {"X-Request-ID": request_id}
            if request_id
            else None
        )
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
        schemas = components.get("schemas", {})
        schemas.pop("HTTPValidationError", None)
        schemas.pop("ValidationError", None)
        return schema

    app.openapi = openapi_with_contract_validation_errors

    return app


app = create_app()

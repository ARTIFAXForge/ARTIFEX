import asyncio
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
from fastapi import FastAPI, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from loguru import logger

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
from artifex.ioc.container import create_container
from artifex.ingestion.import_worker import ImportWorker


@asynccontextmanager
async def lifespan(
    app: FastAPI,
) -> AsyncIterator[None]:
    container: AsyncContainer = (
        app.state.dishka_container
    )

    import_worker: ImportWorker | None = None
    graph_sync_worker: GraphSyncWorker | None = None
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

        # 保存启动时的检查结果。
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

        llm_status = report[
            "dependencies"
        ]["llm"]

        if llm_status["status"] != "ok":
            logger.warning(
                "LLM is unavailable; "
                "application will start "
                "in degraded mode"
            )

        import_worker = await container.get(ImportWorker)
        graph_sync_worker = await container.get(GraphSyncWorker)
        worker_tasks.extend(
            (
                asyncio.create_task(
                    import_worker.run(),
                    name="artifex-import-worker",
                ),
                asyncio.create_task(
                    graph_sync_worker.run(),
                    name="artifex-graph-sync-worker",
                ),
            )
        )
        yield

    finally:
        if import_worker is not None:
            import_worker.stop()
        if graph_sync_worker is not None:
            graph_sync_worker.stop()
        for worker_task in worker_tasks:
            try:
                await asyncio.wait_for(worker_task, timeout=5)
            except TimeoutError:
                worker_task.cancel()
                with suppress(asyncio.CancelledError):
                    await worker_task
        await container.close()
        logger.info("Dishka container closed")


def create_app() -> FastAPI:
    configure_logging()

    settings = Settings()

    app = FastAPI(
        title="ARTIFEX API",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=settings.cors_methods_list,
        allow_headers=settings.cors_headers_list,
    )

    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(RequestLoggingMiddleware)

    container = create_container()

    setup_dishka(
        container=container,
        app=app,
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
        request: object,
        exception: Exception,
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "unknown") if hasattr(request, "state") else "unknown"
        logger.opt(exception=exception).error(
            "Unhandled exception (request_id={request_id}): {error}",
            request_id=request_id,
            error=str(exception),
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=api_error(
                "INTERNAL_ERROR",
                "服务器内部错误，请稍后重试",
            ),
        )

    app.include_router(api_router)

    default_openapi = app.openapi

    def openapi_with_contract_validation_errors() -> dict[str, object]:
        schema = default_openapi()
        for path in schema.get("paths", {}).values():
            for operation in path.values():
                if isinstance(operation, dict):
                    operation.get("responses", {}).pop("422", None)
        schemas = schema.get("components", {}).get("schemas", {})
        schemas.pop("HTTPValidationError", None)
        schemas.pop("ValidationError", None)
        return schema

    # RequestValidationError is handled as HTTP 400, so the generated contract
    # must not advertise FastAPI's default HTTP 422 response.
    app.openapi = openapi_with_contract_validation_errors

    return app


app = create_app()

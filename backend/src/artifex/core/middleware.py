import re
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from uuid import uuid4

from fastapi import Request, Response
from loguru import logger
from starlette.middleware.base import BaseHTTPMiddleware

RequestHandler = Callable[[Request], Awaitable[Response]]

request_id_var: ContextVar[str] = ContextVar("request_id", default="")

_REQUEST_ID_SAFE_PATTERN = re.compile(r"^[a-zA-Z0-9_\-]+$")


def _sanitize_client_request_id(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.replace("\r", "").replace("\n", "").strip()
    if not cleaned or not _REQUEST_ID_SAFE_PATTERN.match(cleaned):
        return None
    if len(cleaned) > 128:
        return None
    return cleaned


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestHandler) -> Response:
        client_request_id = _sanitize_client_request_id(
            request.headers.get("X-Request-ID")
        )
        request_id = client_request_id or f"req_{uuid4().hex}"
        request.state.request_id = request_id
        token = request_id_var.set(request_id)

        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            request_id_var.reset(token)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestHandler) -> Response:
        request_id = getattr(request.state, "request_id", "unknown")
        start_time = time.perf_counter()

        logger.info(
            "Request started: {method} {path} (request_id={request_id})",
            method=request.method,
            path=request.url.path,
            request_id=request_id,
        )

        try:
            response = await call_next(request)
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.info(
                "Request completed: {method} {path} -> {status_code} ({duration_ms:.1f}ms) (request_id={request_id})",
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=duration_ms,
                request_id=request_id,
            )
            response.headers["X-Process-Time-Ms"] = f"{duration_ms:.1f}"
            return response
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.error(
                "Request failed: {method} {path} -> {error} ({duration_ms:.1f}ms) (request_id={request_id})",
                method=request.method,
                path=request.url.path,
                error=str(exc),
                duration_ms=duration_ms,
                request_id=request_id,
                exc_info=True,
            )
            raise

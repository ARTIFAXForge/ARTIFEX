from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from artifex.core.middleware import request_id_var


def _get_meta_request_id(explicit_request_id: str | None = None) -> str:
    if explicit_request_id:
        return explicit_request_id
    request_id = request_id_var.get()
    if request_id:
        return request_id
    return f"req_{uuid4().hex}"


def api_success(data: Any) -> dict[str, Any]:
    return {
        "success": True,
        "data": data,
        "error": None,
        "meta": {
            "request_id": _get_meta_request_id(),
            "timestamp": datetime.now(UTC).isoformat(),
        },
    }


def api_error(
    code: str,
    message: str,
    details: list[dict[str, Any]] | None = None,
    *,
    request_id: str | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details

    return {
        "success": False,
        "data": None,
        "error": error,
        "meta": {
            "request_id": _get_meta_request_id(request_id),
            "timestamp": datetime.now(UTC).isoformat(),
        },
    }

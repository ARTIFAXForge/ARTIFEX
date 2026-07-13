from datetime import UTC, datetime
from typing import Any
from uuid import uuid4


def api_success(data: Any) -> dict[str, Any]:
    return {
        "success": True,
        "data": data,
        "error": None,
        "meta": {
            "request_id": f"req_{uuid4().hex}",
            "timestamp": datetime.now(UTC).isoformat(),
        },
    }


def api_error(
    code: str,
    message: str,
    details: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details

    return {
        "success": False,
        "data": None,
        "error": error,
        "meta": {
            "request_id": f"req_{uuid4().hex}",
            "timestamp": datetime.now(UTC).isoformat(),
        },
    }

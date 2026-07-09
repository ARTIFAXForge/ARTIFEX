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

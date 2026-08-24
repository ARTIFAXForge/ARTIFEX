"""Canonical action identity independent of Planner call IDs or JSON key order."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_arguments(arguments: dict[str, Any]) -> str:
    return json.dumps(arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def action_fingerprint(
    tool_name: str,
    arguments: dict[str, Any],
    target_resource: str | None = None,
    workspace_id: str | None = None,
) -> str:
    payload = {
        "tool": tool_name,
        "arguments": arguments,
        "target_resource": target_resource,
        "workspace_id": workspace_id,
    }
    return hashlib.sha256(canonical_arguments(payload).encode("utf-8")).hexdigest()

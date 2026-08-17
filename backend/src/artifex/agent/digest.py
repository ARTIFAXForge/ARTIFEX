"""Canonical JSON and domain-separated digests for Agent contracts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence, Set
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from hashlib import sha256
import json
import math
from uuid import UUID

from pydantic import BaseModel


ACTION_DIGEST_DOMAIN = "artifex.action.v1"
DECISION_BINDING_DIGEST_DOMAIN = "artifex.decision-binding.v1"
DECISION_DIGEST_DOMAIN = "artifex.decision.v1"
SCHEMA_DIGEST_DOMAIN = "artifex.schema.v1"
TOOL_INPUT_DIGEST_DOMAIN = "artifex.tool-input.v1"
TOOL_OUTPUT_DIGEST_DOMAIN = "artifex.tool-output.v1"
TOOL_SPEC_DIGEST_DOMAIN = "artifex.tool-spec.v1"


def canonical_json(value: object) -> str:
    """Serialize the supported JSON value subset with stable number spelling.

    ARTIFEX canonical JSON v1 sorts object keys, preserves sequence order, sorts
    set values by their canonical encoding, emits UTC datetimes with ``Z``, and
    rejects non-finite numbers and non-string mapping keys.
    """

    return _encode(_normalize(value))


def canonical_digest(domain: str, value: object) -> str:
    if not domain or "\x00" in domain:
        raise ValueError("digest domain must be non-empty and cannot contain NUL")
    payload = domain.encode("utf-8") + b"\x00" + canonical_json(value).encode("utf-8")
    return sha256(payload).hexdigest()


def action_digest(value: object) -> str:
    """Digest only a fully validated Action contract, never an arbitrary mapping."""

    from artifex.agent.contracts import ActionDigestPayload

    if not isinstance(value, ActionDigestPayload):
        raise TypeError("action_digest requires ActionDigestPayload")
    validated = ActionDigestPayload.model_validate(value.model_dump(mode="python"))
    return canonical_digest(ACTION_DIGEST_DOMAIN, validated)


def decision_binding_digest(value: object) -> str:
    return canonical_digest(DECISION_BINDING_DIGEST_DOMAIN, value)


def decision_digest(value: object) -> str:
    return canonical_digest(DECISION_DIGEST_DOMAIN, value)


def schema_digest(value: object) -> str:
    return canonical_digest(SCHEMA_DIGEST_DOMAIN, value)


def tool_input_digest(value: object) -> str:
    return canonical_digest(TOOL_INPUT_DIGEST_DOMAIN, value)


def tool_output_digest(value: object) -> str:
    return canonical_digest(TOOL_OUTPUT_DIGEST_DOMAIN, value)


def tool_spec_digest(value: object) -> str:
    return canonical_digest(TOOL_SPEC_DIGEST_DOMAIN, value)


def _normalize(value: object) -> object:
    if isinstance(value, BaseModel):
        return _normalize(value.model_dump(mode="python"))
    if isinstance(value, Enum):
        return _normalize(value.value)
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("canonical datetime must be timezone-aware")
        normalized = value.astimezone(UTC).isoformat(timespec="microseconds")
        return normalized.replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Decimal):
        return _CanonicalNumber(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("canonical JSON does not allow NaN or Infinity")
        return _CanonicalNumber(Decimal(str(value)))
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, Mapping):
        normalized: dict[str, object] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("canonical JSON object keys must be strings")
            normalized[key] = _normalize(item)
        return normalized
    if isinstance(value, Set) and not isinstance(value, (str, bytes, bytearray)):
        normalized_items = [_normalize(item) for item in value]
        return sorted(normalized_items, key=_encode)
    if isinstance(value, Sequence) and not isinstance(
        value,
        (str, bytes, bytearray),
    ):
        return [_normalize(item) for item in value]
    raise TypeError(f"unsupported canonical JSON value: {type(value).__name__}")


class _CanonicalNumber:
    def __init__(self, value: Decimal) -> None:
        if not value.is_finite():
            raise ValueError("canonical JSON does not allow NaN or Infinity")
        self.value = value


def _encode(value: object) -> str:
    if isinstance(value, _CanonicalNumber):
        return _format_decimal(value.value)
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, list):
        return "[" + ",".join(_encode(item) for item in value) + "]"
    if isinstance(value, dict):
        items = (
            f"{_encode(key)}:{_encode(value[key])}"
            for key in sorted(value)
        )
        return "{" + ",".join(items) + "}"
    raise TypeError(f"unsupported normalized value: {type(value).__name__}")


def _format_decimal(value: Decimal) -> str:
    if value == 0:
        return "0"
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


__all__ = [
    "ACTION_DIGEST_DOMAIN",
    "DECISION_BINDING_DIGEST_DOMAIN",
    "DECISION_DIGEST_DOMAIN",
    "SCHEMA_DIGEST_DOMAIN",
    "TOOL_INPUT_DIGEST_DOMAIN",
    "TOOL_OUTPUT_DIGEST_DOMAIN",
    "TOOL_SPEC_DIGEST_DOMAIN",
    "action_digest",
    "canonical_digest",
    "canonical_json",
    "decision_binding_digest",
    "decision_digest",
    "schema_digest",
    "tool_input_digest",
    "tool_output_digest",
    "tool_spec_digest",
]

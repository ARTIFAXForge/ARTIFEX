"""Fail-closed detection for sensitive values entering external search."""

from __future__ import annotations

import re
from artifex.agent.security.capability import DataEgressPolicy

_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d ()-]{7,}\d)(?!\w)")
_SECRET = re.compile(r"(?i)\b(?:api[_ -]?key|token|password|secret|authorization)\b")


def validate_query(query: str, policy: DataEgressPolicy) -> tuple[bool, str | None]:
    if _EMAIL.search(query) and not policy.allow_candidate_email:
        return False, "email"
    if _PHONE.search(query) and not policy.allow_candidate_phone:
        return False, "phone"
    if _SECRET.search(query) and not policy.allow_credentials:
        return False, "credential"
    if re.search(r"\b(?:candidate|resume|internal[_ -]?id|workspace[_ -]?id)\b", query, re.I) and not policy.allow_internal_ids:
        return False, "internal_identifier"
    return True, None

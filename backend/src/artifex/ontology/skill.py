from __future__ import annotations

import re
import unicodedata


_WHITESPACE = re.compile(r"\s+")
_ASCII_TECHNICAL_END = re.compile(r"[a-z0-9+#/.]$", re.IGNORECASE)
_GENERIC_KNOWLEDGE_BASES = frozenset(
    {"行业", "专业", "业务", "相关", "基础", "理论", "通用", "技术"}
)


def normalize_ontology_name(value: str) -> str:
    """Normalize an extracted concept name into a stable lookup key."""
    normalized = unicodedata.normalize("NFKC", value)
    return _WHITESPACE.sub(" ", normalized).strip().casefold()


def canonicalize_skill_concept_name(value: str) -> str:
    """Remove only semantically redundant wrappers from a skill concept.

    The policy is deliberately narrower than fuzzy matching.  It normalizes
    forms whose base concept remains explicit (``Python编程`` -> ``Python``),
    while preserving scope-bearing phrases such as ``面向对象编程``、
    ``Python数据分析`` and generic labels such as ``行业知识``.
    """
    canonical = _WHITESPACE.sub(
        " ",
        unicodedata.normalize("NFKC", value),
    ).strip()
    for suffix in ("编程", "认证", "分析"):
        if not canonical.endswith(suffix):
            continue
        base = canonical[: -len(suffix)].strip()
        if len(base.replace(" ", "")) >= 2 and _ASCII_TECHNICAL_END.search(base):
            return base

    for suffix in ("专业知识", "知识"):
        if not canonical.endswith(suffix):
            continue
        base = canonical[: -len(suffix)].strip()
        if (
            len(base.replace(" ", "")) >= 3
            and base.casefold() not in _GENERIC_KNOWLEDGE_BASES
        ):
            return base
    return canonical


__all__ = ["canonicalize_skill_concept_name", "normalize_ontology_name"]

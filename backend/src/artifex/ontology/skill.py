from __future__ import annotations

import re
import unicodedata


_WHITESPACE = re.compile(r"\s+")


def normalize_ontology_name(value: str) -> str:
    """Normalize an extracted concept name into a stable lookup key."""
    normalized = unicodedata.normalize("NFKC", value)
    return _WHITESPACE.sub(" ", normalized).strip().casefold()


__all__ = ["normalize_ontology_name"]

from __future__ import annotations

import re
import unicodedata


_WHITESPACE = re.compile(r"\s+")


def normalize_resume_skill_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value)
    return _WHITESPACE.sub("", normalized).strip().casefold()


__all__ = ["normalize_resume_skill_name"]

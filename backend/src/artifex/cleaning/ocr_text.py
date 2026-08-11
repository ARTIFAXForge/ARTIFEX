from __future__ import annotations

import re


_HORIZONTAL_WHITESPACE = re.compile(r"[ \t]+")
_CJK = r"[\u3400-\u4dbf\u4e00-\u9fff]"
_CJK_INTERNAL_SPACE = re.compile(rf"(?<={_CJK})\s+(?={_CJK})")
_CJK_SLASH_SPACE = re.compile(rf"(?<={_CJK})\s*/\s*(?={_CJK})")
_SPACE_BEFORE_CJK_PUNCTUATION = re.compile(r"\s+([，。！？：；、）》】』])")
_SPACE_AFTER_CJK_PUNCTUATION = re.compile(r"([，。！？：；、])\s+")
_SPACE_AFTER_CJK_OPENING = re.compile(r"([（《【『])\s+")


def compact_ocr_markdown(value: str) -> str:
    """Compact Docling OCR Markdown without changing line-based structure.

    This intentionally applies only to OCR output. It removes empty lines,
    trims line edges, collapses horizontal whitespace, and fixes spaces that
    OCR commonly inserts inside Chinese text. Markdown headings, lists,
    tables, English word spacing, and non-empty line order are preserved.
    """

    compacted_lines: list[str] = []
    for line in value.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = _HORIZONTAL_WHITESPACE.sub(" ", line).strip()
        line = _CJK_INTERNAL_SPACE.sub("", line)
        line = _CJK_SLASH_SPACE.sub("/", line)
        line = _SPACE_BEFORE_CJK_PUNCTUATION.sub(r"\1", line)
        line = _SPACE_AFTER_CJK_PUNCTUATION.sub(r"\1", line)
        line = _SPACE_AFTER_CJK_OPENING.sub(r"\1", line)
        if line:
            compacted_lines.append(line)
    return "\n".join(compacted_lines)


__all__ = ["compact_ocr_markdown"]

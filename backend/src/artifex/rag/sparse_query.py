"""Deterministic lexical-query normalization for Evidence Sparse Retrieval."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


_QUERY_STOP_PHRASES = frozenset(
    {
        "\u54ea\u4e9b", "\u4ec0\u4e48", "\u6709\u4ec0\u4e48", "\u6709\u54ea", "\u8868\u660e", "\u8bf4\u660e", "\u8bc1\u660e", "\u662f\u5426", "\u4e3a\u4ec0\u4e48",
        "\u9700\u8981", "\u8981\u6c42", "\u76f8\u5173", "\u80fd\u591f", "\u53ef\u4ee5", "\u8bf7\u95ee", "\u4f1a\u4f7f\u7528", "\u4f7f\u7528", "\u548c", "\u4e0e", "\u6216", "\u4ee5\u53ca", "Evidence", "\u8bc1\u636e", "\u672c\u8eab",
        "\u80fd", "\u4ece",
        "which", "what", "does", "show", "evidence", "indicate", "need", "needs",
        "require", "requires", "related", "can", "could", "please",
    }
)

_TECHNICAL_PHRASES = (
    "Semantic Kernel", "Vector Database", "Function Calling", "RESTful API",
    "\u5411\u91cf\u6570\u636e\u5e93", "\u6a21\u578b\u5fae\u8c03", "\u68c0\u7d22\u589e\u5f3a", "\u68c0\u7d22\u589e\u5f3a\u751f\u6210", "\u591a\u667a\u80fd\u4f53", "\u5de5\u7a0b\u5316\u80fd\u529b",
    "AI Agent", "LangChain", "LangGraph", "LlamaIndex", "AutoGen", "Python", "RAG",
    "LLM", "Redis", "DeepSeek", "Claude", "Cursor", "GPT", "MQ", "\u5bb9\u5668\u5316", "\u5de5\u7a0b\u5316", "\u90e8\u7f72",
    "\u6280\u80fd", "\u6280\u672f", "\u80fd\u529b", "\u77e5\u8bc6\u5e93", "\u68c0\u7d22\u589e\u5f3a",
)
_TECHNICAL_PHRASES_SORTED = tuple(sorted(_TECHNICAL_PHRASES, key=len, reverse=True))
_ASCII_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9+#./_-]*")
_CJK_RUN = re.compile(r"[\u3400-\u9fff]+")
_CONTEXT_TERMS = frozenset({"AI", "Agent", "Engineer", "AI Agent", "\u5c97\u4f4d", "\u804c\u4f4d", "\u6280\u80fd", "\u6280\u672f", "\u80fd\u529b"})
_TERM_ALIASES = {
    "\u68c0\u7d22\u589e\u5f3a": ("RAG",),
    "\u68c0\u7d22\u589e\u5f3a\u751f\u6210": ("RAG",),
    "\u5411\u91cf\u6570\u636e\u5e93": ("Vector Database",),
    "\u6a21\u578b\u5fae\u8c03": ("\u5fae\u8c03",),
}


@dataclass(frozen=True, slots=True)
class SparseNormalizedQuery:
    original_query: str
    normalized_query: str
    primary_terms: tuple[str, ...]
    context_terms: tuple[str, ...]
    all_terms: tuple[str, ...]
    normalizer_fallback: bool = False


class SparseQueryNormalizer:
    """Normalize query noise while preserving meaningful technical phrases."""

    def normalize(self, query: str) -> SparseNormalizedQuery:
        original = query
        normalized = unicodedata.normalize("NFKC", query or "")
        normalized = re.sub(r"\s+", " ", normalized).strip()
        protected: list[str] = []
        remainder = normalized
        for phrase in _TECHNICAL_PHRASES_SORTED:
            pattern = re.compile(re.escape(phrase), re.IGNORECASE if phrase.isascii() else 0)
            if pattern.search(remainder):
                protected.append(phrase)
                remainder = pattern.sub(" ", remainder)

        tokens = protected + _ASCII_TOKEN.findall(remainder)
        for run in _CJK_RUN.findall(remainder):
            tokens.extend(part for part in _split_cjk_run(run) if part)
        terms = _unique(term for term in tokens if not _is_stop(term))
        aliases = _unique(alias for term in terms for alias in _TERM_ALIASES.get(term, ()))
        primary = _unique(tuple(term for term in terms if _is_primary(term)) + aliases)
        context = tuple(term for term in terms if term not in primary and _is_context(term))
        all_terms = _unique((*primary, *context, *(term for term in terms if term not in primary and term not in context)))
        fallback = not bool(all_terms)
        if fallback and normalized:
            fallback_terms = _unique(_ASCII_TOKEN.findall(normalized))
            all_terms = fallback_terms
        return SparseNormalizedQuery(original, normalized, primary, context, all_terms, fallback)


def _split_cjk_run(value: str) -> list[str]:
    result: list[str] = []
    remaining = value
    for phrase in _TECHNICAL_PHRASES_SORTED:
        if not any("\u3400" <= char <= "\u9fff" for char in phrase):
            continue
        if phrase in remaining:
            result.append(phrase)
            remaining = remaining.replace(phrase, " ")
    for phrase in sorted(_QUERY_STOP_PHRASES, key=len, reverse=True):
        if any("\u3400" <= char <= "\u9fff" for char in phrase):
            remaining = remaining.replace(phrase, " ")
    result.extend(part for part in re.split(r"[，。！？；：、（）()\s]+", remaining) if part)
    return result


def _is_stop(term: str) -> bool:
    return term.casefold() in {item.casefold() for item in _QUERY_STOP_PHRASES}


def _is_primary(term: str) -> bool:
    return term not in _CONTEXT_TERMS and not (len(term) <= 2 and term.isascii() and term.isalpha())


def _is_context(term: str) -> bool:
    return term in _CONTEXT_TERMS


def _unique(values: tuple[str, ...] | list[str] | object) -> tuple[str, ...]:
    result: list[str] = []
    for value in values:  # type: ignore[union-attr]
        key = value.casefold()
        if key not in {item.casefold() for item in result}:
            result.append(value)
    return tuple(result)


__all__ = ["SparseNormalizedQuery", "SparseQueryNormalizer"]

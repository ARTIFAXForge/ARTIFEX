"""Deterministic canonical normalization for dynamic knowledge claims."""

from __future__ import annotations

import re


def _key(value: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", value.replace("_", " "), flags=re.UNICODE).split()).casefold()


_OCCUPATION_ALIASES = {
    "ai agent developer": "AI Agent Engineer",
    "agent developer": "AI Agent Engineer",
    "agent engineer": "AI Agent Engineer",
    "ai agent engineer": "AI Agent Engineer",
}

_PREDICATE_ALIASES = {
    "requires": "REQUIRES",
    "requires skill": "REQUIRES",
    "needs skill": "REQUIRES",
    "prefers": "PREFERS",
    "mentions": "MENTIONS",
}

_SKILL_ALIASES = {
    "rag": "RAG",
    "retrieval augmented generation": "RAG",
    "retrieval augmented generation rag": "RAG",
    "prompt engineering": "Prompt Engineering",
    "提示工程": "Prompt Engineering",
    "langchain": "LangChain",
    "llama index": "LlamaIndex",
    "llamaindex": "LlamaIndex",
    "function calling": "Function Calling",
    "tool calling": "Function Calling",
    "function calling tool calling": "Function Calling",
    # Keep the repository's existing canonical form for MCP so older
    # knowledge-store consumers remain compatible.
    "mcp": "model context protocol",
    "model context protocol": "model context protocol",
}


def normalize_occupation(value: str, *, target: str | None = None) -> str:
    if target and _key(value) in _OCCUPATION_ALIASES:
        return target
    return _OCCUPATION_ALIASES.get(_key(value), " ".join(value.split()))


def normalize_predicate(value: str) -> str:
    return _PREDICATE_ALIASES.get(_key(value), value.strip().upper())


def normalize_skill(value: str) -> str:
    return _SKILL_ALIASES.get(_key(value), " ".join(value.split()))


def canonical_claim(subject: str, predicate: str, object_: str, *, target: str | None = None) -> tuple[str, str, str]:
    return (
        normalize_occupation(subject, target=target),
        normalize_predicate(predicate),
        normalize_skill(object_),
    )


__all__ = ["canonical_claim", "normalize_occupation", "normalize_predicate", "normalize_skill"]

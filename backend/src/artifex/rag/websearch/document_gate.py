"""Minimal正文相关性 gate between fetching and extraction."""

from __future__ import annotations

from dataclasses import dataclass

from artifex.llm import EmbeddingProvider
from artifex.rag.contracts import FetchedDocument


@dataclass(frozen=True, slots=True)
class DocumentGateResult:
    accepted: bool
    chunks: tuple[str, ...]
    max_score: float
    chunk_count: int


def chunk_text(text: str, *, max_words: int = 700, overlap_words: int = 50) -> tuple[str, ...]:
    words = text.split()
    if not words:
        return ()
    step = max(1, max_words - overlap_words)
    return tuple(" ".join(words[start : start + max_words]) for start in range(0, len(words), step))


async def gate_document(
    document: FetchedDocument,
    *,
    task_text: str,
    embedding_provider: EmbeddingProvider,
    min_score: float = 0.50,
    top_k: int = 3,
) -> DocumentGateResult:
    chunks = chunk_text(document.clean_content)
    if not chunks:
        return DocumentGateResult(False, (), 0.0, 0)
    vectors = await embedding_provider.embed([task_text, *chunks])
    if len(vectors) != len(chunks) + 1:
        raise ValueError("embedding provider returned an invalid document gate batch")
    task_vector = vectors[0]
    scored = sorted(
        (
            sum(a * b for a, b in zip(task_vector, vector, strict=True)),
            chunk,
        )
        for chunk, vector in zip(chunks, vectors[1:], strict=True)
    )
    max_score = scored[-1][0]
    selected = tuple(chunk for _, chunk in sorted(scored, reverse=True)[: max(1, top_k)])
    return DocumentGateResult(max_score >= min_score, selected if max_score >= min_score else (), max_score, len(chunks))


__all__ = ["DocumentGateResult", "chunk_text", "gate_document"]

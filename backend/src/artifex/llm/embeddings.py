from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

import httpx2


class EmbeddingError(RuntimeError):
    """Raised when the configured embedding service cannot produce vectors."""


class EmbeddingProvider(Protocol):
    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one normalized embedding for each input text."""


def _normalize(vector: Sequence[float]) -> list[float]:
    values = [float(value) for value in vector]
    norm = sum(value * value for value in values) ** 0.5
    if norm == 0:
        raise EmbeddingError("embedding service returned a zero vector")
    return [value / norm for value in values]


class OpenAIEmbeddingProvider:
    """Async client for OpenAI-compatible embedding APIs."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None,
        model: str,
        dimension: int,
        timeout_seconds: float = 30.0,
        client: httpx2.AsyncClient | None = None,
    ) -> None:
        self.model = model
        self.dimension = dimension
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = client or httpx2.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers=headers,
            timeout=timeout_seconds,
        )
        if client is not None and headers:
            client.headers.update(headers)
        self._owns_client = client is None

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise ValueError("embedding texts must be non-empty strings")
        try:
            response = await self._client.post(
                "/embeddings",
                json={"model": self.model, "input": list(texts)},
            )
            response.raise_for_status()
            payload: Any = response.json()
        except ValueError:
            raise
        except Exception as error:
            raise EmbeddingError("embedding service request failed") from error

        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list) or len(data) != len(texts):
            raise EmbeddingError("embedding service returned an invalid batch")

        try:
            ordered = sorted(data, key=lambda item: int(item.get("index", 0)))
            vectors = [_normalize(item["embedding"]) for item in ordered]
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            raise EmbeddingError("embedding service returned an invalid vector") from error
        for vector in vectors:
            if len(vector) != self.dimension:
                raise EmbeddingError(
                    f"embedding dimension mismatch: expected {self.dimension}, "
                    f"got {len(vector)}"
                )
        return vectors

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()


__all__ = ["EmbeddingError", "EmbeddingProvider", "OpenAIEmbeddingProvider"]

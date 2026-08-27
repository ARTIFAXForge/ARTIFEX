from __future__ import annotations

import asyncio
from collections.abc import Sequence
from time import monotonic
from typing import Any, Callable, Protocol

import httpx2


class EmbeddingError(RuntimeError):
    """Raised when the configured embedding service cannot produce vectors."""


class EmbeddingCircuitOpenError(EmbeddingError):
    """Raised without network I/O while the embedding circuit is open."""

    def __init__(self, retry_after_seconds: float) -> None:
        self.retry_after_seconds = max(float(retry_after_seconds), 0.0)
        super().__init__(
            "embedding circuit is open; "
            f"retry_after_seconds={self.retry_after_seconds:.3f}"
        )


class EmbeddingProvider(Protocol):
    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one normalized embedding for each input text."""

    async def close(self) -> None:
        """Release provider resources."""


def _normalize(vector: Sequence[float]) -> list[float]:
    values = [float(value) for value in vector]
    norm = sum(value * value for value in values) ** 0.5
    if norm == 0:
        raise EmbeddingError("embedding service returned a zero vector")
    return [value / norm for value in values]


async def embed_documents(
    provider: EmbeddingProvider, texts: Sequence[str]
) -> list[list[float]]:
    method = getattr(provider, "embed_documents", None)
    return await method(texts) if callable(method) else await provider.embed(texts)


async def embed_queries(
    provider: EmbeddingProvider, texts: Sequence[str]
) -> list[list[float]]:
    method = getattr(provider, "embed_queries", None)
    return await method(texts) if callable(method) else await provider.embed(texts)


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
        circuit_failure_threshold: int = 2,
        circuit_cooldown_seconds: float = 30.0,
        client: httpx2.AsyncClient | None = None,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if circuit_failure_threshold < 1:
            raise ValueError("embedding circuit failure threshold must be positive")
        if circuit_cooldown_seconds <= 0:
            raise ValueError("embedding circuit cooldown must be positive")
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
        self._circuit_failure_threshold = circuit_failure_threshold
        self._circuit_cooldown_seconds = circuit_cooldown_seconds
        self._clock = clock
        self._circuit_lock = asyncio.Lock()
        self._consecutive_failures = 0
        self._circuit_opened_at: float | None = None
        self._half_open_probe_in_flight = False

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise ValueError("embedding texts must be non-empty strings")
        half_open_probe = await self._before_request()
        try:
            response = await self._client.post(
                "/embeddings",
                json={"model": self.model, "input": list(texts)},
            )
            response.raise_for_status()
            payload: Any = response.json()
        except asyncio.CancelledError:
            await self._release_aborted_probe(half_open_probe)
            raise
        except httpx2.HTTPStatusError as error:
            failure = EmbeddingError(
                "embedding service request failed: "
                f"http_status={error.response.status_code}"
            )
            await self._record_failure(half_open_probe)
            raise failure from error
        except Exception as error:
            await self._record_failure(half_open_probe)
            raise EmbeddingError(
                f"embedding service request failed: error_type={type(error).__name__}"
            ) from error

        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list) or len(data) != len(texts):
            await self._record_failure(half_open_probe)
            raise EmbeddingError("embedding service returned an invalid batch")

        try:
            ordered = sorted(data, key=lambda item: int(item.get("index", 0)))
            vectors = [_normalize(item["embedding"]) for item in ordered]
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            await self._record_failure(half_open_probe)
            raise EmbeddingError(
                "embedding service returned an invalid vector"
            ) from error
        for vector in vectors:
            if len(vector) != self.dimension:
                await self._record_failure(half_open_probe)
                raise EmbeddingError(
                    f"embedding dimension mismatch: expected {self.dimension}, "
                    f"got {len(vector)}"
                )
        await self._record_success()
        return vectors

    async def _before_request(self) -> bool:
        async with self._circuit_lock:
            if self._circuit_opened_at is None:
                return False
            elapsed = self._clock() - self._circuit_opened_at
            remaining = self._circuit_cooldown_seconds - elapsed
            if remaining > 0 or self._half_open_probe_in_flight:
                raise EmbeddingCircuitOpenError(max(remaining, 0.0))
            self._half_open_probe_in_flight = True
            return True

    async def _record_success(self) -> None:
        async with self._circuit_lock:
            self._consecutive_failures = 0
            self._circuit_opened_at = None
            self._half_open_probe_in_flight = False

    async def _record_failure(self, half_open_probe: bool) -> None:
        async with self._circuit_lock:
            if self._circuit_opened_at is None or half_open_probe:
                self._consecutive_failures += 1
                if (
                    half_open_probe
                    or self._consecutive_failures >= self._circuit_failure_threshold
                ):
                    self._circuit_opened_at = self._clock()
            self._half_open_probe_in_flight = False

    async def _release_aborted_probe(self, half_open_probe: bool) -> None:
        if not half_open_probe:
            return
        async with self._circuit_lock:
            self._half_open_probe_in_flight = False
            self._circuit_opened_at = self._clock()

    def circuit_diagnostics(self) -> dict[str, object]:
        opened_at = self._circuit_opened_at
        retry_after = (
            max(
                self._circuit_cooldown_seconds - (self._clock() - opened_at),
                0.0,
            )
            if opened_at is not None
            else 0.0
        )
        return {
            "state": "open" if opened_at is not None else "closed",
            "consecutive_failures": self._consecutive_failures,
            "failure_threshold": self._circuit_failure_threshold,
            "retry_after_seconds": round(retry_after, 3),
            "half_open_probe_in_flight": self._half_open_probe_in_flight,
        }

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()


class LocalSentenceTransformerEmbeddingProvider:
    """Lazy, non-blocking local SentenceTransformer embedding provider."""

    def __init__(
        self,
        *,
        model: str,
        dimension: int,
        device: str = "cpu",
        batch_size: int = 32,
        cache_dir: str | None = None,
        local_files_only: bool = True,
        model_path: str | None = None,
        query_prefix: str = "",
        document_prefix: str = "",
        model_loader: Callable[..., Any] | None = None,
    ) -> None:
        if not model.strip():
            raise ValueError("local embedding model cannot be empty")
        if dimension < 1:
            raise ValueError("embedding dimension must be positive")
        if batch_size < 1:
            raise ValueError("local embedding batch size must be positive")
        if not device.strip():
            raise ValueError("local embedding device cannot be empty")
        self.model = model
        self.dimension = dimension
        self._device = device
        self._batch_size = batch_size
        self._cache_dir = cache_dir
        self._local_files_only = local_files_only
        self._model_path = model_path or model
        self._query_prefix = query_prefix
        self._document_prefix = document_prefix
        self._model_loader = model_loader
        self._model_instance: Any | None = None
        self._load_error: str | None = None
        self._lock = asyncio.Lock()

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return await self._embed(texts)

    async def embed_queries(self, texts: Sequence[str]) -> list[list[float]]:
        return await self._embed(_with_prefix(texts, self._query_prefix))

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return await self._embed(_with_prefix(texts, self._document_prefix))

    async def _embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise ValueError("embedding texts must be non-empty strings")
        values = list(texts)
        async with self._lock:
            model = await self._load_model()
            try:
                encoded = await asyncio.to_thread(
                    model.encode,
                    values,
                    batch_size=self._batch_size,
                    normalize_embeddings=True,
                    convert_to_numpy=True,
                    show_progress_bar=False,
                )
            except asyncio.CancelledError:
                raise
            except Exception as error:
                raise EmbeddingError(
                    "local embedding inference failed: "
                    f"error_type={type(error).__name__}"
                ) from error
        raw_vectors = encoded.tolist() if hasattr(encoded, "tolist") else encoded
        if not isinstance(raw_vectors, list) or len(raw_vectors) != len(values):
            raise EmbeddingError("local embedding model returned an invalid batch")
        try:
            vectors = [_normalize(vector) for vector in raw_vectors]
        except (TypeError, ValueError, OverflowError) as error:
            raise EmbeddingError(
                "local embedding model returned an invalid vector"
            ) from error
        for vector in vectors:
            if len(vector) != self.dimension:
                raise EmbeddingError(
                    f"embedding dimension mismatch: expected {self.dimension}, "
                    f"got {len(vector)}"
                )
        return vectors

    async def _load_model(self) -> Any:
        if self._model_instance is not None:
            return self._model_instance
        if self._load_error is not None:
            raise EmbeddingError(self._load_error)
        try:
            model = await asyncio.to_thread(self._load_model_sync)
            dimension_getter = getattr(model, "get_embedding_dimension", None)
            if not callable(dimension_getter):
                dimension_getter = model.get_sentence_embedding_dimension
            actual_dimension = await asyncio.to_thread(dimension_getter)
            if int(actual_dimension or 0) != self.dimension:
                raise EmbeddingError(
                    f"embedding dimension mismatch: expected {self.dimension}, "
                    f"got {actual_dimension}"
                )
        except asyncio.CancelledError:
            raise
        except EmbeddingError as error:
            self._load_error = str(error)
            raise
        except Exception as error:
            self._load_error = (
                f"local embedding model load failed: error_type={type(error).__name__}"
            )
            raise EmbeddingError(self._load_error) from error
        self._model_instance = model
        return model

    def _load_model_sync(self) -> Any:
        loader = self._model_loader
        if loader is None:
            from sentence_transformers import SentenceTransformer

            loader = SentenceTransformer
        return loader(
            self._model_path,
            device=None if self._device == "auto" else self._device,
            cache_folder=self._cache_dir,
            local_files_only=self._local_files_only,
        )

    def circuit_diagnostics(self) -> dict[str, object]:
        return {
            "backend": "local",
            "state": "open" if self._load_error is not None else "closed",
            "consecutive_failures": int(self._load_error is not None),
            "failure_threshold": 1,
            "retry_after_seconds": 0.0,
            "half_open_probe_in_flight": False,
            "model_loaded": self._model_instance is not None,
        }

    async def close(self) -> None:
        self._model_instance = None


def _with_prefix(texts: Sequence[str], prefix: str) -> list[str]:
    if not prefix:
        return list(texts)
    return [text if text.startswith(prefix) else f"{prefix}{text}" for text in texts]


__all__ = [
    "EmbeddingCircuitOpenError",
    "EmbeddingError",
    "EmbeddingProvider",
    "LocalSentenceTransformerEmbeddingProvider",
    "OpenAIEmbeddingProvider",
    "embed_documents",
    "embed_queries",
]

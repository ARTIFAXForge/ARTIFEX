import asyncio
import json

import httpx2
import pytest

from artifex.llm.embeddings import (
    EmbeddingCircuitOpenError,
    EmbeddingError,
    LocalSentenceTransformerEmbeddingProvider,
    OpenAIEmbeddingProvider,
    embed_documents,
    embed_queries,
)


def test_openai_embedding_provider_calls_compatible_api_and_normalizes() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.0, 2.0]},
                    {"index": 0, "embedding": [3.0, 0.0]},
                ]
            },
            request=request,
        )

    async def run() -> list[list[float]]:
        async with httpx2.AsyncClient(
            base_url="https://embedding.example/v1",
            transport=httpx2.MockTransport(handler),
        ) as client:
            provider = OpenAIEmbeddingProvider(
                base_url="https://embedding.example/v1",
                api_key="test-secret",
                model="text-embedding-v4",
                dimension=2,
                client=client,
            )
            return await provider.embed(["Python", "数据分析"])

    vectors = asyncio.run(run())

    assert vectors == [[1.0, 0.0], [0.0, 1.0]]
    assert requests[0].url.path == "/v1/embeddings"
    assert requests[0].headers["authorization"] == "Bearer test-secret"
    assert json.loads(requests[0].content)["model"] == "text-embedding-v4"


def test_openai_embedding_provider_rejects_dimension_mismatch() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={"data": [{"index": 0, "embedding": [1.0]}]},
            request=request,
        )

    async def run() -> None:
        async with httpx2.AsyncClient(
            base_url="https://embedding.example/v1",
            transport=httpx2.MockTransport(handler),
        ) as client:
            provider = OpenAIEmbeddingProvider(
                base_url="https://embedding.example/v1",
                api_key=None,
                model="embedding-model",
                dimension=2,
                client=client,
            )
            await provider.embed(["text"])

    with pytest.raises(EmbeddingError, match="dimension mismatch"):
        asyncio.run(run())


def test_embedding_circuit_opens_without_repeating_failed_network_calls() -> None:
    calls = 0
    now = 10.0

    def clock() -> float:
        return now

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(401, request=request)

    async def run() -> None:
        async with httpx2.AsyncClient(
            base_url="https://embedding.example/v1",
            transport=httpx2.MockTransport(handler),
        ) as client:
            provider = OpenAIEmbeddingProvider(
                base_url="https://embedding.example/v1",
                api_key="invalid",
                model="embedding-model",
                dimension=2,
                circuit_failure_threshold=2,
                circuit_cooldown_seconds=30,
                client=client,
                clock=clock,
            )
            for _ in range(2):
                with pytest.raises(EmbeddingError, match="http_status=401"):
                    await provider.embed(["text"])
            with pytest.raises(EmbeddingCircuitOpenError) as caught:
                await provider.embed(["text"])
            assert caught.value.retry_after_seconds == 30
            assert provider.circuit_diagnostics()["state"] == "open"

    asyncio.run(run())
    assert calls == 2


def test_embedding_circuit_closes_after_successful_half_open_probe() -> None:
    calls = 0
    current_time = [10.0]

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx2.Response(503, request=request)
        return httpx2.Response(
            200,
            json={"data": [{"index": 0, "embedding": [1.0, 0.0]}]},
            request=request,
        )

    async def run() -> None:
        async with httpx2.AsyncClient(
            base_url="https://embedding.example/v1",
            transport=httpx2.MockTransport(handler),
        ) as client:
            provider = OpenAIEmbeddingProvider(
                base_url="https://embedding.example/v1",
                api_key=None,
                model="embedding-model",
                dimension=2,
                circuit_failure_threshold=1,
                circuit_cooldown_seconds=30,
                client=client,
                clock=lambda: current_time[0],
            )
            with pytest.raises(EmbeddingError, match="http_status=503"):
                await provider.embed(["text"])
            with pytest.raises(EmbeddingCircuitOpenError):
                await provider.embed(["text"])
            current_time[0] = 41.0
            assert await provider.embed(["text"]) == [[1.0, 0.0]]
            assert provider.circuit_diagnostics()["state"] == "closed"

    asyncio.run(run())
    assert calls == 2


def test_local_embedding_provider_loads_lazily_and_normalizes_off_loop() -> None:
    load_calls: list[tuple[str, dict[str, object]]] = []

    class FakeModel:
        def get_sentence_embedding_dimension(self) -> int:
            return 2

        def encode(self, texts: list[str], **kwargs: object) -> list[list[float]]:
            assert texts == ["中文", "RAG"]
            assert kwargs["normalize_embeddings"] is True
            assert kwargs["batch_size"] == 8
            return [[3.0, 4.0], [0.0, 2.0]]

    def load(model: str, **kwargs: object) -> FakeModel:
        load_calls.append((model, kwargs))
        return FakeModel()

    async def run() -> list[list[float]]:
        provider = LocalSentenceTransformerEmbeddingProvider(
            model="local-model",
            dimension=2,
            device="cpu",
            batch_size=8,
            cache_dir="/models",
            model_loader=load,
        )
        result = await provider.embed(["中文", "RAG"])
        assert provider.circuit_diagnostics()["model_loaded"] is True
        await provider.close()
        return result

    assert asyncio.run(run()) == [[0.6, 0.8], [0.0, 1.0]]
    assert load_calls == [
        (
            "local-model",
            {
                "device": "cpu",
                "cache_folder": "/models",
                "local_files_only": True,
            },
        )
    ]


def test_local_embedding_provider_rejects_model_dimension_mismatch() -> None:
    class FakeModel:
        def get_sentence_embedding_dimension(self) -> int:
            return 3

    provider = LocalSentenceTransformerEmbeddingProvider(
        model="local-model",
        dimension=2,
        model_loader=lambda *_args, **_kwargs: FakeModel(),
    )

    with pytest.raises(EmbeddingError, match="dimension mismatch"):
        asyncio.run(provider.embed(["text"]))
    assert provider.circuit_diagnostics()["state"] == "open"


def test_local_embedding_provider_applies_query_and_document_prefixes() -> None:
    encoded: list[list[str]] = []

    class FakeModel:
        def get_embedding_dimension(self) -> int:
            return 2

        def encode(self, texts: list[str], **_kwargs: object) -> list[list[float]]:
            encoded.append(texts)
            return [[1.0, 0.0] for _ in texts]

    async def run() -> None:
        provider = LocalSentenceTransformerEmbeddingProvider(
            model="intfloat/e5-large-v2",
            model_path="/models/e5-large-v2",
            dimension=2,
            query_prefix="query: ",
            document_prefix="passage: ",
            model_loader=lambda path, **_kwargs: (
                FakeModel() if path == "/models/e5-large-v2" else None
            ),
        )
        await embed_queries(provider, ["RAG"])
        await embed_documents(provider, ["RAG evidence"])

    asyncio.run(run())
    assert encoded == [["query: RAG"], ["passage: RAG evidence"]]

import asyncio
import json

import httpx2
import pytest

from artifex.llm.embeddings import EmbeddingError, OpenAIEmbeddingProvider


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
                model="Qwen/Qwen3-Embedding-0.6B",
                dimension=2,
                client=client,
            )
            return await provider.embed(["Python", "数据分析"])

    vectors = asyncio.run(run())

    assert vectors == [[1.0, 0.0], [0.0, 1.0]]
    assert requests[0].url.path == "/v1/embeddings"
    assert requests[0].headers["authorization"] == "Bearer test-secret"
    assert json.loads(requests[0].content)["model"] == "Qwen/Qwen3-Embedding-0.6B"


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

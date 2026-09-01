"""Cross-encoder reranking for already-retrieved evidence candidates."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from functools import partial
from math import isfinite
from time import perf_counter
from typing import Literal, Protocol, Sequence

import httpx2
from loguru import logger

from artifex.rag.hybrid_retrieval import HybridCandidate
from artifex.rag.telemetry import RetrievalTelemetry


@dataclass(frozen=True, slots=True)
class RerankDocument:
    evidence_id: str
    text: str


@dataclass(frozen=True, slots=True)
class RerankResult:
    evidence_id: str
    raw_score: float | None
    score: float
    rank: int


class RerankerProvider(Protocol):
    async def rerank(
        self,
        *,
        query: str,
        documents: list[RerankDocument],
        top_k: int,
    ) -> list[RerankResult]: ...

    async def warmup(self) -> None: ...

    def diagnostics(self) -> dict[str, object]: ...

    async def close(self) -> None: ...


class RemoteRerankerProvider:
    """Async client for TEI and SiliconFlow-compatible ``/rerank`` APIs."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None,
        model_name: str,
        timeout_ms: int,
        protocol: Literal["tei", "siliconflow"] = "tei",
        client: httpx2.AsyncClient | None = None,
    ) -> None:
        if not base_url.strip():
            raise ValueError("remote reranker base URL cannot be empty")
        if not model_name.strip():
            raise ValueError("remote reranker model cannot be empty")
        if timeout_ms < 1:
            raise ValueError("reranker timeout must be positive")
        if protocol not in {"tei", "siliconflow"}:
            raise ValueError("reranker protocol must be tei or siliconflow")
        self.model_name = model_name
        self.protocol = protocol
        self.timeout_ms = timeout_ms
        self.device = "remote"
        self.fp16_effective: bool | None = None
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = client or httpx2.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers=headers,
            timeout=timeout_ms / 1000,
        )
        if client is not None and headers:
            client.headers.update(headers)
        self._owns_client = client is None
        self._warmup_ms: int | None = None

    async def warmup(self) -> None:
        started = perf_counter()
        await self.rerank(
            query="warmup",
            documents=[RerankDocument("warmup", "warmup evidence reranker")],
            top_k=1,
        )
        self._warmup_ms = round((perf_counter() - started) * 1000)

    def diagnostics(self) -> dict[str, object]:
        return {
            "provider": "remote",
            "protocol": self.protocol,
            "model": self.model_name,
            "device": self.device,
            "fp16_effective": self.fp16_effective,
            "timeout_ms": self.timeout_ms,
            "warmup_ms": self._warmup_ms,
        }

    async def rerank(
        self,
        *,
        query: str,
        documents: list[RerankDocument],
        top_k: int,
    ) -> list[RerankResult]:
        if top_k < 1:
            raise ValueError("top_k must be positive")
        if not query.strip():
            raise ValueError("reranker query cannot be empty")
        if not documents:
            return []
        if any(not document.text.strip() for document in documents):
            raise ValueError("reranker documents cannot be empty")

        started = perf_counter()
        try:
            request_body: dict[str, object]
            if self.protocol == "siliconflow":
                request_body = {
                    "model": self.model_name,
                    "query": query,
                    "documents": [document.text for document in documents],
                    "return_documents": False,
                    "top_n": min(top_k, len(documents)),
                }
            else:
                request_body = {
                    "query": query,
                    "texts": [document.text for document in documents],
                    "raw_scores": False,
                    "return_text": False,
                }
            response = await self._client.post(
                "/rerank",
                json=request_body,
            )
            response.raise_for_status()
            payload: object = response.json()
        except httpx2.HTTPStatusError as error:
            raise RuntimeError(
                "remote reranker request failed: "
                f"http_status={error.response.status_code}"
            ) from error
        except Exception as error:
            raise RuntimeError(
                "remote reranker request failed: "
                f"error_type={type(error).__name__}"
            ) from error

        if self.protocol == "siliconflow":
            if not isinstance(payload, dict):
                raise RuntimeError("remote reranker returned an invalid batch")
            payload_items: object = payload.get("results")
            if not isinstance(payload_items, list) or not payload_items:
                raise RuntimeError("remote reranker returned an invalid batch")
            if len(payload_items) > len(documents):
                raise RuntimeError("remote reranker returned an invalid batch")
            score_key = "relevance_score"
        else:
            if not isinstance(payload, list) or len(payload) != len(documents):
                raise RuntimeError("remote reranker returned an invalid batch")
            payload_items = payload
            score_key = "score"
        seen_indices: set[int] = set()
        parsed: list[RerankResult] = []
        try:
            for item in payload_items:
                if not isinstance(item, dict):
                    raise TypeError("rank must be an object")
                index = item["index"]
                score = item[score_key]
                if isinstance(index, bool) or not isinstance(index, int):
                    raise TypeError("rank index must be an integer")
                if index < 0 or index >= len(documents) or index in seen_indices:
                    raise ValueError("rank index is out of bounds or duplicated")
                seen_indices.add(index)
                parsed_score = float(score)
                if not isfinite(parsed_score):
                    raise ValueError("rank score must be finite")
                parsed.append(
                    RerankResult(
                        evidence_id=documents[index].evidence_id,
                        raw_score=None,
                        score=_clamp(parsed_score),
                        rank=0,
                    )
                )
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            raise RuntimeError("remote reranker returned an invalid rank") from error

        parsed.sort(key=lambda item: (-item.score, item.evidence_id))
        ranked = [
            replace(result, rank=rank)
            for rank, result in enumerate(parsed[:top_k], start=1)
        ]
        logger.info(
            "event=evidence_reranker_inference_completed provider=remote "
            "model={} candidate_count={} inference_ms={} timeout_ms={}",
            self.model_name,
            len(documents),
            round((perf_counter() - started) * 1000),
            self.timeout_ms,
        )
        return ranked

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()


class BGERerankerProvider:
    """Lazy, process-local FlagEmbedding provider.

    Loading is deferred until the first enabled search so a missing model or
    optional dependency degrades Evidence Retrieval instead of preventing the
    whole ARTIFEX application from starting.
    """

    def __init__(
        self,
        *,
        model_name: str,
        batch_size: int,
        use_fp16: bool,
        timeout_ms: int,
        device: str = "auto",
        cache_dir: str | None = None,
        max_length: int = 512,
        query_max_length: int = 256,
    ) -> None:
        if batch_size < 1 or timeout_ms < 1:
            raise ValueError("reranker batch size and timeout must be positive")
        self.model_name = model_name
        self.batch_size = batch_size
        self.use_fp16 = use_fp16
        self.timeout_ms = timeout_ms
        if device not in {"auto", "cpu", "cuda", "cuda:0"}:
            raise ValueError("reranker device must be auto, cpu, cuda or cuda:0")
        self.device_requested = device
        self.cache_dir = cache_dir
        self.max_length = max_length
        self.query_max_length = query_max_length
        self._model = None
        self._load_lock = asyncio.Lock()
        self._load_task: asyncio.Task | None = None
        self._load_ms: int | None = None
        self._warmup_ms: int | None = None
        self._device: str | None = None
        self._fp16_effective: bool | None = None

    async def _get_model(self):
        if self._model is not None:
            return self._model
        async with self._load_lock:
            if self._load_task is None:
                self._load_task = asyncio.create_task(asyncio.to_thread(self._load_model))
            load_task = self._load_task
        self._model = await asyncio.shield(load_task)
        return self._model

    async def warmup(self) -> None:
        """Load the model and execute one real score before serving requests."""
        started = perf_counter()
        model = await self._get_model()
        await asyncio.to_thread(
            partial(
                model.compute_score,
                [["warmup", "warmup evidence reranker"]],
                batch_size=1,
                normalize=True,
            )
        )
        self._warmup_ms = round((perf_counter() - started) * 1000)
        logger.info(
            "event=evidence_reranker_warmup_completed model={} device={} warmup_ms={}",
            self.model_name,
            self.device,
            self._warmup_ms,
        )

    @property
    def device(self) -> str:
        return self._device or self.device_requested

    @property
    def fp16_effective(self) -> bool | None:
        return self._fp16_effective

    def diagnostics(self) -> dict[str, object]:
        return {
            "provider": "bge",
            "model": self.model_name,
            "device_requested": self.device_requested,
            "device": self.device,
            "fp16_requested": self.use_fp16,
            "fp16_effective": self._fp16_effective,
            "cache_dir": self.cache_dir,
            "load_ms": self._load_ms,
            "warmup_ms": self._warmup_ms,
            "timeout_ms": self.timeout_ms,
            "max_length": self.max_length,
            "query_max_length": self.query_max_length,
        }

    def _load_model(self):
        try:
            from FlagEmbedding import FlagReranker
        except ImportError as error:
            raise RuntimeError("FlagEmbedding is not installed") from error
        use_fp16 = self.use_fp16
        cuda_available = False
        try:
            import torch

            cuda_available = bool(torch.cuda.is_available())
            use_fp16 = use_fp16 and cuda_available and self.device_requested != "cpu"
        except ImportError:
            use_fp16 = False
        if self.device_requested in {"cuda", "cuda:0"} and not cuda_available:
            raise RuntimeError("reranker device requested CUDA but torch.cuda.is_available() is false")
        devices = None if self.device_requested == "auto" else self.device_requested
        started = perf_counter()
        logger.info(
            "event=evidence_reranker_initialization_started model={} device_requested={} cuda_available={} fp16_requested={} fp16_effective={} cache_dir={}",
            self.model_name,
            self.device_requested,
            cuda_available,
            self.use_fp16,
            use_fp16,
            self.cache_dir,
        )
        model = FlagReranker(
            self.model_name,
            use_fp16=use_fp16,
            devices=devices,
            cache_dir=self.cache_dir,
            batch_size=self.batch_size,
            max_length=self.max_length,
            query_max_length=self.query_max_length,
        )
        self._load_ms = round((perf_counter() - started) * 1000)
        self._fp16_effective = use_fp16
        self._device = _model_device(model, fallback="cuda:0" if cuda_available and self.device_requested != "cpu" else "cpu")
        logger.info(
            "event=evidence_reranker_initialized provider=bge model={} device={} cuda_available={} fp16_requested={} fp16_effective={} load_ms={} cache_dir={}",
            self.model_name,
            self.device,
            cuda_available,
            self.use_fp16,
            use_fp16,
            self._load_ms,
            self.cache_dir,
        )
        return model

    async def rerank(
        self,
        *,
        query: str,
        documents: list[RerankDocument],
        top_k: int,
    ) -> list[RerankResult]:
        if top_k < 1:
            raise ValueError("top_k must be positive")
        if not documents:
            return []
        # Model loading belongs to application lifecycle/warmup.  Do not let
        # an online inference timeout cancel or poison the shared load task.
        model = await self._get_model()
        pairs = self._prepare_pairs(model, query, documents)
        started = perf_counter()
        try:
            scores = await asyncio.wait_for(
                asyncio.to_thread(
                    partial(
                        model.compute_score,
                        pairs,
                        batch_size=self.batch_size,
                        normalize=True,
                    )
                ),
                timeout=self.timeout_ms / 1000,
            )
        except asyncio.TimeoutError:
            raise TimeoutError(f"evidence reranker timed out after {self.timeout_ms}ms") from None
        logger.info(
            "event=evidence_reranker_inference_completed model={} device={} fp16={} candidate_count={} inference_ms={} timeout_ms={}",
            self.model_name,
            self.device,
            self.fp16_effective,
            len(documents),
            round((perf_counter() - started) * 1000),
            self.timeout_ms,
        )
        if isinstance(scores, (float, int)) and len(documents) == 1:
            scores = [scores]
        if not isinstance(scores, Sequence) or len(scores) != len(documents):
            raise RuntimeError("reranker returned an invalid score batch")
        ranked = sorted(
            (
                RerankResult(
                    evidence_id=document.evidence_id,
                    raw_score=None,
                    score=_clamp(float(score)),
                    rank=0,
                )
                for document, score in zip(documents, scores, strict=True)
            ),
            key=lambda item: (-item.score, item.evidence_id),
        )
        return [replace(result, rank=index) for index, result in enumerate(ranked[:top_k], start=1)]

    async def close(self) -> None:
        self._model = None
        self._load_task = None

    def _prepare_pairs(self, model: object, query: str, documents: list[RerankDocument]) -> list[list[str]]:
        tokenizer = getattr(model, "tokenizer", None)
        if tokenizer is None:
            # FlagEmbedding normally exposes its tokenizer. Keep a bounded
            # fallback for compatible providers that do not expose it.
            return [[query[: self.query_max_length * 4], document.text[: self.max_length * 4]] for document in documents]

        def truncate(text: str, max_length: int) -> str:
            encoded = tokenizer(text, truncation=True, max_length=max_length, add_special_tokens=True)
            return tokenizer.decode(encoded["input_ids"], skip_special_tokens=True)

        query_text = truncate(query, self.query_max_length)
        return [[query_text, truncate(document.text, self.max_length)] for document in documents]


@dataclass(frozen=True, slots=True)
class EvidenceRerankOutcome:
    candidates: list[HybridCandidate]
    degraded: bool
    latency_ms: int
    failed: bool


class EvidenceReranker:
    """Thin orchestration layer between Hybrid RRF and Evidence Policy."""

    def __init__(self, provider: RerankerProvider, telemetry: RetrievalTelemetry | None = None) -> None:
        self._provider = provider
        self._telemetry = telemetry or RetrievalTelemetry(enabled=False)

    async def rerank(
        self,
        *,
        query: str,
        candidates: list[HybridCandidate],
        top_k: int,
    ) -> EvidenceRerankOutcome:
        started = perf_counter()
        if not candidates:
            return EvidenceRerankOutcome([], False, 0, False)
        documents = [
            RerankDocument(evidence_id=candidate.evidence_id, text=_rerank_text(candidate))
            for candidate in candidates
        ]
        max_passage_length = max((len(document.text) for document in documents), default=0)
        attributes = {
            "candidate_count": len(documents),
            "query_length": len(query),
            "max_passage_length": max_passage_length,
            "timeout_ms": getattr(self._provider, "timeout_ms", None),
            "device": getattr(self._provider, "device", "unknown"),
            "fp16": getattr(self._provider, "fp16_effective", None),
        }
        with self._telemetry.span("evidence.rerank", attributes) as span:
            try:
                scores = await self._provider.rerank(
                    query=query,
                    documents=documents,
                    top_k=top_k,
                )
                score_by_id = {item.evidence_id: item for item in scores}
                ranked = [
                    replace(
                        candidate,
                        rerank_raw_score=score_by_id[candidate.evidence_id].raw_score,
                        rerank_score=score_by_id[candidate.evidence_id].score,
                        rerank_rank=score_by_id[candidate.evidence_id].rank,
                    )
                    for candidate in candidates
                    if candidate.evidence_id in score_by_id
                ]
                ranked.sort(key=lambda item: (-float(item.rerank_score or 0), item.evidence_id))
                outcome = EvidenceRerankOutcome(ranked[:top_k], False, round((perf_counter() - started) * 1000), False)
                span.set_attributes({"success": True, "degraded": False, "inference_ms": outcome.latency_ms})
                logger.debug(
                    "Evidence reranker enabled=true provider={} candidate_count={} reranked_count={} latency_ms={} failed=false degraded=false",
                    type(self._provider).__name__,
                    len(candidates),
                    len(outcome.candidates),
                    outcome.latency_ms,
                )
                return outcome
            except Exception as error:
                span.record_exception(error)
                span.set_attributes({"success": False, "degraded": True, "exception_type": type(error).__name__})
                logger.exception(
                    "event=evidence_reranker_failed provider={} model={} device={} candidate_count={} timeout_ms={} elapsed_ms={} exception_type={} exception_message={}",
                    type(self._provider).__name__,
                    getattr(self._provider, "model_name", "unknown"),
                    getattr(self._provider, "device", "unknown"),
                    len(candidates),
                    getattr(self._provider, "timeout_ms", None),
                    round((perf_counter() - started) * 1000),
                    type(error).__name__,
                    str(error),
                )
                return EvidenceRerankOutcome(candidates[:top_k], True, round((perf_counter() - started) * 1000), True)


def _rerank_text(candidate: HybridCandidate) -> str:
    row = candidate.row
    subject = ""
    if row.entity is not None:
        subject = getattr(row.entity, "canonical_name", "") or ""
    elif row.relation is not None:
        subject = getattr(row.relation, "relation_type", "") or ""
    title = getattr(row.document, "title", "") or ""
    evidence = getattr(row.evidence, "evidence_text", "") or ""
    return "\n".join(part for part in (subject, title, evidence) if part).strip()


def _clamp(value: float) -> float:
    return min(max(value, 0.0), 1.0)


def _model_device(model: object, *, fallback: str) -> str:
    for candidate in (
        getattr(model, "device", None),
        getattr(getattr(model, "model", None), "device", None),
    ):
        if candidate is not None:
            return str(candidate)
    return fallback


__all__ = [
    "BGERerankerProvider",
    "EvidenceRerankOutcome",
    "EvidenceReranker",
    "RerankDocument",
    "RerankResult",
    "RerankerProvider",
    "RemoteRerankerProvider",
]

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Header, status
from fastapi.responses import JSONResponse
from time import perf_counter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.evidence import (
    EvidenceDetailData,
    EvidenceDebugSearchRequest,
    EvidenceSearchData,
    EvidenceSearchRequest,
    EvidenceSearchResult,
    EvidenceRetrievalMetadata,
    EvidenceSource,
    GraphEvidenceData,
)
from artifex.api.schemas.data_source import ErrorResponse
from artifex.identity.permissions import Permission
from artifex.models.extraction import Evidence
from artifex.models.raw_job_posting import RawJobPosting
from artifex.storage.postgres.evidence_retrieval import (
    EvidenceRetrievalRepository,
    EvidenceRow,
)
from artifex.storage.qdrant.evidence import (
    DenseEvidenceRetriever,
    DenseEvidenceUnavailable,
    SparseBm25EvidenceRetriever,
)
from artifex.rag.hybrid_retrieval import (
    HybridEvidenceRetriever,
    HybridEvidenceUnavailable,
)
from artifex.rag.evidence_policy import EvidenceRetrievalPolicy
from artifex.rag.reranker import EvidenceReranker
from artifex.rag.telemetry import RetrievalTelemetry
from artifex.core.settings import Settings

router = APIRouter(
    prefix="/dev/evidence", tags=["dev-evidence"], route_class=AccessControlledRoute
)

retrieval_router = APIRouter(
    prefix="/evidence", tags=["evidence-retrieval"], route_class=AccessControlledRoute
)
debug_router = APIRouter(
    prefix="/internal/evidence/debug",
    tags=["internal-evidence-debug"],
    route_class=AccessControlledRoute,
)


def _retrieval_result(
    row: EvidenceRow,
    *,
    sparse_score: float | None = None,
    sparse_rank: int | None = None,
    dense_score: float | None = None,
    dense_rank: int | None = None,
    rrf_rank: int | None = None,
    rrf_score: float | None = None,
    rerank_raw_score: float | None = None,
    rerank_rank: int | None = None,
    rerank_score: float | None = None,
    final_rank: int | None = None,
    policy_score: float | None = None,
    policy_metadata: dict[str, object] | None = None,
) -> EvidenceSearchResult:
    evidence = row.evidence
    confidence = (
        row.relation.confidence
        if row.relation is not None
        else row.entity.confidence
        if row.entity is not None
        else row.version.quality_score
    )
    return EvidenceSearchResult(
        evidence_id=evidence.evidence_id,
        knowledge_id=row.document.document_id,
        entity_id=evidence.entity_id,
        relation_id=evidence.relation_id,
        version_id=evidence.version_id,
        content=evidence.evidence_text,
        confidence=float(confidence),
        source=EvidenceSource(
            source_id=row.source.source_id,
            source_type=row.source.source_type,
            url=evidence.source_url,
        ),
        retrieval=(
            EvidenceRetrievalMetadata(
                sparse_score=sparse_score,
                sparse_rank=sparse_rank,
                dense_score=dense_score,
                dense_rank=dense_rank,
                rrf_rank=rrf_rank,
                rrf_score=rrf_score,
                rerank_raw_score=rerank_raw_score,
                rerank_rank=rerank_rank,
                rerank_score=rerank_score,
                final_rank=final_rank,
                policy=policy_metadata,
            )
            if any(
                value is not None
                for value in (
                    sparse_score,
                    sparse_rank,
                    dense_score,
                    dense_rank,
                    rrf_rank,
                    rrf_score,
                    rerank_raw_score,
                    rerank_rank,
                    rerank_score,
                    final_rank,
                )
            )
            else None
        ),
        created_at=evidence.created_at,
        published_at=row.document.published_at,
        policy_score=policy_score,
    )


@retrieval_router.post(
    "/search",
    response_model=dict,
    operation_id="searchEvidence",
    responses={status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse}},
)
@require_workspace(Permission.CATALOG_READ)
async def search_dynamic_evidence(
    payload: EvidenceSearchRequest,
    repository: FromDishka[EvidenceRetrievalRepository],
    dense_retriever: FromDishka[DenseEvidenceRetriever],
    sparse_retriever: FromDishka[SparseBm25EvidenceRetriever],
    hybrid_retriever: FromDishka[HybridEvidenceRetriever],
    evidence_policy: FromDishka["EvidenceRetrievalPolicy"],
    evidence_reranker: FromDishka[EvidenceReranker],
    settings: FromDishka[Settings],
    telemetry: FromDishka[RetrievalTelemetry],
    workspace_header: str = Header(alias="X-Workspace-ID"),
) -> dict[str, object]:
    if workspace_header != payload.workspace_id:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content=api_error("WORKSPACE_MISMATCH", "workspace_id 与当前工作区不一致"),
        )
    if payload.retrieval_mode == "hybrid":
        root_span = None
        root_context = telemetry.root(
            workspace_id=payload.workspace_id,
            retrieval_mode=payload.retrieval_mode,
            top_k=payload.top_k,
            query=payload.query,
        )
        root_span = root_context.__enter__()
        candidate_k = max(
            payload.top_k,
            settings.evidence_sparse_top_k,
            settings.evidence_dense_top_k,
            settings.evidence_rerank_candidate_k
            if settings.evidence_rerank_enabled
            else 0,
        )
        try:
            hybrid = await hybrid_retriever.search(
                workspace_id=payload.workspace_id,
                query=payload.query,
                top_k=candidate_k,
                version_id=payload.version_id,
            )
        except HybridEvidenceUnavailable as error:
            root_context.__exit__(type(error), error, error.__traceback__)
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content=api_error("HYBRID_RETRIEVAL_UNAVAILABLE", str(error)),
            )
        candidates_for_policy = hybrid.candidates
        rerank_degraded = False
        rerank_failed = False
        try:
            with telemetry.span(
                "evidence.hard_filter", {"before_count": len(hybrid.candidates)}
            ) as filter_span:
                hard_filtered = evidence_policy.filter_candidates(
                    hybrid.candidates,
                    workspace_id=payload.workspace_id,
                )
                filter_span.set_attributes(
                    {
                        "after_count": len(hard_filtered),
                        "filtered_count": len(hybrid.candidates) - len(hard_filtered),
                    }
                )
            candidates_for_policy = hard_filtered
            if settings.evidence_rerank_enabled:
                reranked = await evidence_reranker.rerank(
                    query=payload.query,
                    candidates=hard_filtered,
                    top_k=min(settings.evidence_rerank_output_k, payload.top_k),
                )
                candidates_for_policy = reranked.candidates
                rerank_degraded = reranked.degraded
                rerank_failed = reranked.failed
            candidates = evidence_policy.apply(
                candidates_for_policy,
                workspace_id=payload.workspace_id,
                top_k=min(payload.top_k, settings.evidence_final_top_k)
                if settings.evidence_rerank_enabled
                else payload.top_k,
            )
            policy_degraded = False
        except Exception:
            candidates = candidates_for_policy[: payload.top_k]
            policy_degraded = True
        with telemetry.span(
            "evidence.finalize", {"input_count": len(candidates)}
        ) as finalize_span:
            data = EvidenceSearchData(
                query=payload.query,
                retrieval_mode="hybrid",
                degraded_mode=hybrid.degraded_mode,
                results=[
                    _retrieval_result(
                        item.row,
                        sparse_rank=item.sparse_rank,
                        sparse_score=item.sparse_score,
                        dense_rank=item.dense_rank,
                        dense_score=item.dense_score,
                        rrf_rank=item.rrf_rank,
                        rrf_score=item.rrf_score,
                        rerank_raw_score=item.rerank_raw_score,
                        rerank_rank=item.rerank_rank,
                        rerank_score=item.rerank_score,
                        final_rank=rank,
                        policy_score=item.policy_score,
                        policy_metadata=item.policy_metadata,
                    )
                    for rank, item in enumerate(candidates, start=1)
                ],
            )
            finalize_span.set_attribute("final_result_count", len(data.results))
        if policy_degraded:
            data.degraded_mode = (
                "policy_degraded"
                if data.degraded_mode is None
                else f"{data.degraded_mode},policy_degraded"
            )
        if rerank_degraded:
            data.degraded_mode = (
                "rerank_degraded"
                if data.degraded_mode is None
                else f"{data.degraded_mode},rerank_degraded"
            )
        if rerank_failed:
            data.degraded_mode = (
                "rerank_failed"
                if data.degraded_mode is None
                else f"{data.degraded_mode},rerank_failed"
            )
        if root_span is not None:
            root_span.set_attributes(
                {
                    "final_result_count": len(data.results),
                    "sparse_degraded": data.degraded_mode == "sparse_only",
                    "dense_degraded": data.degraded_mode == "dense_only",
                    "rerank_degraded": rerank_degraded,
                    "policy_degraded": policy_degraded,
                }
            )
        response_data = data.model_dump(mode="json")
        response_data["trace_id"] = (
            RetrievalTelemetry.trace_id(root_span) if root_span is not None else None
        )
        root_context.__exit__(None, None, None)
        return api_success(response_data)
    if payload.retrieval_mode == "dense":
        try:
            dense_rows = await dense_retriever.search(
                workspace_id=payload.workspace_id,
                query=payload.query,
                top_k=payload.top_k,
                version_id=payload.version_id,
            )
        except (DenseEvidenceUnavailable, ValueError) as error:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content=api_error("DENSE_RETRIEVAL_UNAVAILABLE", str(error)),
            )
        data = EvidenceSearchData(
            query=payload.query,
            retrieval_mode="dense",
            results=[
                _retrieval_result(
                    item.row, dense_score=item.dense_score, dense_rank=item.dense_rank
                )
                for item in dense_rows
            ],
        )
        return api_success(data.model_dump(mode="json"))
    try:
        rows = await sparse_retriever.search(
            workspace_id=payload.workspace_id,
            query=payload.query,
            top_k=payload.top_k,
            version_id=payload.version_id,
        )
    except Exception as error:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=api_error(
                "SPARSE_RETRIEVAL_UNAVAILABLE",
                f"{type(error).__name__}: {error}",
            ),
        )
    data = EvidenceSearchData(
        query=payload.query,
        retrieval_mode="sparse",
        results=[
            _retrieval_result(row, sparse_rank=rank, sparse_score=row.sparse_score)
            for rank, row in enumerate(rows, start=1)
        ],
    )
    return api_success(data.model_dump(mode="json"))


@debug_router.post("/search", response_model=dict, operation_id="debugEvidenceSearch")
@require_workspace(Permission.CATALOG_READ)
async def debug_evidence_search(
    payload: EvidenceDebugSearchRequest,
    hybrid_retriever: FromDishka[HybridEvidenceRetriever],
    evidence_policy: FromDishka["EvidenceRetrievalPolicy"],
    evidence_reranker: FromDishka[EvidenceReranker],
    settings: FromDishka[Settings],
    telemetry: FromDishka[RetrievalTelemetry],
    workspace_header: str = Header(alias="X-Workspace-ID"),
) -> dict[str, object] | JSONResponse:
    """Return rank evolution for an explicitly enabled internal debug surface."""
    if not settings.evidence_debug_api_enabled:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("DEBUG_DISABLED", "Evidence debug API 未启用"),
        )
    if workspace_header != payload.workspace_id:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content=api_error("WORKSPACE_MISMATCH", "workspace_id 与当前工作区不一致"),
        )
    started = perf_counter()
    timings: dict[str, int] = {}
    root_context = telemetry.root(
        workspace_id=payload.workspace_id,
        retrieval_mode=payload.retrieval_mode,
        top_k=payload.top_k,
        query=payload.query,
    )
    root_span = root_context.__enter__()
    try:
        stage_started = perf_counter()
        candidate_k = max(
            payload.top_k,
            settings.evidence_sparse_top_k,
            settings.evidence_dense_top_k,
            settings.evidence_rerank_candidate_k
            if settings.evidence_rerank_enabled
            else 0,
        )
        hybrid = await hybrid_retriever.search(
            workspace_id=payload.workspace_id,
            query=payload.query,
            top_k=candidate_k,
            version_id=payload.version_id,
        )
        timings["hybrid_ms"] = round((perf_counter() - stage_started) * 1000)
        stage_started = perf_counter()
        with telemetry.span(
            "evidence.hard_filter", {"before_count": len(hybrid.candidates)}
        ) as filter_span:
            hard_filtered = evidence_policy.filter_candidates(
                hybrid.candidates, workspace_id=payload.workspace_id
            )
            filter_span.set_attributes(
                {
                    "after_count": len(hard_filtered),
                    "filtered_count": len(hybrid.candidates) - len(hard_filtered),
                }
            )
        timings["hard_filter_ms"] = round((perf_counter() - stage_started) * 1000)
        stage_started = perf_counter()
        reranked = (
            await evidence_reranker.rerank(
                query=payload.query,
                candidates=hard_filtered,
                top_k=min(settings.evidence_rerank_output_k, payload.top_k),
            )
            if settings.evidence_rerank_enabled
            else None
        )
        timings["rerank_ms"] = round((perf_counter() - stage_started) * 1000)
        policy_candidates = (
            reranked.candidates if reranked is not None else hard_filtered
        )
        stage_started = perf_counter()
        final = evidence_policy.apply(
            policy_candidates, workspace_id=payload.workspace_id, top_k=payload.top_k
        )
        timings["policy_ms"] = round((perf_counter() - stage_started) * 1000)
    except (HybridEvidenceUnavailable, ValueError) as error:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=api_error("DEBUG_RETRIEVAL_UNAVAILABLE", str(error)),
        )
    finally:
        root_context.__exit__(None, None, None)

    def stage(items: list, score_name: str) -> list[dict[str, object]]:
        ordered = sorted(
            items,
            key=lambda item: (
                getattr(item, score_name)
                if getattr(item, score_name) is not None
                else float("-inf")
            ),
            reverse=True,
        )
        result = []
        for rank, item in enumerate(ordered, start=1):
            result.append(
                {
                    "evidence_id": item.evidence_id,
                    "rank": rank,
                    "score": getattr(item, score_name),
                }
            )
        return result

    return api_success(
        {
            "query": payload.query,
            "workspace_id": payload.workspace_id,
            "retrieval_mode": "hybrid",
            "trace_id": RetrievalTelemetry.trace_id(root_span),
            "timings": {
                **timings,
                "total_ms": round((perf_counter() - started) * 1000),
            },
            "degraded_mode": hybrid.degraded_mode,
            "stages": {
                "sparse": stage(hybrid.candidates, "sparse_score"),
                "dense": stage(hybrid.candidates, "dense_score"),
                "rrf": stage(hybrid.candidates, "rrf_score"),
                "hard_filter": [item.evidence_id for item in hard_filtered],
                "rerank": stage(reranked.candidates, "rerank_score")
                if reranked
                else [],
                "final": stage(final, "policy_score"),
            },
            "provenance": {
                "candidate_count": len(hybrid.candidates),
                "hard_filtered_count": len(hard_filtered),
                "reranker_enabled": settings.evidence_rerank_enabled,
                "policy_enabled": evidence_policy.settings.enabled,
            },
        }
    )


@retrieval_router.get(
    "/{evidence_id}",
    response_model=dict,
    operation_id="getDynamicEvidence",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.CATALOG_READ)
async def get_dynamic_evidence(
    evidence_id: str,
    workspace_id: str,
    repository: FromDishka[EvidenceRetrievalRepository],
    workspace_header: str = Header(alias="X-Workspace-ID"),
) -> dict[str, object] | JSONResponse:
    if workspace_header != workspace_id:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content=api_error("WORKSPACE_MISMATCH", "workspace_id 与当前工作区不一致"),
        )
    row = await repository.get(workspace_id=workspace_id, evidence_id=evidence_id)
    if row is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("EVIDENCE_NOT_FOUND", f"证据不存在: {evidence_id}"),
        )
    data = EvidenceDetailData(
        **_retrieval_result(row).model_dump(),
        locator=row.evidence.locator_json,
    )
    return api_success(data.model_dump(mode="json"))


@router.get("/{workspace_id}/{evidence_id}", response_model=dict)
@require_workspace(Permission.CATALOG_READ, path=True)
async def get_evidence(
    workspace_id: str,
    evidence_id: str,
    session: FromDishka[AsyncSession],
) -> dict[str, object] | JSONResponse:
    row = await session.execute(
        select(Evidence, RawJobPosting)
        .join(RawJobPosting, RawJobPosting.raw_posting_id == Evidence.raw_posting_id)
        .where(
            Evidence.workspace_id == workspace_id, Evidence.evidence_id == evidence_id
        )
    )
    item = row.one_or_none()
    if item is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("EVIDENCE_NOT_FOUND", f"证据不存在: {evidence_id}"),
        )
    evidence, posting = item
    data = GraphEvidenceData(
        evidence_id=evidence.evidence_id,
        text=evidence.source_text,
        excerpt=evidence.text_span,
        source_name=posting.title,
        source_id=posting.source_id,
        source_url=posting.source_url,
        published_at=posting.published_at,
        collected_at=posting.collected_at,
        created_at=evidence.created_at,
    )
    return api_success(data.model_dump(mode="json"))


__all__ = ["debug_router", "retrieval_router", "router"]

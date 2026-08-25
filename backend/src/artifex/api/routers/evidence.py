from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Header, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.evidence import (
    EvidenceDetailData,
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
from artifex.storage.postgres.evidence_retrieval import EvidenceRetrievalRepository, EvidenceRow
from artifex.storage.qdrant.evidence import DenseEvidenceRetriever, DenseEvidenceUnavailable

router = APIRouter(prefix="/dev/evidence", tags=["dev-evidence"], route_class=AccessControlledRoute)

retrieval_router = APIRouter(prefix="/evidence", tags=["evidence-retrieval"], route_class=AccessControlledRoute)


def _retrieval_result(row: EvidenceRow, *, dense_score: float | None = None, dense_rank: int | None = None) -> EvidenceSearchResult:
    evidence = row.evidence
    confidence = row.relation.confidence if row.relation is not None else row.entity.confidence if row.entity is not None else row.version.quality_score
    return EvidenceSearchResult(
        evidence_id=evidence.evidence_id,
        knowledge_id=row.document.document_id,
        entity_id=evidence.entity_id,
        relation_id=evidence.relation_id,
        version_id=evidence.version_id,
        content=evidence.evidence_text,
        confidence=float(confidence),
        source=EvidenceSource(source_id=row.source.source_id, source_type=row.source.source_type, url=evidence.source_url),
        retrieval=(
            EvidenceRetrievalMetadata(dense_score=dense_score, dense_rank=dense_rank)
            if dense_score is not None and dense_rank is not None
            else None
        ),
        created_at=evidence.created_at,
        published_at=row.document.published_at,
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
    workspace_header: str = Header(alias="X-Workspace-ID"),
) -> dict[str, object]:
    if workspace_header != payload.workspace_id:
        return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content=api_error("WORKSPACE_MISMATCH", "workspace_id 与当前工作区不一致"))
    if payload.retrieval_mode == "dense":
        try:
            dense_rows = await dense_retriever.search(
                workspace_id=payload.workspace_id,
                query=payload.query,
                top_k=payload.top_k,
                version_id=payload.version_id,
            )
        except (DenseEvidenceUnavailable, ValueError) as error:
            return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=api_error("DENSE_RETRIEVAL_UNAVAILABLE", str(error)))
        data = EvidenceSearchData(
            query=payload.query,
            results=[_retrieval_result(item.row, dense_score=item.dense_score, dense_rank=item.dense_rank) for item in dense_rows],
        )
        return api_success(data.model_dump(mode="json"))
    rows = await repository.search(workspace_id=payload.workspace_id, query=payload.query, top_k=payload.top_k, version_id=payload.version_id)
    data = EvidenceSearchData(
        query=payload.query,
        results=[_retrieval_result(row) for row in rows],
    )
    return api_success(data.model_dump(mode="json"))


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
        return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content=api_error("WORKSPACE_MISMATCH", "workspace_id 与当前工作区不一致"))
    row = await repository.get(workspace_id=workspace_id, evidence_id=evidence_id)
    if row is None:
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=api_error("EVIDENCE_NOT_FOUND", f"证据不存在: {evidence_id}"))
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
        .where(Evidence.workspace_id == workspace_id, Evidence.evidence_id == evidence_id)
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


__all__ = ["retrieval_router", "router"]

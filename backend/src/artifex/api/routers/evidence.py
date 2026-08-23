from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.evidence import GraphEvidenceData
from artifex.identity.permissions import Permission
from artifex.models.extraction import Evidence
from artifex.models.raw_job_posting import RawJobPosting

router = APIRouter(prefix="/dev/evidence", tags=["dev-evidence"], route_class=AccessControlledRoute)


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


__all__ = ["router"]

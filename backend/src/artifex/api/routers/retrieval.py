from dataclasses import asdict

from fastapi import APIRouter, Header, status
from fastapi.responses import JSONResponse
from dishka.integrations.fastapi import FromDishka

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.unified_retrieval import UnifiedRetrievalRequest
from artifex.identity.permissions import Permission
from artifex.rag.unified_retrieval import RetrievalOrchestrator, RetrievalRequest

router = APIRouter(prefix="/retrieval", tags=["retrieval"], route_class=AccessControlledRoute)


@router.post(
    "/query",
    operation_id="unifiedRetrievalQuery",
    response_model=dict,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ErrorResponse},
    },
)
@require_workspace(Permission.CATALOG_READ)
async def unified_retrieval_query(
    payload: UnifiedRetrievalRequest,
    orchestrator: FromDishka[RetrievalOrchestrator],
    workspace_header: str = Header(alias="X-Workspace-ID"),
) -> dict[str, object] | JSONResponse:
    if workspace_header != payload.workspace_id:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content=api_error("WORKSPACE_MISMATCH", "workspace_id 与当前工作区不一致"),
        )
    try:
        bundle = await orchestrator.retrieve(RetrievalRequest(
            query=payload.query,
            workspace_id=payload.workspace_id,
            top_k=payload.top_k,
            version_id=payload.version_id,
        ))
    except RuntimeError as exc:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=api_error("RETRIEVAL_UNAVAILABLE", str(exc)),
        )
    return api_success({
        "query": bundle.query,
        "route_plan": {
            "routes": [route.value for route in bundle.route_plan.routes],
            "confidence": bundle.route_plan.confidence,
            "reason": bundle.route_plan.reason,
            "matched_intents": list(bundle.route_plan.matched_intents),
            "decision_version": bundle.route_plan.decision_version,
        },
        "sql_results": [asdict(result) for result in bundle.sql_results],
        "evidence_results": [asdict(result) for result in bundle.evidence_results],
        "graph_results": [asdict(result) for result in bundle.graph_results],
        "route_status": {key: value.value for key, value in bundle.route_status.items()},
        "latency": dict(bundle.latency),
        "degraded": bundle.degraded,
        "trace_id": bundle.trace_id,
        "errors": dict(bundle.errors),
    })


__all__ = ["router"]

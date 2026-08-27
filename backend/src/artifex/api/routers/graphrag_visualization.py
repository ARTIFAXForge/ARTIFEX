from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, HTTPException, Query, status

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_success
from artifex.api.schemas.graphrag_visualization import GraphRAGQueryRequest
from artifex.api.schemas.data_source import ErrorResponse
from artifex.core.settings import Settings
from artifex.identity.permissions import Permission
from artifex.rag.graphrag.exceptions import GraphRAGError
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.rag.graphrag.visualization import GraphRAGVisualizationService
from artifex.rag.graphrag.provenance import GraphRAGProvenanceService

router = APIRouter(
    prefix="/dev/graphrag", tags=["dev-graphrag"], route_class=AccessControlledRoute
)


def _service(settings: Settings) -> GraphRAGVisualizationService:
    return GraphRAGVisualizationService(settings.graphrag_storage_path)


def _provenance_service(settings: Settings) -> GraphRAGProvenanceService:
    return GraphRAGProvenanceService(settings.graphrag_storage_path)


@router.get("/{workspace_id}/graph")
@require_workspace(Permission.CATALOG_READ, path=True)
async def get_graphrag_graph(
    workspace_id: str,
    settings: FromDishka[Settings],
    community_id: str | None = None,
    entity_id: str | None = None,
    hops: int = Query(1, ge=1, le=2),
):
    try:
        return api_success(
            _service(settings).graph(
                workspace_id, community_id=community_id, entity_id=entity_id, hops=hops
            )
        )
    except GraphRAGError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get("/{workspace_id}/entities/{entity_id}")
@require_workspace(Permission.CATALOG_READ, path=True)
async def get_graphrag_entity(
    workspace_id: str, entity_id: str, settings: FromDishka[Settings]
):
    try:
        return api_success(_service(settings).detail(workspace_id, "entity", entity_id))
    except GraphRAGError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get("/{workspace_id}/relationships/{relationship_id}")
@require_workspace(Permission.CATALOG_READ, path=True)
async def get_graphrag_relationship(
    workspace_id: str, relationship_id: str, settings: FromDishka[Settings]
):
    try:
        return api_success(
            _service(settings).detail(workspace_id, "relationship", relationship_id)
        )
    except GraphRAGError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get(
    "/{workspace_id}/entities/{entity_id}/provenance",
    operation_id="getGraphRAGEntityProvenance",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.CATALOG_READ, path=True)
async def get_graphrag_entity_provenance(
    workspace_id: str, entity_id: str, settings: FromDishka[Settings]
):
    try:
        return api_success(
            _provenance_service(settings).entity(workspace_id, entity_id)
        )
    except GraphRAGError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get(
    "/{workspace_id}/relationships/{relationship_id}/provenance",
    operation_id="getGraphRAGRelationshipProvenance",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
@require_workspace(Permission.CATALOG_READ, path=True)
async def get_graphrag_relationship_provenance(
    workspace_id: str, relationship_id: str, settings: FromDishka[Settings]
):
    try:
        return api_success(
            _provenance_service(settings).relationship(workspace_id, relationship_id)
        )
    except GraphRAGError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.post("/{workspace_id}/query")
@require_workspace(Permission.CATALOG_READ, path=True)
async def query_graphrag(
    workspace_id: str,
    payload: GraphRAGQueryRequest,
    graph_rag_retriever: FromDishka[GraphRAGRetriever],
):
    try:
        result = await graph_rag_retriever.local_search(
            workspace_id,
            payload.query,
            version_id=payload.version_id,
        )
        return api_success(
            {
                "query": payload.query,
                "answer": None,
                "context": result.context,
                "metadata": result.metadata,
            }
        )
    except GraphRAGError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc


__all__ = ["router"]

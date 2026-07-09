from dishka.integrations.fastapi import DishkaRoute
from fastapi import APIRouter

from artifex.api.responses import api_success


router = APIRouter(
    prefix="/health",
    tags=["health"],
    route_class=DishkaRoute,
)


@router.get("")
async def health_check() -> dict[str, object]:
    return api_success(
        {
            "status": "ok",
            "service": "artifex-api",
            "version": "0.1.0",
        }
    )


@router.get("/dependencies")
async def dependency_health_check() -> dict[str, object]:
    return api_success(
        {
            "postgres": {"status": "unknown", "latency_ms": None},
            "neo4j": {"status": "unknown", "latency_ms": None},
            "vector_store": {"status": "unknown", "latency_ms": None},
            "llm": {"status": "unknown", "latency_ms": None},
        }
    )

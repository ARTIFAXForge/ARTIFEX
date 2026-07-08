from dishka.integrations.fastapi import DishkaRoute
from fastapi import APIRouter, status


router = APIRouter(
    prefix="/health",
    tags=["health"],
    route_class=DishkaRoute,
)


@router.get("")
async def health_check() -> dict[str, str]:
    return {
        "status": "ok",
        "message": "Service is running",
    }
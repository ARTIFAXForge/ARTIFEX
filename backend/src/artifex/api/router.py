# app/api/router.py

from fastapi import APIRouter

from artifex.api.routers.audit import router as audit_router
from artifex.api.routers.data_sources import router as data_sources_router
from artifex.api.routers.fields import router as fields_router
from artifex.api.routers.graphs import router as graphs_router
from artifex.api.routers.health import router as health_router
from artifex.api.routers.imports import router as imports_router
from artifex.api.routers.jobs import router as jobs_router
from artifex.api.routers.matching import (
    learning_paths_router,
    recommendations_router,
    router as matches_router,
)
from artifex.api.routers.reviews import router as reviews_router
from artifex.api.routers.skills import router as skills_router

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(health_router)
api_router.include_router(data_sources_router)
api_router.include_router(fields_router)
api_router.include_router(graphs_router)
api_router.include_router(imports_router)
api_router.include_router(jobs_router)
api_router.include_router(skills_router)
api_router.include_router(reviews_router)
api_router.include_router(audit_router)
api_router.include_router(matches_router)
api_router.include_router(recommendations_router)
api_router.include_router(learning_paths_router)

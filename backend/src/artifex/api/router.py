# app/api/router.py

from fastapi import APIRouter

from artifex.api.routers.agent import router as agent_router
from artifex.api.routers.audit import router as audit_router
from artifex.api.routers.auth import router as auth_router
from artifex.api.routers.data_sources import router as data_sources_router
from artifex.api.routers.dashboard import router as dashboard_router
from artifex.api.routers.emerging_jobs import router as emerging_jobs_router
from artifex.api.routers.evaluation import router as evaluation_router
from artifex.api.routers.evolution import router as evolution_router
from artifex.api.routers.ecosystem_trends import router as ecosystem_trends_router
from artifex.api.routers.panorama import router as panorama_router
from artifex.api.routers.extractions import router as extractions_router
from artifex.api.routers.evidence import debug_router as evidence_debug_router
from artifex.api.routers.evidence import retrieval_router as evidence_retrieval_router
from artifex.api.routers.evidence import router as evidence_router
from artifex.api.routers.extraction_runs import router as extraction_runs_router
from artifex.api.routers.fields import router as fields_router
from artifex.api.routers.graphs import router as graphs_router
from artifex.api.routers.graphrag_visualization import (
    router as graphrag_visualization_router,
)
from artifex.api.routers.health import router as health_router
from artifex.api.routers.imports import router as imports_router
from artifex.api.routers.jobs import router as jobs_router
from artifex.api.routers.matching import router as matching_router
from artifex.api.routers.recommendations import router as recommendations_router
from artifex.api.routers.resumes import router as resumes_router
from artifex.api.routers.resume_workbench import router as resume_workbench_router
from artifex.api.routers.resume_workbench_analysis import (
    router as resume_workbench_analysis_router,
)
from artifex.api.routers.resume_skills import router as resume_skills_router
from artifex.api.routers.skills import router as skills_router
from artifex.api.routers.source_discovery import router as source_discovery_router
from artifex.api.routers.sso import router as sso_router
from artifex.api.routers.workspaces import router as workspaces_router

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(health_router)
api_router.include_router(agent_router)
api_router.include_router(auth_router)
api_router.include_router(sso_router)
api_router.include_router(workspaces_router)
api_router.include_router(data_sources_router)
api_router.include_router(dashboard_router)
api_router.include_router(source_discovery_router)
api_router.include_router(emerging_jobs_router)
api_router.include_router(evaluation_router)
api_router.include_router(evolution_router)
api_router.include_router(ecosystem_trends_router)
api_router.include_router(panorama_router)
api_router.include_router(extractions_router)
api_router.include_router(evidence_router)
api_router.include_router(extraction_runs_router)
api_router.include_router(evidence_retrieval_router)
api_router.include_router(evidence_debug_router)
api_router.include_router(fields_router)
api_router.include_router(graphs_router)
api_router.include_router(graphrag_visualization_router)
api_router.include_router(imports_router)
api_router.include_router(jobs_router)
api_router.include_router(skills_router)
api_router.include_router(audit_router)
api_router.include_router(resumes_router)
api_router.include_router(resume_workbench_router)
api_router.include_router(resume_workbench_analysis_router)
api_router.include_router(resume_skills_router)
api_router.include_router(matching_router)
api_router.include_router(recommendations_router)

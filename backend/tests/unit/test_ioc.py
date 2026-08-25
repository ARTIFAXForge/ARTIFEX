import asyncio

import pytest

from artifex.cleaning import (
    DocumentCleaningService,
    JobPostingCleaner,
    MarkItDownDocumentConverter,
    RapidOcrDocumentConverter,
    ResumeCleaningService,
)
from artifex.agent.stream import AgentWorkspaceEventQueryService
from artifex.core.settings import Settings
from artifex.extraction import JobPostingExtractor, ResumeExtractor
from artifex.evaluation import JobQualityEvaluator
from artifex.evolution.context_classifier import EvolutionContextClassifier
from artifex.evolution.ecosystem_reviewer import EcosystemImpactReviewer
from artifex.evolution.supplement_worker import RoleCapabilitySupplementWorker
from artifex.graph.sync_worker import GraphSyncWorker
from artifex.ingestion.import_worker import ImportWorker
from artifex.ingestion.job_quality_worker import JobQualityScoringWorker
from artifex.ingestion.resume_worker import ResumeWorker
from artifex.ioc.container import create_container
from artifex.llm import (
    LLM_AGENT_PLANNER_COMPONENT,
    LLM_EVOLUTION_CONTEXT_COMPONENT,
    LLM_JOB_EXTRACTION_COMPONENT,
    LLM_RESUME_EXTRACTION_COMPONENT,
    LLMCapacityLimiter,
    StructuredLLMRuntime,
)
from artifex.ontology.skill_abstain_reviewer import SkillAbstainReviewer
from artifex.ontology.resume_skill_service import ResumeSkillService
from artifex.ontology.skill_resolution_worker import SkillResolutionWorker
from artifex.storage.postgres.skill_resolution import SkillResolutionRunLock
from tests.fakes import FakeStructuredLLMRuntime


def test_container_provides_application_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ARTIFEX_NEO4J_USER", "neo4j")
    monkeypatch.setenv("ARTIFEX_NEO4J_PASSWORD", "neo4j-secret")
    monkeypatch.setenv("ARTIFEX_NEO4J_DB", "neo4j")
    monkeypatch.setenv("ARTIFEX_POSTGRES_HOST", "localhost")
    monkeypatch.setenv("ARTIFEX_POSTGRES_PORT", "5432")
    monkeypatch.setenv("ARTIFEX_POSTGRES_USER", "artifex_user")
    monkeypatch.setenv("ARTIFEX_POSTGRES_PASSWORD", "postgres-secret")
    monkeypatch.setenv("ARTIFEX_POSTGRES_DB", "artifex_db")

    async def resolve_settings() -> Settings:
        container = create_container()
        try:
            return await container.get(Settings)
        finally:
            await container.close()

    settings = asyncio.run(resolve_settings())
    assert settings.llm_profile("job_extraction").model == "unit-test"


def test_container_provides_agent_workspace_event_query_service() -> None:
    async def resolve_service() -> AgentWorkspaceEventQueryService:
        container = create_container()
        try:
            async with container() as request_container:
                return await request_container.get(AgentWorkspaceEventQueryService)
        finally:
            await container.close()

    service = asyncio.run(resolve_service())

    assert isinstance(service, AgentWorkspaceEventQueryService)


def test_container_closes_application_scoped_llm_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = FakeStructuredLLMRuntime()

    async def resolve_runtime() -> StructuredLLMRuntime:
        monkeypatch.setattr(
            "artifex.ioc.provider.create_llm_runtime",
            lambda _settings, *, scenario: runtime,
        )
        container = create_container()
        try:
            resolved = await container.get(
                StructuredLLMRuntime,
                component=LLM_JOB_EXTRACTION_COMPONENT,
            )
            assert runtime.closed is False
            return resolved
        finally:
            await container.close()

    resolved = asyncio.run(resolve_runtime())

    assert resolved is runtime
    assert runtime.closed is True


def test_container_routes_distinct_llm_profiles_to_components(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtimes: dict[str, FakeStructuredLLMRuntime] = {}

    def fake_runtime(
        settings: Settings,
        *,
        scenario: str,
    ) -> FakeStructuredLLMRuntime:
        model_name = settings.llm_profile(scenario).model
        runtime = FakeStructuredLLMRuntime(model_name=model_name)
        runtimes[scenario] = runtime
        return runtime

    monkeypatch.setattr("artifex.ioc.provider.create_llm_runtime", fake_runtime)

    async def resolve_profiles() -> tuple[
        StructuredLLMRuntime,
        StructuredLLMRuntime,
        StructuredLLMRuntime,
        StructuredLLMRuntime,
        JobQualityEvaluator,
        EvolutionContextClassifier,
    ]:
        container = create_container()
        try:
            return (
                await container.get(
                    StructuredLLMRuntime,
                    component=LLM_JOB_EXTRACTION_COMPONENT,
                ),
                await container.get(
                    StructuredLLMRuntime,
                    component=LLM_RESUME_EXTRACTION_COMPONENT,
                ),
                await container.get(
                    StructuredLLMRuntime,
                    component=LLM_AGENT_PLANNER_COMPONENT,
                ),
                await container.get(
                    StructuredLLMRuntime,
                    component=LLM_EVOLUTION_CONTEXT_COMPONENT,
                ),
                await container.get(JobQualityEvaluator),
                await container.get(EvolutionContextClassifier),
            )
        finally:
            await container.close()

    job, resume, agent, evolution, quality_evaluator, classifier = asyncio.run(
        resolve_profiles()
    )

    assert (
        job.model_name,
        resume.model_name,
        agent.model_name,
        evolution.model_name,
    ) == (
        "unit-test",
        "unit-test",
        "unit-test",
        "unit-test",
    )
    assert set(runtimes) == {
        "job_extraction",
        "resume_extraction",
        "agent_planner",
        "evolution_context",
        "job_quality",
    }
    assert quality_evaluator._runtime is runtimes["job_quality"]
    assert classifier._runtime is evolution
    assert all(runtime.closed for runtime in runtimes.values())


def test_container_provides_singleton_job_posting_cleaner() -> None:
    async def resolve_cleaner() -> tuple[JobPostingCleaner, JobPostingCleaner]:
        container = create_container()
        try:
            first = await container.get(JobPostingCleaner)
            second = await container.get(JobPostingCleaner)
            return first, second
        finally:
            await container.close()

    first, second = asyncio.run(resolve_cleaner())

    assert first is second


def test_container_provides_markitdown_document_cleaning_service() -> None:
    async def resolve_components() -> tuple[
        DocumentCleaningService,
        MarkItDownDocumentConverter,
    ]:
        container = create_container()
        try:
            return (
                await container.get(DocumentCleaningService),
                await container.get(MarkItDownDocumentConverter),
            )
        finally:
            await container.close()

    service, converter = asyncio.run(resolve_components())

    assert isinstance(service, DocumentCleaningService)
    assert isinstance(converter, MarkItDownDocumentConverter)


def test_container_provides_rapidocr_document_converter() -> None:
    async def resolve_converter() -> RapidOcrDocumentConverter:
        container = create_container()
        try:
            return await container.get(RapidOcrDocumentConverter)
        finally:
            await container.close()

    converter = asyncio.run(resolve_converter())

    assert isinstance(converter, RapidOcrDocumentConverter)


def test_container_provides_workers_and_extractor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ARTIFEX_NEO4J_USER", "neo4j")
    monkeypatch.setenv("ARTIFEX_NEO4J_PASSWORD", "neo4j-secret")
    monkeypatch.setenv("ARTIFEX_NEO4J_DB", "neo4j")
    monkeypatch.setenv("ARTIFEX_POSTGRES_USER", "artifex_user")
    monkeypatch.setenv("ARTIFEX_POSTGRES_PASSWORD", "postgres-secret")
    monkeypatch.setenv("ARTIFEX_POSTGRES_DB", "artifex_db")

    async def resolve_components() -> tuple[
        ImportWorker,
        JobQualityScoringWorker,
        SkillResolutionWorker,
        GraphSyncWorker,
        JobPostingExtractor,
        JobQualityEvaluator,
        SkillAbstainReviewer,
        LLMCapacityLimiter,
        SkillResolutionRunLock,
        ResumeWorker,
        ResumeExtractor,
        ResumeCleaningService,
        ResumeSkillService,
        EcosystemImpactReviewer,
        RoleCapabilitySupplementWorker,
    ]:
        container = create_container()
        try:
            async with container() as request_container:
                return (
                    await container.get(ImportWorker),
                    await container.get(JobQualityScoringWorker),
                    await container.get(SkillResolutionWorker),
                    await container.get(GraphSyncWorker),
                    await container.get(JobPostingExtractor),
                    await container.get(JobQualityEvaluator),
                    await container.get(SkillAbstainReviewer),
                    await container.get(LLMCapacityLimiter),
                    await container.get(SkillResolutionRunLock),
                    await container.get(ResumeWorker),
                    await container.get(ResumeExtractor),
                    await container.get(ResumeCleaningService),
                    await request_container.get(ResumeSkillService),
                    await container.get(EcosystemImpactReviewer),
                    await container.get(RoleCapabilitySupplementWorker),
                )
        finally:
            await container.close()

    (
        import_worker,
        job_quality_scoring_worker,
        skill_resolution_worker,
        graph_sync_worker,
        extractor,
        quality_evaluator,
        reviewer,
        limiter,
        run_lock,
        resume_worker,
        resume_extractor,
        resume_cleaner,
        resume_skill_service,
        ecosystem_reviewer,
        supplement_worker,
    ) = asyncio.run(resolve_components())

    assert isinstance(import_worker, ImportWorker)
    assert isinstance(job_quality_scoring_worker, JobQualityScoringWorker)
    assert isinstance(skill_resolution_worker, SkillResolutionWorker)
    assert import_worker._skill_resolution_notifier == skill_resolution_worker.notify
    assert isinstance(graph_sync_worker, GraphSyncWorker)
    assert isinstance(extractor, JobPostingExtractor)
    assert isinstance(quality_evaluator, JobQualityEvaluator)
    assert quality_evaluator._runtime.model_name == "unit-test"
    assert isinstance(reviewer, SkillAbstainReviewer)
    assert isinstance(run_lock, SkillResolutionRunLock)
    assert import_worker._llm_capacity_limiter is limiter
    assert reviewer._capacity_limiter is limiter
    assert skill_resolution_worker._reviewer is reviewer
    assert skill_resolution_worker._global_run_lock is run_lock
    assert isinstance(resume_worker, ResumeWorker)
    assert isinstance(resume_extractor, ResumeExtractor)
    assert isinstance(resume_cleaner, ResumeCleaningService)
    assert isinstance(resume_skill_service, ResumeSkillService)
    assert isinstance(ecosystem_reviewer, EcosystemImpactReviewer)
    assert isinstance(supplement_worker, RoleCapabilitySupplementWorker)
    assert supplement_worker._ecosystem_reviewer is ecosystem_reviewer

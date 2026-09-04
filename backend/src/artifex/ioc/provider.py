from collections.abc import AsyncIterator, Callable
from datetime import timedelta
from pathlib import Path
from typing import Annotated, cast

import httpx2
from dishka import FromComponent, Provider, Scope, provide
from fastapi import Request
from loguru import logger
from neo4j import (
    AsyncDriver,
    AsyncSession as Neo4jAsyncSession,
    AsyncTransaction as Neo4jAsyncTransaction,
)
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from artifex.cleaning import (
    DocumentCleaningService,
    JobPostingCleaner,
    MarkItDownDocumentConverter,
    RapidOcrDocumentConverter,
    RoutedDocumentConverter,
)
from artifex.discovery.job_generator import (
    DirectedJobGenerationService,
    DirectedJobGenerator,
)
from artifex.evolution.context_classifier import EvolutionContextClassifier
from artifex.evolution.ecosystem_reviewer import EcosystemImpactReviewer
from artifex.evolution.ecosystem_topic_modeler import EcosystemTopicModeler
from artifex.evolution.ecosystem_worker import EcosystemTrendScanWorker
from artifex.evolution.job_optimizer import JobOptimizationService, JobOptimizer
from artifex.evolution.service import JobEvolutionService
from artifex.evolution.supplement_worker import RoleCapabilitySupplementWorker
from artifex.panorama.service import PanoramaService
from artifex.agent.control import (
    AgentModelOption,
    AgentRuntimeReadiness,
    RunControlService,
)
from artifex.agent.preferences import AgentWorkbenchPreferenceService
from artifex.agent.notification_delivery import AgentNotificationDeliveryWorker
from artifex.agent.action_service import AgentActionService
from artifex.agent.checkpoint_postgres import AgentCheckpointSaverResource
from artifex.agent.failure_summary import (
    AgentFailureSummaryGenerator,
    LLMAgentFailureSummaryGenerator,
)
from artifex.agent.planner import AgentTurnPlanner
from artifex.agent.operations import AgentOperationQueryService
from artifex.agent.observer import build_agent_planner, build_observed_planner
from artifex.agent.observability.records import UsageRecordSink
from artifex.agent.runtime import DurableAgentGraphRunner, F1B_TOOL_REGISTRY
from artifex.agent.stream import (
    AgentWorkspaceEventQueryService,
    AgentWorkspaceEventReader,
)
from artifex.agent.worker import AgentWorker, GraphAttemptRunner
from artifex.core.auth_methods import AuthMethod, AuthMethodPolicy
from artifex.core.health import HealthCheckService
from artifex.core.settings import Settings
from artifex.extraction import JobPostingExtractor, ResumeExtractor
from artifex.evaluation import JobQualityEvaluator
from artifex.graph.projection_worker import GraphProjectionWorker
from artifex.graph.sync_worker import GraphSyncWorker
from artifex.identity import (
    AuthService,
    AuthAuditService,
    IdentityProviderRegistry,
    LoginRateLimiter,
    OwnerBootstrapService,
    RequestAuthorizer,
    SSOProviderRegistry,
    SSOService,
    SSOStateService,
    WebSocketAuthorizer,
)
from artifex.identity.sso_providers import (
    DingTalkSSOProvider,
    FeishuSSOProvider,
    SSOProvider,
    WeChatSSOProvider,
)
from artifex.identity.security import PasswordHasher
from artifex.identity.workspaces import WorkspaceService
from artifex.llm import (
    LLM_AGENT_PLANNER_COMPONENT,
    LLMCapacityLimiter,
    LLM_EVOLUTION_CONTEXT_COMPONENT,
    LLM_JOB_EXTRACTION_COMPONENT,
    LLM_JOB_QUALITY_COMPONENT,
    LLM_JOB_STATUS_COMPONENT,
    LLM_RESUME_EXTRACTION_COMPONENT,
    LLM_SKILL_PAIR_REVIEW_COMPONENT,
    LLM_SOURCE_PROFILE_COMPONENT,
    EmbeddingProvider,
    LocalSentenceTransformerEmbeddingProvider,
    OpenAIEmbeddingProvider,
    StructuredLLMRuntime,
    create_llm_runtime,
    model_reasoning_profile,
)
from artifex.dashboard.cache import (
    DASHBOARD_CACHE_SESSION_KEY,
    DashboardCache,
    dashboard_cache_max_entries,
    dashboard_cache_ttl_seconds,
)
from artifex.dashboard.service import DashboardService
from artifex.ingestion.data_source_service import DataSourceService
from artifex.evaluation.acceptance.service import EvaluationAcceptanceService
from artifex.evaluation.acceptance.worker import EvaluationAcceptanceWorker
from artifex.evaluation.service import EvaluationService
from artifex.ingestion.import_service import ImportService
from artifex.ingestion.import_worker import ImportWorker
from artifex.ingestion.job_quality_worker import JobQualityScoringWorker
from artifex.ingestion.job_status import (
    JobStatusClassifier,
)
from artifex.ingestion.job_status_llm import AgentLLMPageStatusClassifier
from artifex.ingestion.resume_service import ResumeService
from artifex.ingestion.resume_worker import ResumeWorker
from artifex.ingestion.status_refresh_worker import StatusRefreshWorker
from artifex.ingestion.source_discovery.locator import JobLocatorService
from artifex.ingestion.source_discovery.parser import CrawlExecutor
from artifex.ingestion.source_discovery.profiler import SourceProfiler
from artifex.ingestion.source_discovery.service import SourceDiscoveryService
from artifex.ingestion.source_discovery.worker import SourceDiscoveryWorker
from artifex.matching import MatchingService
from artifex.matching.evidence_engine import EvidenceMatchingEngine
from artifex.ontology.audit_service import AuditLogService
from artifex.ontology.field_service import OccupationFieldService
from artifex.ontology.graph_service import GraphService
from artifex.ontology.extraction_revision import ExtractionRevisionService
from artifex.ontology.extraction_run_service import ExtractionRunQueryService
from artifex.ontology.job_service import JobService
from artifex.ontology.resume_skill_service import ResumeSkillService
from artifex.ontology.skill_abstain_reviewer import SkillAbstainReviewer
from artifex.ontology.skill_resolution_worker import SkillResolutionWorker
from artifex.ontology.skill_semantic_candidates import SkillSemanticCandidateProvider
from artifex.ontology.skill_service import SkillService
from artifex.recommendation import RecommendationService
from artifex.recommendation.planning_engine import CareerGrowthPlanningEngine
from artifex.storage.neo4j import (
    Neo4jSessionFactory,
    create_neo4j_driver,
    create_neo4j_session_factory,
)
from artifex.storage.postgres import (
    AsyncSessionFactory,
    create_postgres_conninfo,
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.qdrant import (
    JobContentEmbeddingIndex,
    QdrantClientManager,
    create_qdrant_client,
)
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.agent import AgentControlRepository
from artifex.storage.postgres.agent_actions import AgentActionRepository
from artifex.storage.postgres.data_sources import DataSourceRepository
from artifex.storage.postgres.dashboard import DashboardRepository
from artifex.storage.postgres.evaluation import EvaluationRepository
from artifex.storage.postgres.evaluation_acceptance import (
    EvaluationAcceptanceRepository,
)
from artifex.storage.postgres.evidence_retrieval import EvidenceRetrievalRepository
from artifex.storage.qdrant.evidence import (
    DenseEvidenceRetriever,
    EvidenceVectorProjectionBuilder,
)
from artifex.storage.qdrant.catalog import CatalogCorpus, CatalogSemanticIndex
from artifex.rag.catalog_projection import CatalogProjectionBuilder
from artifex.rag.hybrid_retrieval import HybridEvidenceRetriever
from artifex.rag.evidence_policy import EvidencePolicySettings, EvidenceRetrievalPolicy
from artifex.rag.evidence_projection_worker import EvidenceProjectionWorker
from artifex.rag.reranker import (
    BGERerankerProvider,
    EvidenceReranker,
    RemoteRerankerProvider,
    RerankerProvider,
)
from artifex.rag.telemetry import RetrievalTelemetry
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.rag.graphrag.artifex_adapter import (
    ArtifexGraphRAGAdapter,
    Neo4jGraphExpander,
    PostgresProvenanceResolver,
)
from artifex.rag.unified_retrieval import (
    EvidenceRetrieverAdapter,
    GraphRetrieverAdapter,
    RetrievalOrchestrator,
    RuleQueryRouter,
    SQLRetriever,
    RetrieverType,
)
from artifex.storage.postgres.discovery import EmergingRoleDiscoveryRepository
from artifex.storage.postgres.ecosystem_trends import EcosystemTrendRepository
from artifex.storage.postgres.ecosystem_skill_candidates import (
    EcosystemSkillCandidateRepository,
)
from artifex.storage.postgres.role_capability import RoleCapabilityRepository
from artifex.storage.postgres.panorama import PanoramaRepository
from artifex.storage.postgres.extractions import ExtractionRepository
from artifex.storage.postgres.fields import OccupationFieldRepository
from artifex.storage.postgres.import_tasks import ImportTaskRepository
from artifex.storage.postgres.identity import IdentityRepository
from artifex.storage.postgres.jobs import JobRepository
from artifex.storage.postgres.job_comprehensive_quality import (
    JobComprehensiveQualityRepository,
)
from artifex.storage.postgres.job_quality import JobQualityEvaluationRepository
from artifex.storage.postgres.job_status import JobStatusRepository
from artifex.storage.postgres.matching import MatchingRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.post_commit import (
    discard_post_commit_callbacks,
    discard_rollback_callbacks,
    run_post_commit_callbacks,
    run_rollback_callbacks,
)
from artifex.storage.postgres.skill_resolution import SkillResolutionRunLock
from artifex.storage.postgres.job_skills import JobSkillRepository
from artifex.storage.postgres.source_discovery import SourceDiscoveryRepository
from artifex.storage.postgres.skills import SkillRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from artifex.storage.files import ResumeFileStorage
from artifex.storage.postgres.resumes import ResumeRepository
from artifex.cleaning import ResumeCleaningService
from artifex.websearch import WebSearchService, build_web_search_service


def _observed_planner(planner: AgentTurnPlanner) -> AgentTurnPlanner:
    """Wrap the real planner so every turn's usage is persisted.

    Observability must never break the Agent loop: the recorder swallows sink
    failures and leaves the planner result untouched. Records are written to
    ``../runtime/agent-observations/usage.jsonl``, the same backend-relative
    directory that the operation API (:class:`AgentOperationQueryService`) and
    the ``agent_observe`` CLI aggregate from.
    """
    sink = UsageRecordSink(Path("../runtime/agent-observations/usage.jsonl"))
    return build_observed_planner(planner, sink)


class AppProvider(Provider):
    @provide(scope=Scope.APP)
    def provide_logger(self) -> type(logger):
        return logger

    @provide(scope=Scope.REQUEST)
    def provide_evidence_retrieval_repository(
        self, session: AsyncSession, telemetry: RetrievalTelemetry
    ) -> EvidenceRetrievalRepository:
        return EvidenceRetrievalRepository(session, telemetry=telemetry)

    @provide(scope=Scope.REQUEST)
    def provide_dense_evidence_retriever(
        self,
        session: AsyncSession,
        embedding_provider: EmbeddingProvider,
        qdrant_manager: QdrantClientManager,
        settings: Settings,
        telemetry: RetrievalTelemetry,
    ) -> DenseEvidenceRetriever:
        return DenseEvidenceRetriever(
            EvidenceRetrievalRepository(session),
            qdrant_manager,
            embedding_provider,
            model=settings.embedding_model,
            dimension=settings.embedding_dimension,
            collection_name=settings.evidence_qdrant_collection_name,
            telemetry=telemetry,
        )

    @provide(scope=Scope.REQUEST)
    def provide_hybrid_evidence_retriever(
        self,
        repository: EvidenceRetrievalRepository,
        dense_retriever: DenseEvidenceRetriever,
        settings: Settings,
        telemetry: RetrievalTelemetry,
    ) -> HybridEvidenceRetriever:
        return HybridEvidenceRetriever(
            repository,
            dense_retriever,
            sparse_top_k=settings.evidence_sparse_top_k,
            dense_top_k=settings.evidence_dense_top_k,
            rrf_k=settings.evidence_rrf_k,
            sparse_weight=settings.evidence_sparse_rrf_weight,
            dense_weight=settings.evidence_dense_rrf_weight,
            sparse_anchor_k=settings.evidence_sparse_anchor_k,
            telemetry=telemetry,
        )

    @provide(scope=Scope.APP)
    def provide_retrieval_telemetry(self, settings: Settings) -> RetrievalTelemetry:
        if not settings.evidence_observability_enabled:
            return RetrievalTelemetry(
                enabled=False, content_mode=settings.evidence_trace_content_mode
            )
        try:
            from opentelemetry import trace
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            provider = TracerProvider(
                resource=Resource.create({"service.name": "artifex-evidence-rag"})
            )
            exporter = OTLPSpanExporter(
                endpoint=settings.evidence_otel_exporter_otlp_endpoint
            )
            provider.add_span_processor(BatchSpanProcessor(exporter))
            trace.set_tracer_provider(provider)
            return RetrievalTelemetry(
                enabled=True,
                content_mode=settings.evidence_trace_content_mode,
                tracer=trace.get_tracer("artifex.evidence"),
            )
        except Exception as error:
            logger.warning(
                "Evidence observability unavailable; search remains enabled: {}", error
            )
            return RetrievalTelemetry(
                enabled=False, content_mode=settings.evidence_trace_content_mode
            )

    @provide(scope=Scope.APP)
    async def provide_reranker_provider(
        self,
        settings: Settings,
    ) -> AsyncIterator[RerankerProvider]:
        provider: RerankerProvider
        if settings.evidence_rerank_provider == "bge":
            provider = BGERerankerProvider(
                model_name=settings.evidence_rerank_model,
                batch_size=settings.evidence_rerank_batch_size,
                use_fp16=settings.evidence_rerank_use_fp16,
                timeout_ms=settings.evidence_rerank_timeout_ms,
                device=settings.evidence_rerank_device,
                cache_dir=settings.evidence_rerank_cache_dir,
                max_length=settings.evidence_rerank_max_length,
                query_max_length=settings.evidence_rerank_query_max_length,
            )
        else:
            provider = RemoteRerankerProvider(
                base_url=settings.evidence_rerank_base_url,
                api_key=(
                    settings.evidence_rerank_api_key.get_secret_value()
                    if settings.evidence_rerank_api_key is not None
                    else None
                ),
                model_name=settings.evidence_rerank_model,
                protocol=settings.evidence_rerank_protocol,
                timeout_ms=settings.evidence_rerank_timeout_ms,
            )
        try:
            yield provider
        finally:
            await provider.close()

    @provide(scope=Scope.REQUEST)
    def provide_evidence_reranker(
        self,
        provider: RerankerProvider,
        telemetry: RetrievalTelemetry,
    ) -> EvidenceReranker:
        return EvidenceReranker(provider, telemetry=telemetry)

    @provide(scope=Scope.REQUEST)
    def provide_sql_retriever(self, session: AsyncSession) -> SQLRetriever:
        return SQLRetriever(session)

    @provide(scope=Scope.REQUEST)
    def provide_graph_rag_retriever(
        self,
        settings: Settings,
        hybrid_retriever: HybridEvidenceRetriever,
        evidence_retrieval_repository: EvidenceRetrievalRepository,
        neo4j_transaction: Neo4jAsyncTransaction,
        evidence_reranker: EvidenceReranker,
        evidence_policy: EvidenceRetrievalPolicy,
    ) -> GraphRAGRetriever:
        artifex = ArtifexGraphRAGAdapter(
            hybrid_retriever,
            graph_expander=Neo4jGraphExpander(
                neo4j_transaction,
                max_hops=settings.graphrag_max_hops,
                max_paths=settings.graphrag_max_paths,
            ),
            provenance_resolver=PostgresProvenanceResolver(
                evidence_retrieval_repository
            ),
            reranker=evidence_reranker,
            evidence_policy=evidence_policy,
            rerank_enabled=settings.evidence_rerank_enabled,
            candidate_k=max(
                settings.evidence_sparse_top_k,
                settings.evidence_dense_top_k,
                settings.evidence_rerank_candidate_k
                if settings.evidence_rerank_enabled
                else 0,
            ),
        )
        return GraphRAGRetriever(
            artifex,
            timeout_seconds=settings.graphrag_query_timeout_seconds,
        )

    @provide(scope=Scope.REQUEST)
    def provide_retrieval_orchestrator(
        self,
        sql_retriever: SQLRetriever,
        hybrid_retriever: HybridEvidenceRetriever,
        evidence_policy: EvidenceRetrievalPolicy,
        evidence_reranker: EvidenceReranker,
        graph_rag_retriever: GraphRAGRetriever,
        settings: Settings,
        telemetry: RetrievalTelemetry,
    ) -> RetrievalOrchestrator:
        return RetrievalOrchestrator(
            {
                RetrieverType.SQL: sql_retriever,
                RetrieverType.EVIDENCE: EvidenceRetrieverAdapter(
                    hybrid_retriever, evidence_policy, evidence_reranker, settings
                ),
                RetrieverType.GRAPH: GraphRetrieverAdapter(graph_rag_retriever),
            },
            router=RuleQueryRouter(),
            telemetry=telemetry,
            parallel_routes=False,
        )

    @provide(scope=Scope.APP)
    def provide_evidence_policy_settings(self) -> EvidencePolicySettings:
        return EvidencePolicySettings()

    @provide(scope=Scope.REQUEST)
    def provide_evidence_retrieval_policy(
        self, settings: EvidencePolicySettings
    ) -> EvidenceRetrievalPolicy:
        try:
            from opentelemetry import trace

            tracer = trace.get_tracer("artifex.evidence")
        except ImportError:
            tracer = None
        return EvidenceRetrievalPolicy(settings, tracer)

    @provide(scope=Scope.APP)
    def provide_agent_runtime_readiness(self) -> AgentRuntimeReadiness:
        # The lifecycle owns this process-local source. It starts fail-closed;
        # configuration alone can never make the API accept durable Runs.
        return AgentRuntimeReadiness()

    @provide(scope=Scope.APP)
    def provide_dashboard_cache(self) -> DashboardCache:
        # 尺寸从环境读，不写死：默认的 512 条要被所有工作区和所有块类型共享，
        # 工作区一多就只剩 LRU 抖动。坏值回落默认，不让运维旋钮阻止启动。
        return DashboardCache(
            ttl_seconds=dashboard_cache_ttl_seconds(),
            max_entries=dashboard_cache_max_entries(),
        )

    @provide(scope=Scope.APP)
    async def provide_agent_checkpoint_resource(
        self,
        settings: Settings,
    ) -> AsyncIterator[AgentCheckpointSaverResource]:
        resource = AgentCheckpointSaverResource(
            create_postgres_conninfo(settings),
            min_size=settings.agent_checkpoint_pool_min_size,
            max_size=settings.agent_checkpoint_pool_max_size,
            connect_timeout=settings.agent_checkpoint_connect_timeout_seconds,
            probe_timeout=settings.agent_checkpoint_probe_timeout_seconds,
            close_timeout=settings.agent_checkpoint_close_timeout_seconds,
        )
        try:
            yield resource
        finally:
            await resource.close()

    @provide(scope=Scope.APP)
    def provide_job_posting_cleaner(self) -> JobPostingCleaner:
        return JobPostingCleaner()

    @provide(scope=Scope.APP)
    def provide_markitdown_document_converter(
        self,
    ) -> MarkItDownDocumentConverter:
        return MarkItDownDocumentConverter()

    @provide(scope=Scope.APP)
    def provide_rapidocr_document_converter(
        self,
        settings: Settings,
    ) -> RapidOcrDocumentConverter:
        return RapidOcrDocumentConverter(
            max_num_pages=settings.ocr_max_num_pages,
            max_pixels_per_page=settings.ocr_max_pixels_per_page,
            document_timeout_seconds=settings.ocr_document_timeout_seconds,
        )

    @provide(scope=Scope.APP)
    def provide_document_converter(
        self,
        markitdown: MarkItDownDocumentConverter,
        rapidocr: RapidOcrDocumentConverter,
    ) -> RoutedDocumentConverter:
        return RoutedDocumentConverter(markitdown, rapidocr)

    @provide(scope=Scope.APP)
    def provide_document_cleaning_service(
        self,
        cleaner: JobPostingCleaner,
        document_converter: RoutedDocumentConverter,
    ) -> DocumentCleaningService:
        return DocumentCleaningService(cleaner, document_converter)

    @provide(scope=Scope.APP)
    async def provide_web_search_service(
        self,
        settings: Settings,
        cleaner: JobPostingCleaner,
    ) -> AsyncIterator[WebSearchService]:
        service = build_web_search_service(settings, cleaner=cleaner)
        try:
            yield service
        finally:
            await service.close()

    @provide(scope=Scope.APP)
    def provide_crawl_executor(
        self,
        web_search: WebSearchService,
    ) -> CrawlExecutor:
        return CrawlExecutor(web_search)

    @provide(scope=Scope.APP)
    def provide_source_profiler(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_SOURCE_PROFILE_COMPONENT),
        ],
        web_search: WebSearchService,
        executor: CrawlExecutor,
        settings: Settings,
    ) -> SourceProfiler:
        return SourceProfiler(llm_runtime, web_search, executor, settings)

    @provide(scope=Scope.APP)
    def provide_resume_cleaning_service(
        self,
        document_converter: RoutedDocumentConverter,
    ) -> ResumeCleaningService:
        return ResumeCleaningService(document_converter)

    @provide(scope=Scope.APP)
    def provide_resume_file_storage(self, settings: Settings) -> ResumeFileStorage:
        return ResumeFileStorage(settings.resume_storage_path)

    @provide(scope=Scope.APP)
    def provide_settings(self) -> Settings:
        return Settings()

    @provide(scope=Scope.APP)
    def provide_password_hasher(self) -> PasswordHasher:
        return PasswordHasher()

    @provide(scope=Scope.APP)
    def provide_auth_method_policy(self, settings: Settings) -> AuthMethodPolicy:
        return AuthMethodPolicy(settings.enabled_auth_methods)

    @provide(scope=Scope.APP)
    async def provide_sso_http_client(
        self,
        settings: Settings,
    ) -> AsyncIterator[httpx2.AsyncClient]:
        async with httpx2.AsyncClient(
            timeout=settings.sso_http_timeout_seconds,
            follow_redirects=False,
        ) as client:
            yield client

    @provide(scope=Scope.APP)
    def provide_job_status_classifier(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_JOB_STATUS_COMPONENT),
        ],
        settings: Settings,
        llm_capacity_limiter: LLMCapacityLimiter,
    ) -> JobStatusClassifier:
        return AgentLLMPageStatusClassifier(
            llm_runtime,
            settings.llm_profile("job_status"),
            llm_capacity_limiter,
        )

    @provide(scope=Scope.APP)
    def provide_evolution_context_classifier(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_EVOLUTION_CONTEXT_COMPONENT),
        ],
        settings: Settings,
        llm_capacity_limiter: LLMCapacityLimiter,
    ) -> EvolutionContextClassifier:
        return EvolutionContextClassifier(
            llm_runtime,
            settings.llm_profile("evolution_context"),
            llm_capacity_limiter,
        )

    @provide(scope=Scope.APP)
    def provide_ecosystem_impact_reviewer(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_EVOLUTION_CONTEXT_COMPONENT),
        ],
        settings: Settings,
        llm_capacity_limiter: LLMCapacityLimiter,
    ) -> EcosystemImpactReviewer:
        return EcosystemImpactReviewer(
            llm_runtime,
            settings.llm_profile("evolution_context"),
            llm_capacity_limiter,
        )

    @provide(scope=Scope.APP)
    def provide_ecosystem_topic_modeler(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_EVOLUTION_CONTEXT_COMPONENT),
        ],
        settings: Settings,
        llm_capacity_limiter: LLMCapacityLimiter,
    ) -> EcosystemTopicModeler:
        return EcosystemTopicModeler(
            llm_runtime,
            settings.llm_profile("evolution_context"),
            llm_capacity_limiter,
        )

    @provide(scope=Scope.APP)
    def provide_job_optimizer(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_EVOLUTION_CONTEXT_COMPONENT),
        ],
        settings: Settings,
        llm_capacity_limiter: LLMCapacityLimiter,
    ) -> JobOptimizer:
        return JobOptimizer(
            llm_runtime,
            settings.llm_profile("evolution_context"),
            llm_capacity_limiter,
        )

    @provide(scope=Scope.APP)
    def provide_directed_job_generator(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_EVOLUTION_CONTEXT_COMPONENT),
        ],
        settings: Settings,
        llm_capacity_limiter: LLMCapacityLimiter,
    ) -> DirectedJobGenerator:
        return DirectedJobGenerator(
            llm_runtime,
            settings.llm_profile("evolution_context"),
            llm_capacity_limiter,
        )

    @provide(scope=Scope.APP)
    def provide_sso_provider_registry(
        self,
        settings: Settings,
        policy: AuthMethodPolicy,
        client: httpx2.AsyncClient,
    ) -> SSOProviderRegistry:
        providers: list[SSOProvider] = []
        # Settings rejects an enabled provider with any missing value before
        # the container can reach this provider factory.
        if policy.is_enabled(AuthMethod.FEISHU):
            providers.append(
                FeishuSSOProvider(
                    client,
                    app_id=cast(str, settings.feishu_app_id),
                    app_secret=cast(
                        SecretStr,
                        settings.feishu_app_secret,
                    ).get_secret_value(),
                    redirect_uri=cast(str, settings.feishu_redirect_uri),
                )
            )
        if policy.is_enabled(AuthMethod.DINGTALK):
            providers.append(
                DingTalkSSOProvider(
                    client,
                    app_key=cast(str, settings.dingtalk_app_key),
                    app_secret=cast(
                        SecretStr,
                        settings.dingtalk_app_secret,
                    ).get_secret_value(),
                    redirect_uri=cast(str, settings.dingtalk_redirect_uri),
                )
            )
        if policy.is_enabled(AuthMethod.WECHAT):
            providers.append(
                WeChatSSOProvider(
                    client,
                    app_id=cast(str, settings.wechat_app_id),
                    app_secret=cast(
                        SecretStr,
                        settings.wechat_app_secret,
                    ).get_secret_value(),
                    redirect_uri=cast(str, settings.wechat_redirect_uri),
                )
            )
        return SSOProviderRegistry(tuple(providers))

    @provide(scope=Scope.APP)
    def provide_identity_provider_registry(self) -> IdentityProviderRegistry:
        # OIDC/SAML adapters can be registered here without changing local login,
        # user linkage, session issuance, or authorization code.
        return IdentityProviderRegistry()

    @provide(scope=Scope.APP)
    async def provide_postgres_engine(
        self,
        settings: Settings,
    ) -> AsyncIterator[AsyncEngine]:
        engine = create_postgres_engine(settings)
        try:
            yield engine
        finally:
            await engine.dispose()

    @provide(scope=Scope.APP)
    def provide_postgres_session_factory(
        self,
        engine: AsyncEngine,
        dashboard_cache: DashboardCache,
    ) -> AsyncSessionFactory:
        return create_postgres_session_factory(
            engine,
            session_info={DASHBOARD_CACHE_SESSION_KEY: dashboard_cache},
        )

    @provide(scope=Scope.APP)
    def provide_websocket_authorizer(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
    ) -> WebSocketAuthorizer:
        return WebSocketAuthorizer(session_factory, settings)

    @provide(scope=Scope.APP)
    def provide_agent_workspace_event_reader(
        self,
        session_factory: AsyncSessionFactory,
    ) -> AgentWorkspaceEventReader:
        return AgentWorkspaceEventReader(session_factory)

    @provide(scope=Scope.APP)
    def provide_agent_operation_query_service(
        self,
        settings: Settings,
    ) -> AgentOperationQueryService:
        return AgentOperationQueryService(settings=settings)

    @provide(scope=Scope.APP)
    def provide_owner_bootstrap_service(
        self,
        session_factory: AsyncSessionFactory,
        password_hasher: PasswordHasher,
        settings: Settings,
        method_policy: AuthMethodPolicy,
    ) -> OwnerBootstrapService:
        return OwnerBootstrapService(
            session_factory,
            password_hasher,
            settings,
            method_policy,
        )

    @provide(scope=Scope.APP)
    def provide_login_rate_limiter(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
    ) -> LoginRateLimiter:
        return LoginRateLimiter(session_factory, settings)

    @provide(scope=Scope.APP)
    def provide_auth_audit_service(
        self,
        session_factory: AsyncSessionFactory,
    ) -> AuthAuditService:
        return AuthAuditService(session_factory)

    @provide(scope=Scope.APP)
    def provide_sso_state_service(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
    ) -> SSOStateService:
        return SSOStateService(session_factory, settings)

    @provide(scope=Scope.REQUEST)
    async def provide_postgres_session(
        self,
        session_factory: AsyncSessionFactory,
    ) -> AsyncIterator[AsyncSession]:
        session = session_factory()
        try:
            exception = yield session
            if exception is None:
                try:
                    await session.commit()
                except BaseException:
                    discard_post_commit_callbacks(session)
                    try:
                        await session.rollback()
                    finally:
                        await run_rollback_callbacks(session)
                    raise
                discard_rollback_callbacks(session)
                await run_post_commit_callbacks(session)
            else:
                discard_post_commit_callbacks(session)
                try:
                    await session.rollback()
                finally:
                    await run_rollback_callbacks(session)
        finally:
            discard_post_commit_callbacks(session)
            discard_rollback_callbacks(session)
            await session.close()

    @provide(scope=Scope.REQUEST)
    def provide_extraction_repository(
        self,
        session: AsyncSession,
    ) -> ExtractionRepository:
        return ExtractionRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_extraction_run_query_service(
        self,
        repository: ExtractionRepository,
    ) -> ExtractionRunQueryService:
        return ExtractionRunQueryService(repository)

    @provide(scope=Scope.REQUEST)
    def provide_extraction_revision_service(
        self,
        session: AsyncSession,
        repository: ExtractionRepository,
        audit_repository: AuditLogRepository,
        outbox_repository: OutboxRepository,
    ) -> ExtractionRevisionService:
        return ExtractionRevisionService(
            session,
            repository,
            audit_repository,
            outbox_repository,
        )

    @provide(scope=Scope.APP)
    def provide_extraction_revision_service_factory(
        self,
    ) -> Callable[[AsyncSession], ExtractionRevisionService]:
        def factory(session: AsyncSession) -> ExtractionRevisionService:
            return ExtractionRevisionService(
                session,
                ExtractionRepository(session),
                AuditLogRepository(session),
                OutboxRepository(session),
            )

        return factory

    @provide(scope=Scope.REQUEST)
    def provide_data_source_repository(
        self,
        session: AsyncSession,
    ) -> DataSourceRepository:
        return DataSourceRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_identity_repository(
        self,
        session: AsyncSession,
    ) -> IdentityRepository:
        return IdentityRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_request_authorizer(
        self,
        repository: IdentityRepository,
        settings: Settings,
    ) -> RequestAuthorizer:
        return RequestAuthorizer(repository, settings)

    @provide(scope=Scope.REQUEST)
    def provide_auth_service(
        self,
        repository: IdentityRepository,
        password_hasher: PasswordHasher,
        settings: Settings,
        method_policy: AuthMethodPolicy,
        audit_service: AuthAuditService,
    ) -> AuthService:
        return AuthService(
            repository,
            password_hasher,
            settings,
            method_policy,
            audit_service,
        )

    @provide(scope=Scope.REQUEST)
    def provide_sso_service(
        self,
        repository: IdentityRepository,
        state_service: SSOStateService,
        provider_registry: SSOProviderRegistry,
        method_policy: AuthMethodPolicy,
        auth_service: AuthService,
        password_hasher: PasswordHasher,
        settings: Settings,
        audit_service: AuthAuditService,
    ) -> SSOService:
        return SSOService(
            repository,
            state_service,
            provider_registry,
            method_policy,
            auth_service,
            password_hasher,
            settings,
            audit_service,
        )

    @provide(scope=Scope.REQUEST)
    def provide_workspace_service(
        self,
        repository: IdentityRepository,
        field_repository: OccupationFieldRepository,
        audit_repository: AuditLogRepository,
        settings: Settings,
    ) -> WorkspaceService:
        return WorkspaceService(
            repository,
            field_repository,
            settings,
            audit_repository,
        )

    @provide(scope=Scope.REQUEST)
    def provide_import_task_repository(
        self,
        session: AsyncSession,
    ) -> ImportTaskRepository:
        return ImportTaskRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_occupation_field_repository(
        self,
        session: AsyncSession,
    ) -> OccupationFieldRepository:
        return OccupationFieldRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_job_repository(
        self,
        session: AsyncSession,
    ) -> JobRepository:
        return JobRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_job_quality_evaluation_repository(
        self,
        session: AsyncSession,
    ) -> JobQualityEvaluationRepository:
        return JobQualityEvaluationRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_job_comprehensive_quality_repository(
        self,
        session: AsyncSession,
    ) -> JobComprehensiveQualityRepository:
        return JobComprehensiveQualityRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_job_status_repository(
        self,
        session: AsyncSession,
    ) -> JobStatusRepository:
        return JobStatusRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_outbox_repository(
        self,
        session: AsyncSession,
    ) -> OutboxRepository:
        return OutboxRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_source_discovery_repository(
        self,
        session: AsyncSession,
    ) -> SourceDiscoveryRepository:
        return SourceDiscoveryRepository(session)

    @provide(scope=Scope.REQUEST)
    async def provide_dashboard_repository(
        self,
        session_factory: AsyncSessionFactory,
        request: Request,
    ) -> AsyncIterator[DashboardRepository]:
        workspace_context = getattr(request.state, "workspace_context", None)
        workspace_id = getattr(workspace_context, "workspace_id", None)
        if not isinstance(workspace_id, str) or not workspace_id:
            raise RuntimeError("Dashboard Repository 需要已授权的 Workspace 上下文")

        # Authentication uses the ordinary request transaction before the
        # workspace is known. Cache misses open one dedicated repeatable-read
        # snapshot lazily; cache hits never lease a PostgreSQL connection.
        session = session_factory()
        set_workspace_scope(session, workspace_id)
        try:
            yield DashboardRepository(session)
        finally:
            await session.rollback()
            await session.close()

    @provide(scope=Scope.REQUEST)
    def provide_agent_control_repository(
        self,
        session: AsyncSession,
    ) -> AgentControlRepository:
        return AgentControlRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_agent_workbench_preference_service(
        self,
        repository: AgentControlRepository,
    ) -> AgentWorkbenchPreferenceService:
        return AgentWorkbenchPreferenceService(repository)

    @provide(scope=Scope.REQUEST)
    def provide_agent_action_repository(
        self,
        session: AsyncSession,
    ) -> AgentActionRepository:
        return AgentActionRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_audit_log_repository(
        self,
        session: AsyncSession,
    ) -> AuditLogRepository:
        return AuditLogRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_skill_repository(
        self,
        session: AsyncSession,
    ) -> SkillRepository:
        return SkillRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_job_skill_repository(
        self,
        session: AsyncSession,
    ) -> JobSkillRepository:
        return JobSkillRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_resume_repository(self, session: AsyncSession) -> ResumeRepository:
        return ResumeRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_matching_repository(
        self,
        session: AsyncSession,
    ) -> MatchingRepository:
        return MatchingRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_evaluation_repository(
        self,
        session: AsyncSession,
    ) -> EvaluationRepository:
        return EvaluationRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_emerging_role_repository(
        self,
        session: AsyncSession,
    ) -> EmergingRoleDiscoveryRepository:
        return EmergingRoleDiscoveryRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_job_evolution_repository(
        self,
        session: AsyncSession,
    ) -> RoleCapabilityRepository:
        return RoleCapabilityRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_ecosystem_trend_repository(
        self,
        session: AsyncSession,
    ) -> EcosystemTrendRepository:
        return EcosystemTrendRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_ecosystem_skill_candidate_repository(
        self,
        session: AsyncSession,
    ) -> EcosystemSkillCandidateRepository:
        return EcosystemSkillCandidateRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_job_evolution_service(
        self,
        repository: RoleCapabilityRepository,
        ecosystem_repository: EcosystemTrendRepository,
        ecosystem_reviewer: EcosystemImpactReviewer,
        session: AsyncSession,
        settings: Settings,
    ) -> JobEvolutionService:
        return JobEvolutionService(
            repository,
            session,
            settings,
            ecosystem_repository=ecosystem_repository,
            ecosystem_reviewer=ecosystem_reviewer,
        )

    @provide(scope=Scope.REQUEST)
    def provide_job_optimization_service(
        self,
        session: AsyncSession,
        jobs: JobRepository,
        ecosystem: EcosystemTrendRepository,
        skill_candidates: EcosystemSkillCandidateRepository,
        revisions: ExtractionRevisionService,
        optimizer: JobOptimizer,
    ) -> JobOptimizationService:
        return JobOptimizationService(
            session=session,
            jobs=jobs,
            ecosystem=ecosystem,
            skill_candidates=skill_candidates,
            revisions=revisions,
            optimizer=optimizer,
        )

    @provide(scope=Scope.REQUEST)
    def provide_directed_job_generation_service(
        self,
        session: AsyncSession,
        discovery: EmergingRoleDiscoveryRepository,
        jobs: JobRepository,
        job_service: JobService,
        data_source_service: DataSourceService,
        ecosystem: EcosystemTrendRepository,
        revisions: ExtractionRevisionService,
        generator: DirectedJobGenerator,
        web_search: WebSearchService,
        quality_evaluations: JobQualityEvaluationRepository,
        skill_candidates: EcosystemSkillCandidateRepository,
        job_skills: JobSkillRepository,
    ) -> DirectedJobGenerationService:
        return DirectedJobGenerationService(
            session=session,
            discovery=discovery,
            jobs=jobs,
            job_service=job_service,
            data_source_service=data_source_service,
            ecosystem=ecosystem,
            revisions=revisions,
            generator=generator,
            web_search=web_search,
            quality_evaluations=quality_evaluations,
            skill_candidates=skill_candidates,
            job_skills=job_skills,
        )

    @provide(scope=Scope.APP)
    def provide_directed_job_generation_service_factory(
        self,
        generator: DirectedJobGenerator,
        web_search: WebSearchService,
    ) -> Callable[[AsyncSession], DirectedJobGenerationService]:
        """Close over APP-scoped LLM/search singletons; rebuild per session.

        Agent Action 执行端口没有 REQUEST 作用域的 DI 上下文，用该工厂在
        执行会话内组装定向生成服务的全部 REQUEST 依赖。
        """

        def factory(session: AsyncSession) -> DirectedJobGenerationService:
            quality_evaluations = JobQualityEvaluationRepository(session)
            outbox = OutboxRepository(session)
            return DirectedJobGenerationService(
                session=session,
                discovery=EmergingRoleDiscoveryRepository(session),
                jobs=JobRepository(session),
                job_service=JobService(
                    JobRepository(session),
                    session,
                    outbox,
                    quality_evaluation_repository=quality_evaluations,
                    status_repository=JobStatusRepository(session),
                    comprehensive_quality_repository=(
                        JobComprehensiveQualityRepository(session)
                    ),
                ),
                data_source_service=DataSourceService(
                    DataSourceRepository(session),
                    session,
                    SourceDiscoveryRepository(session),
                    outbox,
                ),
                ecosystem=EcosystemTrendRepository(session),
                revisions=ExtractionRevisionService(
                    session,
                    ExtractionRepository(session),
                    AuditLogRepository(session),
                    outbox,
                ),
                generator=generator,
                web_search=web_search,
                quality_evaluations=quality_evaluations,
                skill_candidates=EcosystemSkillCandidateRepository(session),
                job_skills=JobSkillRepository(session),
            )

        return factory

    @provide(scope=Scope.REQUEST)
    def provide_panorama_repository(
        self,
        session: AsyncSession,
    ) -> PanoramaRepository:
        return PanoramaRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_panorama_service(
        self,
        repository: PanoramaRepository,
        dashboard_cache: DashboardCache,
        request: Request,
    ) -> PanoramaService:
        return PanoramaService(
            repository,
            cache=dashboard_cache,
            workspace_id=request.state.workspace_context.workspace_id,
        )

    @provide(scope=Scope.REQUEST)
    def provide_data_source_service(
        self,
        repository: DataSourceRepository,
        discovery_repository: SourceDiscoveryRepository,
        outbox_repository: OutboxRepository,
        session: AsyncSession,
    ) -> DataSourceService:
        return DataSourceService(
            repository,
            session,
            discovery_repository,
            outbox_repository,
        )

    @provide(scope=Scope.REQUEST)
    def provide_source_discovery_service(
        self,
        repository: SourceDiscoveryRepository,
        outbox_repository: OutboxRepository,
    ) -> SourceDiscoveryService:
        return SourceDiscoveryService(repository, outbox_repository)

    @provide(scope=Scope.REQUEST)
    def provide_dashboard_service(
        self,
        repository: DashboardRepository,
        dashboard_cache: DashboardCache,
        request: Request,
    ) -> DashboardService:
        return DashboardService(
            repository,
            cache=dashboard_cache,
            workspace_id=request.state.workspace_context.workspace_id,
        )

    @provide(scope=Scope.REQUEST)
    def provide_evaluation_service(
        self,
        repository: EvaluationRepository,
    ) -> EvaluationService:
        return EvaluationService(repository)

    @provide(scope=Scope.REQUEST)
    def provide_evaluation_acceptance_repository(
        self,
        session: AsyncSession,
    ) -> EvaluationAcceptanceRepository:
        return EvaluationAcceptanceRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_evaluation_acceptance_service(
        self,
        repository: EvaluationAcceptanceRepository,
        settings: Settings,
    ) -> EvaluationAcceptanceService:
        return EvaluationAcceptanceService(repository, settings)

    @provide(scope=Scope.APP)
    def provide_evaluation_acceptance_worker(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
    ) -> EvaluationAcceptanceWorker:
        return EvaluationAcceptanceWorker(session_factory, settings)

    @provide(scope=Scope.REQUEST)
    def provide_job_locator_service(
        self,
        session_factory: AsyncSessionFactory,
        web_search: WebSearchService,
        request: Request,
    ) -> JobLocatorService:
        return JobLocatorService(
            session_factory,
            web_search,
            workspace_id=request.state.workspace_context.workspace_id,
        )

    @provide(scope=Scope.REQUEST)
    def provide_run_control_service(
        self,
        repository: AgentControlRepository,
        outbox_repository: OutboxRepository,
        readiness: AgentRuntimeReadiness,
        settings: Settings,
    ) -> RunControlService:
        llm_profile = settings.llm_profile("agent_planner")
        reasoning_profile = model_reasoning_profile(llm_profile)
        available_models: list[AgentModelOption] = []
        for model_profile in settings.llm_available_models("agent_planner"):
            model_reasoning = model_reasoning_profile(model_profile)
            available_models.append(
                AgentModelOption(
                    id=model_profile.model,
                    label=model_profile.name or model_profile.model,
                    supported_reasoning_efforts=model_reasoning.supported_efforts,
                )
            )
        return RunControlService(
            repository,
            outbox_repository,
            readiness,
            default_model=llm_profile.model,
            default_model_label=llm_profile.name or llm_profile.model,
            available_models=tuple(available_models),
            default_reasoning_effort=reasoning_profile.default_effort,
            supported_reasoning_efforts=reasoning_profile.supported_efforts,
        )

    @provide(scope=Scope.REQUEST)
    def provide_agent_action_service(
        self,
        repository: AgentActionRepository,
        control_repository: AgentControlRepository,
        outbox_repository: OutboxRepository,
        session: AsyncSession,
        readiness: AgentRuntimeReadiness,
        settings: Settings,
    ) -> AgentActionService:
        return AgentActionService(
            repository,
            control_repository,
            outbox_repository,
            session,
            readiness,
            environment=settings.environment,
            auth_mode=settings.auth_mode,
            dev_workspace_id=settings.auth_dev_workspace_id,
        )

    @provide(scope=Scope.REQUEST)
    def provide_agent_workspace_event_query_service(
        self,
        repository: AgentControlRepository,
    ) -> AgentWorkspaceEventQueryService:
        return AgentWorkspaceEventQueryService(repository)

    @provide(scope=Scope.REQUEST)
    def provide_import_service(
        self,
        repository: ImportTaskRepository,
        session: AsyncSession,
        cleaner: JobPostingCleaner,
    ) -> ImportService:
        return ImportService(repository, session, cleaner)

    @provide(scope=Scope.REQUEST)
    def provide_occupation_field_service(
        self,
        repository: OccupationFieldRepository,
        session: AsyncSession,
    ) -> OccupationFieldService:
        return OccupationFieldService(repository, session)

    @provide(scope=Scope.REQUEST)
    def provide_job_service(
        self,
        repository: JobRepository,
        session: AsyncSession,
        outbox_repository: OutboxRepository,
        quality_evaluation_repository: JobQualityEvaluationRepository,
        comprehensive_quality_repository: JobComprehensiveQualityRepository,
        status_repository: JobStatusRepository,
    ) -> JobService:
        return JobService(
            repository,
            session,
            outbox_repository,
            quality_evaluation_repository=quality_evaluation_repository,
            status_repository=status_repository,
            comprehensive_quality_repository=comprehensive_quality_repository,
        )

    @provide(scope=Scope.REQUEST)
    def provide_matching_service(
        self,
        matching_repository: MatchingRepository,
        job_repository: JobRepository,
        resume_repository: ResumeRepository,
        session: AsyncSession,
        evidence_engine: EvidenceMatchingEngine,
    ) -> MatchingService:
        return MatchingService(
            matching_repository,
            job_repository,
            resume_repository,
            session,
            evidence_engine,
        )

    @provide(scope=Scope.REQUEST)
    def provide_recommendation_service(
        self,
        matching_repository: MatchingRepository,
        matching_service: MatchingService,
        planning_engine: CareerGrowthPlanningEngine,
        retrieval_orchestrator: RetrievalOrchestrator,
        session: AsyncSession,
        settings: Settings,
    ) -> RecommendationService:
        return RecommendationService(
            matching_repository,
            matching_service,
            planning_engine,
            retrieval_orchestrator=retrieval_orchestrator,
            session=session,
            rag_enabled=settings.recommendation_rag_enabled,
            rag_top_k=settings.recommendation_rag_top_k,
        )

    @provide(scope=Scope.REQUEST)
    def provide_skill_service(
        self,
        repository: SkillRepository,
        audit_repository: AuditLogRepository,
        outbox_repository: OutboxRepository,
    ) -> SkillService:
        return SkillService(repository, audit_repository, outbox_repository)

    @provide(scope=Scope.REQUEST)
    def provide_audit_log_service(
        self,
        repository: AuditLogRepository,
    ) -> AuditLogService:
        return AuditLogService(repository)

    @provide(scope=Scope.REQUEST)
    def provide_resume_service(
        self,
        repository: ResumeRepository,
        session: AsyncSession,
        file_storage: ResumeFileStorage,
        extractor: ResumeExtractor,
        settings: Settings,
        outbox_repository: OutboxRepository,
    ) -> ResumeService:
        return ResumeService(
            repository,
            session,
            file_storage,
            extractor,
            settings.resume_max_file_size_bytes,
            outbox_repository=outbox_repository,
        )

    @provide(scope=Scope.REQUEST)
    def provide_resume_skill_service(
        self,
        repository: ResumeRepository,
        session: AsyncSession,
    ) -> ResumeSkillService:
        return ResumeSkillService(repository, session)

    @provide(scope=Scope.REQUEST)
    def provide_graph_service(
        self,
        session_factory: AsyncSessionFactory,
        neo4j_session_factory: Neo4jSessionFactory,
        dashboard_cache: DashboardCache,
        request: Request,
    ) -> GraphService:
        return GraphService(
            postgres_session_factory=session_factory,
            neo4j_session_factory=neo4j_session_factory,
            workspace_id=request.state.workspace_context.workspace_id,
            dashboard_cache=dashboard_cache,
        )

    @provide(scope=Scope.APP)
    def provide_job_posting_extractor(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_JOB_EXTRACTION_COMPONENT),
        ],
        settings: Settings,
    ) -> JobPostingExtractor:
        return JobPostingExtractor(llm_runtime, settings)

    @provide(scope=Scope.APP)
    def provide_job_quality_evaluator(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_JOB_QUALITY_COMPONENT),
        ],
        settings: Settings,
    ) -> JobQualityEvaluator:
        return JobQualityEvaluator(llm_runtime, settings)

    @provide(scope=Scope.APP)
    def provide_resume_extractor(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_RESUME_EXTRACTION_COMPONENT),
        ],
        settings: Settings,
    ) -> ResumeExtractor:
        return ResumeExtractor(llm_runtime, settings)

    @provide(scope=Scope.APP)
    def provide_evidence_matching_engine(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_SKILL_PAIR_REVIEW_COMPONENT),
        ],
        settings: Settings,
        embedding_provider: EmbeddingProvider,
    ) -> EvidenceMatchingEngine:
        return EvidenceMatchingEngine(
            llm_runtime,
            settings,
            embedding_provider=(
                embedding_provider
                if settings.embedding_enabled
                else None
            ),
        )

    @provide(scope=Scope.APP)
    def provide_career_growth_planning_engine(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_SKILL_PAIR_REVIEW_COMPONENT),
        ],
        settings: Settings,
    ) -> CareerGrowthPlanningEngine:
        return CareerGrowthPlanningEngine(llm_runtime, settings)

    @provide(scope=Scope.APP)
    def provide_llm_capacity_limiter(
        self,
        settings: Settings,
    ) -> LLMCapacityLimiter:
        return LLMCapacityLimiter(settings.llm_concurrency)

    @provide(scope=Scope.APP)
    def provide_skill_abstain_reviewer(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_SKILL_PAIR_REVIEW_COMPONENT),
        ],
        settings: Settings,
        llm_capacity_limiter: LLMCapacityLimiter,
    ) -> SkillAbstainReviewer:
        return SkillAbstainReviewer(
            llm_runtime,
            settings,
            llm_capacity_limiter,
        )

    @provide(scope=Scope.APP)
    def provide_skill_resolution_run_lock(
        self,
        engine: AsyncEngine,
    ) -> SkillResolutionRunLock:
        return SkillResolutionRunLock(engine)

    @provide(scope=Scope.APP)
    def provide_import_worker(
        self,
        session_factory: AsyncSessionFactory,
        extractor: JobPostingExtractor,
        quality_evaluator: JobQualityEvaluator,
        settings: Settings,
        skill_resolution_worker: SkillResolutionWorker,
        llm_capacity_limiter: LLMCapacityLimiter,
        embedding_index: JobContentEmbeddingIndex,
        extraction_revision_service_factory: Callable[
            [AsyncSession], ExtractionRevisionService
        ],
    ) -> ImportWorker:
        return ImportWorker(
            session_factory,
            extractor,
            settings,
            quality_evaluator=quality_evaluator,
            embedding_index=(embedding_index if settings.embedding_enabled else None),
            llm_capacity_limiter=llm_capacity_limiter,
            skill_resolution_notifier=skill_resolution_worker.notify,
            extraction_revision_service_factory=extraction_revision_service_factory,
        )

    @provide(scope=Scope.APP)
    def provide_job_quality_scoring_worker(
        self,
        session_factory: AsyncSessionFactory,
        quality_evaluator: JobQualityEvaluator,
        settings: Settings,
        llm_capacity_limiter: LLMCapacityLimiter,
        embedding_index: JobContentEmbeddingIndex,
    ) -> JobQualityScoringWorker:
        return JobQualityScoringWorker(
            session_factory,
            quality_evaluator,
            settings,
            embedding_index=(embedding_index if settings.embedding_enabled else None),
            llm_capacity_limiter=llm_capacity_limiter,
        )

    @provide(scope=Scope.APP)
    def provide_status_refresh_worker(
        self,
        session_factory: AsyncSessionFactory,
        web_search: WebSearchService,
        classifier: JobStatusClassifier,
        settings: Settings,
    ) -> StatusRefreshWorker:
        return StatusRefreshWorker(
            session_factory,
            web_search,
            classifier,
            settings,
        )

    @provide(scope=Scope.APP)
    def provide_source_discovery_worker(
        self,
        session_factory: AsyncSessionFactory,
        profiler: SourceProfiler,
        executor: CrawlExecutor,
        web_search: WebSearchService,
        cleaner: JobPostingCleaner,
        settings: Settings,
    ) -> SourceDiscoveryWorker:
        return SourceDiscoveryWorker(
            session_factory,
            profiler,
            executor,
            web_search,
            cleaner,
            settings,
        )

    @provide(scope=Scope.APP)
    def provide_role_capability_supplement_worker(
        self,
        session_factory: AsyncSessionFactory,
        web_search: WebSearchService,
        cleaner: JobPostingCleaner,
        settings: Settings,
        ecosystem_reviewer: EcosystemImpactReviewer,
    ) -> RoleCapabilitySupplementWorker:
        return RoleCapabilitySupplementWorker(
            session_factory,
            web_search,
            cleaner,
            settings,
            ecosystem_reviewer=ecosystem_reviewer,
        )

    @provide(scope=Scope.APP)
    def provide_ecosystem_trend_scan_worker(
        self,
        session_factory: AsyncSessionFactory,
        web_search: WebSearchService,
        settings: Settings,
        embedding_provider: EmbeddingProvider,
        topic_modeler: EcosystemTopicModeler,
        catalog_index: CatalogSemanticIndex,
    ) -> EcosystemTrendScanWorker:
        return EcosystemTrendScanWorker(
            session_factory,
            web_search,
            settings,
            embedding_provider=embedding_provider,
            topic_modeler=topic_modeler,
            semantic_index=catalog_index,
        )

    @provide(scope=Scope.APP)
    def provide_resume_worker(
        self,
        session_factory: AsyncSessionFactory,
        file_storage: ResumeFileStorage,
        cleaner: ResumeCleaningService,
        extractor: ResumeExtractor,
        settings: Settings,
        llm_capacity_limiter: LLMCapacityLimiter,
    ) -> ResumeWorker:
        return ResumeWorker(
            session_factory,
            file_storage,
            cleaner,
            extractor,
            settings,
            llm_capacity_limiter,
        )

    @provide(scope=Scope.APP)
    def provide_skill_resolution_worker(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
        run_lock: SkillResolutionRunLock,
        reviewer: SkillAbstainReviewer,
        catalog_index: CatalogSemanticIndex,
    ) -> SkillResolutionWorker:
        return SkillResolutionWorker(
            session_factory,
            settings,
            run_lock,
            reviewer,
            SkillSemanticCandidateProvider(
                catalog_index,
                top_k=settings.skill_resolution_semantic_top_k,
            ),
        )

    @provide(scope=Scope.APP)
    def provide_graph_sync_worker(
        self,
        postgres_session_factory: AsyncSessionFactory,
        neo4j_session_factory: Neo4jSessionFactory,
        settings: Settings,
    ) -> GraphSyncWorker:
        return GraphSyncWorker(
            postgres_session_factory,
            neo4j_session_factory,
            settings,
        )

    @provide(scope=Scope.APP)
    def provide_graph_projection_worker(
        self,
        postgres_session_factory: AsyncSessionFactory,
        neo4j_session_factory: Neo4jSessionFactory,
        settings: Settings,
    ) -> GraphProjectionWorker:
        return GraphProjectionWorker(
            postgres_session_factory,
            neo4j_session_factory,
            settings,
        )

    @provide(scope=Scope.APP)
    def provide_evidence_projection_worker(
        self,
        postgres_session_factory: AsyncSessionFactory,
        qdrant_manager: QdrantClientManager,
        embedding_provider: EmbeddingProvider,
        settings: Settings,
        catalog_index: CatalogSemanticIndex,
    ) -> EvidenceProjectionWorker:
        projector = EvidenceVectorProjectionBuilder(
            postgres_session_factory,
            qdrant_manager,
            embedding_provider,
            model=settings.embedding_model,
            dimension=settings.embedding_dimension,
            batch_size=settings.evidence_projection_batch_size,
            collection_name=settings.evidence_qdrant_collection_name,
        )
        return EvidenceProjectionWorker(
            postgres_session_factory,
            projector,
            settings,
            catalog_projector=CatalogProjectionBuilder(
                postgres_session_factory,
                catalog_index,
            ),
        )

    @provide(scope=Scope.APP)
    def provide_agent_turn_planner(
        self,
        llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_AGENT_PLANNER_COMPONENT),
        ],
        llm_capacity_limiter: LLMCapacityLimiter,
        settings: Settings,
    ) -> AgentTurnPlanner:
        return build_agent_planner(
            llm_runtime,
            settings,
            capacity_limiter=llm_capacity_limiter,
            tool_registry=F1B_TOOL_REGISTRY,
        )

    @provide(scope=Scope.APP)
    def provide_agent_graph_attempt_runner(
        self,
        session_factory: AsyncSessionFactory,
        checkpoint_resource: AgentCheckpointSaverResource,
        planner: AgentTurnPlanner,
        neo4j_session_factory: Neo4jSessionFactory,
        settings: Settings,
        web_search_service: WebSearchService,
        catalog_index: CatalogSemanticIndex,
        directed_job_generation_factory: Callable[
            [AsyncSession], DirectedJobGenerationService
        ],
    ) -> GraphAttemptRunner:
        return DurableAgentGraphRunner(
            session_factory,
            checkpoint_resource.create_saver,
            _observed_planner(planner),
            settings,
            neo4j_session_factory,
            web_search_service,
            catalog_index,
            directed_job_generation_factory,
        )

    @provide(scope=Scope.APP)
    def provide_agent_failure_summary_generator(
        self,
        planner: AgentTurnPlanner,
    ) -> AgentFailureSummaryGenerator:
        return LLMAgentFailureSummaryGenerator(planner)

    @provide(scope=Scope.APP)
    def provide_agent_worker(
        self,
        session_factory: AsyncSessionFactory,
        graph_runner: GraphAttemptRunner,
        failure_summary_generator: AgentFailureSummaryGenerator,
        settings: Settings,
    ) -> AgentWorker:
        return AgentWorker(
            session_factory,
            graph_runner,
            poll_interval=settings.agent_worker_poll_interval_seconds,
            recovery_interval=settings.agent_recovery_sweep_interval_seconds,
            run_lease_duration=timedelta(seconds=settings.agent_run_lease_seconds),
            heartbeat_interval=(settings.agent_run_lease_renew_interval_seconds),
            max_recoveries=settings.agent_run_max_recoveries,
            retry_base_seconds=settings.agent_retry_base_seconds,
            retry_max_seconds=settings.agent_retry_max_seconds,
            failure_summary_generator=failure_summary_generator,
        )

    @provide(scope=Scope.APP)
    def provide_agent_notification_delivery_worker(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
    ) -> AgentNotificationDeliveryWorker:
        return AgentNotificationDeliveryWorker(session_factory, settings)

    @provide(
        scope=Scope.APP,
        provides=Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_JOB_EXTRACTION_COMPONENT),
        ],
    )
    async def provide_job_extraction_llm_runtime(
        self,
        settings: Settings,
    ) -> AsyncIterator[StructuredLLMRuntime]:
        runtime = create_llm_runtime(settings, scenario="job_extraction")
        try:
            yield runtime
        finally:
            await runtime.close()

    @provide(
        scope=Scope.APP,
        provides=Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_JOB_QUALITY_COMPONENT),
        ],
    )
    async def provide_job_quality_llm_runtime(
        self,
        settings: Settings,
    ) -> AsyncIterator[StructuredLLMRuntime]:
        runtime = create_llm_runtime(settings, scenario="job_quality")
        try:
            yield runtime
        finally:
            await runtime.close()

    @provide(
        scope=Scope.APP,
        provides=Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_RESUME_EXTRACTION_COMPONENT),
        ],
    )
    async def provide_resume_extraction_llm_runtime(
        self,
        settings: Settings,
    ) -> AsyncIterator[StructuredLLMRuntime]:
        runtime = create_llm_runtime(settings, scenario="resume_extraction")
        try:
            yield runtime
        finally:
            await runtime.close()

    @provide(
        scope=Scope.APP,
        provides=Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_SKILL_PAIR_REVIEW_COMPONENT),
        ],
    )
    async def provide_skill_pair_review_llm_runtime(
        self,
        settings: Settings,
    ) -> AsyncIterator[StructuredLLMRuntime]:
        runtime = create_llm_runtime(settings, scenario="skill_pair_review")
        try:
            yield runtime
        finally:
            await runtime.close()

    @provide(
        scope=Scope.APP,
        provides=Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_AGENT_PLANNER_COMPONENT),
        ],
    )
    async def provide_agent_planner_llm_runtime(
        self,
        settings: Settings,
    ) -> AsyncIterator[StructuredLLMRuntime]:
        runtime = create_llm_runtime(settings, scenario="agent_planner")
        try:
            yield runtime
        finally:
            await runtime.close()

    @provide(
        scope=Scope.APP,
        provides=Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_SOURCE_PROFILE_COMPONENT),
        ],
    )
    async def provide_source_profile_llm_runtime(
        self,
        settings: Settings,
    ) -> AsyncIterator[StructuredLLMRuntime]:
        runtime = create_llm_runtime(settings, scenario="source_profile")
        try:
            yield runtime
        finally:
            await runtime.close()

    @provide(
        scope=Scope.APP,
        provides=Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_JOB_STATUS_COMPONENT),
        ],
    )
    async def provide_job_status_llm_runtime(
        self,
        settings: Settings,
    ) -> AsyncIterator[StructuredLLMRuntime]:
        runtime = create_llm_runtime(settings, scenario="job_status")
        try:
            yield runtime
        finally:
            await runtime.close()

    @provide(
        scope=Scope.APP,
        provides=Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_EVOLUTION_CONTEXT_COMPONENT),
        ],
    )
    async def provide_evolution_context_llm_runtime(
        self,
        settings: Settings,
    ) -> AsyncIterator[StructuredLLMRuntime]:
        runtime = create_llm_runtime(settings, scenario="evolution_context")
        try:
            yield runtime
        finally:
            await runtime.close()

    @provide(scope=Scope.APP)
    async def provide_neo4j_driver(
        self,
        settings: Settings,
    ) -> AsyncIterator[AsyncDriver]:
        driver = create_neo4j_driver(settings)

        try:
            yield driver
        finally:
            await driver.close()

    @provide(scope=Scope.APP)
    def provide_neo4j_session_factory(
        self,
        driver: AsyncDriver,
        settings: Settings,
    ) -> Neo4jSessionFactory:
        return create_neo4j_session_factory(driver, settings)

    @provide(scope=Scope.REQUEST)
    async def provide_neo4j_session(
        self,
        session_factory: Neo4jSessionFactory,
    ) -> AsyncIterator[Neo4jAsyncSession]:
        session = session_factory()
        try:
            yield session
        finally:
            await session.close()

    @provide(scope=Scope.REQUEST)
    async def provide_neo4j_transaction(
        self,
        session: Neo4jAsyncSession,
    ) -> AsyncIterator[Neo4jAsyncTransaction]:
        transaction = await session.begin_transaction()
        try:
            exception = yield transaction
            if exception is None:
                await transaction.commit()
            else:
                try:
                    await transaction.rollback()
                except Exception as error:
                    # A timed-out Neo4j operation may already close the
                    # transaction. Cleanup must not mask the primary error.
                    logger.warning(
                        "Neo4j transaction rollback skipped after close: {}", error
                    )
        finally:
            await transaction.close()

    @provide(scope=Scope.APP)
    async def provide_qdrant_client(
        self,
        settings: Settings,
    ) -> AsyncIterator[QdrantClientManager]:
        manager = create_qdrant_client(settings)
        try:
            yield manager
        finally:
            await manager.client.close()

    @provide(scope=Scope.APP)
    async def provide_embedding_provider(
        self,
        settings: Settings,
    ) -> AsyncIterator[EmbeddingProvider]:
        provider: EmbeddingProvider
        if settings.embedding_backend == "local":
            provider = LocalSentenceTransformerEmbeddingProvider(
                model=settings.embedding_model,
                dimension=settings.embedding_dimension,
                device=settings.embedding_local_device,
                batch_size=settings.embedding_local_batch_size,
                cache_dir=settings.embedding_local_cache_dir,
                local_files_only=settings.embedding_local_files_only,
                model_path=settings.embedding_local_model_path,
                query_prefix=settings.embedding_local_query_prefix,
                document_prefix=settings.embedding_local_document_prefix,
            )
        else:
            provider = OpenAIEmbeddingProvider(
                base_url=settings.embedding_base_url,
                api_key=(
                    settings.embedding_api_key.get_secret_value()
                    if settings.embedding_api_key is not None
                    else None
                ),
                model=settings.embedding_model,
                dimension=settings.embedding_dimension,
                timeout_seconds=settings.embedding_timeout_seconds,
                circuit_failure_threshold=settings.embedding_circuit_failure_threshold,
                circuit_cooldown_seconds=settings.embedding_circuit_cooldown_seconds,
            )
        try:
            yield provider
        finally:
            await provider.close()

    @provide(scope=Scope.APP)
    def provide_catalog_semantic_index(
        self,
        qdrant_manager: QdrantClientManager,
        embedding_provider: EmbeddingProvider,
        settings: Settings,
    ) -> CatalogSemanticIndex:
        return CatalogSemanticIndex(
            qdrant_manager,
            embedding_provider,
            model=settings.embedding_model,
            dimension=settings.embedding_dimension,
            collections={
                CatalogCorpus.JOB: settings.job_qdrant_collection_name,
                CatalogCorpus.SKILL: settings.skill_qdrant_collection_name,
                CatalogCorpus.ECOSYSTEM: settings.ecosystem_qdrant_collection_name,
            },
            batch_size=settings.evidence_projection_batch_size,
        )

    @provide(scope=Scope.APP)
    def provide_job_content_embedding_index(
        self,
        qdrant_manager: QdrantClientManager,
        embedding_provider: EmbeddingProvider,
        settings: Settings,
    ) -> JobContentEmbeddingIndex:
        return JobContentEmbeddingIndex(
            qdrant_manager,
            embedding_provider,
            model_name=settings.embedding_model,
            dimension=settings.embedding_dimension,
            batch_size=settings.job_quality_embedding_batch_size,
            top_k=settings.job_quality_embedding_top_k,
        )

    @provide(scope=Scope.APP)
    def provide_health_check_service(
        self,
        session_factory: AsyncSessionFactory,
        job_extraction_llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_JOB_EXTRACTION_COMPONENT),
        ],
        job_quality_llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_JOB_QUALITY_COMPONENT),
        ],
        resume_extraction_llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_RESUME_EXTRACTION_COMPONENT),
        ],
        skill_pair_review_llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_SKILL_PAIR_REVIEW_COMPONENT),
        ],
        agent_planner_llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_AGENT_PLANNER_COMPONENT),
        ],
        source_profile_llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_SOURCE_PROFILE_COMPONENT),
        ],
        job_status_llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_JOB_STATUS_COMPONENT),
        ],
        evolution_context_llm_runtime: Annotated[
            StructuredLLMRuntime,
            FromComponent(LLM_EVOLUTION_CONTEXT_COMPONENT),
        ],
        neo4j_driver: AsyncDriver,
        qdrant_manager: QdrantClientManager,
        settings: Settings,
    ) -> HealthCheckService:
        return HealthCheckService(
            session_factory=session_factory,
            llm_runtimes={
                "job_extraction": job_extraction_llm_runtime,
                "job_quality": job_quality_llm_runtime,
                "resume_extraction": resume_extraction_llm_runtime,
                "skill_pair_review": skill_pair_review_llm_runtime,
                "agent_planner": agent_planner_llm_runtime,
                "source_profile": source_profile_llm_runtime,
                "job_status": job_status_llm_runtime,
                "evolution_context": evolution_context_llm_runtime,
            },
            neo4j_driver=neo4j_driver,
            qdrant_manager=qdrant_manager,
            settings=settings,
        )

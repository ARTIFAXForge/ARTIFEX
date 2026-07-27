from collections.abc import AsyncIterator

from dishka import Provider, Scope, provide
from loguru import logger
from neo4j import (
    AsyncDriver,
    AsyncSession as Neo4jAsyncSession,
    AsyncTransaction as Neo4jAsyncTransaction,
)
from pydantic_ai.models import Model
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from artifex.cleaning import (
    DocumentCleaningService,
    JobPostingCleaner,
    MarkItDownDocumentConverter,
)
from artifex.core.health import HealthCheckService
from artifex.core.settings import Settings
from artifex.extraction import JobPostingExtractor
from artifex.graph.sync_worker import GraphSyncWorker
from artifex.llm import create_llm_model
from artifex.ingestion.data_source_service import DataSourceService
from artifex.ingestion.import_service import ImportService
from artifex.ingestion.import_worker import ImportWorker
from artifex.ontology.audit_service import AuditLogService
from artifex.ontology.field_service import OccupationFieldService
from artifex.ontology.graph_service import GraphService
from artifex.ontology.job_service import JobService
from artifex.ontology.review_workflow import ReviewWorkflowService
from artifex.ontology.skill_service import SkillService
from artifex.storage.neo4j import (
    Neo4jSessionFactory,
    create_neo4j_driver,
    create_neo4j_session_factory,
)
from artifex.storage.postgres import (
    AsyncSessionFactory,
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.matching import MatchService
from artifex.recommendation import RecommendationService
from artifex.storage.qdrant import QdrantClientManager, create_qdrant_client
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.data_sources import DataSourceRepository
from artifex.storage.postgres.fields import OccupationFieldRepository
from artifex.storage.postgres.import_tasks import ImportTaskRepository
from artifex.storage.postgres.jobs import JobRepository
from artifex.storage.postgres.matching import (
    LearningPathRepository,
    MatchingRepository,
    RecommendationRepository,
)
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.review_workflow import ReviewWorkflowRepository
from artifex.storage.postgres.skills import SkillRepository


class AppProvider(Provider):
    @provide(scope=Scope.APP)
    def provide_logger(self) -> type(logger):
        return logger

    @provide(scope=Scope.APP)
    def provide_job_posting_cleaner(self) -> JobPostingCleaner:
        return JobPostingCleaner()

    @provide(scope=Scope.APP)
    def provide_markitdown_document_converter(
        self,
    ) -> MarkItDownDocumentConverter:
        return MarkItDownDocumentConverter()

    @provide(scope=Scope.APP)
    def provide_document_cleaning_service(
        self,
        cleaner: JobPostingCleaner,
        document_converter: MarkItDownDocumentConverter,
    ) -> DocumentCleaningService:
        return DocumentCleaningService(cleaner, document_converter)

    @provide(scope=Scope.APP)
    def provide_settings(self) -> Settings:
        return Settings()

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
    ) -> AsyncSessionFactory:
        return create_postgres_session_factory(engine)

    @provide(scope=Scope.REQUEST)
    async def provide_postgres_session(
        self,
        session_factory: AsyncSessionFactory,
    ) -> AsyncIterator[AsyncSession]:
        session = session_factory()
        try:
            exception = yield session
            if exception is None:
                await session.commit()
            else:
                await session.rollback()
        finally:
            await session.close()

    @provide(scope=Scope.REQUEST)
    def provide_data_source_repository(
        self,
        session: AsyncSession,
    ) -> DataSourceRepository:
        return DataSourceRepository(session)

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
    def provide_outbox_repository(
        self,
        session: AsyncSession,
    ) -> OutboxRepository:
        return OutboxRepository(session)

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
    def provide_review_workflow_repository(
        self,
        session: AsyncSession,
    ) -> ReviewWorkflowRepository:
        return ReviewWorkflowRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_matching_repository(
        self,
        session: AsyncSession,
    ) -> MatchingRepository:
        return MatchingRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_recommendation_repository(
        self,
        session: AsyncSession,
    ) -> RecommendationRepository:
        return RecommendationRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_learning_path_repository(
        self,
        session: AsyncSession,
    ) -> LearningPathRepository:
        return LearningPathRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_data_source_service(
        self,
        repository: DataSourceRepository,
        session: AsyncSession,
    ) -> DataSourceService:
        return DataSourceService(repository, session)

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
    ) -> JobService:
        return JobService(repository, session)

    @provide(scope=Scope.REQUEST)
    def provide_skill_service(
        self,
        repository: SkillRepository,
        audit_repository: AuditLogRepository,
        outbox_repository: OutboxRepository,
    ) -> SkillService:
        return SkillService(repository, audit_repository, outbox_repository)

    @provide(scope=Scope.REQUEST)
    def provide_review_workflow_service(
        self,
        repository: ReviewWorkflowRepository,
        audit_repository: AuditLogRepository,
        outbox_repository: OutboxRepository,
    ) -> ReviewWorkflowService:
        return ReviewWorkflowService(
            repository,
            audit_repository,
            outbox_repository,
        )

    @provide(scope=Scope.REQUEST)
    def provide_audit_log_service(
        self,
        repository: AuditLogRepository,
    ) -> AuditLogService:
        return AuditLogService(repository)

    @provide(scope=Scope.REQUEST)
    def provide_match_service(
        self,
        repository: MatchingRepository,
    ) -> MatchService:
        return MatchService(repository)

    @provide(scope=Scope.REQUEST)
    def provide_recommendation_service(
        self,
        match_service: MatchService,
        recommendation_repository: RecommendationRepository,
        learning_path_repository: LearningPathRepository,
    ) -> RecommendationService:
        return RecommendationService(
            match_service=match_service,
            recommendation_repository=recommendation_repository,
            learning_path_repository=learning_path_repository,
        )

    @provide(scope=Scope.REQUEST)
    def provide_graph_service(
        self,
        session_factory: AsyncSessionFactory,
        neo4j_session_factory: Neo4jSessionFactory,
    ) -> GraphService:
        return GraphService(
            postgres_session_factory=session_factory,
            neo4j_session_factory=neo4j_session_factory,
        )

    @provide(scope=Scope.APP)
    def provide_job_posting_extractor(
        self,
        llm_model: Model,
        settings: Settings,
    ) -> JobPostingExtractor:
        return JobPostingExtractor(llm_model, settings)

    @provide(scope=Scope.APP)
    def provide_import_worker(
        self,
        session_factory: AsyncSessionFactory,
        extractor: JobPostingExtractor,
        settings: Settings,
    ) -> ImportWorker:
        return ImportWorker(session_factory, extractor, settings)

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
    async def provide_llm_model(
        self,
        settings: Settings,
    ) -> AsyncIterator[Model]:
        model, client = create_llm_model(settings)

        try:
            yield model
        finally:
            await client.close()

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
                await transaction.rollback()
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
    def provide_health_check_service(
        self,
        session_factory: AsyncSessionFactory,
        llm_model: Model,
        neo4j_driver: AsyncDriver,
        qdrant_manager: QdrantClientManager,
        settings: Settings,
    ) -> HealthCheckService:
        return HealthCheckService(
            session_factory=session_factory,
            llm_model=llm_model,
            neo4j_driver=neo4j_driver,
            qdrant_manager=qdrant_manager,
            settings=settings,
        )

from collections.abc import AsyncIterator

from dishka import Provider, Scope, provide
from loguru import logger
from pydantic_ai.models import Model
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from artifex.core.health import HealthCheckService
from artifex.core.settings import Settings
from artifex.llm import create_llm_model
from artifex.storage.postgres import (
    AsyncSessionFactory,
    create_postgres_engine,
    create_postgres_session_factory,
)


class AppProvider(Provider):
    @provide(scope=Scope.APP)
    def provide_logger(self) -> type(logger):
        return logger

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
    def provide_health_check_service(
            self,
            session_factory: AsyncSessionFactory,
            llm_model: Model,
    ) -> HealthCheckService:
        return HealthCheckService(
            session_factory=session_factory,
            llm_model=llm_model,
        )
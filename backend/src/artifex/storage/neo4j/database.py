from dataclasses import dataclass

from neo4j import AsyncDriver, AsyncGraphDatabase, AsyncSession

from artifex.core.settings import Settings


@dataclass(frozen=True, slots=True)
class Neo4jSessionFactory:
    """Create Neo4j sessions bound to the configured database."""

    driver: AsyncDriver
    database: str

    def __call__(self) -> AsyncSession:
        return self.driver.session(database=self.database)


def create_neo4j_driver(
    settings: Settings,
) -> AsyncDriver:
    return AsyncGraphDatabase.driver(
        settings.neo4j_uri,
        auth=(
            settings.neo4j_user,
            settings.neo4j_password.get_secret_value(),
        ),
    )


def create_neo4j_session_factory(
    driver: AsyncDriver,
    settings: Settings,
) -> Neo4jSessionFactory:
    return Neo4jSessionFactory(
        driver=driver,
        database=settings.neo4j_db,
    )

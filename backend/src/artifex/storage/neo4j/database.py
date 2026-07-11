from neo4j import AsyncDriver, AsyncGraphDatabase

from artifex.core.settings import Settings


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
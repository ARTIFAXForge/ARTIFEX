import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from artifex.storage.neo4j.migrations import (
    Neo4jMigrationError,
    Neo4jMigrationManager,
    Neo4jMigrationStateError,
    load_neo4j_migrations,
    split_cypher_statements,
)


@dataclass
class FakeResult:
    records: list[dict[str, Any]]


class FakeDriver:
    def __init__(self) -> None:
        self.applied: dict[str, dict[str, str]] = {}
        self.executed: list[str] = []

    async def execute_query(
        self,
        query: str,
        parameters_: dict[str, Any] | None = None,
        **_kwargs: Any,
    ) -> FakeResult:
        normalized = " ".join(query.split())
        if "CALL db.labels()" in normalized:
            return FakeResult([{"exists": bool(self.applied)}])
        if "RETURN migration.version AS version" in normalized:
            return FakeResult(
                [self.applied[version] for version in sorted(self.applied)]
            )
        if "CREATE (migration:ArtifexMigration" in normalized:
            assert parameters_ is not None
            version = str(parameters_["version"])
            self.applied[version] = {
                "version": version,
                "name": str(parameters_["name"]),
                "checksum": str(parameters_["checksum"]),
            }
            return FakeResult([])
        if "DELETE migration" in normalized:
            assert parameters_ is not None
            self.applied.pop(str(parameters_["version"]))
            return FakeResult([])

        self.executed.append(normalized)
        return FakeResult([])


def write_migration(
    directory: Path,
    version: str,
    name: str,
    *,
    up: str,
    down: str,
) -> None:
    (directory / f"{version}_{name}.up.cypher").write_text(
        up,
        encoding="utf-8",
    )
    (directory / f"{version}_{name}.down.cypher").write_text(
        down,
        encoding="utf-8",
    )


def test_split_cypher_statements_preserves_quoted_and_commented_semicolons() -> None:
    statements = split_cypher_statements(
        """
        // comment; remains part of the statement
        CREATE (:Example {text: 'one;two'});
        /* block; comment */
        CREATE (:Example {name: `semi;colon`});
        """
    )

    assert len(statements) == 2
    assert "'one;two'" in statements[0]
    assert "`semi;colon`" in statements[1]


def test_load_neo4j_migrations_requires_up_and_down_pair(tmp_path: Path) -> None:
    (tmp_path / "20260719_0001_example.up.cypher").write_text(
        "RETURN 1;",
        encoding="utf-8",
    )

    with pytest.raises(Neo4jMigrationError, match="both up and down"):
        load_neo4j_migrations(tmp_path)


def test_manager_upgrades_checks_and_downgrades_linear_history(
    tmp_path: Path,
) -> None:
    write_migration(
        tmp_path,
        "20260719_0001",
        "first",
        up="CREATE (:First);",
        down="MATCH (node:First) DELETE node;",
    )
    write_migration(
        tmp_path,
        "20260719_0002",
        "second",
        up="CREATE (:Second);",
        down="MATCH (node:Second) DELETE node;",
    )
    driver = FakeDriver()
    manager = Neo4jMigrationManager(driver, "neo4j", tmp_path)  # type: ignore[arg-type]

    async def exercise() -> None:
        assert await manager.current() is None
        assert await manager.upgrade("head") == (
            "20260719_0001",
            "20260719_0002",
        )
        assert await manager.current() == "20260719_0002"
        await manager.check()
        assert await manager.downgrade("-1") == ("20260719_0002",)
        assert await manager.current() == "20260719_0001"
        assert await manager.downgrade("base") == ("20260719_0001",)
        assert await manager.current() is None

    asyncio.run(exercise())
    assert any("CREATE (:First)" in query for query in driver.executed)
    assert any("CREATE (:Second)" in query for query in driver.executed)
    assert any("MATCH (node:Second) DELETE node" in query for query in driver.executed)


def test_manager_check_rejects_database_behind_head(tmp_path: Path) -> None:
    write_migration(
        tmp_path,
        "20260719_0001",
        "example",
        up="RETURN 1;",
        down="RETURN 1;",
    )
    manager = Neo4jMigrationManager(
        FakeDriver(),  # type: ignore[arg-type]
        "neo4j",
        tmp_path,
    )

    with pytest.raises(Neo4jMigrationStateError, match="behind head"):
        asyncio.run(manager.check())


def test_manager_rejects_applied_migration_checksum_drift(tmp_path: Path) -> None:
    write_migration(
        tmp_path,
        "20260719_0001",
        "example",
        up="RETURN 1;",
        down="RETURN 1;",
    )
    driver = FakeDriver()
    driver.applied["20260719_0001"] = {
        "version": "20260719_0001",
        "name": "example",
        "checksum": "changed",
    }
    manager = Neo4jMigrationManager(
        driver,  # type: ignore[arg-type]
        "neo4j",
        tmp_path,
    )

    with pytest.raises(Neo4jMigrationStateError, match="checksum changed"):
        asyncio.run(manager.current())


def test_checked_in_initial_migration_covers_documented_constraints() -> None:
    migrations = load_neo4j_migrations()

    assert [migration.version for migration in migrations] == ["20260719_0001"]
    up = "\n".join(migrations[0].up_statements)
    for expected in (
        "Job",
        "Skill",
        "Field",
        "Source",
        "Evidence",
    ):
        assert f":{expected}" in up

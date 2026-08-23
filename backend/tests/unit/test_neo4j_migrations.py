from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from artifex.storage.neo4j.migrations import (
    Neo4jMigrationError,
    Neo4jMigrationManager,
    Neo4jMigrationStateError,
    load_neo4j_migrations,
    split_cypher_statements,
)


def load_neo4j_migrate_tool() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "tools" / "neo4j_migrate.py"
    spec = importlib.util.spec_from_file_location("neo4j_migrate_tool", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load Neo4j migration tool: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


neo4j_migrate = load_neo4j_migrate_tool()


@dataclass
class FakeResult:
    records: list[dict[str, Any]]

    async def consume(self) -> None:
        return None

    async def single(self, *, strict: bool = False) -> dict[str, Any] | None:
        if strict and len(self.records) != 1:
            raise RuntimeError("expected exactly one record")
        return self.records[0] if self.records else None


class FakeTransaction:
    def __init__(self, driver: FakeDriver, batch: list[str]) -> None:
        self._driver = driver
        self._batch = batch

    async def run(
        self,
        query: str,
        parameters: dict[str, Any] | None = None,
    ) -> FakeResult:
        normalized = " ".join(query.split())
        self._batch.append(normalized)
        if (
            self._driver.fail_on_query is not None
            and self._driver.fail_on_query in normalized
        ):
            raise RuntimeError(f"query failed: {self._driver.fail_on_query}")
        return self._driver.apply_query(normalized, parameters)


class FakeSession:
    def __init__(self, driver: FakeDriver) -> None:
        self._driver = driver

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def execute_write(
        self,
        callback: Any,
        *args: object,
    ) -> Any:
        applied_before = {
            version: migration.copy()
            for version, migration in self._driver.applied.items()
        }
        executed_before = list(self._driver.executed)
        batch: list[str] = []
        self._driver.write_batches.append(batch)
        try:
            return await callback(
                FakeTransaction(self._driver, batch),
                *args,
            )
        except BaseException:
            self._driver.applied = applied_before
            self._driver.executed = executed_before
            raise


class FakeDriver:
    def __init__(self) -> None:
        self.applied: dict[str, dict[str, str]] = {}
        self.executed: list[str] = []
        self.write_batches: list[list[str]] = []
        self.fail_on_query: str | None = None
        self.non_default_workspace_count = 0

    def session(self, **_kwargs: Any) -> FakeSession:
        return FakeSession(self)

    async def execute_query(
        self,
        query: str,
        parameters_: dict[str, Any] | None = None,
        **_kwargs: Any,
    ) -> FakeResult:
        normalized = " ".join(query.split())
        if self.fail_on_query is not None and self.fail_on_query in normalized:
            raise RuntimeError(f"query failed: {self.fail_on_query}")
        return self.apply_query(normalized, parameters_)

    def apply_query(
        self,
        normalized: str,
        parameters: dict[str, Any] | None,
    ) -> FakeResult:
        if "CALL db.labels()" in normalized:
            return FakeResult([{"exists": bool(self.applied)}])
        if "RETURN migration.version AS version" in normalized:
            return FakeResult(
                [self.applied[version] for version in sorted(self.applied)]
            )
        if "CREATE (migration:ArtifexMigration" in normalized:
            assert parameters is not None
            version = str(parameters["version"])
            self.applied[version] = {
                "version": version,
                "name": str(parameters["name"]),
                "checksum": str(parameters["checksum"]),
            }
            return FakeResult([])
        if "DELETE migration" in normalized:
            assert parameters is not None
            self.applied.pop(str(parameters["version"]), None)
            return FakeResult([])
        if "RETURN count(node) AS non_default_count" in normalized:
            return FakeResult(
                [
                    {
                        "non_default_count": self.non_default_workspace_count,
                    }
                ]
            )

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


def test_load_neo4j_migrations_rejects_mixed_schema_and_data(
    tmp_path: Path,
) -> None:
    write_migration(
        tmp_path,
        "20260719_0001",
        "mixed",
        up="""
        CREATE CONSTRAINT example_unique IF NOT EXISTS
        FOR (node:Example) REQUIRE node.id IS UNIQUE;
        CREATE (:Example {id: 'example'});
        """,
        down="""
        MATCH (node:Example) DELETE node;
        DROP CONSTRAINT example_unique IF EXISTS;
        """,
    )

    with pytest.raises(Neo4jMigrationError, match="mixes schema and data"):
        load_neo4j_migrations(tmp_path)


@pytest.mark.parametrize(
    ("up", "down", "message"),
    [
        (
            "CREATE CONSTRAINT example_unique "
            "FOR (node:Example) REQUIRE node.id IS UNIQUE;",
            "DROP CONSTRAINT example_unique IF EXISTS;",
            "IF NOT EXISTS",
        ),
        (
            "CREATE CONSTRAINT example_unique IF NOT EXISTS "
            "FOR (node:Example) REQUIRE node.id IS UNIQUE;",
            "DROP CONSTRAINT example_unique;",
            "IF EXISTS",
        ),
    ],
)
def test_load_neo4j_migrations_requires_retry_safe_schema_statements(
    tmp_path: Path,
    up: str,
    down: str,
    message: str,
) -> None:
    write_migration(
        tmp_path,
        "20260719_0001",
        "schema",
        up=up,
        down=down,
    )

    with pytest.raises(Neo4jMigrationError, match=message):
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
    assert "CREATE (:First)" in driver.write_batches[0][0]
    assert "CREATE (migration:ArtifexMigration" in driver.write_batches[0][1]


def test_data_upgrade_rolls_back_all_statements_when_one_fails(
    tmp_path: Path,
) -> None:
    write_migration(
        tmp_path,
        "20260719_0001",
        "data",
        up="CREATE (:First); CREATE (:Second);",
        down="MATCH (node) WHERE node:First OR node:Second DELETE node;",
    )
    driver = FakeDriver()
    driver.fail_on_query = "CREATE (:Second)"
    manager = Neo4jMigrationManager(driver, "neo4j", tmp_path)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match=r"CREATE \(:Second\)"):
        asyncio.run(manager.upgrade())

    assert driver.applied == {}
    assert not any("CREATE (:First)" in query for query in driver.executed)
    assert len(driver.write_batches) == 1
    assert any("CREATE (:First)" in query for query in driver.write_batches[0])
    assert any("CREATE (:Second)" in query for query in driver.write_batches[0])


def test_data_downgrade_rolls_back_statements_when_history_delete_fails(
    tmp_path: Path,
) -> None:
    write_migration(
        tmp_path,
        "20260719_0001",
        "data",
        up="CREATE (:Example);",
        down="""
        MATCH (node:Example) SET node.rollback_step = 1;
        MATCH (node:Example) DELETE node;
        """,
    )
    driver = FakeDriver()
    manager = Neo4jMigrationManager(driver, "neo4j", tmp_path)  # type: ignore[arg-type]
    asyncio.run(manager.upgrade())
    executed_before = list(driver.executed)
    driver.fail_on_query = "DELETE migration"

    with pytest.raises(RuntimeError, match="DELETE migration"):
        asyncio.run(manager.downgrade())

    assert "20260719_0001" in driver.applied
    assert driver.executed == executed_before
    failed_batch = driver.write_batches[-1]
    assert any("rollback_step = 1" in query for query in failed_batch)
    assert any("MATCH (node:Example) DELETE node" in query for query in failed_batch)
    assert any("DELETE migration" in query for query in failed_batch)


def test_schema_upgrade_rolls_back_the_whole_schema_batch(
    tmp_path: Path,
) -> None:
    write_migration(
        tmp_path,
        "20260719_0001",
        "schema",
        up="""
        CREATE CONSTRAINT first_unique IF NOT EXISTS
        FOR (node:First) REQUIRE node.id IS UNIQUE;
        CREATE CONSTRAINT second_unique IF NOT EXISTS
        FOR (node:Second) REQUIRE node.id IS UNIQUE;
        """,
        down="""
        DROP CONSTRAINT second_unique IF EXISTS;
        DROP CONSTRAINT first_unique IF EXISTS;
        """,
    )
    driver = FakeDriver()
    driver.fail_on_query = "second_unique"
    manager = Neo4jMigrationManager(driver, "neo4j", tmp_path)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="second_unique"):
        asyncio.run(manager.upgrade())

    assert driver.applied == {}
    assert not any("first_unique" in query for query in driver.executed)
    assert len(driver.write_batches) == 1
    assert any("first_unique" in query for query in driver.write_batches[0])
    assert any("second_unique" in query for query in driver.write_batches[0])


def test_schema_upgrade_can_retry_after_history_record_failure(
    tmp_path: Path,
) -> None:
    write_migration(
        tmp_path,
        "20260719_0001",
        "schema",
        up="""
        CREATE CONSTRAINT example_unique IF NOT EXISTS
        FOR (node:Example) REQUIRE node.id IS UNIQUE;
        """,
        down="DROP CONSTRAINT example_unique IF EXISTS;",
    )
    driver = FakeDriver()
    driver.fail_on_query = "CREATE (migration:ArtifexMigration"
    manager = Neo4jMigrationManager(driver, "neo4j", tmp_path)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="ArtifexMigration"):
        asyncio.run(manager.upgrade())

    assert driver.applied == {}
    assert any("example_unique" in query for query in driver.executed)

    driver.fail_on_query = None
    assert asyncio.run(manager.upgrade()) == ("20260719_0001",)
    assert "20260719_0001" in driver.applied


def test_schema_downgrade_guard_rejects_non_default_workspace_data(
    tmp_path: Path,
) -> None:
    write_migration(
        tmp_path,
        "20260719_0001",
        "workspace_schema",
        up="""
        CREATE CONSTRAINT scoped_unique IF NOT EXISTS
        FOR (node:Example) REQUIRE (node.workspace_id, node.id) IS UNIQUE;
        """,
        down="""
        // artifex: require-default-workspace-only
        DROP CONSTRAINT scoped_unique IF EXISTS;
        """,
    )
    driver = FakeDriver()
    manager = Neo4jMigrationManager(
        driver,  # type: ignore[arg-type]
        "neo4j",
        tmp_path,
    )
    asyncio.run(manager.upgrade())
    executed_before = list(driver.executed)
    driver.non_default_workspace_count = 1

    with pytest.raises(Neo4jMigrationStateError, match="非默认 Workspace"):
        asyncio.run(manager.downgrade())

    assert "20260719_0001" in driver.applied
    assert driver.executed == executed_before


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


def test_checked_in_migrations_cover_constraints_and_field_code_upgrade() -> None:
    migrations = load_neo4j_migrations()

    assert [migration.version for migration in migrations] == [
        "20260719_0001",
        "20260720_0002",
        "20260720_0003",
        "20260807_0004",
        "20260807_0005",
        "20260822_0006",
    ]
    up = "\n".join(migrations[0].up_statements)
    for expected in (
        "Job",
        "Skill",
        "Field",
        "Source",
        "Evidence",
    ):
        assert f":{expected}" in up
    assert (
        "field.code = coalesce(field.code, field.name)"
        in (migrations[1].up_statements[0])
    )
    assert "REMOVE field.name" in migrations[1].up_statements[0]
    constraint_up = "\n".join(migrations[2].up_statements)
    assert "artifex_field_code_unique" in constraint_up
    assert "node.code IS UNIQUE" in constraint_up
    assert "workspace_id" in migrations[3].up_statements[0]
    workspace_constraints = "\n".join(migrations[4].up_statements)
    assert "artifex_job_workspace_job_id_unique" in workspace_constraints
    assert "(node.workspace_id, node.job_id) IS UNIQUE" in workspace_constraints
    search_indexes = "\n".join(migrations[5].up_statements)
    assert "TEXT INDEX artifex_job_normalized_name_text" in search_indexes
    assert "RANGE INDEX artifex_job_workspace_status" in search_indexes


def test_online_cli_closes_driver_when_manager_initialization_fails(
    tmp_path: Path,
) -> None:
    driver = MagicMock()
    driver.close = AsyncMock()
    settings = MagicMock(neo4j_db="neo4j")
    args = argparse.Namespace(command="current", migrations_path=tmp_path)

    with (
        patch.object(neo4j_migrate, "Settings", return_value=settings),
        patch.object(
            neo4j_migrate,
            "create_neo4j_driver",
            return_value=driver,
        ),
        patch.object(
            neo4j_migrate,
            "Neo4jMigrationManager",
            side_effect=Neo4jMigrationError("invalid migrations"),
        ),
        pytest.raises(Neo4jMigrationError, match="invalid migrations"),
    ):
        asyncio.run(neo4j_migrate.run_online(args))

    driver.close.assert_awaited_once_with()

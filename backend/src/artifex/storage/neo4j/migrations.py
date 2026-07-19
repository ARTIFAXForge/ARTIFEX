from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re

from neo4j import AsyncDriver, RoutingControl


MIGRATION_LABEL = "ArtifexMigration"
MIGRATION_CONSTRAINT = "artifex_migration_version_unique"
DEFAULT_MIGRATIONS_PATH = (
    Path(__file__).resolve().parents[5]
    / "database"
    / "neo4j"
    / "migrations"
    / "versions"
)

_MIGRATION_FILE_PATTERN = re.compile(
    r"^(?P<version>\d{8}_\d{4})_"
    r"(?P<name>[a-z][a-z0-9_]*)\."
    r"(?P<direction>up|down)\.cypher$"
)

_MIGRATION_LABEL_EXISTS_QUERY = """
CALL db.labels() YIELD label
WHERE label = $migration_label
RETURN count(label) > 0 AS exists
"""

_READ_APPLIED_QUERY = f"""
MATCH (migration:{MIGRATION_LABEL})
RETURN migration.version AS version,
       migration.name AS name,
       migration.checksum AS checksum
ORDER BY migration.version
"""

_CREATE_MIGRATION_CONSTRAINT_QUERY = f"""
CREATE CONSTRAINT {MIGRATION_CONSTRAINT} IF NOT EXISTS
FOR (migration:{MIGRATION_LABEL})
REQUIRE migration.version IS UNIQUE
"""

_RECORD_MIGRATION_QUERY = f"""
CREATE (migration:{MIGRATION_LABEL} {{
    version: $version,
    name: $name,
    checksum: $checksum,
    applied_at: datetime()
}})
"""

_DELETE_MIGRATION_QUERY = f"""
MATCH (migration:{MIGRATION_LABEL} {{version: $version}})
DELETE migration
"""


class Neo4jMigrationError(RuntimeError):
    """Base error for Neo4j migration operations."""


class Neo4jMigrationStateError(Neo4jMigrationError):
    """Raised when database migration state and local history disagree."""


@dataclass(frozen=True, slots=True)
class Neo4jMigration:
    version: str
    name: str
    checksum: str
    up_path: Path
    down_path: Path
    up_statements: tuple[str, ...]
    down_statements: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AppliedNeo4jMigration:
    version: str
    name: str
    checksum: str


def split_cypher_statements(source: str) -> tuple[str, ...]:
    """Split a controlled migration file without breaking quoted semicolons."""

    statements: list[str] = []
    buffer: list[str] = []
    quote: str | None = None
    in_line_comment = False
    in_block_comment = False
    index = 0

    while index < len(source):
        character = source[index]
        following = source[index + 1] if index + 1 < len(source) else ""

        if in_line_comment:
            buffer.append(character)
            if character == "\n":
                in_line_comment = False
            index += 1
            continue

        if in_block_comment:
            buffer.append(character)
            if character == "*" and following == "/":
                buffer.append(following)
                in_block_comment = False
                index += 2
            else:
                index += 1
            continue

        if quote is not None:
            buffer.append(character)
            if character == "\\" and quote in {"'", '"'} and following:
                buffer.append(following)
                index += 2
                continue
            if character == quote:
                if following == quote:
                    buffer.append(following)
                    index += 2
                    continue
                quote = None
            index += 1
            continue

        if character == "/" and following == "/":
            buffer.extend((character, following))
            in_line_comment = True
            index += 2
            continue

        if character == "/" and following == "*":
            buffer.extend((character, following))
            in_block_comment = True
            index += 2
            continue

        if character in {"'", '"', "`"}:
            quote = character
            buffer.append(character)
            index += 1
            continue

        if character == ";":
            statement = "".join(buffer).strip()
            if statement:
                statements.append(statement)
            buffer.clear()
            index += 1
            continue

        buffer.append(character)
        index += 1

    if quote is not None or in_block_comment:
        raise Neo4jMigrationError(
            "Cypher migration contains an unterminated quote or block comment"
        )

    statement = "".join(buffer).strip()
    if statement:
        statements.append(statement)
    return tuple(statements)


def load_neo4j_migrations(
    migrations_path: Path = DEFAULT_MIGRATIONS_PATH,
) -> tuple[Neo4jMigration, ...]:
    if not migrations_path.is_dir():
        raise Neo4jMigrationError(
            f"Neo4j migration directory does not exist: {migrations_path}"
        )

    files_by_version: dict[str, dict[str, Path | str]] = {}
    for path in sorted(migrations_path.glob("*.cypher")):
        match = _MIGRATION_FILE_PATTERN.fullmatch(path.name)
        if match is None:
            raise Neo4jMigrationError(
                "Invalid Neo4j migration filename: "
                f"{path.name}; expected VERSION_name.up|down.cypher"
            )

        version = match.group("version")
        name = match.group("name")
        direction = match.group("direction")
        entry = files_by_version.setdefault(version, {"name": name})
        if entry["name"] != name:
            raise Neo4jMigrationError(
                f"Neo4j migration version {version} has multiple names"
            )
        if direction in entry:
            raise Neo4jMigrationError(
                f"Neo4j migration version {version} has duplicate {direction} files"
            )
        entry[direction] = path

    migrations: list[Neo4jMigration] = []
    for version, entry in sorted(files_by_version.items()):
        if "up" not in entry or "down" not in entry:
            raise Neo4jMigrationError(
                f"Neo4j migration {version} must have both up and down files"
            )

        name = str(entry["name"])
        up_path = entry["up"]
        down_path = entry["down"]
        assert isinstance(up_path, Path)
        assert isinstance(down_path, Path)
        up_source = up_path.read_text(encoding="utf-8")
        down_source = down_path.read_text(encoding="utf-8")
        up_statements = split_cypher_statements(up_source)
        down_statements = split_cypher_statements(down_source)
        if not up_statements or not down_statements:
            raise Neo4jMigrationError(
                f"Neo4j migration {version} cannot contain an empty direction"
            )

        checksum = sha256(
            up_source.encode("utf-8") + b"\0" + down_source.encode("utf-8")
        ).hexdigest()
        migrations.append(
            Neo4jMigration(
                version=version,
                name=name,
                checksum=checksum,
                up_path=up_path,
                down_path=down_path,
                up_statements=up_statements,
                down_statements=down_statements,
            )
        )

    return tuple(migrations)


class Neo4jMigrationManager:
    """Manage a linear, checksum-protected Neo4j migration history."""

    def __init__(
        self,
        driver: AsyncDriver,
        database: str,
        migrations_path: Path = DEFAULT_MIGRATIONS_PATH,
    ) -> None:
        self._driver = driver
        self._database = database
        self._migrations = load_neo4j_migrations(migrations_path)

    @property
    def migrations(self) -> tuple[Neo4jMigration, ...]:
        return self._migrations

    @property
    def head(self) -> str | None:
        return self._migrations[-1].version if self._migrations else None

    async def applied(self) -> tuple[AppliedNeo4jMigration, ...]:
        label_result = await self._driver.execute_query(
            _MIGRATION_LABEL_EXISTS_QUERY,
            parameters_={"migration_label": MIGRATION_LABEL},
            database_=self._database,
            routing_=RoutingControl.READ,
        )
        if not bool(label_result.records[0]["exists"]):
            return ()

        result = await self._driver.execute_query(
            _READ_APPLIED_QUERY,
            database_=self._database,
            routing_=RoutingControl.READ,
        )
        applied = tuple(
            AppliedNeo4jMigration(
                version=str(record["version"]),
                name=str(record["name"]),
                checksum=str(record["checksum"]),
            )
            for record in result.records
        )
        self._validate_applied(applied)
        return applied

    async def current(self) -> str | None:
        applied = await self.applied()
        return applied[-1].version if applied else None

    async def check(self) -> None:
        applied = await self.applied()
        if len(applied) != len(self._migrations):
            current = applied[-1].version if applied else "base"
            head = self.head or "base"
            raise Neo4jMigrationStateError(
                f"Neo4j database is behind head: current={current}, head={head}"
            )

    async def upgrade(self, target: str = "head") -> tuple[str, ...]:
        applied = await self.applied()
        target_count = self._target_count(target)
        if target_count < len(applied):
            raise Neo4jMigrationStateError(
                "Upgrade target is behind the current revision; use downgrade"
            )
        if target_count == len(applied):
            return ()

        await self._driver.execute_query(
            _CREATE_MIGRATION_CONSTRAINT_QUERY,
            database_=self._database,
            routing_=RoutingControl.WRITE,
        )

        upgraded: list[str] = []
        for migration in self._migrations[len(applied) : target_count]:
            for statement in migration.up_statements:
                await self._driver.execute_query(
                    statement,
                    database_=self._database,
                    routing_=RoutingControl.WRITE,
                )
            await self._driver.execute_query(
                _RECORD_MIGRATION_QUERY,
                parameters_={
                    "version": migration.version,
                    "name": migration.name,
                    "checksum": migration.checksum,
                },
                database_=self._database,
                routing_=RoutingControl.WRITE,
            )
            upgraded.append(migration.version)
        return tuple(upgraded)

    async def downgrade(self, target: str = "-1") -> tuple[str, ...]:
        applied = await self.applied()
        if target == "-1":
            target_count = max(0, len(applied) - 1)
        else:
            target_count = self._target_count(target)

        if target_count > len(applied):
            raise Neo4jMigrationStateError(
                "Downgrade target is ahead of the current revision; use upgrade"
            )

        downgraded: list[str] = []
        migration_by_version = {
            migration.version: migration for migration in self._migrations
        }
        for applied_migration in reversed(applied[target_count:]):
            migration = migration_by_version[applied_migration.version]
            for statement in migration.down_statements:
                await self._driver.execute_query(
                    statement,
                    database_=self._database,
                    routing_=RoutingControl.WRITE,
                )
            await self._driver.execute_query(
                _DELETE_MIGRATION_QUERY,
                parameters_={"version": migration.version},
                database_=self._database,
                routing_=RoutingControl.WRITE,
            )
            downgraded.append(migration.version)
        return tuple(downgraded)

    def _target_count(self, target: str) -> int:
        if target == "head":
            return len(self._migrations)
        if target == "base":
            return 0

        for index, migration in enumerate(self._migrations):
            if migration.version == target:
                return index + 1
        raise Neo4jMigrationError(f"Unknown Neo4j migration target: {target}")

    def _validate_applied(
        self,
        applied: tuple[AppliedNeo4jMigration, ...],
    ) -> None:
        local_by_version = {
            migration.version: migration for migration in self._migrations
        }
        applied_versions = [migration.version for migration in applied]
        if len(applied_versions) != len(set(applied_versions)):
            raise Neo4jMigrationStateError(
                "Neo4j database contains duplicate migration versions"
            )

        for applied_migration in applied:
            local = local_by_version.get(applied_migration.version)
            if local is None:
                raise Neo4jMigrationStateError(
                    "Neo4j database contains an unknown migration: "
                    f"{applied_migration.version}"
                )
            if applied_migration.name != local.name:
                raise Neo4jMigrationStateError(
                    "Neo4j migration name changed after application: "
                    f"{applied_migration.version}"
                )
            if applied_migration.checksum != local.checksum:
                raise Neo4jMigrationStateError(
                    "Neo4j migration checksum changed after application: "
                    f"{applied_migration.version}"
                )

        expected_prefix = [
            migration.version for migration in self._migrations[: len(applied)]
        ]
        if applied_versions != expected_prefix:
            raise Neo4jMigrationStateError(
                "Neo4j applied migrations are not a contiguous local prefix"
            )

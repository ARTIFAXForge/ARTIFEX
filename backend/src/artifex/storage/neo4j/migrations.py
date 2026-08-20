from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re

from neo4j import AsyncDriver, AsyncManagedTransaction, RoutingControl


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

_SCHEMA_STATEMENT_PATTERN = re.compile(
    r"^(?P<action>CREATE|DROP|ALTER)\s+"
    r"(?:OR\s+REPLACE\s+)?"
    r"(?:(?:BTREE|FULLTEXT|LOOKUP|POINT|RANGE|TEXT|VECTOR)\s+)?"
    r"(?:CONSTRAINT|INDEX)\b",
    re.IGNORECASE,
)
_IF_NOT_EXISTS_PATTERN = re.compile(r"\bIF\s+NOT\s+EXISTS\b", re.IGNORECASE)
_IF_EXISTS_PATTERN = re.compile(r"\bIF\s+EXISTS\b", re.IGNORECASE)
_DEFAULT_WORKSPACE_DOWNGRADE_GUARD = (
    "artifex: require-default-workspace-only"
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

_COUNT_NON_DEFAULT_WORKSPACE_DATA_QUERY = """
MATCH (node)
WHERE (node:Job OR node:Skill OR node:Field OR node:Source OR node:Evidence)
  AND coalesce(node.workspace_id, 'ws_default') <> 'ws_default'
RETURN count(node) AS non_default_count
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
    up_is_schema: bool
    down_is_schema: bool
    down_requires_default_workspace: bool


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


def _without_leading_comments(statement: str) -> str:
    remaining = statement.lstrip()
    while remaining:
        if remaining.startswith("//"):
            newline = remaining.find("\n")
            if newline < 0:
                return ""
            remaining = remaining[newline + 1 :].lstrip()
            continue
        if remaining.startswith("/*"):
            comment_end = remaining.find("*/", 2)
            if comment_end < 0:
                return ""
            remaining = remaining[comment_end + 2 :].lstrip()
            continue
        break
    return remaining


def _schema_action(statement: str) -> str | None:
    match = _SCHEMA_STATEMENT_PATTERN.match(
        _without_leading_comments(statement)
    )
    return match.group("action").upper() if match is not None else None


def _validate_migration_direction(
    version: str,
    direction: str,
    statements: tuple[str, ...],
) -> bool:
    actions = tuple(_schema_action(statement) for statement in statements)
    schema_statement_count = sum(action is not None for action in actions)
    if schema_statement_count == 0:
        return False
    if schema_statement_count != len(statements):
        raise Neo4jMigrationError(
            f"Neo4j migration {version} {direction} direction mixes schema "
            "and data statements; split them into separate migrations"
        )

    for statement, action in zip(statements, actions, strict=True):
        executable = _without_leading_comments(statement)
        if action == "CREATE" and not _IF_NOT_EXISTS_PATTERN.search(executable):
            raise Neo4jMigrationError(
                f"Neo4j migration {version} {direction} schema CREATE must "
                "use IF NOT EXISTS so it can be retried safely"
            )
        if action == "DROP" and not _IF_EXISTS_PATTERN.search(executable):
            raise Neo4jMigrationError(
                f"Neo4j migration {version} {direction} schema DROP must "
                "use IF EXISTS so it can be retried safely"
            )
        if action == "ALTER":
            raise Neo4jMigrationError(
                f"Neo4j migration {version} {direction} contains ALTER schema "
                "DDL, which is not guaranteed to be retry-safe"
            )
    return True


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
        if not isinstance(up_path, Path) or not isinstance(down_path, Path):
            raise Neo4jMigrationError(
                f"Neo4j migration {version} resolved to invalid file paths"
            )
        up_source = up_path.read_text(encoding="utf-8")
        down_source = down_path.read_text(encoding="utf-8")
        up_statements = split_cypher_statements(up_source)
        down_statements = split_cypher_statements(down_source)
        if not up_statements or not down_statements:
            raise Neo4jMigrationError(
                f"Neo4j migration {version} cannot contain an empty direction"
            )
        up_is_schema = _validate_migration_direction(
            version,
            "up",
            up_statements,
        )
        down_is_schema = _validate_migration_direction(
            version,
            "down",
            down_statements,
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
                up_is_schema=up_is_schema,
                down_is_schema=down_is_schema,
                down_requires_default_workspace=(
                    _DEFAULT_WORKSPACE_DOWNGRADE_GUARD in down_source
                ),
            )
        )

    return tuple(migrations)


async def _run_statements(
    transaction: AsyncManagedTransaction,
    statements: tuple[str, ...],
) -> None:
    for statement in statements:
        result = await transaction.run(statement)
        await result.consume()


async def _assert_default_workspace_only(
    transaction: AsyncManagedTransaction,
) -> None:
    result = await transaction.run(_COUNT_NON_DEFAULT_WORKSPACE_DATA_QUERY)
    record = await result.single(strict=True)
    if int(record["non_default_count"]) != 0:
        raise Neo4jMigrationStateError(
            "不能恢复 Neo4j 全局唯一约束：图中包含非默认 Workspace 数据"
        )


async def _run_downgrade_statements(
    transaction: AsyncManagedTransaction,
    migration: Neo4jMigration,
) -> None:
    if migration.down_requires_default_workspace:
        await _assert_default_workspace_only(transaction)
    await _run_statements(transaction, migration.down_statements)


async def _record_migration(
    transaction: AsyncManagedTransaction,
    migration: Neo4jMigration,
) -> None:
    result = await transaction.run(
        _RECORD_MIGRATION_QUERY,
        parameters={
            "version": migration.version,
            "name": migration.name,
            "checksum": migration.checksum,
        },
    )
    await result.consume()


async def _delete_migration(
    transaction: AsyncManagedTransaction,
    migration: Neo4jMigration,
) -> None:
    result = await transaction.run(
        _DELETE_MIGRATION_QUERY,
        parameters={"version": migration.version},
    )
    await result.consume()


async def _upgrade_data_migration(
    transaction: AsyncManagedTransaction,
    migration: Neo4jMigration,
) -> None:
    await _run_statements(transaction, migration.up_statements)
    await _record_migration(transaction, migration)


async def _downgrade_data_migration(
    transaction: AsyncManagedTransaction,
    migration: Neo4jMigration,
) -> None:
    await _run_downgrade_statements(transaction, migration)
    await _delete_migration(transaction, migration)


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
        async with self._driver.session(database=self._database) as session:
            for migration in self._migrations[len(applied) : target_count]:
                if migration.up_is_schema:
                    await session.execute_write(
                        _run_statements,
                        migration.up_statements,
                    )
                    await session.execute_write(_record_migration, migration)
                else:
                    await session.execute_write(
                        _upgrade_data_migration,
                        migration,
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
        async with self._driver.session(database=self._database) as session:
            for applied_migration in reversed(applied[target_count:]):
                migration = migration_by_version[applied_migration.version]
                if migration.down_is_schema:
                    await session.execute_write(
                        _run_downgrade_statements,
                        migration,
                    )
                    await session.execute_write(_delete_migration, migration)
                else:
                    await session.execute_write(
                        _downgrade_data_migration,
                        migration,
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

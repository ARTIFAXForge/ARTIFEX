"""Application-scoped PostgreSQL checkpoint resources for Agent runs.

Runtime startup only opens the dedicated psycopg pool and probes the schema.
It intentionally never calls ``AsyncPostgresSaver.setup()``; schema changes
belong to the explicit ``tools/setup_agent_checkpoints.py`` command.
"""

from __future__ import annotations

import asyncio
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
    Mapping,
)
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.mysql.aio import AIOMySQLSaver
from sqlalchemy.engine import make_url
import aiomysql
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from artifex.agent.checkpoint import create_strict_checkpoint_serializer


AGENT_CHECKPOINT_SCHEMA_VERSION = len(AsyncPostgresSaver.MIGRATIONS) - 1
_EXPECTED_MIGRATION_VERSIONS = tuple(range(len(AsyncPostgresSaver.MIGRATIONS)))
_MIGRATION_PROBE_SQL = "SELECT v FROM checkpoint_migrations ORDER BY v"
_TABLE_PROBE_SQL = (
    """
    SELECT
        thread_id,
        checkpoint_ns,
        checkpoint_id,
        parent_checkpoint_id,
        type,
        checkpoint,
        metadata
    FROM checkpoints
    LIMIT 0
    """,
    """
    SELECT thread_id, checkpoint_ns, channel, version, type, blob
    FROM checkpoint_blobs
    LIMIT 0
    """,
    """
    SELECT
        thread_id,
        checkpoint_ns,
        checkpoint_id,
        task_id,
        task_path,
        idx,
        channel,
        type,
        blob
    FROM checkpoint_writes
    LIMIT 0
    """,
)


@dataclass(frozen=True, slots=True)
class AgentCheckpointReadiness:
    """Fail-closed result of checking the official Saver schema."""

    ready: bool
    expected_schema_version: int
    current_schema_version: int | None
    error_code: str | None = None
    error_type: str | None = None


class AgentCheckpointSchemaNotReadyError(RuntimeError):
    """The runtime cannot safely use the configured checkpoint database."""

    def __init__(self, readiness: AgentCheckpointReadiness) -> None:
        self.readiness = readiness
        detail = readiness.error_code or "unknown"
        super().__init__(
            "Agent checkpoint schema is not ready "
            f"(expected={readiness.expected_schema_version}, "
            f"current={readiness.current_schema_version}, reason={detail})"
        )


PoolFactory = Callable[..., AsyncConnectionPool]
SaverFactory = Callable[..., AsyncPostgresSaver]
ReadinessProbe = Callable[..., Awaitable[AgentCheckpointReadiness]]


def create_agent_checkpoint_pool(
    conninfo: str,
    *,
    min_size: int = 1,
    max_size: int = 4,
    timeout: float = 30.0,
) -> AsyncConnectionPool:
    """Build the independent native psycopg pool without opening it."""

    if not conninfo:
        raise ValueError("Agent checkpoint conninfo cannot be empty")
    if min_size < 1:
        raise ValueError("Agent checkpoint pool min_size must be positive")
    if max_size < min_size:
        raise ValueError(
            "Agent checkpoint pool max_size cannot be smaller than min_size"
        )
    if timeout <= 0:
        raise ValueError("Agent checkpoint pool timeout must be positive")
    return AsyncConnectionPool(
        conninfo=conninfo,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
        min_size=min_size,
        max_size=max_size,
        open=False,
        name="artifex-agent-checkpoints",
        timeout=timeout,
    )


def create_agent_checkpoint_saver(
    connection_source: Any,
    *,
    allowed_modules: Collection[tuple[str, ...]] = (),
) -> AsyncPostgresSaver:
    """Create a strict Saver over a caller-owned connection or pool."""

    return AsyncPostgresSaver(
        connection_source,
        serde=create_strict_checkpoint_serializer(
            allowed_modules=allowed_modules,
        ),
    )


async def probe_agent_checkpoint_schema(
    connection_source: Any,
    *,
    timeout: float = 5.0,
) -> AgentCheckpointReadiness:
    """Verify official migration history and required tables without mutation."""

    if timeout <= 0:
        raise ValueError("Agent checkpoint probe timeout must be positive")
    try:
        async with asyncio.timeout(timeout):
            async with _probe_connection(connection_source) as connection:
                cursor = await connection.execute(_MIGRATION_PROBE_SQL)
                rows = await cursor.fetchall()
                for statement in _TABLE_PROBE_SQL:
                    await connection.execute(statement)
    except TimeoutError as error:
        return AgentCheckpointReadiness(
            ready=False,
            expected_schema_version=AGENT_CHECKPOINT_SCHEMA_VERSION,
            current_schema_version=None,
            error_code="schema_probe_timeout",
            error_type=type(error).__name__,
        )
    except Exception as error:
        return AgentCheckpointReadiness(
            ready=False,
            expected_schema_version=AGENT_CHECKPOINT_SCHEMA_VERSION,
            current_schema_version=None,
            error_code="schema_unavailable",
            error_type=type(error).__name__,
        )

    versions = _migration_versions(rows)
    if versions is None:
        return AgentCheckpointReadiness(
            ready=False,
            expected_schema_version=AGENT_CHECKPOINT_SCHEMA_VERSION,
            current_schema_version=None,
            error_code="invalid_probe_result",
        )
    current_version = versions[-1] if versions else None
    ready = versions == _EXPECTED_MIGRATION_VERSIONS
    return AgentCheckpointReadiness(
        ready=ready,
        expected_schema_version=AGENT_CHECKPOINT_SCHEMA_VERSION,
        current_schema_version=current_version,
        error_code=None if ready else "schema_version_mismatch",
    )


async def mysql_checkpoint_pool(conninfo, *, min_size, max_size, timeout):
    url = make_url(conninfo)
    return await aiomysql.create_pool(host=url.host,port=url.port or 3306,
        user=url.username,password=url.password or "",db=url.database,autocommit=True,
        minsize=min_size,maxsize=max_size,connect_timeout=timeout)


async def probe_mysql_checkpoints(pool, *, timeout):
    async with asyncio.timeout(timeout), pool.acquire() as connection, connection.cursor() as cursor:
        await cursor.execute("SELECT v FROM checkpoint_migrations ORDER BY v")
        versions = [row[0] for row in await cursor.fetchall()]
        for table in ("checkpoints","checkpoint_blobs","checkpoint_writes"):
            await cursor.execute(f"SELECT 1 FROM {table} LIMIT 0")
    expected = len(AIOMySQLSaver.MIGRATIONS)
    ready = versions == list(range(expected))
    return AgentCheckpointReadiness(ready, expected-1, versions[-1] if versions else None,
                                     None if ready else "schema_version_mismatch")


class AgentCheckpointSaverResource:
    """Own one APP-lifetime pool and create strict per-Run Savers."""

    def __init__(
        self,
        conninfo: str,
        *,
        min_size: int = 1,
        max_size: int = 4,
        connect_timeout: float = 30.0,
        probe_timeout: float = 5.0,
        close_timeout: float = 5.0,
        allowed_modules: Collection[tuple[str, ...]] = (),
        pool_factory: PoolFactory = create_agent_checkpoint_pool,
        saver_factory: SaverFactory = create_agent_checkpoint_saver,
        readiness_probe: ReadinessProbe = probe_agent_checkpoint_schema,
    ) -> None:
        if not conninfo:
            raise ValueError("Agent checkpoint conninfo cannot be empty")
        if min_size < 1:
            raise ValueError("Agent checkpoint pool min_size must be positive")
        if max_size < min_size:
            raise ValueError(
                "Agent checkpoint pool max_size cannot be smaller than min_size"
            )
        if connect_timeout <= 0 or probe_timeout <= 0 or close_timeout <= 0:
            raise ValueError("Agent checkpoint pool timeouts must be positive")
        self._mysql = conninfo.startswith("mysql")
        self._conninfo = conninfo
        self._min_size = min_size
        self._max_size = max_size
        self._connect_timeout = connect_timeout
        self._probe_timeout = probe_timeout
        self._close_timeout = close_timeout
        self._allowed_modules = tuple(allowed_modules)
        self._pool_factory = pool_factory
        self._saver_factory = saver_factory
        self._readiness_probe = probe_mysql_checkpoints if self._mysql else readiness_probe
        self._pool: AsyncConnectionPool | None = None
        self._closed = False
        self._readiness = _not_ready("not_started")
        self._lifecycle_lock = asyncio.Lock()

    @property
    def readiness(self) -> AgentCheckpointReadiness:
        return self._readiness

    @property
    def ready(self) -> bool:
        return self._readiness.ready

    @property
    def saver(self) -> AsyncPostgresSaver:
        """Return a new Saver instance so Runs do not share its operation lock."""

        return self.create_saver()

    def create_saver(self) -> AsyncPostgresSaver:
        """Create one strict Saver for a Run/adapter over the APP-owned pool."""

        pool = self._pool
        if not self.ready or pool is None or self._closed:
            raise AgentCheckpointSchemaNotReadyError(self._readiness)
        if self._mysql:
            return AIOMySQLSaver(pool,serde=create_strict_checkpoint_serializer(allowed_modules=self._allowed_modules))
        return self._saver_factory(
            pool,
            allowed_modules=self._allowed_modules,
        )

    async def start(self) -> None:
        """Open the pool and prove schema readiness; never create tables."""

        async with self._lifecycle_lock:
            if self._closed:
                raise RuntimeError("Agent checkpoint resource is already closed")
            if self.ready:
                return
            factory = mysql_checkpoint_pool if self._mysql else self._pool_factory
            pool = factory(
                self._conninfo,
                min_size=self._min_size,
                max_size=self._max_size,
                timeout=self._connect_timeout,
            )
            if self._mysql:
                pool = await pool
            self._pool = pool
            try:
                if not self._mysql:
                    await pool.open(wait=True, timeout=self._connect_timeout)
                readiness = await self._probe_readiness_unlocked()
                if not readiness.ready:
                    raise AgentCheckpointSchemaNotReadyError(readiness)
            except BaseException as error:
                if not isinstance(error, AgentCheckpointSchemaNotReadyError):
                    self._readiness = AgentCheckpointReadiness(
                        ready=False,
                        expected_schema_version=AGENT_CHECKPOINT_SCHEMA_VERSION,
                        current_schema_version=None,
                        error_code="startup_failed",
                        error_type=type(error).__name__,
                    )
                self._pool = None
                try:
                    await self._close_pool(pool)
                except Exception:
                    pass
                raise

    async def probe_readiness(self) -> AgentCheckpointReadiness:
        """Refresh readiness and fail closed on any probe implementation error."""

        async with self._lifecycle_lock:
            return await self._probe_readiness_unlocked()

    async def _probe_readiness_unlocked(self) -> AgentCheckpointReadiness:
        if self._closed:
            self._readiness = _not_ready("closed")
            return self._readiness
        if self._pool is None:
            self._readiness = _not_ready("not_started")
            return self._readiness
        try:
            async with asyncio.timeout(self._probe_timeout):
                readiness = await self._readiness_probe(
                    self._pool,
                    timeout=self._probe_timeout,
                )
        except TimeoutError as error:
            readiness = AgentCheckpointReadiness(
                ready=False,
                expected_schema_version=AGENT_CHECKPOINT_SCHEMA_VERSION,
                current_schema_version=None,
                error_code="probe_timeout",
                error_type=type(error).__name__,
            )
        except Exception as error:
            readiness = AgentCheckpointReadiness(
                ready=False,
                expected_schema_version=AGENT_CHECKPOINT_SCHEMA_VERSION,
                current_schema_version=None,
                error_code="probe_failed",
                error_type=type(error).__name__,
            )
        if not isinstance(readiness, AgentCheckpointReadiness):
            readiness = _not_ready("invalid_probe_result")
        if self._closed:
            readiness = _not_ready("closed")
        self._readiness = readiness
        return readiness

    async def _close_pool(self,pool):
        if self._mysql:
            pool.close()
            await asyncio.wait_for(pool.wait_closed(), timeout=self._close_timeout)
        else:
            await pool.close(timeout=self._close_timeout)

    async def close(self) -> None:
        """Fail closed first, then release the caller-owned Saver pool."""

        self._closed = True
        self._readiness = _not_ready("closed")
        async with self._lifecycle_lock:
            pool = self._pool
            self._pool = None
            if pool is not None:
                await self._close_pool(pool)


@asynccontextmanager
async def _probe_connection(source: Any) -> AsyncIterator[Any]:
    connection_factory = getattr(source, "connection", None)
    if callable(connection_factory):
        async with connection_factory() as connection:
            yield connection
        return
    yield source


def _migration_versions(rows: object) -> tuple[int, ...] | None:
    if not isinstance(rows, list):
        return None
    versions: list[int] = []
    for row in rows:
        if not isinstance(row, Mapping):
            return None
        version = _optional_int(row.get("v"))
        if version is None:
            return None
        versions.append(version)
    return tuple(versions)


def _not_ready(error_code: str) -> AgentCheckpointReadiness:
    return AgentCheckpointReadiness(
        ready=False,
        expected_schema_version=AGENT_CHECKPOINT_SCHEMA_VERSION,
        current_schema_version=None,
        error_code=error_code,
    )


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


__all__ = [
    "AGENT_CHECKPOINT_SCHEMA_VERSION",
    "AgentCheckpointReadiness",
    "AgentCheckpointSaverResource",
    "AgentCheckpointSchemaNotReadyError",
    "PoolFactory",
    "ReadinessProbe",
    "SaverFactory",
    "create_agent_checkpoint_pool",
    "create_agent_checkpoint_saver",
    "probe_agent_checkpoint_schema",
]

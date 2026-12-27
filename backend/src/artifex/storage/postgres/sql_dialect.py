"""Small SQL dialect helpers shared by the MySQL 8.4 storage layer.

The repositories keep their PostgreSQL statements for the legacy dialect while
the production MySQL path uses transaction-scoped row locks and ``INSERT
IGNORE`` / ``ON DUPLICATE KEY UPDATE`` equivalents.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from hashlib import sha256
from typing import Any

from sqlalchemy import String, column, func, select, table, values

_MYSQL_LOCK_TABLE = table(
    "mysql_advisory_locks",
    column("lock_key", String(191)),
)


def session_dialect_name(session: Any) -> str:
    """Return the active SQL dialect name, defaulting to PostgreSQL for fakes."""

    dialect = getattr(session, "dialect", None)
    name = getattr(dialect, "name", None)
    if isinstance(name, str) and name:
        return name
    bind = getattr(session, "bind", None)
    dialect = getattr(bind, "dialect", None)
    name = getattr(dialect, "name", None)
    return name if isinstance(name, str) and name else "postgresql"


def connection_dialect_name(connection: Any) -> str:
    dialect = getattr(connection, "dialect", None)
    name = getattr(dialect, "name", None)
    return name if isinstance(name, str) and name else "postgresql"


def is_mysql(session: Any) -> bool:
    return session_dialect_name(session) == "mysql"


def mysql_null_ordering(column: Any, *, descending: bool = False):
    """Emulate ``NULLS FIRST``/``NULLS LAST`` ordering on MySQL.

    MySQL has no ``NULLS LAST`` syntax. ``column IS NULL`` yields 0/1, so an
    ascending boolean key keeps non-null values first and a descending boolean
    key keeps nulls first.
    """

    null_rank = column.is_(None).desc() if descending else column.is_(None).asc()
    value_order = column.desc() if descending else column.asc()
    return (null_rank, value_order)


def normalize_lock_key(key: str) -> str:
    value = str(key).strip()
    if len(value) <= 190:
        return value
    digest = sha256(value.encode("utf-8")).hexdigest()
    return f"{value[:140]}:{digest[:48]}"


async def acquire_transaction_locks(
    session: Any,
    keys: Iterable[str],
) -> None:
    """Acquire transaction-scoped locks in a stable order.

    MySQL uses rows in ``mysql_advisory_locks`` because ``GET_LOCK`` is
    connection-scoped and would leak when the connection returns to the pool.
    Writing the row acquires an exclusive row lock that is released by the
    surrounding COMMIT/ROLLBACK.
    """

    normalized = sorted({normalize_lock_key(key) for key in keys if key})
    if not normalized:
        return
    if is_mysql(session):
        from sqlalchemy.dialects.mysql import insert as mysql_insert

        statement = mysql_insert(_MYSQL_LOCK_TABLE).values(
            [{"lock_key": key} for key in normalized]
        )
        statement = statement.on_duplicate_key_update(
            lock_key=_MYSQL_LOCK_TABLE.c.lock_key
        )
        await session.execute(statement)
        return

    lock_rows = values(
        column("lock_key", String),
        name="tx_locks",
    ).data((key,) for key in normalized)
    ordered_locks = (
        select(lock_rows.c.lock_key)
        .order_by(lock_rows.c.lock_key)
        .subquery()
    )
    await session.execute(
        select(
            func.pg_advisory_xact_lock(
                func.hashtextextended(ordered_locks.c.lock_key, 0)
            )
        ).select_from(ordered_locks)
    )


async def execute_insert_ignore(
    session: Any,
    model: Any,
    values_payload: dict[str, Any] | Sequence[dict[str, Any]],
) -> int:
    """Insert rows ignoring duplicate-key conflicts and return affected rows."""

    if is_mysql(session):
        from sqlalchemy.dialects.mysql import insert as mysql_insert

        statement = (
            mysql_insert(model)
            .prefix_with("IGNORE")
            .values(values_payload)
        )
        result = await session.execute(statement)
        return max(int(result.rowcount or 0), 0)

    from sqlalchemy.dialects.postgresql import insert as postgres_insert

    result = await session.execute(
        postgres_insert(model)
        .values(values_payload)
        .on_conflict_do_nothing()
    )
    return max(int(result.rowcount or 0), 0)


__all__ = [
    "acquire_transaction_locks",
    "connection_dialect_name",
    "execute_insert_ignore",
    "is_mysql",
    "normalize_lock_key",
    "session_dialect_name",
]

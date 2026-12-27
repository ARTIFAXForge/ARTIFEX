from collections.abc import Iterable

from sqlalchemy import String, column, func, literal, select, values
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.storage.postgres.sql_dialect import acquire_transaction_locks, is_mysql
from artifex.storage.postgres.workspace_scope import get_workspace_scope


_SKILL_NAME_LOCK_BATCH_SIZE = 1000


async def lock_skill_names(
    session: AsyncSession,
    normalized_names: Iterable[str],
) -> None:
    """Serialize writes that share a canonical skill name or alias."""
    workspace_id = get_workspace_scope(session)
    scoped_names = tuple(
        f"{workspace_id}:{normalized_name}"
        for normalized_name in sorted(set(normalized_names))
    )
    if is_mysql(session):
        await acquire_transaction_locks(
            session, (f"skill-name:{name}" for name in scoped_names)
        )
        return
    for offset in range(0, len(scoped_names), _SKILL_NAME_LOCK_BATCH_SIZE):
        lock_rows = values(
            column("normalized_name", String),
            name="skill_name_locks",
        ).data(
            (normalized_name,)
            for normalized_name in scoped_names[
                offset : offset + _SKILL_NAME_LOCK_BATCH_SIZE
            ]
        )
        ordered_locks = (
            select(lock_rows.c.normalized_name)
            .order_by(lock_rows.c.normalized_name)
            .subquery()
        )
        await session.execute(
            select(
                func.pg_advisory_xact_lock(
                    func.hashtextextended(
                        literal("skill-name:") + ordered_locks.c.normalized_name,
                        0,
                    )
                )
            ).select_from(ordered_locks)
        )


__all__ = ["lock_skill_names"]

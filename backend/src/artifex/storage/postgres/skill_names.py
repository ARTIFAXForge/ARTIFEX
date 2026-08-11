from collections.abc import Iterable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.storage.postgres.workspace_scope import get_workspace_scope


_LOCK_SKILL_NAME = text(
    "SELECT pg_advisory_xact_lock("
    "hashtextextended('skill-name:' || :normalized_name, 0)"
    ")"
)


async def lock_skill_names(
    session: AsyncSession,
    normalized_names: Iterable[str],
) -> None:
    """Serialize writes that share a canonical skill name or alias."""
    workspace_id = get_workspace_scope(session)
    for normalized_name in sorted(set(normalized_names)):
        await session.execute(
            _LOCK_SKILL_NAME,
            {"normalized_name": f"{workspace_id}:{normalized_name}"},
        )


__all__ = ["lock_skill_names"]

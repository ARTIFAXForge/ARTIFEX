from collections.abc import Iterable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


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
    for normalized_name in sorted(set(normalized_names)):
        await session.execute(
            _LOCK_SKILL_NAME,
            {"normalized_name": normalized_name},
        )


__all__ = ["lock_skill_names"]

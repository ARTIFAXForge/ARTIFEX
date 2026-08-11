from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.identity import SSOOAuthState


class SSOStateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, state: SSOOAuthState) -> None:
        self._session.add(state)

    async def flush(self) -> None:
        await self._session.flush()

    async def get_by_hash(
        self,
        state_hash: str,
        *,
        for_update: bool = False,
    ) -> SSOOAuthState | None:
        statement = select(SSOOAuthState).where(SSOOAuthState.state_hash == state_hash)
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)


__all__ = ["SSOStateRepository"]

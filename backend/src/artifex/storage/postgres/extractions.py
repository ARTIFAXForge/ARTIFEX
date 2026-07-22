from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.extraction import Evidence, ExtractionRun, ExtractionStatus


class ExtractionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def acquire_fingerprint_lock(self, extraction_fingerprint: str) -> None:
        await self._session.execute(
            select(func.pg_advisory_lock(func.hashtextextended(extraction_fingerprint, 0)))
        )

    async def release_fingerprint_lock(self, extraction_fingerprint: str) -> None:
        await self._session.execute(
            select(func.pg_advisory_unlock(func.hashtextextended(extraction_fingerprint, 0)))
        )

    async def find_succeeded_by_fingerprint(
        self,
        extraction_fingerprint: str,
    ) -> ExtractionRun | None:
        return await self._session.scalar(
            select(ExtractionRun)
            .where(
                ExtractionRun.extraction_fingerprint == extraction_fingerprint,
                ExtractionRun.status == ExtractionStatus.SUCCEEDED.value,
            )
            .order_by(ExtractionRun.created_at.asc())
            .limit(1)
        )

    def add_run(self, run: ExtractionRun) -> None:
        self._session.add(run)

    async def flush(self) -> None:
        await self._session.flush()

    def add_evidences(self, evidences: list[Evidence]) -> None:
        self._session.add_all(evidences)


__all__ = ["ExtractionRepository"]

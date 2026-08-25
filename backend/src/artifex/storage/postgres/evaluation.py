from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from artifex.models.evaluation import (
    EvaluationCase,
    EvaluationDataset,
    EvaluationFailure,
    EvaluationRun,
)


@dataclass(frozen=True, slots=True)
class EvaluationDatasetPage:
    items: list[EvaluationDataset]
    page: int
    page_size: int
    total: int


@dataclass(frozen=True, slots=True)
class EvaluationFailureRow:
    failure: EvaluationFailure
    external_case_id: str


@dataclass(frozen=True, slots=True)
class EvaluationFailurePage:
    items: list[EvaluationFailureRow]
    page: int
    page_size: int
    total: int


class EvaluationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add_dataset(self, dataset: EvaluationDataset) -> None:
        self._session.add(dataset)

    def add_cases(self, cases: list[EvaluationCase]) -> None:
        self._session.add_all(cases)

    def add_run(self, run: EvaluationRun) -> None:
        self._session.add(run)

    def add_failures(self, failures: list[EvaluationFailure]) -> None:
        self._session.add_all(failures)

    async def flush(self) -> None:
        await self._session.flush()

    async def rollback(self) -> None:
        await self._session.rollback()

    async def get_dataset(
        self,
        *,
        workspace_id: str,
        dataset_id: str,
        include_cases: bool = False,
    ) -> EvaluationDataset | None:
        statement = select(EvaluationDataset).where(
            EvaluationDataset.workspace_id == workspace_id,
            EvaluationDataset.dataset_id == dataset_id,
        )
        if include_cases:
            statement = statement.options(selectinload(EvaluationDataset.cases))
        return await self._session.scalar(statement)

    async def find_dataset_by_identity(
        self,
        *,
        workspace_id: str,
        evaluation_type: str,
        dataset_name: str,
        dataset_version: str,
        content_sha256: str,
    ) -> EvaluationDataset | None:
        return await self._session.scalar(
            select(EvaluationDataset).where(
                EvaluationDataset.workspace_id == workspace_id,
                EvaluationDataset.evaluation_type == evaluation_type,
                EvaluationDataset.dataset_name == dataset_name,
                EvaluationDataset.dataset_version == dataset_version,
                EvaluationDataset.content_sha256 == content_sha256,
            )
        )

    async def list_datasets(
        self,
        *,
        workspace_id: str,
        page: int,
        page_size: int,
        evaluation_type: str | None = None,
        status: str | None = None,
    ) -> EvaluationDatasetPage:
        predicates = [EvaluationDataset.workspace_id == workspace_id]
        if evaluation_type is not None:
            predicates.append(EvaluationDataset.evaluation_type == evaluation_type)
        if status is not None:
            predicates.append(EvaluationDataset.status == status)

        total = int(
            (await self._session.scalar(select(func.count()).where(*predicates))) or 0
        )
        statement = (
            select(EvaluationDataset)
            .where(*predicates)
            .order_by(
                EvaluationDataset.created_at.desc(),
                EvaluationDataset.dataset_id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self._session.scalars(statement)).all())
        return EvaluationDatasetPage(
            items=items,
            page=page,
            page_size=page_size,
            total=total,
        )

    async def get_run(
        self,
        *,
        workspace_id: str,
        run_id: str,
    ) -> EvaluationRun | None:
        return await self._session.scalar(
            select(EvaluationRun).where(
                EvaluationRun.workspace_id == workspace_id,
                EvaluationRun.run_id == run_id,
            )
        )

    async def list_failures(
        self,
        *,
        workspace_id: str,
        run_id: str,
        page: int,
        page_size: int,
    ) -> EvaluationFailurePage:
        predicates = (
            EvaluationFailure.workspace_id == workspace_id,
            EvaluationFailure.run_id == run_id,
        )
        total = int(
            (await self._session.scalar(select(func.count()).where(*predicates))) or 0
        )
        statement = (
            select(EvaluationFailure, EvaluationCase.external_case_id)
            .join(
                EvaluationCase,
                (EvaluationCase.workspace_id == EvaluationFailure.workspace_id)
                & (EvaluationCase.case_id == EvaluationFailure.case_id),
            )
            .where(*predicates)
            .order_by(
                EvaluationFailure.created_at.asc(),
                EvaluationFailure.failure_id.asc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self._session.execute(statement)).all()
        return EvaluationFailurePage(
            items=[
                EvaluationFailureRow(
                    failure=row.EvaluationFailure,
                    external_case_id=str(row.external_case_id),
                )
                for row in rows
            ],
            page=page,
            page_size=page_size,
            total=total,
        )


__all__ = [
    "EvaluationDatasetPage",
    "EvaluationFailurePage",
    "EvaluationFailureRow",
    "EvaluationRepository",
]

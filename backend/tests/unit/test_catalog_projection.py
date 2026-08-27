from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

from artifex.rag.catalog_projection import (
    CatalogProjectionBuilder,
    CatalogProjectionReport,
)
from artifex.storage.qdrant.catalog import CatalogCorpus, CatalogDocument


def _document(
    document_id: str,
    *,
    corpus: CatalogCorpus,
) -> CatalogDocument:
    return CatalogDocument(
        corpus=corpus,
        workspace_id="ws_a",
        document_id=document_id,
        text=f"document {document_id}",
        content_hash=f"hash-{document_id}",
    )


def test_job_projection_deletes_when_pg_head_is_not_publishable() -> None:
    async def exercise() -> None:
        index = AsyncMock()
        builder = CatalogProjectionBuilder(AsyncMock(), index)
        builder._load_job = AsyncMock(return_value=None)  # type: ignore[method-assign]  # noqa: SLF001

        projected = await builder.project_job(
            workspace_id="ws_a",
            job_id="job_1",
            expected_version_id="jobv_stale",
        )

        assert projected is False
        index.upsert.assert_not_awaited()
        index.delete.assert_awaited_once_with(
            corpus=CatalogCorpus.JOB,
            workspace_id="ws_a",
            document_ids=("job_1",),
        )

    asyncio.run(exercise())


def test_skill_projection_upserts_active_and_deletes_archived_or_merged() -> None:
    async def exercise() -> None:
        index = AsyncMock()
        builder = CatalogProjectionBuilder(AsyncMock(), index)
        active = _document("skill_active", corpus=CatalogCorpus.SKILL)
        builder._load_skills = AsyncMock(  # type: ignore[method-assign]  # noqa: SLF001
            return_value=(active,)
        )

        result = await builder.project_skills(
            workspace_id="ws_a",
            skill_ids=("skill_active", "skill_archived", "skill_active"),
        )

        assert result == (1, 1)
        index.upsert.assert_awaited_once_with((active,))
        index.delete.assert_awaited_once_with(
            corpus=CatalogCorpus.SKILL,
            workspace_id="ws_a",
            document_ids=("skill_archived",),
        )

    asyncio.run(exercise())


def test_workspace_projection_backfills_and_reconciles_catalogs() -> None:
    async def exercise() -> None:
        index = AsyncMock()
        index.get_vectors.side_effect = ({}, {})
        index.delete_stale.side_effect = (2, 3)
        builder = CatalogProjectionBuilder(AsyncMock(), index)
        jobs = (
            _document("job_1", corpus=CatalogCorpus.JOB),
            _document("job_2", corpus=CatalogCorpus.JOB),
        )
        skills = (_document("skill_1", corpus=CatalogCorpus.SKILL),)
        builder._load_jobs = AsyncMock(return_value=jobs)  # type: ignore[method-assign]  # noqa: SLF001
        builder._load_skills = AsyncMock(return_value=skills)  # type: ignore[method-assign]  # noqa: SLF001

        report = await builder.project_workspace(workspace_id="ws_a")

        assert report == CatalogProjectionReport(
            workspace_id="ws_a",
            jobs_upserted=2,
            jobs_skipped=0,
            jobs_deleted=2,
            skills_upserted=1,
            skills_skipped=0,
            skills_deleted=3,
        )
        assert index.upsert.await_args_list[0].args == (jobs,)
        assert index.upsert.await_args_list[1].args == (skills,)
        assert index.delete_stale.await_args_list[0].kwargs == {
            "corpus": CatalogCorpus.JOB,
            "workspace_id": "ws_a",
            "active_document_ids": ("job_1", "job_2"),
        }
        assert index.delete_stale.await_args_list[1].kwargs == {
            "corpus": CatalogCorpus.SKILL,
            "workspace_id": "ws_a",
            "active_document_ids": ("skill_1",),
        }

    asyncio.run(exercise())


def test_workspace_projection_skips_unchanged_vectors() -> None:
    async def exercise() -> None:
        index = AsyncMock()
        builder = CatalogProjectionBuilder(AsyncMock(), index)
        job = _document("job_1", corpus=CatalogCorpus.JOB)
        skill = _document("skill_1", corpus=CatalogCorpus.SKILL)
        builder._load_jobs = AsyncMock(return_value=(job,))  # type: ignore[method-assign]  # noqa: SLF001
        builder._load_skills = AsyncMock(return_value=(skill,))  # type: ignore[method-assign]  # noqa: SLF001
        index.get_vectors.side_effect = (
            {job.document_id: [1.0]},
            {skill.document_id: [1.0]},
        )
        index.delete_stale.side_effect = (0, 0)

        report = await builder.project_workspace(workspace_id="ws_a")

        assert report.jobs_upserted == 0
        assert report.jobs_skipped == 1
        assert report.skills_upserted == 0
        assert report.skills_skipped == 1
        index.upsert.assert_not_awaited()

    asyncio.run(exercise())

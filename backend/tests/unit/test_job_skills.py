from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.models import Base
from artifex.models.job import Job
from artifex.models.skill import Skill
from artifex.storage.postgres.job_skills import JobSkillRepository


def make_job(*, current_version: int = 1) -> Job:
    return Job(
        job_id="job_001",
        normalized_name="机器学习工程师",
        field="artificial_intelligence",
        level="senior",
        status="draft",
        current_version=current_version,
    )


def make_skill(
    *,
    skill_id: str = "skill_python",
    status: str = "draft",
    merged_into_skill_id: str | None = None,
) -> Skill:
    return Skill(
        skill_id=skill_id,
        name="Python",
        normalized_name="python",
        category="programming_language",
        status=status,
        merged_into_skill_id=merged_into_skill_id,
    )


def test_repository_creates_first_extracted_job_version() -> None:
    session = MagicMock()
    job = make_job()
    session.scalar = AsyncMock(side_effect=[job.job_id, job])
    session.flush = AsyncMock()

    version = asyncio.run(
        JobSkillRepository(session).create_extracted_job_version(
            job_id=job.job_id,
            job_version_id="jobv_001",
            normalized_name=job.normalized_name,
            field=job.field,
            level=job.level,
            job_name="高级机器学习工程师",
            definition="负责机器学习模型研发。",
            confidence=0.93,
        )
    )

    assert version.job_id == job.job_id
    assert version.version == 1
    assert version.review_status == "draft"
    session.add.assert_called_once_with(version)
    session.flush.assert_awaited_once_with()
    lock_query = session.scalar.await_args_list[1].args[0]
    assert lock_query._for_update_arg is not None


def test_repository_increments_existing_job_version_under_lock() -> None:
    session = MagicMock()
    job = make_job(current_version=2)
    session.scalar = AsyncMock(side_effect=[None, job])
    session.flush = AsyncMock()

    version = asyncio.run(
        JobSkillRepository(session).create_extracted_job_version(
            job_id=job.job_id,
            job_version_id="jobv_003",
            normalized_name=job.normalized_name,
            field=job.field,
            level=job.level,
            job_name="高级机器学习工程师",
            definition="负责机器学习模型研发。",
            confidence=0.93,
        )
    )

    assert job.current_version == 3
    assert version.version == 3


def test_repository_reuses_skill_by_normalized_name_without_inserting() -> None:
    session = MagicMock()
    skill = make_skill()
    session.execute = AsyncMock()
    session.scalar = AsyncMock(return_value=skill)

    result = asyncio.run(
        JobSkillRepository(session).ensure_skill(
            proposed_skill_id="skill_proposed",
            name="PYTHON",
            normalized_name="python",
            category="programming_language",
        )
    )

    assert result is skill
    assert session.execute.await_count == 1
    assert "pg_advisory_xact_lock" in str(session.execute.await_args.args[0])


def test_repository_resolves_existing_alias_before_inserting() -> None:
    session = MagicMock()
    skill = make_skill()
    session.execute = AsyncMock()
    session.scalar = AsyncMock(side_effect=[None, skill])

    result = asyncio.run(
        JobSkillRepository(session).ensure_skill(
            proposed_skill_id="skill_proposed",
            name="Py",
            normalized_name="py",
            category="programming_language",
        )
    )

    assert result is skill
    assert session.execute.await_count == 1


def test_repository_creates_skill_only_after_canonical_and_alias_miss() -> None:
    session = MagicMock()
    created = make_skill(skill_id="skill_proposed")
    session.execute = AsyncMock()
    session.scalar = AsyncMock(side_effect=[None, None, created])

    result = asyncio.run(
        JobSkillRepository(session).ensure_skill(
            proposed_skill_id=created.skill_id,
            name=created.name,
            normalized_name=created.normalized_name,
            category=created.category,
        )
    )

    assert result is created
    assert session.execute.await_count == 2
    insert_statement = session.execute.await_args_list[1].args[0]
    params = insert_statement.compile().params.values()
    assert "skill_proposed" in params
    assert "python" in params


def test_repository_resolves_archived_skill_to_merge_target() -> None:
    session = MagicMock()
    archived = make_skill(
        skill_id="skill_old",
        status="archived",
        merged_into_skill_id="skill_target",
    )
    target = make_skill(skill_id="skill_target", status="approved")
    session.execute = AsyncMock()
    session.scalar = AsyncMock(return_value=archived)
    session.get = AsyncMock(return_value=target)

    result = asyncio.run(
        JobSkillRepository(session).ensure_skill(
            proposed_skill_id="skill_old",
            name=archived.name,
            normalized_name=archived.normalized_name,
            category=archived.category,
        )
    )

    assert result is target


def test_repository_rejects_archived_skill_without_merge_target() -> None:
    session = MagicMock()
    archived = make_skill(skill_id="skill_old", status="archived")
    session.execute = AsyncMock()
    session.scalar = AsyncMock(return_value=archived)

    with pytest.raises(ValueError, match="已归档"):
        asyncio.run(
            JobSkillRepository(session).ensure_skill(
                proposed_skill_id=archived.skill_id,
                name=archived.name,
                normalized_name=archived.normalized_name,
                category=archived.category,
            )
        )


def test_job_skill_evidence_tables_are_registered_in_metadata() -> None:
    expected = {
        "jobs",
        "job_versions",
        "skills",
        "job_version_skills",
        "job_skill_evidences",
    }

    assert expected <= set(Base.metadata.tables)
    evidence_table = Base.metadata.tables["job_skill_evidences"]
    assert set(evidence_table.primary_key.columns.keys()) == {
        "job_version_skill_id",
        "evidence_id",
    }
    evidence_fk = next(
        foreign_key
        for foreign_key in evidence_table.foreign_keys
        if foreign_key.parent.name == "evidence_id"
    )
    assert evidence_fk.ondelete == "RESTRICT"

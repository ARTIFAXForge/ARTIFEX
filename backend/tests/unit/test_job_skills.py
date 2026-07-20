from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.models import Base
from artifex.models.job import Job
from artifex.models.skill import Skill, SkillName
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


def make_skill(**overrides: str | None) -> Skill:
    values = {
        "skill_id": "skill_python",
        "name": "Python",
        "normalized_name": "python",
        "category": "programming_language",
        "status": "draft",
        "merged_into_skill_id": None,
    }
    values.update(overrides)
    return Skill(**values)


def make_skill_name(skill: Skill, *, name_type: str = "canonical") -> SkillName:
    return SkillName(
        normalized_name=skill.normalized_name,
        skill_id=skill.skill_id,
        display_name=skill.name,
        name_type=name_type,
        source="test",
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


def test_repository_reuses_skill_by_registered_name() -> None:
    session = MagicMock()
    skill = make_skill()
    session.get = AsyncMock(side_effect=[make_skill_name(skill), skill])

    result = asyncio.run(
        JobSkillRepository(session).ensure_skill(
            proposed_skill_id="skill_proposed",
            name="PYTHON",
            normalized_name="python",
            category="programming_language",
        )
    )

    assert result is skill
    session.add.assert_not_called()


def test_repository_resolves_alias_name_to_registered_skill() -> None:
    session = MagicMock()
    skill = make_skill()
    alias_name = SkillName(
        normalized_name="python3",
        skill_id=skill.skill_id,
        display_name="python3",
        name_type="alias",
        source="manual",
    )
    session.get = AsyncMock(side_effect=[alias_name, skill])

    result = asyncio.run(
        JobSkillRepository(session).ensure_skill(
            proposed_skill_id="skill_python3",
            name="python3",
            normalized_name="python3",
            category="programming_language",
        )
    )

    assert result is skill
    session.add.assert_not_called()


def test_repository_creates_skill_and_registers_name_when_absent() -> None:
    session = MagicMock()
    session.get = AsyncMock(return_value=None)

    result = asyncio.run(
        JobSkillRepository(session).ensure_skill(
            proposed_skill_id="skill_python",
            name="Python",
            normalized_name="python",
            category="programming_language",
        )
    )

    assert result.skill_id == "skill_python"
    added = session.add.call_args_list
    assert isinstance(added[0].args[0], Skill)
    assert isinstance(added[1].args[0], SkillName)
    assert added[1].args[0].normalized_name == "python"
    assert added[1].args[0].name_type == "canonical"


def test_repository_resolves_archived_skill_to_merge_target() -> None:
    session = MagicMock()
    archived = make_skill(
        skill_id="skill_old",
        name="旧技能",
        normalized_name="旧技能",
        category="engineering_practice",
        status="archived",
        merged_into_skill_id="skill_target",
    )
    target = make_skill(
        skill_id="skill_target",
        name="目标技能",
        normalized_name="目标技能",
        category="engineering_practice",
        status="approved",
    )
    session.get = AsyncMock(side_effect=[make_skill_name(archived), archived, target])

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
    archived = make_skill(
        skill_id="skill_old",
        name="旧技能",
        normalized_name="旧技能",
        category="engineering_practice",
        status="archived",
    )
    session.get = AsyncMock(side_effect=[make_skill_name(archived), archived])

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
        "skill_aliases",
        "skill_names",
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

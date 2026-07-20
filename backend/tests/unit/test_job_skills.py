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


def test_repository_reuses_skill_by_normalized_name() -> None:
    session = MagicMock()
    skill = Skill(
        skill_id="skill_python",
        name="Python",
        normalized_name="python",
        category="programming_language",
        status="draft",
    )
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
    insert_statement = session.execute.await_args.args[0]
    params = insert_statement.compile().params.values()
    assert "skill_proposed" in params
    assert "python" in params


def test_repository_resolves_archived_skill_to_merge_target() -> None:
    session = MagicMock()
    archived = Skill(
        skill_id="skill_old",
        name="旧技能",
        normalized_name="旧技能",
        category="engineering_practice",
        status="archived",
        merged_into_skill_id="skill_target",
    )
    target = Skill(
        skill_id="skill_target",
        name="目标技能",
        normalized_name="目标技能",
        category="engineering_practice",
        status="approved",
    )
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
    archived = Skill(
        skill_id="skill_old",
        name="旧技能",
        normalized_name="旧技能",
        category="engineering_practice",
        status="archived",
    )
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
        "job_version_sources",
        "job_responsibilities",
        "job_scenarios",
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

def test_job_version_source_table_matches_contract() -> None:
    source_table = Base.metadata.tables["job_version_sources"]

    assert set(source_table.primary_key.columns.keys()) == {
        "job_version_id",
        "raw_posting_id",
    }
    assert source_table.c.contribution_weight.nullable is True
    raw_posting_fk = next(
        foreign_key
        for foreign_key in source_table.foreign_keys
        if foreign_key.parent.name == "raw_posting_id"
    )
    version_fk = next(
        foreign_key
        for foreign_key in source_table.foreign_keys
        if foreign_key.parent.name == "job_version_id"
    )
    assert raw_posting_fk.ondelete == "RESTRICT"
    assert version_fk.ondelete == "CASCADE"


def test_job_responsibility_and_scenario_tables_match_contract() -> None:
    responsibility_table = Base.metadata.tables["job_responsibilities"]
    scenario_table = Base.metadata.tables["job_scenarios"]

    assert set(responsibility_table.c.keys()) == {
        "responsibility_id",
        "job_version_id",
        "content",
        "sort_order",
        "confidence",
        "created_at",
    }
    assert set(scenario_table.c.keys()) == {
        "scenario_id",
        "job_version_id",
        "content",
        "sort_order",
        "created_at",
    }
    assert responsibility_table.c.confidence.nullable is False
    assert "confidence" not in scenario_table.c
    for table in (responsibility_table, scenario_table):
        version_fk = next(
            foreign_key
            for foreign_key in table.foreign_keys
            if foreign_key.parent.name == "job_version_id"
        )
        assert version_fk.ondelete == "CASCADE"

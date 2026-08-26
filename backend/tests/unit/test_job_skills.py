from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.models import Base
from artifex.models.job import Job
from artifex.models.skill import Skill
from artifex.ontology.job_service import JobService
from artifex.storage.postgres.job_skills import JobSkillRepository, SkillProposal
from artifex.storage.postgres.jobs import JobRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


class FixedJobNumberGenerator:
    async def next(self) -> str:
        return "JOB-000999"


def make_job(*, current_version: int = 1) -> Job:
    return Job(
        job_id="job_001",
        job_number="JOB-000001",
        identity_type="source_posting",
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
        category="software_development",
        status=status,
        merged_into_skill_id=merged_into_skill_id,
    )


def test_repository_creates_first_extracted_job_version() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    job = make_job()
    session.execute = AsyncMock()
    session.scalar = AsyncMock(side_effect=[job.field, None])
    session.flush = AsyncMock()
    outbox = MagicMock(spec=OutboxRepository)

    version = asyncio.run(
        JobService(
            JobRepository(session),
            session,
            outbox,
            job_number_generator=FixedJobNumberGenerator(),
        ).create_extracted_job_version(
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
    assert version.review_status == "published"
    assert version.published_at is not None
    persisted_job = next(
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], Job)
    )
    assert persisted_job.job_number == "JOB-000999"
    assert any(call.args[0] is version for call in session.add.call_args_list)
    session.flush.assert_awaited_once_with()
    assert "pg_advisory_xact_lock" in str(session.execute.await_args.args[0])
    assert "job-id:" in str(session.execute.await_args.args[0])
    assert session.execute.await_args.args[1] == {"job_id": f"ws_default:{job.job_id}"}
    lock_query = session.scalar.await_args.args[0]
    assert lock_query._for_update_arg is not None
    assert job.job_id in lock_query.compile().params.values()
    outbox.enqueue_job_published.assert_called_once_with(
        job_id=job.job_id,
        job_version_id=version.job_version_id,
    )


def test_repository_increments_existing_job_version_under_lock() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    job = make_job(current_version=2)
    session.execute = AsyncMock()
    session.scalar = AsyncMock(side_effect=["data_engineering", job])
    session.flush = AsyncMock()

    version = asyncio.run(
        JobService(
            JobRepository(session),
            session,
            job_number_generator=FixedJobNumberGenerator(),
        ).create_extracted_job_version(
            job_id=job.job_id,
            job_version_id="jobv_003",
            normalized_name="高级机器学习工程师",
            field="data_engineering",
            level="expert",
            job_name="高级机器学习工程师",
            definition="负责机器学习模型研发。",
            confidence=0.93,
        )
    )

    assert job.current_version == 3
    assert version.version == 3
    assert version.job_id == job.job_id
    assert job.normalized_name == "高级机器学习工程师"
    assert job.field == "data_engineering"
    assert job.level == "expert"


def test_repository_does_not_reuse_job_by_normalized_name() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    separate_job = Job(
        job_id="job_source_posting_002",
        job_number="JOB-000002",
        identity_type="source_posting",
        normalized_name="机器学习工程师",
        field="artificial_intelligence",
        level="senior",
        status="draft",
        current_version=1,
    )
    session.execute = AsyncMock()
    session.scalar = AsyncMock(side_effect=[separate_job.field, None])
    session.flush = AsyncMock()

    version = asyncio.run(
        JobService(
            JobRepository(session),
            session,
            job_number_generator=FixedJobNumberGenerator(),
        ).create_extracted_job_version(
            job_id=separate_job.job_id,
            job_version_id="jobv_source_posting_002",
            normalized_name=separate_job.normalized_name,
            field=separate_job.field,
            level=separate_job.level,
            job_name="机器学习工程师",
            definition="负责另一条招聘信息。",
            confidence=0.91,
        )
    )

    assert version.job_id == separate_job.job_id
    assert version.version == 1
    persisted_job = next(
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], Job)
    )
    assert persisted_job.job_id == separate_job.job_id
    assert persisted_job.job_number == "JOB-000999"


def test_repository_reuses_skill_by_normalized_name_without_inserting() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    skill = make_skill()
    session.execute = AsyncMock()
    session.scalars = AsyncMock(
        return_value=MagicMock(all=MagicMock(return_value=[skill]))
    )

    result = asyncio.run(
        JobSkillRepository(session).ensure_skill(
            proposed_skill_id="skill_proposed",
            name="PYTHON",
            normalized_name="python",
            category="software_development",
        )
    )

    assert result is skill
    assert skill.status == "published"
    assert session.execute.await_count == 1
    assert "pg_advisory_xact_lock" in str(session.execute.await_args.args[0])


def test_repository_resolves_existing_alias_before_inserting() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    skill = make_skill()
    alias_result = MagicMock(all=MagicMock(return_value=[("py", skill)]))
    session.execute = AsyncMock(side_effect=[MagicMock(), alias_result])
    session.scalars = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[])))

    result = asyncio.run(
        JobSkillRepository(session).ensure_skill(
            proposed_skill_id="skill_proposed",
            name="Py",
            normalized_name="py",
            category="software_development",
        )
    )

    assert result is skill
    assert skill.status == "published"
    assert session.execute.await_count == 2


def test_repository_creates_skill_only_after_canonical_and_alias_miss() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    created = make_skill(skill_id="skill_proposed")
    alias_result = MagicMock(all=MagicMock(return_value=[]))
    session.execute = AsyncMock(side_effect=[MagicMock(), alias_result, MagicMock()])
    session.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=MagicMock(return_value=[])),
            MagicMock(all=MagicMock(return_value=[created])),
        ]
    )

    result = asyncio.run(
        JobSkillRepository(session).ensure_skill(
            proposed_skill_id=created.skill_id,
            name=created.name,
            normalized_name=created.normalized_name,
            category=created.category,
        )
    )

    assert result is created
    assert created.status == "published"
    assert session.execute.await_count == 3
    insert_statement = session.execute.await_args_list[2].args[0]
    params = insert_statement.compile().params.values()
    assert "skill_proposed" in params
    assert "python" in params


def test_repository_resolves_archived_skill_to_merge_target() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    archived = make_skill(
        skill_id="skill_old",
        status="archived",
        merged_into_skill_id="skill_target",
    )
    target = make_skill(skill_id="skill_target", status="approved")
    session.execute = AsyncMock()
    session.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=MagicMock(return_value=[archived])),
            MagicMock(all=MagicMock(return_value=[target])),
        ]
    )

    result = asyncio.run(
        JobSkillRepository(session).ensure_skill(
            proposed_skill_id="skill_old",
            name=archived.name,
            normalized_name=archived.normalized_name,
            category=archived.category,
        )
    )

    assert result is target
    assert target.status == "published"
    assert session.scalars.await_count == 2


def test_repository_resolves_archived_skill_batch_with_one_query_per_depth() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    first = make_skill(
        skill_id="skill_first",
        status="archived",
        merged_into_skill_id="skill_first_target",
    )
    first.normalized_name = "first"
    second = make_skill(
        skill_id="skill_second",
        status="archived",
        merged_into_skill_id="skill_second_target",
    )
    second.normalized_name = "second"
    first_target = make_skill(skill_id="skill_first_target", status="published")
    second_target = make_skill(skill_id="skill_second_target", status="approved")
    session.execute = AsyncMock()
    session.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=MagicMock(return_value=[first, second])),
            MagicMock(all=MagicMock(return_value=[first_target, second_target])),
        ]
    )

    result = asyncio.run(
        JobSkillRepository(session).ensure_skills(
            (
                SkillProposal(
                    proposed_skill_id=first.skill_id,
                    name="First",
                    normalized_name="first",
                    category=first.category,
                ),
                SkillProposal(
                    proposed_skill_id=second.skill_id,
                    name="Second",
                    normalized_name="second",
                    category=second.category,
                ),
            )
        )
    )

    assert result == {"first": first_target, "second": second_target}
    assert second_target.status == "published"
    assert session.scalars.await_count == 2


def test_repository_rejects_missing_archived_skill_merge_target() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    archived = make_skill(
        skill_id="skill_old",
        status="archived",
        merged_into_skill_id="skill_missing",
    )
    session.execute = AsyncMock()
    session.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=MagicMock(return_value=[archived])),
            MagicMock(all=MagicMock(return_value=[])),
        ]
    )

    with pytest.raises(ValueError, match="合并目标无效"):
        asyncio.run(
            JobSkillRepository(session).ensure_skill(
                proposed_skill_id=archived.skill_id,
                name=archived.name,
                normalized_name=archived.normalized_name,
                category=archived.category,
            )
        )


def test_repository_rejects_archived_skill_merge_cycle() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    first = make_skill(
        skill_id="skill_first",
        status="archived",
        merged_into_skill_id="skill_second",
    )
    second = make_skill(
        skill_id="skill_second",
        status="archived",
        merged_into_skill_id="skill_first",
    )
    session.execute = AsyncMock()
    session.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=MagicMock(return_value=[first])),
            MagicMock(all=MagicMock(return_value=[second])),
        ]
    )

    with pytest.raises(ValueError, match="合并链存在循环"):
        asyncio.run(
            JobSkillRepository(session).ensure_skill(
                proposed_skill_id=first.skill_id,
                name=first.name,
                normalized_name=first.normalized_name,
                category=first.category,
            )
        )


def test_repository_rejects_archived_skill_without_merge_target() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    archived = make_skill(skill_id="skill_old", status="archived")
    session.execute = AsyncMock()
    session.scalars = AsyncMock(
        return_value=MagicMock(all=MagicMock(return_value=[archived]))
    )

    with pytest.raises(ValueError, match="已归档"):
        asyncio.run(
            JobSkillRepository(session).ensure_skill(
                proposed_skill_id=archived.skill_id,
                name=archived.name,
                normalized_name=archived.normalized_name,
                category=archived.category,
            )
        )


def test_repository_resolves_skill_batch_with_fixed_query_count() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    python = make_skill(status="published")
    spark = Skill(
        skill_id="skill_spark",
        name="Apache Spark",
        normalized_name="apache spark",
        category="data_ai",
        status="published",
    )
    session.execute = AsyncMock()
    session.scalars = AsyncMock(
        return_value=MagicMock(all=MagicMock(return_value=[python, spark]))
    )

    resolved = asyncio.run(
        JobSkillRepository(session).ensure_skills(
            (
                SkillProposal(
                    proposed_skill_id="skill_python_proposed",
                    name="Python",
                    normalized_name="python",
                    category="software_development",
                ),
                SkillProposal(
                    proposed_skill_id="skill_spark_proposed",
                    name="Apache Spark",
                    normalized_name="apache spark",
                    category="data_ai",
                ),
            )
        )
    )

    assert resolved == {"apache spark": spark, "python": python}
    assert session.execute.await_count == 1
    assert session.scalars.await_count == 1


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

    jobs_table = Base.metadata.tables["jobs"]
    assert jobs_table.c.job_number.nullable is False
    assert jobs_table.c.note.nullable is True
    assert {
        constraint.name
        for constraint in jobs_table.constraints
        if constraint.name == "uq_jobs_job_number"
    } == {"uq_jobs_job_number"}
    assert jobs_table.c.identity_type.server_default is not None
    indexes = {index.name: index for index in jobs_table.indexes}
    assert indexes["ix_jobs_normalized_name"].unique is False
    concept_name_index = indexes["uq_jobs_concept_normalized_name"]
    assert concept_name_index.unique is True
    assert tuple(concept_name_index.columns.keys()) == (
        "workspace_id",
        "normalized_name",
    )
    assert "identity_type = 'concept'" in str(
        concept_name_index.dialect_options["postgresql"]["where"]
    )

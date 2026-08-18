from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.jobs import (
    create_job,
    get_job,
    list_jobs,
    unarchive_job,
    update_job,
)
from artifex.api.schemas.job import (
    CreateJobRequest,
    JobSkillInput as JobSkillRequest,
    UpdateJobRequest,
)
from artifex.models.enums import JobLevel, RequirementType, ReviewStatus
from artifex.models.job import Job, JobVersion
from artifex.ontology.job_service import (
    EvidenceNotFoundError,
    JobConflictError,
    JobDetailResult,
    JobMutationResult,
    JobNumberGenerator,
    JobNotFoundError,
    JobPageResult,
    JobService,
    JobSkillInput,
    JobSkillResult,
    JobSummaryResult,
    JobTransitionError,
    SkillConflictError,
    SkillNotFoundError,
)
from artifex.storage.postgres.jobs import (
    JobDetailRow,
    JobRepository,
    JobSkillRow,
    JobSummaryRow,
)


NOW = datetime(2026, 7, 28, 8, 30, tzinfo=UTC)
LEGACY_FIELD = "artificial_intelligence"
DYNAMIC_FIELD = "content_operations"


class FixedJobNumberGenerator:
    async def next(self) -> str:
        return "JOB-000999"


def make_job(
    *,
    status: str = ReviewStatus.DRAFT.value,
    current_version: int = 1,
) -> Job:
    job = Job(
        job_id="job_ai_platform",
        job_number="JOB-000001",
        normalized_name="ai_platform_engineer",
        field=LEGACY_FIELD,
        level=JobLevel.SENIOR.value,
        status=status,
        current_version=current_version,
    )
    job.created_at = NOW
    job.updated_at = NOW
    return job


def make_version(
    *,
    version: int = 1,
    definition: str = "负责 AI 平台建设",
    review_status: str = ReviewStatus.DRAFT.value,
) -> JobVersion:
    job_version = JobVersion(
        job_version_id=f"jv_ai_platform_{version}",
        job_id="job_ai_platform",
        version=version,
        job_name="AI 平台工程师",
        definition=definition,
        confidence=Decimal("0.8"),
        review_status=review_status,
        change_reason="初始创建" if version == 1 else "人工优化",
    )
    job_version.created_at = NOW
    return job_version


def skill_payload(
    skill_id: str,
    *,
    confidence: float = 0.9,
    evidence_id: str | None = None,
) -> dict[str, object]:
    return {
        "skill_id": skill_id,
        "weight": 1.0,
        "confidence": confidence,
        "evidence_ids": [evidence_id or f"evidence_{skill_id}"],
    }


def make_create_request() -> CreateJobRequest:
    return CreateJobRequest(
        job_name="AI 平台工程师",
        field=DYNAMIC_FIELD,
        level=JobLevel.SENIOR,
        definition="负责 AI 平台建设",
        required_skills=[
            JobSkillRequest(
                skill_id="skill_python",
                weight=1.0,
                confidence=0.9,
                evidence_ids=["evidence_python"],
            )
        ],
        preferred_skills=[],
        core_responsibilities=["设计平台架构"],
        application_scenarios=["模型训练平台"],
    )


def test_job_number_generator_formats_database_sequence_value() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=123)

    number = asyncio.run(JobNumberGenerator(session).next())

    assert number == "JOB-000123"
    assert "nextval('job_number_seq')" in str(session.scalar.await_args.args[0])


def test_job_number_is_rejected_by_create_and_update_requests() -> None:
    with pytest.raises(ValueError):
        CreateJobRequest(
            job_number="CLIENT-001",
            job_name="AI 平台工程师",
            field=DYNAMIC_FIELD,
            definition="负责 AI 平台建设",
        )
    with pytest.raises(ValueError):
        UpdateJobRequest(
            job_number="CLIENT-001",
            change_reason="人工优化",
        )


def make_detail_result() -> JobDetailResult:
    return JobDetailResult(
        job_id="job_ai_platform",
        job_version_id="jv_ai_platform_2",
        job_number="JOB-000001",
        note=None,
        job_name="AI 平台工程师",
        normalized_name="ai_platform_engineer",
        field=DYNAMIC_FIELD,
        level=JobLevel.SENIOR.value,
        status=ReviewStatus.PUBLISHED.value,
        version=2,
        definition="负责 AI 平台建设",
        confidence=0.85,
        review_status=ReviewStatus.PUBLISHED.value,
        change_reason="补充技能要求",
        core_responsibilities=["设计平台架构"],
        application_scenarios=["模型训练平台"],
        required_skills=[
            JobSkillResult(
                skill_id="skill_python",
                skill_name="Python",
                weight=1.0,
                confidence=0.9,
                evidence_ids=["evidence_python"],
            )
        ],
        preferred_skills=[],
        created_at=NOW,
        updated_at=NOW,
    )


def configure_update_repository(
    *,
    flush_side_effect: BaseException | None = None,
) -> tuple[MagicMock, MagicMock, Job]:
    repository = MagicMock(spec=JobRepository)
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()
    job = make_job(status=ReviewStatus.PUBLISHED.value, current_version=2)
    current_version = make_version(
        version=2,
        definition="负责现有 AI 平台",
        review_status=ReviewStatus.PUBLISHED.value,
    )
    old_skills = [
        JobSkillRow(
            skill_id="skill_python",
            skill_name="Python",
            requirement_type=RequirementType.REQUIRED.value,
            weight=Decimal("1.0"),
            confidence=Decimal("0.9"),
            evidence_ids=["evidence_python"],
        ),
        JobSkillRow(
            skill_id="skill_kubernetes",
            skill_name="Kubernetes",
            requirement_type=RequirementType.PREFERRED.value,
            weight=Decimal("0.7"),
            confidence=Decimal("0.7"),
            evidence_ids=["evidence_kubernetes"],
        ),
    ]
    repository.get_by_id_for_update = AsyncMock(return_value=job)
    repository.get_current_version = AsyncMock(return_value=current_version)
    repository.get_version_skills = AsyncMock(return_value=old_skills)
    repository.get_responsibilities = AsyncMock(
        return_value=["维护训练平台", "优化推理链路"]
    )
    repository.get_scenarios = AsyncMock(return_value=["模型训练", "在线推理"])
    repository.check_skills_exist = AsyncMock(
        return_value=["skill_python", "skill_kubernetes"]
    )
    repository.check_evidences_exist = AsyncMock(
        return_value=["evidence_python", "evidence_kubernetes"]
    )
    repository.flush = AsyncMock(side_effect=flush_side_effect)
    return repository, session, job


def test_service_lists_jobs_and_computes_has_next() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.list = AsyncMock(
        return_value=(
            [
                JobSummaryRow(
                    job_id="job_ai_platform",
                    job_number="JOB-000001",
                    note=None,
                    job_name="AI 平台工程师",
                    normalized_name="ai_platform_engineer",
                    field=DYNAMIC_FIELD,
                    level=JobLevel.SENIOR.value,
                    status=ReviewStatus.PUBLISHED.value,
                    confidence=0.88,
                    updated_at=NOW,
                )
            ],
            3,
        )
    )

    result = asyncio.run(
        JobService(repository, MagicMock()).list(
            page=1,
            page_size=2,
            keyword="平台",
            field=DYNAMIC_FIELD,
            level=JobLevel.SENIOR,
            status=ReviewStatus.PUBLISHED,
        )
    )

    assert result.items[0].job_name == "AI 平台工程师"
    assert result.items[0].job_number == "JOB-000001"
    assert result.items[0].note is None
    assert result.items[0].confidence == 0.88
    assert result.total == 3
    assert result.has_next is True
    repository.list.assert_awaited_once_with(
        page=1,
        page_size=2,
        keyword="平台",
        field=DYNAMIC_FIELD,
        level=JobLevel.SENIOR,
        status=ReviewStatus.PUBLISHED,
    )


def test_service_maps_repository_skill_row() -> None:
    result = JobService._skill_result(
        JobSkillRow(
            skill_id="skill_python",
            skill_name="Python",
            requirement_type=RequirementType.REQUIRED.value,
            weight=Decimal("0.75"),
            confidence=Decimal("0.9"),
            evidence_ids=["evidence_python"],
        )
    )

    assert result == JobSkillResult(
        skill_id="skill_python",
        skill_name="Python",
        weight=0.75,
        confidence=0.9,
        evidence_ids=["evidence_python"],
    )


def test_service_get_detail_maps_skills_and_child_lists() -> None:
    repository = MagicMock(spec=JobRepository)
    version = SimpleNamespace(
        job_version_id="jv_ai_platform_2",
        job_name="AI 平台工程师",
        version=2,
        definition="负责 AI 平台建设",
        confidence=Decimal("0.85"),
        review_status=ReviewStatus.PUBLISHED.value,
        change_reason="补充技能要求",
        skills=[
            SimpleNamespace(
                skill_id="skill_python",
                skill=SimpleNamespace(name="Python"),
                requirement_type=RequirementType.REQUIRED.value,
                weight=Decimal("1.0"),
                confidence=Decimal("0.9"),
                evidences=[SimpleNamespace(evidence_id="evidence_python")],
            ),
            SimpleNamespace(
                skill_id="skill_communication",
                skill=None,
                requirement_type=RequirementType.PREFERRED.value,
                weight=Decimal("0.5"),
                confidence=Decimal("0.7"),
                evidences=[SimpleNamespace(evidence_id="evidence_communication")],
            ),
        ],
        responsibilities=[
            SimpleNamespace(content="设计平台架构"),
            SimpleNamespace(content="维护服务稳定性"),
        ],
        scenarios=[SimpleNamespace(content="模型训练平台")],
    )
    repository.get_by_id_with_version = AsyncMock(
        return_value=JobDetailRow(job=make_job(), version=version)
    )

    result = asyncio.run(
        JobService(repository, MagicMock()).get_detail("job_ai_platform")
    )

    assert result.version == 2
    assert result.job_number == "JOB-000001"
    assert result.note is None
    assert result.core_responsibilities == ["设计平台架构", "维护服务稳定性"]
    assert result.application_scenarios == ["模型训练平台"]
    assert result.required_skills[0].skill_name == "Python"
    assert result.required_skills[0].evidence_ids == ["evidence_python"]
    assert result.preferred_skills[0].skill_name == ""
    assert result.preferred_skills[0].evidence_ids == ["evidence_communication"]


def test_service_get_detail_rejects_unknown_job() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.get_by_id_with_version = AsyncMock(return_value=None)

    with pytest.raises(JobNotFoundError, match="job_missing"):
        asyncio.run(
            JobService(repository, MagicMock()).get_detail("job_missing")
        )


def test_service_creates_complete_draft_graph() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.check_skills_exist = AsyncMock(
        return_value=["skill_python", "skill_kubernetes"]
    )
    repository.check_evidences_exist = AsyncMock(
        return_value=["evidence_python", "evidence_kubernetes"]
    )
    repository.flush = AsyncMock()
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()

    result = asyncio.run(
        JobService(
            repository,
            session,
            job_number_generator=FixedJobNumberGenerator(),
        ).create_draft(
            job_name=" AI 平台工程师! ",
            field=DYNAMIC_FIELD,
            definition="负责 AI 平台建设",
            required_skills=[
                skill_payload(
                    "skill_python",
                    confidence=0.9,
                    evidence_id="evidence_python",
                )
            ],
            preferred_skills=[
                skill_payload(
                    "skill_kubernetes",
                    confidence=0.7,
                    evidence_id="evidence_kubernetes",
                )
            ],
            core_responsibilities=["设计平台架构", "维护服务稳定性"],
            application_scenarios=["模型训练平台"],
        )
    )

    persisted_job = repository.add_job.call_args.args[0]
    persisted_version = repository.add_version.call_args.args[0]
    assert result.job_id == persisted_job.job_id
    assert result.status == ReviewStatus.PUBLISHED.value
    assert result.version == 1
    assert result.change_log_id.startswith("cl_")
    assert persisted_job.job_id.startswith("job_ai_平台工程师_")
    assert persisted_job.job_number == "JOB-000999"
    assert result.job_number == "JOB-000999"
    assert result.note is None
    assert persisted_job.normalized_name == "ai_平台工程师"
    assert persisted_job.level == JobLevel.INTERMEDIATE.value
    assert persisted_job.current_version == 1
    assert persisted_version.job_id == persisted_job.job_id
    assert persisted_version.confidence == Decimal("0.8")
    assert persisted_version.review_status == ReviewStatus.PUBLISHED.value
    assert persisted_version.change_reason == "初始创建"
    assert [
        call.args[0].requirement_type
        for call in repository.add_skill.call_args_list
    ] == [RequirementType.REQUIRED.value, RequirementType.PREFERRED.value]
    assert {
        call.args[0].evidence_id
        for call in repository.add_skill_evidence.call_args_list
    } == {"evidence_python", "evidence_kubernetes"}
    assert [
        call.args[0].sort_order
        for call in repository.add_responsibility.call_args_list
    ] == [0, 1]
    assert repository.add_scenario.call_args.args[0].sort_order == 0
    assert repository.flush.await_count == 4
    session.rollback.assert_not_awaited()


def test_service_create_rejects_skill_in_both_requirement_lists() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.check_skills_exist = AsyncMock()

    with pytest.raises(SkillConflictError, match="skill_python"):
        asyncio.run(
            JobService(repository, MagicMock()).create_draft(
                job_name="AI 平台工程师",
                field=DYNAMIC_FIELD,
                definition="负责 AI 平台建设",
                required_skills=[skill_payload("skill_python")],
                preferred_skills=[skill_payload("skill_python")],
                core_responsibilities=[],
                application_scenarios=[],
            )
        )

    repository.check_skills_exist.assert_not_awaited()
    repository.add_job.assert_not_called()


def test_service_create_rejects_unknown_skill_before_writing() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.check_skills_exist = AsyncMock(return_value=["skill_python"])
    repository.check_evidences_exist = AsyncMock()

    with pytest.raises(SkillNotFoundError, match="skill_kubernetes"):
        asyncio.run(
            JobService(repository, MagicMock()).create_draft(
                job_name="AI 平台工程师",
                field=DYNAMIC_FIELD,
                definition="负责 AI 平台建设",
                required_skills=[skill_payload("skill_python")],
                preferred_skills=[skill_payload("skill_kubernetes")],
                core_responsibilities=[],
                application_scenarios=[],
            )
        )

    repository.check_evidences_exist.assert_not_awaited()
    repository.add_job.assert_not_called()


def test_service_create_rolls_back_duplicate_job() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.check_skills_exist = AsyncMock(return_value=[])
    repository.check_evidences_exist = AsyncMock(return_value=[])
    repository.flush = AsyncMock(
        side_effect=IntegrityError("INSERT", {}, Exception("duplicate"))
    )
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()

    with pytest.raises(JobConflictError, match="岗位名称已存在"):
        asyncio.run(
            JobService(repository, session).create_draft(
                job_name="AI 平台工程师",
                field=DYNAMIC_FIELD,
                definition="负责 AI 平台建设",
                required_skills=[],
                preferred_skills=[],
                core_responsibilities=[],
                application_scenarios=[],
            )
        )

    session.rollback.assert_awaited_once_with()
    repository.add_skill.assert_not_called()


def test_service_update_carries_forward_omitted_children() -> None:
    repository, session, job = configure_update_repository()

    result = asyncio.run(
        JobService(repository, session).update_job(
            job_id="job_ai_platform",
            definition=None,
            change_reason="重新提交审核",
            required_skills=None,
            preferred_skills=None,
            core_responsibilities=None,
            application_scenarios=None,
        )
    )

    new_version = repository.add_version.call_args.args[0]
    assert result.status == ReviewStatus.PUBLISHED.value
    assert result.version == 3
    assert result.change_log_id.startswith("cl_")
    assert job.current_version == 3
    assert job.status == ReviewStatus.PUBLISHED.value
    assert new_version.version == 3
    assert new_version.definition == "负责现有 AI 平台"
    assert new_version.review_status == ReviewStatus.PUBLISHED.value
    assert new_version.change_reason == "重新提交审核"
    assert new_version.confidence == Decimal("0.8")
    assert [
        call.args[0].requirement_type
        for call in repository.add_skill.call_args_list
    ] == [RequirementType.REQUIRED.value, RequirementType.PREFERRED.value]
    assert [
        call.args[0].content
        for call in repository.add_responsibility.call_args_list
    ] == ["维护训练平台", "优化推理链路"]
    assert [
        call.args[0].content
        for call in repository.add_scenario.call_args_list
    ] == ["模型训练", "在线推理"]
    repository.get_by_id_for_update.assert_awaited_once_with("job_ai_platform")
    assert repository.flush.await_count == 4
    session.rollback.assert_not_awaited()


def test_service_update_writes_note_without_changing_job_number() -> None:
    repository, session, job = configure_update_repository()

    result = asyncio.run(
        JobService(repository, session).update_job(
            job_id="job_ai_platform",
            change_reason="补充人工备注",
            note="用于算法测试",
            note_provided=True,
        )
    )

    assert job.note == "用于算法测试"
    assert result.job_number == "JOB-000001"
    assert result.note == "用于算法测试"


def test_service_update_replaces_provided_collections_with_empty_lists() -> None:
    repository, session, job = configure_update_repository()

    result = asyncio.run(
        JobService(repository, session).update_job(
            job_id="job_ai_platform",
            definition="仅保留岗位定义",
            change_reason="清理过期要求",
            required_skills=[],
            preferred_skills=[],
            core_responsibilities=[],
            application_scenarios=[],
        )
    )

    new_version = repository.add_version.call_args.args[0]
    assert result.version == 3
    assert job.current_version == 3
    assert new_version.definition == "仅保留岗位定义"
    assert new_version.confidence == Decimal("0.0")
    repository.add_skill.assert_not_called()
    repository.add_responsibility.assert_not_called()
    repository.add_scenario.assert_not_called()
    repository.check_skills_exist.assert_not_awaited()
    repository.check_evidences_exist.assert_not_awaited()
    assert repository.flush.await_count == 2
    session.rollback.assert_not_awaited()


def test_service_update_rejects_unknown_job() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.get_by_id_for_update = AsyncMock(return_value=None)
    repository.get_current_version = AsyncMock()

    with pytest.raises(JobNotFoundError, match="job_missing"):
        asyncio.run(
            JobService(repository, MagicMock()).update_job(
                job_id="job_missing",
                change_reason="人工优化",
            )
        )

    repository.get_current_version.assert_not_awaited()


def test_service_update_rejects_non_editable_status() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.get_by_id_for_update = AsyncMock(
        return_value=make_job(status=ReviewStatus.NEEDS_REVIEW.value)
    )
    repository.get_current_version = AsyncMock()

    with pytest.raises(JobConflictError, match="needs_review"):
        asyncio.run(
            JobService(repository, MagicMock()).update_job(
                job_id="job_ai_platform",
                change_reason="人工优化",
            )
        )

    repository.get_current_version.assert_not_awaited()


def test_service_update_rejects_job_without_current_version() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.get_by_id_for_update = AsyncMock(return_value=make_job())
    repository.get_current_version = AsyncMock(return_value=None)

    with pytest.raises(JobNotFoundError, match="job_ai_platform"):
        asyncio.run(
            JobService(repository, MagicMock()).update_job(
                job_id="job_ai_platform",
                change_reason="人工优化",
            )
    )


def test_service_unarchives_job_and_publishes_current_version() -> None:
    repository = MagicMock(spec=JobRepository)
    job = make_job(status=ReviewStatus.ARCHIVED.value, current_version=2)
    version = make_version(version=2, review_status=ReviewStatus.ARCHIVED.value)
    repository.get_by_id_for_update = AsyncMock(return_value=job)
    repository.get_current_version = AsyncMock(return_value=version)
    repository.flush = AsyncMock()
    outbox = MagicMock()

    result = asyncio.run(
        JobService(repository, MagicMock(), outbox).unarchive_job(job.job_id)
    )

    assert result.status == ReviewStatus.PUBLISHED.value
    assert job.status == ReviewStatus.PUBLISHED.value
    assert job.published_version == version.version
    assert version.review_status == ReviewStatus.PUBLISHED.value
    repository.flush.assert_awaited_once_with()
    outbox.enqueue_job_published.assert_called_once_with(
        job_id=job.job_id,
        job_version_id=version.job_version_id,
    )


def test_service_unarchive_job_is_idempotent_for_published_job() -> None:
    repository = MagicMock(spec=JobRepository)
    job = make_job(status=ReviewStatus.PUBLISHED.value, current_version=2)
    job.published_version = 2
    version = make_version(version=2, review_status=ReviewStatus.PUBLISHED.value)
    repository.get_by_id_for_update = AsyncMock(return_value=job)
    repository.get_current_version = AsyncMock(return_value=version)
    repository.flush = AsyncMock()
    outbox = MagicMock()

    result = asyncio.run(
        JobService(repository, MagicMock(), outbox).unarchive_job(job.job_id)
    )

    assert result.status == ReviewStatus.PUBLISHED.value
    repository.flush.assert_not_awaited()
    outbox.enqueue_job_published.assert_not_called()


def test_service_unarchive_job_rejects_non_archived_job() -> None:
    repository = MagicMock(spec=JobRepository)
    job = make_job(status=ReviewStatus.DRAFT.value)
    version = make_version(review_status=ReviewStatus.DRAFT.value)
    repository.get_by_id_for_update = AsyncMock(return_value=job)
    repository.get_current_version = AsyncMock(return_value=version)
    repository.flush = AsyncMock()

    with pytest.raises(JobTransitionError, match="不能取消归档"):
        asyncio.run(JobService(repository, MagicMock()).unarchive_job(job.job_id))

    repository.flush.assert_not_awaited()


def test_unarchive_job_endpoint_maps_transition_conflict() -> None:
    service = MagicMock(spec=JobService)
    service.unarchive_job = AsyncMock(
        side_effect=JobTransitionError("岗位当前状态不能取消归档")
    )

    response = asyncio.run(unarchive_job("job_ai_platform", service))

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    assert json.loads(response.body)["error"]["code"] == "JOB_INVALID_TRANSITION"


def test_service_update_rolls_back_version_conflict() -> None:
    repository, session, _ = configure_update_repository(
        flush_side_effect=IntegrityError(
            "INSERT",
            {},
            Exception("uq_job_versions_job_version"),
        )
    )

    with pytest.raises(JobConflictError, match="岗位版本冲突"):
        asyncio.run(
            JobService(repository, session).update_job(
                job_id="job_ai_platform",
                change_reason="人工优化",
            )
        )

    session.rollback.assert_awaited_once_with()
    repository.add_skill.assert_not_called()


def test_service_update_reraises_unrelated_integrity_error_after_rollback() -> None:
    database_error = IntegrityError(
        "INSERT",
        {},
        Exception("foreign key violation"),
    )
    repository, session, _ = configure_update_repository(
        flush_side_effect=database_error
    )

    with pytest.raises(IntegrityError) as raised:
        asyncio.run(
            JobService(repository, session).update_job(
                job_id="job_ai_platform",
                change_reason="人工优化",
            )
        )

    assert raised.value is database_error
    session.rollback.assert_awaited_once_with()


def test_create_skills_persists_evidence_links() -> None:
    repository = MagicMock()
    repository.flush = AsyncMock()
    service = JobService(repository, MagicMock())

    asyncio.run(
        service._create_skills(
            "jv_001",
            [
                JobSkillInput(
                    skill_id="skill_python",
                    weight=1.0,
                    confidence=0.9,
                    evidence_ids=["evidence_001", "evidence_002"],
                )
            ],
            [],
        )
    )

    assert repository.add_skill.call_count == 1
    assert repository.add_skill_evidence.call_count == 2
    assert {
        call.args[0].evidence_id
        for call in repository.add_skill_evidence.call_args_list
    } == {"evidence_001", "evidence_002"}
    assert repository.flush.await_count == 1


@pytest.mark.parametrize(
    "evidence_ids",
    [[], ["evidence_001", "evidence_001"]],
)
def test_job_skill_request_rejects_empty_or_duplicate_evidence_ids(
    evidence_ids: list[str],
) -> None:
    with pytest.raises(ValueError):
        JobSkillRequest(
            skill_id="skill_python",
            weight=1.0,
            confidence=0.9,
            evidence_ids=evidence_ids,
        )


def test_create_request_deduplicates_ordered_text_lists() -> None:
    payload = CreateJobRequest(
        job_name="AI 平台工程师",
        field=DYNAMIC_FIELD,
        definition="负责 AI 平台建设",
        core_responsibilities=["设计架构", "设计架构", "维护服务"],
        application_scenarios=["模型训练", "模型训练"],
    )

    assert payload.core_responsibilities == ["设计架构", "维护服务"]
    assert payload.application_scenarios == ["模型训练"]


def test_create_request_rejects_duplicate_skills_in_same_list() -> None:
    duplicate = JobSkillRequest(
        skill_id="skill_python",
        weight=1.0,
        confidence=0.9,
        evidence_ids=["evidence_python"],
    )

    with pytest.raises(ValueError, match="重复的 skill_id"):
        CreateJobRequest(
            job_name="AI 平台工程师",
            field=DYNAMIC_FIELD,
            definition="负责 AI 平台建设",
            required_skills=[duplicate, duplicate],
        )


def test_validate_evidences_rejects_unknown_references() -> None:
    repository = MagicMock()
    repository.check_evidences_exist = AsyncMock(return_value=["evidence_001"])
    service = JobService(repository, MagicMock())

    with pytest.raises(EvidenceNotFoundError, match="evidence_002"):
        asyncio.run(
            service._validate_evidences_exist(
                [
                    JobSkillInput(
                        skill_id="skill_python",
                        weight=1.0,
                        confidence=0.9,
                        evidence_ids=["evidence_001", "evidence_002"],
                    )
                ]
            )
        )


def test_list_jobs_endpoint_maps_page_and_filters() -> None:
    service = MagicMock(spec=JobService)
    service.list = AsyncMock(
        return_value=JobPageResult(
            items=[
                JobSummaryResult(
                    job_id="job_ai_platform",
                    job_number="JOB-000001",
                    note="岗位备注",
                    job_name="AI 平台工程师",
                    normalized_name="ai_platform_engineer",
                    field=DYNAMIC_FIELD,
                    level=JobLevel.SENIOR.value,
                    status=ReviewStatus.PUBLISHED.value,
                    confidence=0.88,
                    updated_at=NOW,
                )
            ],
            page=2,
            page_size=10,
            total=11,
            has_next=False,
        )
    )

    result = asyncio.run(
        list_jobs(
            service=service,
            page=2,
            page_size=10,
            keyword="平台",
            field=DYNAMIC_FIELD,
            level=JobLevel.SENIOR,
            status_filter=ReviewStatus.PUBLISHED,
        )
    )

    assert result["success"] is True
    assert result["data"]["items"][0]["job_id"] == "job_ai_platform"
    assert result["data"]["items"][0]["job_number"] == "JOB-000001"
    assert result["data"]["items"][0]["note"] == "岗位备注"
    assert result["data"]["page"] == 2
    assert result["data"]["has_next"] is False
    service.list.assert_awaited_once_with(
        page=2,
        page_size=10,
        keyword="平台",
        field=DYNAMIC_FIELD,
        level=JobLevel.SENIOR,
        status=ReviewStatus.PUBLISHED,
    )


def test_create_job_endpoint_forwards_payload_and_returns_mutation() -> None:
    service = MagicMock(spec=JobService)
    service.create_draft = AsyncMock(
        return_value=JobMutationResult(
            job_id="job_ai_platform",
            job_number="JOB-000001",
            note="人工录入岗位",
            status=ReviewStatus.DRAFT.value,
            version=1,
            change_log_id="cl_create",
        )
    )

    result = asyncio.run(create_job(make_create_request(), service))

    assert result["data"] == {
        "job_id": "job_ai_platform",
        "job_number": "JOB-000001",
        "note": "人工录入岗位",
        "status": ReviewStatus.DRAFT.value,
        "version": 1,
        "change_log_id": "cl_create",
    }
    call = service.create_draft.await_args.kwargs
    assert call["field"] == DYNAMIC_FIELD
    assert call["level"] is JobLevel.SENIOR
    assert call["required_skills"][0]["skill_id"] == "skill_python"
    assert call["core_responsibilities"] == ["设计平台架构"]


@pytest.mark.parametrize(
    ("service_error", "expected_status", "expected_code"),
    [
        (SkillNotFoundError("技能不存在"), 404, "SKILL_NOT_FOUND"),
        (EvidenceNotFoundError("证据不存在"), 404, "EVIDENCE_NOT_FOUND"),
        (SkillConflictError("技能冲突"), 409, "SKILL_CONFLICT"),
        (JobConflictError("岗位冲突"), 409, "JOB_CONFLICT"),
    ],
)
def test_create_job_endpoint_maps_domain_errors(
    service_error: Exception,
    expected_status: int,
    expected_code: str,
) -> None:
    service = MagicMock(spec=JobService)
    service.create_draft = AsyncMock(side_effect=service_error)

    result = asyncio.run(create_job(make_create_request(), service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == expected_status
    assert json.loads(result.body)["error"]["code"] == expected_code


def test_get_job_endpoint_returns_complete_detail() -> None:
    service = MagicMock(spec=JobService)
    service.get_detail = AsyncMock(return_value=make_detail_result())

    result = asyncio.run(get_job("job_ai_platform", service))

    assert result["success"] is True
    assert result["data"]["job_version_id"] == "jv_ai_platform_2"
    assert result["data"]["required_skills"][0] == {
        "skill_id": "skill_python",
        "skill_name": "Python",
        "weight": 1.0,
        "confidence": 0.9,
        "evidence_ids": ["evidence_python"],
    }
    assert result["data"]["created_at"] == "2026-07-28T08:30:00Z"


def test_get_job_endpoint_maps_missing_job() -> None:
    service = MagicMock(spec=JobService)
    service.get_detail = AsyncMock(side_effect=JobNotFoundError("job_missing"))

    result = asyncio.run(get_job("job_missing", service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 404
    assert json.loads(result.body)["error"] == {
        "code": "JOB_NOT_FOUND",
        "message": "岗位不存在",
    }


def test_update_job_endpoint_preserves_explicit_empty_lists() -> None:
    service = MagicMock(spec=JobService)
    service.update_job = AsyncMock(
        return_value=JobMutationResult(
            job_id="job_ai_platform",
            job_number="JOB-000001",
            note=None,
            status=ReviewStatus.DRAFT.value,
            version=3,
            change_log_id="cl_update",
        )
    )
    payload = UpdateJobRequest(
        definition="精简岗位定义",
        change_reason="人工优化",
        required_skills=[],
        preferred_skills=[],
        core_responsibilities=[],
        application_scenarios=[],
    )

    result = asyncio.run(update_job("job_ai_platform", payload, service))

    assert result["data"]["version"] == 3
    service.update_job.assert_awaited_once_with(
        job_id="job_ai_platform",
        definition="精简岗位定义",
        note=None,
        note_provided=False,
        change_reason="人工优化",
        required_skills=[],
        preferred_skills=[],
        core_responsibilities=[],
        application_scenarios=[],
    )


@pytest.mark.parametrize(
    ("service_error", "expected_status", "expected_code"),
    [
        (JobNotFoundError("岗位不存在"), 404, "JOB_NOT_FOUND"),
        (SkillNotFoundError("技能不存在"), 404, "SKILL_NOT_FOUND"),
        (EvidenceNotFoundError("证据不存在"), 404, "EVIDENCE_NOT_FOUND"),
        (SkillConflictError("技能冲突"), 409, "SKILL_CONFLICT"),
        (JobConflictError("岗位冲突"), 409, "JOB_CONFLICT"),
    ],
)
def test_update_job_endpoint_maps_domain_errors(
    service_error: Exception,
    expected_status: int,
    expected_code: str,
) -> None:
    service = MagicMock(spec=JobService)
    service.update_job = AsyncMock(side_effect=service_error)
    payload = UpdateJobRequest(change_reason="人工优化")

    result = asyncio.run(update_job("job_ai_platform", payload, service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == expected_status
    assert json.loads(result.body)["error"]["code"] == expected_code


def test_repository_list_applies_filters_pagination_and_stable_order() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=2)
    query_result = MagicMock()
    query_result.all.return_value = [
        (
            SimpleNamespace(
                job_id="job_ai_platform",
                job_number="JOB-000001",
                note=None,
                normalized_name="ai_platform_engineer",
                field=DYNAMIC_FIELD,
                level=JobLevel.SENIOR.value,
                status=ReviewStatus.PUBLISHED.value,
                updated_at=NOW,
            ),
            SimpleNamespace(
                job_name="AI 平台工程师",
                confidence=Decimal("0.88"),
            ),
        )
    ]
    session.execute = AsyncMock(return_value=query_result)

    rows, total = asyncio.run(
        JobRepository(session).list(
            page=2,
            page_size=10,
            keyword="平台",
            field=DYNAMIC_FIELD,
            level=JobLevel.SENIOR,
            status=ReviewStatus.PUBLISHED,
        )
    )

    assert total == 2
    assert rows == [
        JobSummaryRow(
            job_id="job_ai_platform",
            job_name="AI 平台工程师",
            normalized_name="ai_platform_engineer",
            field=DYNAMIC_FIELD,
            level=JobLevel.SENIOR.value,
            status=ReviewStatus.PUBLISHED.value,
            confidence=0.88,
            updated_at=NOW,
            job_number="JOB-000001",
            note=None,
        )
    ]
    count_query = str(session.scalar.await_args.args[0])
    page_statement = session.execute.await_args.args[0]
    page_query = str(page_statement)
    assert "lower(job_versions.job_name) LIKE lower(" in page_query
    assert "jobs.field =" in page_query
    assert "jobs.level =" in page_query
    assert "jobs.status =" in page_query
    assert "ORDER BY jobs.updated_at DESC, jobs.job_id DESC" in page_query
    assert "LIMIT" in page_query
    assert "OFFSET" in page_query
    assert "count(*)" in count_query.lower()
    assert "%平台%" in page_statement.compile().params.values()
    assert 10 in page_statement.compile().params.values()


def test_repository_list_without_filters_returns_empty_first_page() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=None)
    query_result = MagicMock()
    query_result.all.return_value = []
    session.execute = AsyncMock(return_value=query_result)

    rows, total = asyncio.run(
        JobRepository(session).list(page=1, page_size=20)
    )

    assert rows == []
    assert total == 0
    page_statement = session.execute.await_args.args[0]
    page_query = str(page_statement)
    assert "lower(job_versions.job_name)" not in page_query
    assert "jobs.field =" not in page_query
    assert "jobs.level =" not in page_query
    assert "jobs.status =" not in page_query


def test_repository_update_lookup_uses_row_lock() -> None:
    session = MagicMock(spec=AsyncSession)
    job = make_job()
    session.scalar = AsyncMock(return_value=job)

    result = asyncio.run(
        JobRepository(session).get_by_id_for_update("job_ai_platform")
    )

    statement = session.scalar.await_args.args[0]
    assert result is job
    assert "FOR UPDATE" in str(statement)
    assert "job_ai_platform" in statement.compile().params.values()


def test_repository_identity_lookups_target_requested_ids() -> None:
    session = MagicMock(spec=AsyncSession)
    job = make_job()
    version = make_version()
    skill = SimpleNamespace(skill_id="skill_python")
    session.scalar = AsyncMock(side_effect=[job, version, skill])
    repository = JobRepository(session)

    assert asyncio.run(repository.get_by_id("job_ai_platform")) is job
    assert asyncio.run(
        repository.get_current_version("job_ai_platform")
    ) is version
    assert asyncio.run(repository.get_skill_by_id("skill_python")) is skill

    job_statement = session.scalar.await_args_list[0].args[0]
    version_statement = session.scalar.await_args_list[1].args[0]
    skill_statement = session.scalar.await_args_list[2].args[0]
    assert "job_ai_platform" in job_statement.compile().params.values()
    assert "job_versions.version = jobs.current_version" in str(
        version_statement
    )
    assert "job_ai_platform" in version_statement.compile().params.values()
    assert "skill_python" in skill_statement.compile().params.values()


@pytest.mark.parametrize("database_row", [None, "present"])
def test_repository_get_detail_handles_missing_and_present_rows(
    database_row: str | None,
) -> None:
    session = MagicMock(spec=AsyncSession)
    query_result = MagicMock()
    job = make_job()
    version = make_version()
    query_result.first.return_value = (
        (job, version) if database_row == "present" else None
    )
    session.execute = AsyncMock(return_value=query_result)

    result = asyncio.run(
        JobRepository(session).get_by_id_with_version("job_ai_platform")
    )

    if database_row == "present":
        assert result == JobDetailRow(job=job, version=version)
    else:
        assert result is None
    statement = session.execute.await_args.args[0]
    assert "job_versions.version = jobs.current_version" in str(statement)
    assert "job_ai_platform" in statement.compile().params.values()


def test_repository_reference_checks_short_circuit_and_query_ids() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalars = AsyncMock()
    repository = JobRepository(session)

    assert asyncio.run(repository.check_skills_exist([])) == []
    assert asyncio.run(repository.check_evidences_exist([])) == []
    session.scalars.assert_not_awaited()

    skill_result = MagicMock()
    skill_result.all.return_value = ["skill_python"]
    evidence_result = MagicMock()
    evidence_result.all.return_value = ["evidence_python"]
    session.scalars.side_effect = [skill_result, evidence_result]

    assert asyncio.run(
        repository.check_skills_exist(["skill_python", "skill_missing"])
    ) == ["skill_python"]
    assert asyncio.run(
        repository.check_evidences_exist(["evidence_python", "evidence_missing"])
    ) == ["evidence_python"]

    skill_statement = session.scalars.await_args_list[0].args[0]
    evidence_statement = session.scalars.await_args_list[1].args[0]
    assert ["skill_python", "skill_missing"] in (
        skill_statement.compile().params.values()
    )
    assert ["evidence_python", "evidence_missing"] in (
        evidence_statement.compile().params.values()
    )


def test_repository_get_version_skills_maps_names_and_evidences() -> None:
    session = MagicMock(spec=AsyncSession)
    scalar_result = MagicMock()
    scalar_result.all.return_value = [
        SimpleNamespace(
            skill_id="skill_python",
            skill=SimpleNamespace(name="Python"),
            requirement_type=RequirementType.REQUIRED.value,
            weight=Decimal("1.0"),
            confidence=Decimal("0.9"),
            evidences=[
                SimpleNamespace(evidence_id="evidence_python"),
                SimpleNamespace(evidence_id="evidence_typing"),
            ],
        ),
        SimpleNamespace(
            skill_id="skill_missing_name",
            skill=None,
            requirement_type=RequirementType.PREFERRED.value,
            weight=Decimal("0.5"),
            confidence=Decimal("0.6"),
            evidences=[],
        ),
    ]
    session.scalars = AsyncMock(return_value=scalar_result)

    result = asyncio.run(
        JobRepository(session).get_version_skills("jv_ai_platform_2")
    )

    assert result[0] == JobSkillRow(
        skill_id="skill_python",
        skill_name="Python",
        requirement_type=RequirementType.REQUIRED.value,
        weight=Decimal("1.0"),
        confidence=Decimal("0.9"),
        evidence_ids=["evidence_python", "evidence_typing"],
    )
    assert result[1].skill_name == ""
    assert result[1].evidence_ids == []
    statement = session.scalars.await_args.args[0]
    assert "ORDER BY job_version_skills.created_at ASC" in str(statement)


def test_repository_reads_ordered_children() -> None:
    session = MagicMock(spec=AsyncSession)
    responsibilities = MagicMock()
    responsibilities.all.return_value = ["设计平台架构", "维护服务稳定性"]
    scenarios = MagicMock()
    scenarios.all.return_value = ["模型训练", "在线推理"]
    session.scalars = AsyncMock(side_effect=[responsibilities, scenarios])
    repository = JobRepository(session)

    assert asyncio.run(repository.get_responsibilities("jv_ai_platform_2")) == [
        "设计平台架构",
        "维护服务稳定性",
    ]
    assert asyncio.run(repository.get_scenarios("jv_ai_platform_2")) == [
        "模型训练",
        "在线推理",
    ]

    responsibilities_query = str(session.scalars.await_args_list[0].args[0])
    scenarios_query = str(session.scalars.await_args_list[1].args[0])
    assert "ORDER BY job_responsibilities.sort_order ASC" in responsibilities_query
    assert "ORDER BY job_scenarios.sort_order ASC" in scenarios_query


def test_repository_write_helpers_delegate_to_session() -> None:
    session = MagicMock(spec=AsyncSession)
    session.flush = AsyncMock()
    repository = JobRepository(session)
    entities = [object() for _ in range(6)]

    repository.add_job(entities[0])
    repository.add_version(entities[1])
    repository.add_skill(entities[2])
    repository.add_skill_evidence(entities[3])
    repository.add_responsibility(entities[4])
    repository.add_scenario(entities[5])
    asyncio.run(repository.flush())

    assert [call.args[0] for call in session.add.call_args_list] == entities
    session.flush.assert_awaited_once_with()

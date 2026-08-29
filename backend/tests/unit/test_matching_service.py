from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.matching import archive_match, create_match, unarchive_match
from artifex.api.schemas.matching import CreateMatchRequest, DimensionScores
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.types import WorkspaceContext
from artifex.matching.service import (
    CandidateSkillInput,
    CandidateSkillNotFoundError,
    CreateMatchCommand,
    DuplicateCandidateSkillError,
    GetMatchDetailQuery,
    InvalidCandidateInputError,
    InvalidCandidateSourceError,
    JobNotFoundError,
    ListMatchesQuery,
    MatchAnalysisUnavailableError,
    MatchArchiveConflictError,
    MatchDetailResult,
    MatchNotFoundError,
    MatchingService,
    ResumeNotFoundError,
)
from artifex.matching.limits import (
    MAX_CANDIDATE_EVIDENCE_CHARS,
    MAX_CANDIDATE_NAME_CHARS,
    MAX_CANDIDATE_PROFICIENCY_CHARS,
    MAX_CANDIDATE_SKILL_NAME_CHARS,
    MAX_CANDIDATE_YEARS_EXPERIENCE,
    MAX_MANUAL_CANDIDATE_SKILLS,
    MAX_MATCH_IDENTIFIER_CHARS,
    MAX_RESUME_IDENTIFIER_CHARS,
)
from artifex.matching.evidence_engine import JobSkillGroup, RequirementAssessment
from artifex.models.enums import RequirementType
from artifex.models.job import JobVersion, JobVersionSkill
from artifex.models.matching import (
    LearningPathStep,
    MatchResult,
    MatchStatus,
)
from artifex.models.matching_evidence import (
    RequirementCategory,
    RequirementNecessity,
    RequirementVerdict,
)
from artifex.models.resume import ResumeParseStatus
from artifex.models.skill import Skill
from artifex.recommendation.service import (
    GetLearningPathQuery,
    RecommendationService,
)
from artifex.storage.postgres.jobs import JobDetailRow, JobRepository
from artifex.storage.postgres.matching import (
    LearningPathRow,
    MatchingRepository,
)
from artifex.storage.postgres.resumes import ResumeRepository


NOW = datetime(2026, 8, 9, 10, 0, tzinfo=UTC)


def make_workspace(workspace_id: str = "ws_a") -> WorkspaceContext:
    return WorkspaceContext(
        workspace_id=workspace_id,
        organization_id="org_1",
        role=WorkspaceRole.OWNER,
        reviewer_can_run_agent=True,
    )


def make_match_record(**overrides) -> MatchResult:
    record = MatchResult(
        match_id="match_1",
        workspace_id="ws_a",
        target_job_id="job_1",
        resume_id=None,
        candidate_name="张三",
        status=MatchStatus.FAILED.value,
        overall_score=None,
        dimension_scores=None,
        matched_skills=None,
        missing_skills=None,
        advantage_skills=None,
    )
    record.created_at = NOW
    record.updated_at = NOW
    for key, value in overrides.items():
        setattr(record, key, value)
    return record


def make_match_detail_result() -> MatchDetailResult:
    return MatchDetailResult(
        match_id="match_1",
        target_job_id="job_1",
        resume_id=None,
        candidate_name="张三",
        overall_score=0.8,
        dimension_scores={
            "required_skills": 0.9,
            "preferred_skills": 0.8,
            "project_experience": 0.88,
            "domain_experience": 0.87,
        },
        matched_skills=[],
        missing_skills=[],
        advantage_skills=[],
        status=MatchStatus.SUCCEEDED.value,
        error_message=None,
        match_level="excellent",
        created_at=NOW,
        updated_at=NOW,
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"target_job_id": "job_1"},
        {
            "target_job_id": "job_1",
            "resume_id": "resume_1",
            "candidate_skills": [{"skill_id": "skill_python"}],
        },
    ],
)
def test_create_match_request_requires_exactly_one_candidate_source(
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        CreateMatchRequest.model_validate(payload)


@pytest.mark.parametrize(
    "candidate_skill",
    [
        {},
        {"years_experience": -1},
        {"skill_name": "   "},
    ],
)
def test_create_match_request_rejects_invalid_manual_skill(
    candidate_skill: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        CreateMatchRequest.model_validate(
            {
                "target_job_id": "job_1",
                "candidate_skills": [candidate_skill],
            }
        )


@pytest.mark.parametrize(
    "payload",
    [
        {
            "target_job_id": "j" * (MAX_MATCH_IDENTIFIER_CHARS + 1),
            "candidate_skills": [{"skill_id": "skill_python"}],
        },
        {
            "target_job_id": "job_1",
            "resume_id": "r" * (MAX_RESUME_IDENTIFIER_CHARS + 1),
        },
        {
            "target_job_id": "job_1",
            "candidate_name": "候" * (MAX_CANDIDATE_NAME_CHARS + 1),
            "candidate_skills": [{"skill_id": "skill_python"}],
        },
        {
            "target_job_id": "job_1",
            "candidate_skills": [
                {"skill_id": f"skill_{index}"}
                for index in range(MAX_MANUAL_CANDIDATE_SKILLS + 1)
            ],
        },
        {
            "target_job_id": "job_1",
            "candidate_skills": [
                {"skill_name": "技" * (MAX_CANDIDATE_SKILL_NAME_CHARS + 1)}
            ],
        },
        {
            "target_job_id": "job_1",
            "candidate_skills": [
                {
                    "skill_id": "skill_python",
                    "proficiency_level": "高" * (MAX_CANDIDATE_PROFICIENCY_CHARS + 1),
                }
            ],
        },
        {
            "target_job_id": "job_1",
            "candidate_skills": [
                {
                    "skill_id": "skill_python",
                    "evidence": "证" * (MAX_CANDIDATE_EVIDENCE_CHARS + 1),
                }
            ],
        },
        {
            "target_job_id": "job_1",
            "candidate_skills": [
                {
                    "skill_id": "skill_python",
                    "years_experience": MAX_CANDIDATE_YEARS_EXPERIENCE + 1,
                }
            ],
        },
    ],
)
def test_create_match_request_rejects_oversized_manual_inputs(
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        CreateMatchRequest.model_validate(payload)


def test_matching_service_rejects_oversized_input_before_database_reads() -> None:
    job_repo = MagicMock(spec=JobRepository)
    job_repo.get_by_id_with_version = AsyncMock()
    service = MatchingService(
        MagicMock(spec=MatchingRepository),
        job_repo,
        MagicMock(spec=ResumeRepository),
        MagicMock(spec=AsyncSession),
    )

    with pytest.raises(InvalidCandidateInputError, match="candidate_name"):
        asyncio.run(
            service.create_match(
                CreateMatchCommand(
                    workspace=make_workspace(),
                    target_job_id="job_1",
                    candidate_name="候" * (MAX_CANDIDATE_NAME_CHARS + 1),
                    candidate_skills=[CandidateSkillInput(skill_id="skill_python")],
                )
            )
        )

    job_repo.get_by_id_with_version.assert_not_awaited()


@pytest.mark.parametrize(
    "option_name",
    ["include_recommendations", "include_learning_path"],
)
def test_create_match_request_rejects_unsupported_derived_options(
    option_name: str,
) -> None:
    with pytest.raises(ValidationError):
        CreateMatchRequest.model_validate(
            {
                "target_job_id": "job_1",
                "resume_id": "resume_1",
                "options": {option_name: True},
            }
        )


def test_create_match_request_accepts_current_false_options() -> None:
    request = CreateMatchRequest.model_validate(
        {
            "target_job_id": "job_1",
            "resume_id": "resume_1",
            "options": {
                "include_recommendations": False,
                "include_learning_path": False,
            },
        }
    )

    assert request.resume_id == "resume_1"


def test_get_match_detail_scopes_query_by_workspace() -> None:
    repo = MagicMock(spec=MatchingRepository)
    repo.get_match_by_id = AsyncMock(return_value=None)
    service = MatchingService(repo, MagicMock(), MagicMock(), MagicMock())

    result = asyncio.run(
        service.get_match_detail(
            GetMatchDetailQuery(workspace=make_workspace("ws_b"), match_id="match_1")
        )
    )

    assert result is None
    repo.get_match_by_id.assert_awaited_once_with("match_1", workspace_id="ws_b")


def test_matching_service_rejects_oversized_read_filters_before_database() -> None:
    repo = MagicMock(spec=MatchingRepository)
    repo.get_match_by_id = AsyncMock()
    repo.list_matches = AsyncMock()
    service = MatchingService(repo, MagicMock(), MagicMock(), MagicMock())

    with pytest.raises(InvalidCandidateInputError, match="match_id"):
        asyncio.run(
            service.get_match_detail(
                GetMatchDetailQuery(
                    workspace=make_workspace(),
                    match_id="m" * (MAX_MATCH_IDENTIFIER_CHARS + 1),
                )
            )
        )
    with pytest.raises(InvalidCandidateInputError, match="resume_id"):
        asyncio.run(
            service.list_matches(
                ListMatchesQuery(
                    workspace=make_workspace(),
                    resume_id="r" * (MAX_RESUME_IDENTIFIER_CHARS + 1),
                )
            )
        )

    repo.get_match_by_id.assert_not_awaited()
    repo.list_matches.assert_not_awaited()


def test_get_match_detail_defaults_empty_dimension_scores() -> None:
    repo = MagicMock(spec=MatchingRepository)
    repo.get_match_by_id = AsyncMock(return_value=make_match_record())
    service = MatchingService(repo, MagicMock(), MagicMock(), MagicMock())

    result = asyncio.run(
        service.get_match_detail(
            GetMatchDetailQuery(workspace=make_workspace(), match_id="match_1")
        )
    )

    assert result is not None
    assert result.dimension_scores == {
        "required_skills": 0.0,
        "preferred_skills": 0.0,
        "project_experience": 0.0,
        "domain_experience": 0.0,
    }
    # 构造响应模型不再因维度缺失而抛出校验异常（原 500 问题）
    response = DimensionScores(**result.dimension_scores)
    assert response.required_skills == 0.0


def test_get_match_detail_exposes_persisted_failure_message() -> None:
    repo = MagicMock(spec=MatchingRepository)
    repo.get_match_by_id = AsyncMock(
        return_value=make_match_record(error_message="scoring unavailable")
    )
    service = MatchingService(repo, MagicMock(), MagicMock(), MagicMock())

    result = asyncio.run(
        service.get_match_detail(
            GetMatchDetailQuery(workspace=make_workspace(), match_id="match_1")
        )
    )

    assert result is not None
    assert result.error_message == "scoring unavailable"


def test_skill_coverage_uses_jd_weights_and_never_reports_skill_as_both_states() -> (
    None
):
    proven = RequirementAssessment(
        requirement_id="requirement_0123456789abcdef01234567",
        category=RequirementCategory.SKILL,
        necessity=RequirementNecessity.REQUIRED,
        statement="必需能力：C++",
        verdict=RequirementVerdict.DIRECT,
        confidence=0.9,
        episode_ids=["episode_0123456789abcdef01234567"],
        evidence_segment_ids=["seg_0123456789abcdef"],
    )
    mentioned = RequirementAssessment(
        requirement_id="requirement_1123456789abcdef01234567",
        category=RequirementCategory.SKILL,
        necessity=RequirementNecessity.REQUIRED,
        statement="必需能力：ARM",
        verdict=RequirementVerdict.MENTION_ONLY,
        confidence=0.8,
    )
    skills = [
        SimpleNamespace(
            skill_id="skill_cpp",
            skill_name="C++",
            weight=Decimal("0.9"),
            evidence_ids=(),
            requirement_type="required",
        ),
        SimpleNamespace(
            skill_id="skill_arm",
            skill_name="ARM",
            weight=Decimal("0.1"),
            evidence_ids=(),
            requirement_type="required",
        ),
    ]
    service = MatchingService(MagicMock(), MagicMock(), MagicMock(), MagicMock())

    coverage, matched, missing = service._score_skill_group(
        skills,
        {
            "skill_cpp": {"evidence": "负责 C++ 仪器控制开发"},
            "skill_arm": {"evidence": "技能列表提及 ARM"},
        },
        {"skill_cpp": proven, "skill_arm": mentioned},
    )

    assert coverage == pytest.approx(0.9)
    assert [item.skill_name for item in matched] == ["C++"]
    assert [item.skill_name for item in missing] == ["ARM"]


def test_missing_skills_are_sorted_by_job_importance() -> None:
    service = MatchingService(MagicMock(), MagicMock(), MagicMock(), MagicMock())
    skills = [
        SimpleNamespace(
            skill_id="skill_docs",
            skill_name="文档归档",
            weight=Decimal("0.3"),
            evidence_ids=(),
            requirement_type="required",
        ),
        SimpleNamespace(
            skill_id="skill_embedded",
            skill_name="嵌入式软件开发",
            weight=Decimal("1.0"),
            evidence_ids=(),
            requirement_type="required",
        ),
        SimpleNamespace(
            skill_id="skill_driver",
            skill_name="外设驱动设计",
            weight=Decimal("0.8"),
            evidence_ids=(),
            requirement_type="required",
        ),
    ]

    coverage, matched, missing = service._score_skill_group(skills, {}, {})

    assert coverage == 0
    assert matched == []
    assert [item.skill_name for item in missing] == [
        "嵌入式软件开发",
        "外设驱动设计",
        "文档归档",
    ]


def test_satisfied_alternative_group_does_not_require_every_member() -> None:
    service = MatchingService(MagicMock(), MagicMock(), MagicMock(), MagicMock())
    skills = [
        SimpleNamespace(
            skill_id=f"skill_{name.casefold().replace('+', 'p')}",
            skill_name=name,
            weight=Decimal("1"),
            evidence_ids=("evidence_languages",),
        )
        for name in ("C++", "Java", "Python")
    ]
    python_assessment = RequirementAssessment(
        requirement_id="requirement_" + "3" * 24,
        category=RequirementCategory.SKILL,
        necessity=RequirementNecessity.REQUIRED,
        statement="必需能力：Python",
        verdict=RequirementVerdict.DIRECT,
        confidence=0.95,
        episode_ids=["episode_" + "1" * 24],
        evidence_segment_ids=["seg_" + "2" * 16],
        proven_facts=["在推荐服务中实际使用 Python 完成交付"],
    )
    group = JobSkillGroup(
        skill_group_id="skill_group_" + "4" * 24,
        necessity=RequirementNecessity.REQUIRED,
        minimum_required=1,
        member_requirement_ids=[
            "requirement_" + "1" * 24,
            "requirement_" + "2" * 24,
            "requirement_" + "3" * 24,
        ],
        member_skill_ids=["skill_cpp", "skill_java", "skill_python"],
        member_skill_names=["C++", "Java", "Python"],
        statement="C++、Java、Python 中至少满足 1 项",
        source_logic="原文要求掌握其中任意一种编程语言",
        job_evidence_ids=["evidence_languages"],
    )

    coverage, matched, missing = service._score_skill_group(
        skills,
        {"skill_python": {"evidence": "使用 Python 完成交付"}},
        {"skill_python": python_assessment},
        [group],
    )

    assert coverage == 1
    assert [item.skill_name for item in matched] == ["Python"]
    assert missing == []


def test_unsatisfied_alternative_group_reports_shared_minimum_once_per_option() -> None:
    service = MatchingService(MagicMock(), MagicMock(), MagicMock(), MagicMock())
    skills = [
        SimpleNamespace(
            skill_id=f"skill_{name.casefold()}",
            skill_name=name,
            weight=Decimal("1"),
            evidence_ids=("evidence_clouds",),
        )
        for name in ("AWS", "Azure", "GCP")
    ]
    group = JobSkillGroup(
        skill_group_id="skill_group_" + "5" * 24,
        necessity=RequirementNecessity.REQUIRED,
        minimum_required=1,
        member_requirement_ids=[
            "requirement_" + "4" * 24,
            "requirement_" + "5" * 24,
            "requirement_" + "6" * 24,
        ],
        member_skill_ids=["skill_aws", "skill_azure", "skill_gcp"],
        member_skill_names=["AWS", "Azure", "GCP"],
        statement="AWS、Azure、GCP 中至少满足 1 项",
        source_logic="原文要求至少熟悉一种云平台",
        job_evidence_ids=["evidence_clouds"],
    )

    coverage, matched, missing = service._score_skill_group(skills, {}, {}, [group])

    assert coverage == 0
    assert matched == []
    assert len(missing) == 3
    assert {item.reason for item in missing} == {
        "岗位原文要求在AWS、Azure、GCP中至少满足 1 项；"
        "当前有可核验证据 0 项，仍需补足 1 项"
    }


def test_transferable_skill_counts_less_than_direct_job_experience() -> None:
    assessment = RequirementAssessment(
        requirement_id="requirement_0123456789abcdef01234567",
        category=RequirementCategory.SKILL,
        necessity=RequirementNecessity.REQUIRED,
        statement="必需能力：汽车通信协议",
        verdict=RequirementVerdict.TRANSFERABLE,
        confidence=0.6,
        episode_ids=["episode_0123456789abcdef01234567"],
        evidence_segment_ids=["seg_0123456789abcdef"],
        proven_facts=["实际开发 TCP/IP 通信与串口数据采集模块"],
        transfer_reason="设备通信机制可迁移，CAN 与 UDS 经验尚未证明",
    )
    skill = SimpleNamespace(
        skill_id="skill_automotive_protocol",
        skill_name="汽车通信协议",
        weight=Decimal("1.0"),
        evidence_ids=(),
        requirement_type="required",
    )
    service = MatchingService(MagicMock(), MagicMock(), MagicMock(), MagicMock())

    coverage, matched, missing = service._score_skill_group(
        [skill], {}, {skill.skill_id: assessment}
    )

    assert coverage == pytest.approx(0.65)
    assert matched[0].match_type == "related"
    assert "TCP/IP" in matched[0].candidate_evidence
    assert missing == []


@pytest.mark.parametrize("status", [MatchStatus.SUCCEEDED, MatchStatus.FAILED])
def test_archive_match_preserves_result_and_scopes_by_workspace(
    status: MatchStatus,
) -> None:
    record = make_match_record(status=status.value, error_message="历史失败原因")
    repository = MagicMock(spec=MatchingRepository)
    repository.get_match_by_id = AsyncMock(return_value=record)
    repository.flush = AsyncMock()
    service = MatchingService(repository, MagicMock(), MagicMock(), MagicMock())

    result = asyncio.run(
        service.archive_match(workspace=make_workspace("ws_b"), match_id="match_1")
    )

    assert result.archived_at is not None
    assert result.status == status.value
    assert result.error_message == "历史失败原因"
    repository.get_match_by_id.assert_awaited_once_with("match_1", workspace_id="ws_b")
    repository.flush.assert_awaited_once()


@pytest.mark.parametrize("status", [MatchStatus.PENDING, MatchStatus.RUNNING])
def test_archive_match_rejects_unfinished_analysis(status: MatchStatus) -> None:
    record = make_match_record(status=status.value)
    repository = MagicMock(spec=MatchingRepository)
    repository.get_match_by_id = AsyncMock(return_value=record)
    repository.flush = AsyncMock()
    service = MatchingService(repository, MagicMock(), MagicMock(), MagicMock())

    with pytest.raises(MatchArchiveConflictError, match="尚未完成"):
        asyncio.run(
            service.archive_match(workspace=make_workspace(), match_id="match_1")
        )

    assert record.archived_at is None
    repository.flush.assert_not_awaited()


def test_unarchive_match_restores_original_computation_status() -> None:
    record = make_match_record(archived_at=NOW, status=MatchStatus.FAILED.value)
    repository = MagicMock(spec=MatchingRepository)
    repository.get_match_by_id = AsyncMock(return_value=record)
    repository.flush = AsyncMock()
    service = MatchingService(repository, MagicMock(), MagicMock(), MagicMock())

    result = asyncio.run(
        service.unarchive_match(workspace=make_workspace(), match_id="match_1")
    )

    assert result.archived_at is None
    assert result.status == MatchStatus.FAILED.value
    repository.flush.assert_awaited_once()


@pytest.mark.parametrize("operation", ["archive_match", "unarchive_match"])
def test_match_archive_operations_reject_foreign_or_missing_records(
    operation: str,
) -> None:
    repository = MagicMock(spec=MatchingRepository)
    repository.get_match_by_id = AsyncMock(return_value=None)
    service = MatchingService(repository, MagicMock(), MagicMock(), MagicMock())

    with pytest.raises(MatchNotFoundError, match="match_missing"):
        asyncio.run(
            getattr(service, operation)(
                workspace=make_workspace("ws_b"), match_id="match_missing"
            )
        )


@pytest.mark.parametrize(
    ("endpoint", "service_method", "status"),
    [
        (archive_match, "archive_match", "archived"),
        (unarchive_match, "unarchive_match", "active"),
    ],
)
def test_match_archive_endpoints_return_existing_archive_contract(
    endpoint, service_method: str, status: str
) -> None:
    request = MagicMock()
    request.state.workspace_context = make_workspace()
    service = MagicMock(spec=MatchingService)
    setattr(service, service_method, AsyncMock(return_value=make_match_record()))

    response = asyncio.run(endpoint(request, "match_1", service))

    assert response["data"] == {
        "resource_type": "match",
        "resource_id": "match_1",
        "status": status,
    }


def test_archive_match_endpoint_maps_running_conflict() -> None:
    request = MagicMock()
    request.state.workspace_context = make_workspace()
    service = MagicMock(spec=MatchingService)
    service.archive_match = AsyncMock(
        side_effect=MatchArchiveConflictError("匹配分析尚未完成，暂时不能归档")
    )

    response = asyncio.run(archive_match(request, "match_1", service))

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    assert json.loads(response.body)["error"]["code"] == "MATCH_ARCHIVE_CONFLICT"


def test_create_match_batches_extra_skill_name_lookup() -> None:
    version = JobVersion(
        job_version_id="jv_1",
        job_id="job_1",
        version=1,
        job_name="AI 工程师",
        definition="负责 AI 平台建设",
        confidence=Decimal("0.9"),
        review_status="published",
    )
    version.skills = [
        JobVersionSkill(
            job_version_id="jv_1",
            skill_id="skill_python",
            requirement_type=RequirementType.REQUIRED.value,
            weight=Decimal("1.0"),
            confidence=Decimal("0.9"),
            evidences=[],
        )
    ]

    job_repo = MagicMock(spec=JobRepository)
    job_repo.get_by_id_with_version = AsyncMock(
        return_value=JobDetailRow(
            job=SimpleNamespace(job_id="job_1"),
            version=version,
        )
    )
    job_repo.get_by_id_for_update = AsyncMock(
        return_value=SimpleNamespace(job_id="job_1")
    )
    job_repo.get_skills_by_ids = AsyncMock(
        return_value=[
            Skill(
                skill_id="skill_extra",
                name="额外技能",
                normalized_name="额外技能",
                category="data_ai",
                status="published",
            )
        ]
    )

    match_repo = MagicMock(spec=MatchingRepository)
    match_repo.flush = AsyncMock()
    session = MagicMock(spec=AsyncSession)
    session.refresh = AsyncMock()

    service = MatchingService(
        match_repo, job_repo, MagicMock(spec=ResumeRepository), session
    )
    command = CreateMatchCommand(
        workspace=make_workspace(),
        target_job_id="job_1",
        candidate_skills=[
            CandidateSkillInput(
                skill_id="skill_extra",
                skill_name="客户端提供的非规范名称",
            )
        ],
    )

    result = asyncio.run(service.create_match(command))

    assert result.status == MatchStatus.SUCCEEDED.value
    assert result.advantage_skills[0].skill_name == "额外技能"
    job_repo.get_skills_by_ids.assert_awaited_once_with(["skill_extra"])
    job_repo.get_skill_by_id.assert_not_awaited()


def test_create_match_resolves_manual_skill_by_normalized_name() -> None:
    python = Skill(
        skill_id="skill_python",
        name="Python",
        normalized_name="python",
        category="software_development",
        status="published",
    )
    version = JobVersion(
        job_version_id="jv_1",
        job_id="job_1",
        version=1,
        job_name="AI 工程师",
        definition="负责 AI 平台建设",
        confidence=Decimal("0.9"),
        review_status="published",
    )
    version.skills = [
        JobVersionSkill(
            job_version_id="jv_1",
            skill_id="skill_python",
            requirement_type=RequirementType.REQUIRED.value,
            weight=Decimal("1.0"),
            confidence=Decimal("0.9"),
            skill=python,
            evidences=[],
        )
    ]
    job_repo = MagicMock(spec=JobRepository)
    job_repo.get_by_id_with_version = AsyncMock(
        return_value=JobDetailRow(
            job=SimpleNamespace(job_id="job_1"),
            version=version,
        )
    )
    job_repo.get_by_id_for_update = AsyncMock(
        return_value=SimpleNamespace(job_id="job_1")
    )
    job_repo.get_skills_by_normalized_names = AsyncMock(return_value={"python": python})
    match_repo = MagicMock(spec=MatchingRepository)
    match_repo.flush = AsyncMock()
    session = MagicMock(spec=AsyncSession)
    session.refresh = AsyncMock()
    service = MatchingService(match_repo, job_repo, MagicMock(), session)

    result = asyncio.run(
        service.create_match(
            CreateMatchCommand(
                workspace=make_workspace(),
                target_job_id="job_1",
                candidate_skills=[
                    CandidateSkillInput(
                        skill_name="ＰＹＴＨＯＮ",
                        evidence="项目中使用 Python",
                    )
                ],
            )
        )
    )

    job_repo.get_skills_by_normalized_names.assert_awaited_once_with(["python"])
    assert result.matched_skills == []
    assert result.missing_skills[0].skill_id == "skill_python"
    assert result.evidence_report is not None
    assert any(
        item["verdict"] == "mention_only"
        for item in result.evidence_report["assessments"]
        if item["category"] == "skill"
    )


def test_create_match_rejects_unknown_manual_skill_before_persisting() -> None:
    version = JobVersion(
        job_version_id="jv_1",
        job_id="job_1",
        version=1,
        job_name="AI 工程师",
        definition="负责 AI 平台建设",
        confidence=Decimal("0.9"),
        review_status="published",
    )
    version.skills = []
    job_repo = MagicMock(spec=JobRepository)
    job_repo.get_by_id_with_version = AsyncMock(
        return_value=JobDetailRow(job=SimpleNamespace(), version=version)
    )
    job_repo.get_skills_by_normalized_names = AsyncMock(return_value={})
    match_repo = MagicMock(spec=MatchingRepository)
    service = MatchingService(
        match_repo,
        job_repo,
        MagicMock(spec=ResumeRepository),
        MagicMock(spec=AsyncSession),
    )

    with pytest.raises(CandidateSkillNotFoundError, match="未知技能"):
        asyncio.run(
            service.create_match(
                CreateMatchCommand(
                    workspace=make_workspace(),
                    target_job_id="job_1",
                    candidate_skills=[CandidateSkillInput(skill_name="未知技能")],
                )
            )
        )

    match_repo.add_match_result.assert_not_called()


@pytest.mark.parametrize(
    ("returned_skills", "skill_id"),
    [
        ([], "skill_missing"),
        (
            [
                Skill(
                    skill_id="skill_archived",
                    name="归档技能",
                    normalized_name="归档技能",
                    category="data_ai",
                    status="archived",
                )
            ],
            "skill_archived",
        ),
    ],
)
def test_create_match_rejects_unknown_or_archived_manual_skill_id_before_persisting(
    returned_skills: list[Skill],
    skill_id: str,
) -> None:
    version = JobVersion(
        job_version_id="jv_1",
        job_id="job_1",
        version=1,
        job_name="AI 工程师",
        definition="负责 AI 平台建设",
        confidence=Decimal("0.9"),
        review_status="published",
    )
    version.skills = []
    job_repo = MagicMock(spec=JobRepository)
    job_repo.get_by_id_with_version = AsyncMock(
        return_value=JobDetailRow(job=SimpleNamespace(), version=version)
    )
    job_repo.get_skills_by_ids = AsyncMock(return_value=returned_skills)
    match_repo = MagicMock(spec=MatchingRepository)
    service = MatchingService(
        match_repo,
        job_repo,
        MagicMock(spec=ResumeRepository),
        MagicMock(spec=AsyncSession),
    )

    with pytest.raises(CandidateSkillNotFoundError, match=skill_id):
        asyncio.run(
            service.create_match(
                CreateMatchCommand(
                    workspace=make_workspace(),
                    target_job_id="job_1",
                    candidate_skills=[CandidateSkillInput(skill_id=skill_id)],
                )
            )
        )

    job_repo.get_skills_by_ids.assert_awaited_once_with([skill_id])
    match_repo.add_match_result.assert_not_called()


def test_create_match_rejects_duplicate_canonical_manual_skill_before_persisting() -> (
    None
):
    python = Skill(
        skill_id="skill_python",
        name="Python",
        normalized_name="python",
        category="software_development",
        status="published",
    )
    version = JobVersion(
        job_version_id="jv_1",
        job_id="job_1",
        version=1,
        job_name="AI 工程师",
        definition="负责 AI 平台建设",
        confidence=Decimal("0.9"),
        review_status="published",
    )
    version.skills = []
    job_repo = MagicMock(spec=JobRepository)
    job_repo.get_by_id_with_version = AsyncMock(
        return_value=JobDetailRow(job=SimpleNamespace(), version=version)
    )
    job_repo.get_skills_by_ids = AsyncMock(return_value=[python])
    job_repo.get_skills_by_normalized_names = AsyncMock(return_value={"py": python})
    match_repo = MagicMock(spec=MatchingRepository)
    service = MatchingService(
        match_repo,
        job_repo,
        MagicMock(spec=ResumeRepository),
        MagicMock(spec=AsyncSession),
    )

    with pytest.raises(DuplicateCandidateSkillError, match="Python"):
        asyncio.run(
            service.create_match(
                CreateMatchCommand(
                    workspace=make_workspace(),
                    target_job_id="job_1",
                    candidate_skills=[
                        CandidateSkillInput(skill_id="skill_python"),
                        CandidateSkillInput(skill_name="Py"),
                    ],
                )
            )
        )

    match_repo.add_match_result.assert_not_called()


def test_create_match_endpoint_maps_duplicate_manual_skill_to_bad_request() -> None:
    request = MagicMock()
    request.state.workspace_context = make_workspace()
    service = MagicMock(spec=MatchingService)
    service.create_match = AsyncMock(
        side_effect=DuplicateCandidateSkillError(["Python"])
    )

    response = asyncio.run(
        create_match(
            request,
            CreateMatchRequest(
                target_job_id="job_1",
                candidate_skills=[
                    {"skill_id": "skill_python"},
                    {"skill_name": "Py"},
                ],
            ),
            service,
        )
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    body = json.loads(response.body)
    assert body["error"]["code"] == "DUPLICATE_CANDIDATE_SKILL"
    assert "Python" in body["error"]["message"]


@pytest.mark.parametrize(
    ("code", "expected_status", "expected_retry_after"),
    [
        ("MATCH_MODEL_INVALID_RESPONSE", 502, None),
        ("MATCH_MODEL_RATE_LIMITED", 503, "15"),
        ("MATCH_MODEL_TIMEOUT", 504, None),
    ],
)
def test_create_match_endpoint_returns_durable_failed_record_on_model_failure(
    code: str, expected_status: int, expected_retry_after: str | None
) -> None:
    request = MagicMock()
    request.state.workspace_context = make_workspace()
    service = MagicMock(spec=MatchingService)
    service.create_match = AsyncMock(
        side_effect=MatchAnalysisUnavailableError(
            match_id="match_failed", code=code, message="模型服务暂时不可用"
        )
    )

    response = asyncio.run(
        create_match(
            request,
            CreateMatchRequest(target_job_id="job_1", resume_id="resume_1"),
            service,
        )
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == expected_status
    body = json.loads(response.body)
    assert body["error"]["code"] == code
    assert body["error"]["details"] == [{"field": "match_id", "reason": "match_failed"}]
    assert response.headers.get("Retry-After") == expected_retry_after


@pytest.mark.parametrize(
    ("failure", "expected_message", "expected_error"),
    [
        (RuntimeError("scoring unavailable"), "scoring unavailable", RuntimeError),
        (
            TimeoutError(),
            "模型分析超时，尚未完成岗位证据评审；请稍后重新发起匹配",
            MatchAnalysisUnavailableError,
        ),
        (
            RuntimeError("ox-alpha rate-limited upstream user_id=private"),
            "模型服务暂时限流（HTTP 429），请稍后重新发起匹配",
            MatchAnalysisUnavailableError,
        ),
        (
            json.JSONDecodeError("Expecting value", "", 0),
            "模型返回的结构化结果不是有效 JSON，请重新发起匹配",
            MatchAnalysisUnavailableError,
        ),
        (RuntimeError(), "匹配分析失败：RuntimeError", RuntimeError),
    ],
)
def test_create_match_commits_actionable_failed_record_before_reraising(
    failure: Exception, expected_message: str, expected_error: type[Exception]
) -> None:
    version = JobVersion(
        job_version_id="jv_1",
        job_id="job_1",
        version=1,
        job_name="AI 工程师",
        definition="负责 AI 平台建设",
        confidence=Decimal("0.9"),
        review_status="published",
    )
    version.skills = []
    job_repo = MagicMock(spec=JobRepository)
    job_repo.get_by_id_with_version = AsyncMock(
        return_value=JobDetailRow(
            job=SimpleNamespace(job_id="job_1"),
            version=version,
        )
    )
    job_repo.get_skills_by_ids = AsyncMock(
        return_value=[
            Skill(
                skill_id="skill_python",
                name="Python",
                normalized_name="python",
                category="software_development",
                status="published",
            )
        ]
    )
    match_repo = MagicMock(spec=MatchingRepository)
    match_repo.flush = AsyncMock()
    session = MagicMock(spec=AsyncSession)
    session.commit = AsyncMock()
    service = MatchingService(match_repo, job_repo, MagicMock(), session)
    service._calculate_match = AsyncMock(  # type: ignore[method-assign]
        side_effect=failure
    )

    with pytest.raises(expected_error):
        asyncio.run(
            service.create_match(
                CreateMatchCommand(
                    workspace=make_workspace(),
                    target_job_id="job_1",
                    candidate_skills=[CandidateSkillInput(skill_id="skill_python")],
                )
            )
        )

    failed_record = match_repo.add_match_result.call_args.args[0]
    assert failed_record.status == MatchStatus.FAILED.value
    assert failed_record.error_message == expected_message
    assert match_repo.flush.await_count == 1
    session.rollback.assert_awaited_once_with()
    session.commit.assert_awaited_once_with()


def test_matching_service_rejects_manual_skill_without_identity() -> None:
    version = JobVersion(
        job_version_id="jv_1",
        job_id="job_1",
        version=1,
        job_name="AI 工程师",
        definition="负责 AI 平台建设",
        confidence=Decimal("0.9"),
        review_status="published",
    )
    version.skills = []
    job_repo = MagicMock(spec=JobRepository)
    job_repo.get_by_id_with_version = AsyncMock(
        return_value=JobDetailRow(job=SimpleNamespace(), version=version)
    )
    match_repo = MagicMock(spec=MatchingRepository)
    service = MatchingService(
        match_repo,
        job_repo,
        MagicMock(spec=ResumeRepository),
        MagicMock(spec=AsyncSession),
    )

    with pytest.raises(InvalidCandidateSourceError):
        asyncio.run(
            service.create_match(
                CreateMatchCommand(
                    workspace=make_workspace(),
                    target_job_id="job_1",
                    candidate_skills=[CandidateSkillInput()],
                )
            )
        )

    match_repo.add_match_result.assert_not_called()


def test_create_match_endpoint_maps_unknown_manual_skill_to_bad_request() -> None:
    request = MagicMock()
    request.state.workspace_context = make_workspace()
    service = MagicMock(spec=MatchingService)
    service.create_match = AsyncMock(
        side_effect=CandidateSkillNotFoundError(["未知技能"])
    )

    response = asyncio.run(
        create_match(
            request,
            CreateMatchRequest(
                target_job_id="job_1",
                candidate_skills=[{"skill_name": "未知技能"}],
            ),
            service,
        )
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    body = json.loads(response.body)
    assert body["error"]["code"] == "CANDIDATE_SKILL_NOT_FOUND"
    assert "未知技能" in body["error"]["message"]


def test_create_match_rejects_missing_job_before_persisting() -> None:
    match_repo = MagicMock(spec=MatchingRepository)
    match_repo.flush = AsyncMock()
    job_repo = MagicMock(spec=JobRepository)
    job_repo.get_by_id_with_version = AsyncMock(return_value=None)
    resume_repo = MagicMock(spec=ResumeRepository)
    session = MagicMock(spec=AsyncSession)

    service = MatchingService(match_repo, job_repo, resume_repo, session)

    with pytest.raises(JobNotFoundError):
        asyncio.run(
            service.create_match(
                CreateMatchCommand(
                    workspace=make_workspace(),
                    target_job_id="job_missing",
                )
            )
        )

    match_repo.add_match_result.assert_not_called()
    match_repo.flush.assert_not_awaited()


def test_create_match_rejects_missing_resume_before_persisting() -> None:
    version = JobVersion(
        job_version_id="jv_1",
        job_id="job_1",
        version=1,
        job_name="AI 工程师",
        definition="负责 AI 平台建设",
        confidence=Decimal("0.9"),
        review_status="published",
    )
    version.skills = []

    match_repo = MagicMock(spec=MatchingRepository)
    match_repo.flush = AsyncMock()
    job_repo = MagicMock(spec=JobRepository)
    job_repo.get_by_id_with_version = AsyncMock(
        return_value=JobDetailRow(job=SimpleNamespace(), version=version)
    )
    resume_repo = MagicMock(spec=ResumeRepository)
    resume_repo.get_active = AsyncMock(return_value=None)
    resume_repo.get_latest_confirmed_run = AsyncMock(return_value=None)
    session = MagicMock(spec=AsyncSession)

    service = MatchingService(match_repo, job_repo, resume_repo, session)

    with pytest.raises(ResumeNotFoundError):
        asyncio.run(
            service.create_match(
                CreateMatchCommand(
                    workspace=make_workspace(),
                    target_job_id="job_1",
                    resume_id="resume_missing",
                )
            )
        )

    match_repo.add_match_result.assert_not_called()
    match_repo.flush.assert_not_awaited()


@pytest.mark.parametrize(
    "parse_status",
    [
        ResumeParseStatus.PENDING.value,
        ResumeParseStatus.RUNNING.value,
        ResumeParseStatus.FAILED.value,
        ResumeParseStatus.CANCELLED.value,
    ],
)
def test_create_match_rejects_resume_without_succeeded_parse(
    parse_status: str,
) -> None:
    version = JobVersion(
        job_version_id="jv_1",
        job_id="job_1",
        version=1,
        job_name="AI 工程师",
        definition="负责 AI 平台建设",
        confidence=Decimal("0.9"),
        review_status="published",
    )
    version.skills = []
    match_repo = MagicMock(spec=MatchingRepository)
    match_repo.flush = AsyncMock()
    job_repo = MagicMock(spec=JobRepository)
    job_repo.get_by_id_with_version = AsyncMock(
        return_value=JobDetailRow(job=SimpleNamespace(), version=version)
    )
    resume_repo = MagicMock(spec=ResumeRepository)
    resume_repo.get_active = AsyncMock(
        return_value=SimpleNamespace(resume_id="resume_1")
    )
    resume_repo.get_latest_run = AsyncMock(
        return_value=SimpleNamespace(
            parse_run_id="rprun_1",
            status=parse_status,
        )
    )
    resume_repo.get_latest_confirmed_run = AsyncMock(return_value=None)
    resume_repo.list_run_skills = AsyncMock(return_value=[])
    session = MagicMock(spec=AsyncSession)
    session.refresh = AsyncMock()
    service = MatchingService(match_repo, job_repo, resume_repo, session)

    with pytest.raises(ResumeNotFoundError):
        asyncio.run(
            service.create_match(
                CreateMatchCommand(
                    workspace=make_workspace(),
                    target_job_id="job_1",
                    resume_id="resume_1",
                )
            )
        )

    match_repo.add_match_result.assert_not_called()
    match_repo.flush.assert_not_awaited()
    resume_repo.get_latest_confirmed_run.assert_awaited_once_with("resume_1")
    resume_repo.get_latest_run.assert_not_awaited()


def test_create_match_rejects_archived_resume_before_persisting() -> None:
    version = JobVersion(
        job_version_id="jv_1",
        job_id="job_1",
        version=1,
        job_name="AI 工程师",
        definition="负责 AI 平台建设",
        confidence=Decimal("0.9"),
        review_status="published",
    )
    version.skills = []
    match_repo = MagicMock(spec=MatchingRepository)
    match_repo.flush = AsyncMock()
    job_repo = MagicMock(spec=JobRepository)
    job_repo.get_by_id_with_version = AsyncMock(
        return_value=JobDetailRow(job=SimpleNamespace(), version=version)
    )
    resume_repo = MagicMock(spec=ResumeRepository)
    resume_repo.get_active = AsyncMock(return_value=None)
    resume_repo.get_latest_run = AsyncMock(
        return_value=SimpleNamespace(
            parse_run_id="rprun_1",
            status=ResumeParseStatus.SUCCEEDED.value,
        )
    )
    resume_repo.list_run_skills = AsyncMock(return_value=[])
    session = MagicMock(spec=AsyncSession)
    session.refresh = AsyncMock()
    service = MatchingService(match_repo, job_repo, resume_repo, session)

    with pytest.raises(ResumeNotFoundError):
        asyncio.run(
            service.create_match(
                CreateMatchCommand(
                    workspace=make_workspace(),
                    target_job_id="job_1",
                    resume_id="resume_1",
                )
            )
        )

    match_repo.add_match_result.assert_not_called()
    match_repo.flush.assert_not_awaited()


def test_list_matches_uses_job_version_name_as_title() -> None:
    match = make_match_record()
    match.job_version_id = "jobv_1"
    row_result = MagicMock()
    row_result.all.return_value = [(match, "AI 工程师")]
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=1)
    session.execute = AsyncMock(return_value=row_result)

    repository = MatchingRepository(session)
    result = asyncio.run(
        repository.list_matches(
            workspace_id="ws_a",
            page=1,
            page_size=20,
        )
    )

    assert result.items[0].job_title == "AI 工程师"
    statement = session.execute.await_args.args[0]
    compiled = " ".join(
        str(statement.compile(compile_kwargs={"literal_binds": True})).split()
    )
    assert "match_results.job_version_id" in compiled
    assert "coalesce(" in compiled.lower()


def test_repository_batches_evidence_report_children() -> None:
    requirements = [
        SimpleNamespace(
            requirement_id=f"requirement_{index}",
            category=SimpleNamespace(value="skill"),
            necessity=SimpleNamespace(value="required"),
            priority=index,
            statement=f"requirement {index}",
            canonical_skill_id=f"skill_{index}",
            model_dump=lambda *, mode, index=index: {  # noqa: ARG005
                "requirement_id": f"requirement_{index}"
            },
        )
        for index in range(2)
    ]
    assessments = [
        SimpleNamespace(
            requirement_id=f"requirement_{index}",
            verdict=SimpleNamespace(value="supported"),
            confidence=0.9,
            model_dump=lambda *, mode, index=index: {  # noqa: ARG005
                "requirement_id": f"requirement_{index}"
            },
        )
        for index in range(2)
    ]
    profile = SimpleNamespace(
        job_profile_run_id="job_profile_run_1",
        job_id="job_1",
        job_version_id="jobv_1",
        builder_version="evidence-builder-v1",
        skill_group_prompt_version="1.0.0",
        requirements=requirements,
        model_dump=lambda *, mode: {"requirements": []},  # noqa: ARG005
    )
    report = SimpleNamespace(job_profile=profile, assessments=assessments)
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock()

    asyncio.run(
        MatchingRepository(session).persist_evidence_report(
            workspace_id="ws_a",
            match_id="match_1",
            report=report,
            evidence_run_id="evidence_run_1",
        )
    )

    assert session.execute.await_count == 3
    profile_statement = session.execute.await_args_list[0].args[0]
    assert "DO UPDATE SET status" in str(profile_statement.compile())


def test_repository_reads_completed_job_profile_cache_by_workspace() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value={"job_profile_run_id": "jprofile_1"})
    repository = MatchingRepository(session)

    profile = asyncio.run(
        repository.get_job_success_profile(
            workspace_id="ws_a",
            job_version_id="jobv_1",
            builder_version="job-success-profile/1.1.0",
        )
    )

    assert profile == {"job_profile_run_id": "jprofile_1"}
    statement = session.scalar.await_args.args[0]
    compiled = statement.compile()
    assert {"ws_a", "jobv_1", "job-success-profile/1.1.0", "succeeded"} <= set(
        compiled.params.values()
    )


def test_get_learning_path_uses_persisted_step_order_without_time() -> None:
    step = LearningPathStep(
        learning_path_step_id="step_1",
        learning_path_id="path_1",
        match_id="match_1",
        step_order=1,
        title="掌握核心技能",
        target_skills=["skill_python"],
        deliverable="完成综合 Demo",
    )
    row = LearningPathRow(
        learning_path_id="path_1",
        match_id="match_1",
        created_at=NOW,
        steps=[step],
    )

    repo = MagicMock(spec=MatchingRepository)
    repo.get_learning_path_by_id = AsyncMock(return_value=row)
    matching_service = MagicMock(spec=MatchingService)
    matching_service.get_match_detail = AsyncMock(
        return_value=make_match_detail_result()
    )

    service = RecommendationService(repo, matching_service)
    result = asyncio.run(
        service.get_learning_path(
            GetLearningPathQuery(workspace=make_workspace(), learning_path_id="path_1")
        )
    )

    assert result is not None
    assert [item.order for item in result.steps] == [1]
    assert result.steps[0].deliverable == "完成综合 Demo"

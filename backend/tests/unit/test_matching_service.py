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

from artifex.api.routers.matching import create_match
from artifex.api.schemas.matching import CreateMatchRequest, DimensionScores
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.types import WorkspaceContext
from artifex.matching.service import (
    CandidateSkillInput,
    CandidateSkillNotFoundError,
    CreateMatchCommand,
    DuplicateCandidateSkillError,
    GetMatchDetailQuery,
    InvalidCandidateSourceError,
    JobNotFoundError,
    MatchDetailResult,
    MatchingService,
    ResumeNotFoundError,
)
from artifex.models.enums import RequirementType
from artifex.models.job import JobVersion, JobVersionSkill
from artifex.models.matching import (
    LearningPathStep,
    MatchResult,
    MatchStatus,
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
        CreateMatchRequest.model_validate({
            "target_job_id": "job_1",
            "candidate_skills": [candidate_skill],
        })


@pytest.mark.parametrize(
    "option_name",
    ["include_recommendations", "include_learning_path"],
)
def test_create_match_request_rejects_unsupported_derived_options(
    option_name: str,
) -> None:
    with pytest.raises(ValidationError):
        CreateMatchRequest.model_validate({
            "target_job_id": "job_1",
            "resume_id": "resume_1",
            "options": {option_name: True},
        })


def test_create_match_request_accepts_current_false_options() -> None:
    request = CreateMatchRequest.model_validate({
        "target_job_id": "job_1",
        "resume_id": "resume_1",
        "options": {
            "include_recommendations": False,
            "include_learning_path": False,
        },
    })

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
        return_value=JobDetailRow(job=SimpleNamespace(), version=version)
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

    service = MatchingService(match_repo, job_repo, MagicMock(spec=ResumeRepository), session)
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
        return_value=JobDetailRow(job=SimpleNamespace(), version=version)
    )
    job_repo.get_skills_by_normalized_names = AsyncMock(
        return_value={"python": python}
    )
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
    assert result.matched_skills[0].skill_id == "skill_python"
    assert result.matched_skills[0].candidate_evidence == "项目中使用 Python"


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


def test_create_match_rejects_duplicate_canonical_manual_skill_before_persisting() -> None:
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
    job_repo.get_skills_by_normalized_names = AsyncMock(
        return_value={"py": python}
    )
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


def test_create_match_commits_failed_record_before_reraising() -> None:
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
        side_effect=RuntimeError("scoring unavailable")
    )

    with pytest.raises(RuntimeError, match="scoring unavailable"):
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
    assert failed_record.error_message == "scoring unavailable"
    assert match_repo.flush.await_count == 2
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
    resume_repo.get_latest_run = AsyncMock(return_value=None)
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
    resume_repo.get_active = AsyncMock(return_value=SimpleNamespace(resume_id="resume_1"))
    resume_repo.get_latest_run = AsyncMock(
        return_value=SimpleNamespace(
            parse_run_id="rprun_1",
            status=parse_status,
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
    match.target_job = SimpleNamespace(
        versions=[SimpleNamespace(job_name="AI 工程师")]
    )
    scalars_result = MagicMock()
    scalars_result.all.return_value = [match]
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=1)
    session.scalars = AsyncMock(return_value=scalars_result)

    repository = MatchingRepository(session)
    result = asyncio.run(
        repository.list_matches(
            workspace_id="ws_a",
            page=1,
            page_size=20,
        )
    )

    assert result.items[0].job_title == "AI 工程师"


def test_get_learning_path_uses_persisted_weekly_hours() -> None:
    step = LearningPathStep(
        learning_path_step_id="step_1",
        learning_path_id="path_1",
        match_id="match_1",
        step_order=1,
        title="掌握核心技能",
        target_skills=["skill_python"],
        estimated_weeks=3,
        weekly_hours=20,
        deliverable="完成综合 Demo",
    )
    row = LearningPathRow(
        learning_path_id="path_1",
        match_id="match_1",
        requested_time_budget_weeks=None,
        total_weeks=3,
        weekly_hours=20,
        created_at=NOW,
        steps=[step],
    )

    repo = MagicMock(spec=MatchingRepository)
    repo.get_learning_path_by_id = AsyncMock(return_value=row)
    matching_service = MagicMock(spec=MatchingService)
    matching_service.get_match_detail = AsyncMock(return_value=make_match_detail_result())

    service = RecommendationService(repo, matching_service)
    result = asyncio.run(
        service.get_learning_path(
            GetLearningPathQuery(workspace=make_workspace(), learning_path_id="path_1")
        )
    )

    assert result is not None
    assert result.requested_time_budget_weeks is None
    assert result.total_weeks == 3
    assert result.weekly_hours == 20
    assert result.total_hours == 60
    assert result.expected_duration == "约3周（每周20小时）"

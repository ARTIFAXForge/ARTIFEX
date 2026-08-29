from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.matching.service import (
    MATCHING_ALGORITHM_VERSION,
    MatchingService,
)
from artifex.models.enums import RequirementType
from artifex.models.job import JobVersion, JobVersionSkill
from artifex.models.matching import MatchResult, MatchStatus
from artifex.models.resume import (
    ResumeJobSkillMapping,
    ResumeParseRun,
    ResumeParseStatus,
    ResumeRunSkill,
)
from artifex.models.skill import Skill
from artifex.storage.postgres.jobs import JobDetailRow, JobRepository
from artifex.storage.postgres.matching import MatchingRepository
from artifex.storage.postgres.resumes import ResumeRepository


_NOW = datetime(2026, 8, 20, 11, 0, tzinfo=UTC)


def test_prepare_bound_resume_match_uses_exact_published_resources() -> None:
    service, match_repo, job_repo, resume_repo, _ = _service()

    preparation = asyncio.run(
        service.prepare_bound_resume_match(
            workspace_id="workspace_1",
            target_job_id="job_1",
            resume_id="resume_1",
        )
    )

    assert preparation.job_version_id == "jobv_1"
    assert preparation.resume_parse_run_id == "parse_1"
    assert preparation.algorithm_version == MATCHING_ALGORITHM_VERSION
    assert preparation.detail.overall_score == 0.0
    assert preparation.detail.interview_recommendation == "insufficient_evidence"
    assert preparation.detail.evidence_report is not None
    assert any(
        assessment["verdict"] == "mention_only"
        for assessment in preparation.detail.evidence_report["assessments"]
    )
    assert preparation.detail.matched_skills == []
    assert preparation.detail.missing_skills[0].skill_name == "Python"
    assert preparation.job_snapshot["job_version_id"] == "jobv_1"
    assert preparation.resume_snapshot["parse_run_id"] == "parse_1"
    job_repo.get_published_version_detail.assert_awaited_once_with(
        "job_1",
        for_update=False,
    )
    resume_repo.get_latest_confirmed_run.assert_awaited_once_with(
        "resume_1",
        for_update=False,
    )
    match_repo.add_match_result.assert_not_called()


def test_prepare_bound_resume_match_reloads_requested_versions_for_execution() -> None:
    service, _, job_repo, resume_repo, _ = _service()

    preparation = asyncio.run(
        service.prepare_bound_resume_match(
            workspace_id="workspace_1",
            target_job_id="job_1",
            resume_id="resume_1",
            job_version_id="jobv_1",
            resume_parse_run_id="parse_1",
            for_update=True,
        )
    )

    assert preparation.job_version_id == "jobv_1"
    job_repo.get_exact_version_detail.assert_awaited_once_with(
        "job_1",
        "jobv_1",
        for_update=True,
    )
    resume_repo.get_confirmed_run.assert_awaited_once_with(
        "resume_1",
        "parse_1",
        for_update=True,
    )
    job_repo.get_published_version_detail.assert_not_awaited()


def test_persist_bound_resume_match_writes_action_provenance_without_commit() -> None:
    service, match_repo, _, _, session = _service()
    preparation = asyncio.run(
        service.prepare_bound_resume_match(
            workspace_id="workspace_1",
            target_job_id="job_1",
            resume_id="resume_1",
        )
    )

    result = asyncio.run(
        service.persist_bound_resume_match(
            preparation,
            agent_action_id="agact_1",
            origin_tool_name="matching.create_match",
            origin_tool_version="1",
        )
    )

    record = match_repo.add_match_result.call_args.args[0]
    assert isinstance(record, MatchResult)
    assert record.status == MatchStatus.SUCCEEDED.value
    assert record.agent_action_id == "agact_1"
    assert record.job_version_id == "jobv_1"
    assert record.resume_parse_run_id == "parse_1"
    assert record.algorithm_version == MATCHING_ALGORITHM_VERSION
    assert record.match_id.startswith("match_agent_")
    assert result.match_id == record.match_id
    match_repo.flush.assert_awaited_once()
    session.refresh.assert_awaited_once_with(record)
    session.commit.assert_not_called()


def _service():
    python = Skill(
        skill_id="skill_python",
        name="Python",
        normalized_name="python",
        category="software_development",
        status="published",
    )
    version = JobVersion(
        job_version_id="jobv_1",
        job_id="job_1",
        version=1,
        job_name="AI 工程师",
        definition="负责 AI 平台",
        confidence=Decimal("0.9"),
        review_status="published",
    )
    version.skills = [
        JobVersionSkill(
            job_version_skill_id="jobvskill_1",
            job_version_id="jobv_1",
            skill_id="skill_python",
            requirement_type=RequirementType.REQUIRED.value,
            weight=Decimal("1.0"),
            confidence=Decimal("1.0"),
            skill=python,
            evidences=[],
        )
    ]
    detail = JobDetailRow(
        job=SimpleNamespace(job_id="job_1"),
        version=version,
    )
    parse_run = ResumeParseRun(
        parse_run_id="parse_1",
        resume_id="resume_1",
        run_no=1,
        status=ResumeParseStatus.SUCCEEDED.value,
        attempt_count=1,
        skill_review_mode="auto",
        cleaned_content_hash="c" * 64,
        model_name="test-model",
        parser_version="1",
        prompt_version="1",
        schema_version="1",
        extractor_version="1",
        extraction_fingerprint="e" * 64,
        parsed_result={"name": "候选人"},
    )
    run_skill = ResumeRunSkill(
        resume_run_skill_id="runskill_1",
        parse_run_id="parse_1",
        source_skill_index=0,
        resume_skill_id="resumeskill_python",
        extracted_name="Python",
        normalized_name="python",
        confidence=Decimal("1.0"),
        evidence_segment_ids=["segment_1"],
        resolution_status="resolved",
        resolution_method="exact_name",
    )
    mapping = ResumeJobSkillMapping(
        resume_skill_id="resumeskill_python",
        job_skill_id="skill_python",
        mapping_type="exact",
        confidence=Decimal("1.0"),
        mapping_source="unit_test",
        is_active=True,
    )

    match_repo = MagicMock(spec=MatchingRepository)
    match_repo.get_match_by_agent_action = AsyncMock(return_value=None)
    match_repo.flush = AsyncMock()
    job_repo = MagicMock(spec=JobRepository)
    job_repo.get_published_version_detail = AsyncMock(return_value=detail)
    job_repo.get_exact_version_detail = AsyncMock(return_value=detail)
    job_repo.get_skills_by_ids = AsyncMock(return_value=[])
    resume_repo = MagicMock(spec=ResumeRepository)
    resume_repo.get_latest_confirmed_run = AsyncMock(return_value=parse_run)
    resume_repo.get_confirmed_run = AsyncMock(return_value=parse_run)
    resume_repo.list_run_skills = AsyncMock(return_value=[run_skill])
    resume_repo.list_mappings = AsyncMock(return_value=[mapping])
    resume_repo.get_review = AsyncMock(return_value=None)
    resume_repo.get_candidate_evidence_run = AsyncMock(return_value=None)
    session = MagicMock(spec=AsyncSession)
    session.refresh = AsyncMock(
        side_effect=lambda record: (
            setattr(record, "created_at", _NOW),
            setattr(record, "updated_at", _NOW),
        )
    )
    return (
        MatchingService(match_repo, job_repo, resume_repo, session),
        match_repo,
        job_repo,
        resume_repo,
        session,
    )

from __future__ import annotations

import asyncio
from decimal import Decimal
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from artifex.extraction.candidate_evidence import (
    CandidateEvidenceProfile,
    ExperienceEpisodeDraft,
    ExperienceEpisodeType,
    ExperienceOwnership,
    TechnologyUsageMode,
    build_candidate_evidence_profile,
)
from artifex.matching.evidence_engine import (
    EvidenceMatchingEngine,
    EvidenceRequirementJudgments,
    RequirementAssessment,
    build_job_success_profile,
)
from artifex.matching.service import CandidateSkillInput, MatchingService
from artifex.models.enums import RequirementType
from artifex.models.matching import CandidateSkillEvidenceSource
from artifex.models.matching_evidence import (
    EligibilityVerdict,
    InterviewRecommendation,
    RequirementCategory,
    RequirementNecessity,
    RequirementVerdict,
)
from artifex.models.resume import ResumeParseRun, ResumeParseStatus, ResumeRunSkill
from artifex.models.skill import Skill
from artifex.storage.postgres.jobs import JobDetailRow, JobRepository
from artifex.storage.postgres.matching import MatchingRepository
from artifex.storage.postgres.resumes import ResumeRepository


_SEGMENT = "seg_0123456789abcdef"


def _job(
    *,
    definition: str = "设计并交付可靠异步任务平台",
    responsibilities: tuple[str, ...] = ("设计异步任务队列和故障恢复机制",),
    scenarios: tuple[str, ...] = (),
    skill_name: str | None = "Celery",
) -> JobDetailRow:
    skills = []
    if skill_name is not None:
        skills.append(
            SimpleNamespace(
                skill_id=f"skill_{skill_name.casefold()}",
                skill=SimpleNamespace(name=skill_name),
                requirement_type=RequirementType.REQUIRED.value,
                evidences=[],
                weight=Decimal("1"),
                confidence=Decimal("1"),
                job_version_skill_id="jvs_1",
            )
        )
    version = SimpleNamespace(
        job_version_id="jobv_evidence",
        job_id="job_evidence",
        job_name="异步任务平台工程师",
        definition=definition,
        responsibilities=[SimpleNamespace(content=item) for item in responsibilities],
        scenarios=[SimpleNamespace(content=item) for item in scenarios],
        skills=skills,
        version=1,
        review_status="published",
    )
    return JobDetailRow(job=SimpleNamespace(job_id="job_evidence"), version=version)


def _candidate(
    text: str,
    *,
    skill_names: tuple[str, ...] = ("PostgreSQL",),
) -> CandidateEvidenceProfile:
    return build_candidate_evidence_profile(
        parse_run_id="parse_evidence",
        cleaning_result={
            "segments": [
                {
                    "segment_id": _SEGMENT,
                    "section": "project_experience",
                    "text": text,
                }
            ]
        },
        work_experiences=[],
        project_experiences=[
            {
                "title": "订单异步处理项目",
                "description": text,
                "evidence_segment_ids": [_SEGMENT],
            }
        ],
        skills=[
            {"name": item, "evidence_segment_ids": [_SEGMENT]} for item in skill_names
        ],
    )


def _evaluate(
    *,
    job: JobDetailRow,
    candidate: CandidateEvidenceProfile,
    source_text: str = "",
    skill_map: dict[str, dict[str, object]] | None = None,
    engine: EvidenceMatchingEngine | None = None,
):
    return asyncio.run(
        (engine or EvidenceMatchingEngine()).evaluate(
            job_profile=build_job_success_profile(job),
            candidate_profile=candidate,
            source_segments={_SEGMENT: source_text},
            skill_map=skill_map or {},
        )
    )


def test_job_profile_uses_real_definition_responsibilities_and_scenarios() -> None:
    profile = build_job_success_profile(
        _job(
            responsibilities=("建设故障恢复机制", "交付异步任务系统"),
            scenarios=("多租户数据同步场景",),
        )
    )

    assert profile.mission == "设计并交付可靠异步任务平台"
    assert profile.core_responsibilities == ["建设故障恢复机制", "交付异步任务系统"]
    assert profile.application_scenarios == ["多租户数据同步场景"]
    assert {item.category for item in profile.requirements} == {
        RequirementCategory.MISSION,
        RequirementCategory.RESPONSIBILITY,
        RequirementCategory.SCENARIO,
        RequirementCategory.SKILL,
    }


def test_different_tools_with_shared_delivery_mechanism_are_transferable() -> None:
    text = (
        "独立设计并实现 PostgreSQL SKIP LOCKED Worker，负责租约续期、"
        "失败重试、任务幂等和故障恢复"
    )
    report = _evaluate(job=_job(), candidate=_candidate(text), source_text=text)

    celery = next(
        item
        for item in report.assessments
        if item.category is RequirementCategory.SKILL
    )
    assert celery.verdict is RequirementVerdict.TRANSFERABLE
    assert celery.episode_ids
    assert celery.evidence_segment_ids == [_SEGMENT]
    assert celery.transfer_reason is not None
    assert "可靠异步任务处理" in celery.transfer_reason
    assert report.recommendation is not InterviewRecommendation.INSUFFICIENT_EVIDENCE


def test_actual_use_of_requested_technology_produces_direct_evidence() -> None:
    text = "独立设计并使用 Celery 实现异步任务处理、失败重试和故障恢复"
    report = _evaluate(
        job=_job(),
        candidate=_candidate(text, skill_names=("Celery",)),
        source_text=text,
        skill_map={"skill_celery": {"evidence": text}},
    )

    celery = next(
        item
        for item in report.assessments
        if item.category is RequirementCategory.SKILL
    )
    assert celery.verdict is RequirementVerdict.DIRECT
    assert celery.episode_ids
    assert celery.evidence_segment_ids == [_SEGMENT]


def test_skill_list_without_delivery_evidence_remains_mention_only() -> None:
    report = _evaluate(
        job=_job(),
        candidate=CandidateEvidenceProfile(),
        skill_map={"skill_celery": {"evidence": "Celery"}},
    )

    celery = next(
        item
        for item in report.assessments
        if item.category is RequirementCategory.SKILL
    )
    assert celery.verdict is RequirementVerdict.MENTION_ONLY
    assert not celery.episode_ids
    assert report.recommendation is InterviewRecommendation.INSUFFICIENT_EVIDENCE


def test_team_accomplishments_do_not_become_personal_delivery_evidence() -> None:
    text = "团队使用 Celery 实现异步任务和故障恢复，个人参与需求会议"
    candidate = _candidate(text, skill_names=("Celery",))
    report = _evaluate(
        job=_job(),
        candidate=candidate,
        source_text=text,
        skill_map={"skill_celery": {"evidence": text}},
    )

    episode = candidate.episodes[0]
    assert episode.actions == ["参与"]
    assert episode.technology_usage[0].usage_mode is TechnologyUsageMode.MENTIONED
    assert not candidate.capability_claims
    assert any("团队成果" in item for item in episode.unknowns)
    celery = next(
        item
        for item in report.assessments
        if item.category is RequirementCategory.SKILL
    )
    assert celery.verdict is RequirementVerdict.POTENTIAL
    assert not celery.episode_ids


def test_internship_remains_distinct_from_professional_work() -> None:
    text = "后端开发实习：协助实现 Celery 异步任务处理和失败重试"
    candidate = build_candidate_evidence_profile(
        parse_run_id="parse_internship",
        cleaning_result={
            "segments": [
                {
                    "segment_id": _SEGMENT,
                    "section": "work_experience",
                    "text": text,
                }
            ]
        },
        work_experiences=[
            {
                "title": "后端开发实习",
                "description": text,
                "evidence_segment_ids": [_SEGMENT],
            }
        ],
        project_experiences=[],
        skills=[{"name": "Celery", "evidence_segment_ids": [_SEGMENT]}],
    )

    assert candidate.episodes[0].episode_type is ExperienceEpisodeType.INTERNSHIP
    assert candidate.episodes[0].ownership is ExperienceOwnership.CONTRIBUTOR
    assert candidate.capability_claims


def test_senior_ownership_without_personal_actions_is_rejected() -> None:
    with pytest.raises(ValidationError, match="实际动作"):
        ExperienceEpisodeDraft.model_validate(
            {
                "episode_key": "project_0",
                "episode_type": "project",
                "title": "异步任务平台",
                "ownership": "module_owner",
                "evidence_segment_ids": [_SEGMENT],
            }
        )


def test_technology_evidence_cannot_reference_a_different_episode_segment() -> None:
    with pytest.raises(ValidationError, match="自身的证据"):
        ExperienceEpisodeDraft.model_validate(
            {
                "episode_key": "project_0",
                "episode_type": "project",
                "title": "异步任务平台",
                "evidence_segment_ids": [_SEGMENT],
                "technology_usage": [
                    {
                        "technology": "Celery",
                        "evidence_segment_ids": ["seg_" + "f" * 16],
                    }
                ],
            }
        )


def test_missing_production_scale_is_unknown_not_invented() -> None:
    text = "独立设计并使用 Celery 实现异步任务处理与失败重试"
    candidate = _candidate(text, skill_names=("Celery",))
    report = _evaluate(job=_job(), candidate=candidate, source_text=text)

    assert candidate.episodes[0].scale_facts == []
    assert any("生产规模" in item for item in report.unknowns)
    assert not any("万" in item or "QPS" in item for item in report.unknowns)


def test_unknown_hard_gate_is_not_treated_as_a_failure() -> None:
    report = _evaluate(
        job=_job(
            responsibilities=("必须持有信息安全资格证书",),
            skill_name=None,
        ),
        candidate=CandidateEvidenceProfile(),
    )

    gate = next(
        item
        for item in report.assessments
        if item.necessity is RequirementNecessity.HARD_GATE
    )
    assert gate.verdict is RequirementVerdict.NO_EVIDENCE
    assert report.eligibility is EligibilityVerdict.UNKNOWN
    assert report.recommendation is not InterviewRecommendation.INELIGIBLE


def test_unsupported_episode_and_segment_identifiers_are_rejected() -> None:
    requirement = build_job_success_profile(_job()).requirements[0]
    payload = {
        "requirement_id": requirement.requirement_id,
        "category": requirement.category,
        "necessity": requirement.necessity,
        "statement": requirement.statement,
        "verdict": "direct",
        "confidence": 0.9,
        "episode_ids": ["episode_" + "f" * 24],
        "evidence_segment_ids": [_SEGMENT],
    }

    with pytest.raises(ValidationError, match="召回之外"):
        RequirementAssessment.model_validate(
            payload,
            context={
                "requirement_evidence": {
                    requirement.requirement_id: {
                        "episode_ids": [],
                        "claim_ids": [],
                        "evidence_segment_ids": [],
                        "segments_by_episode": {},
                    }
                }
            },
        )


def test_transfer_verdict_without_explanation_is_rejected() -> None:
    requirement = build_job_success_profile(_job()).requirements[0]

    with pytest.raises(ValidationError, match="来源机制"):
        RequirementAssessment.model_validate(
            {
                "requirement_id": requirement.requirement_id,
                "category": requirement.category,
                "necessity": requirement.necessity,
                "statement": requirement.statement,
                "verdict": "transferable",
                "confidence": 0.8,
                "episode_ids": ["episode_" + "a" * 24],
                "evidence_segment_ids": [_SEGMENT],
            }
        )


def test_equivalent_verdict_without_explanation_is_rejected() -> None:
    requirement = build_job_success_profile(_job()).requirements[0]

    with pytest.raises(ValidationError, match="来源机制"):
        RequirementAssessment.model_validate(
            {
                "requirement_id": requirement.requirement_id,
                "category": requirement.category,
                "necessity": requirement.necessity,
                "statement": requirement.statement,
                "verdict": "equivalent",
                "confidence": 0.8,
                "episode_ids": ["episode_" + "a" * 24],
                "evidence_segment_ids": [_SEGMENT],
            }
        )


def test_contradicted_verdict_without_real_counterevidence_is_rejected() -> None:
    requirement = build_job_success_profile(_job()).requirements[0]

    with pytest.raises(ValidationError, match="原文反证"):
        RequirementAssessment.model_validate(
            {
                "requirement_id": requirement.requirement_id,
                "category": requirement.category,
                "necessity": requirement.necessity,
                "statement": requirement.statement,
                "verdict": "contradicted",
                "confidence": 0.9,
            }
        )


def test_capability_claim_from_another_episode_is_rejected() -> None:
    requirement = build_job_success_profile(_job()).requirements[0]
    selected_episode = "episode_" + "a" * 24
    other_claim = "claim_" + "b" * 24

    with pytest.raises(ValidationError, match="能力声明必须属于"):
        RequirementAssessment.model_validate(
            {
                "requirement_id": requirement.requirement_id,
                "category": requirement.category,
                "necessity": requirement.necessity,
                "statement": requirement.statement,
                "verdict": "direct",
                "confidence": 0.9,
                "episode_ids": [selected_episode],
                "claim_ids": [other_claim],
                "evidence_segment_ids": [_SEGMENT],
            },
            context={
                "requirement_evidence": {
                    requirement.requirement_id: {
                        "episode_ids": [selected_episode],
                        "claim_ids": [other_claim],
                        "evidence_segment_ids": [_SEGMENT],
                        "segments_by_episode": {selected_episode: [_SEGMENT]},
                        "claims_by_episode": {selected_episode: []},
                    }
                }
            },
        )


def test_structured_llm_receives_redacted_evidence_and_complete_requirements() -> None:
    text = "独立使用 Celery 实现异步任务，联系方式 13800138000，邮箱 test@example.com"
    candidate = _candidate(text, skill_names=("Celery",))
    captured: dict[str, object] = {}

    class Runtime:
        async def run(self, **kwargs):
            captured.update(kwargs)
            payload = json.loads(str(kwargs["prompt"]).split("\n", maxsplit=1)[1])
            assessments = []
            for item in payload["requirements"]:
                requirement = item["requirement"]
                episodes = item["episodes"]
                if episodes:
                    episode = episodes[0]
                    assessment = {
                        "requirement_id": requirement["requirement_id"],
                        "category": requirement["category"],
                        "necessity": requirement["necessity"],
                        "statement": requirement["statement"],
                        "verdict": "direct",
                        "confidence": 0.9,
                        "episode_ids": [episode["episode_id"]],
                        "evidence_segment_ids": episode["evidence_segment_ids"][:1],
                    }
                else:
                    assessment = {
                        "requirement_id": requirement["requirement_id"],
                        "category": requirement["category"],
                        "necessity": requirement["necessity"],
                        "statement": requirement["statement"],
                        "verdict": "no_evidence",
                        "confidence": 1.0,
                    }
                assessments.append(assessment)
            return SimpleNamespace(
                output=EvidenceRequirementJudgments.model_validate(
                    {"assessments": assessments}
                ),
                model_name="structured-review-model",
            )

    report = _evaluate(
        job=_job(),
        candidate=candidate,
        source_text=text,
        skill_map={"skill_celery": {"evidence": text}},
        engine=EvidenceMatchingEngine(Runtime()),
    )

    prompt = str(captured["prompt"])
    assert "13800138000" not in prompt
    assert "test@example.com" not in prompt
    assert "联系方式已脱敏" in prompt
    assert "邮箱已脱敏" in prompt
    assert report.evaluator == "structured_llm"
    assert report.model_name == "structured-review-model"
    assert len(report.assessments) == len(report.job_profile.requirements)


def test_canonical_skill_link_works_without_legacy_manual_mapping() -> None:
    skill = Skill(
        skill_id="skill_celery",
        name="Celery",
        normalized_name="celery",
        category="software_development",
        status="published",
    )
    parse_run = ResumeParseRun(
        parse_run_id="parse_canonical",
        resume_id="resume_canonical",
        run_no=1,
        status=ResumeParseStatus.SUCCEEDED.value,
        attempt_count=1,
        skill_review_mode="auto",
        parsed_result={},
    )
    run_skill = ResumeRunSkill(
        resume_run_skill_id="rskill_1",
        parse_run_id="parse_canonical",
        source_skill_index=0,
        resume_skill_id=None,
        canonical_skill_id=skill.skill_id,
        extracted_name="Celery",
        normalized_name="celery",
        confidence=Decimal("0.95"),
        evidence_segment_ids=[],
        resolution_status="resolved",
    )
    resume_repo = MagicMock(spec=ResumeRepository)
    resume_repo.list_run_skills = AsyncMock(return_value=[run_skill])
    resume_repo.list_mappings = AsyncMock(return_value=[])
    resume_repo.get_candidate_evidence_run = AsyncMock(return_value=None)
    job_repo = MagicMock(spec=JobRepository)
    service = MatchingService(
        MagicMock(spec=MatchingRepository), job_repo, resume_repo, MagicMock()
    )

    snapshot = asyncio.run(
        service._load_resume_candidate_snapshot(
            parse_run, all_job_skill_ids={skill.skill_id}
        )
    )

    assert snapshot.skill_map[skill.skill_id]["mapping_type"] == "exact"
    resume_repo.list_mappings.assert_awaited_once_with([])
    job_repo.get_skills_by_normalized_names.assert_not_called()


def test_project_and_scenario_scores_are_separate_observed_dimensions() -> None:
    text = "独立使用 Celery 实现异步任务处理和失败重试"
    job = _job(scenarios=("证券交易柜台实时清结算场景",))
    service = MatchingService(
        MagicMock(spec=MatchingRepository),
        MagicMock(spec=JobRepository),
        MagicMock(spec=ResumeRepository),
        MagicMock(),
    )

    result = asyncio.run(
        service._calculate_match(
            workspace_id="ws_evidence",
            match_id="match_evidence",
            target_job_id="job_evidence",
            resume_id=None,
            candidate_name=None,
            candidate_skills=[
                CandidateSkillInput(
                    skill_id="skill_celery",
                    skill_name="Celery",
                    source=CandidateSkillEvidenceSource.PROJECT_EXPERIENCE,
                    evidence=text,
                )
            ],
            job_detail=job,
            latest_run=None,
        )
    )

    assert result.dimension_scores["project_experience"] > 0
    assert result.dimension_scores["domain_experience"] == 0
    assert result.evidence_report is not None
    scenario = next(
        item
        for item in result.evidence_report["assessments"]
        if item["category"] == "scenario"
    )
    assert scenario["verdict"] == "no_evidence"

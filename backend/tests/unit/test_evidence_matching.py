from __future__ import annotations

import asyncio
from decimal import Decimal
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

import artifex.matching.evidence_engine as evidence_engine_module
from artifex.core.reasoning import ReasoningEffort
from artifex.core.settings import LLMProfileSettings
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


def test_job_profile_prioritizes_critical_skills_above_generic_competencies() -> None:
    job = _job(skill_name="C++")
    job.version.skills.append(
        SimpleNamespace(
            skill_id="skill_teamwork",
            skill=SimpleNamespace(name="团队合作"),
            requirement_type=RequirementType.REQUIRED.value,
            evidences=[],
            weight=Decimal("0.5"),
            confidence=Decimal("1"),
            job_version_skill_id="jvs_teamwork",
        )
    )

    requirements = {
        item.canonical_skill_name: item
        for item in build_job_success_profile(job).requirements
        if item.category is RequirementCategory.SKILL
    }

    assert requirements["C++"].priority == 1
    assert requirements["团队合作"].priority == 5


def test_critical_gaps_prioritize_technical_delivery_over_administrative_tasks() -> (
    None
):
    report = _evaluate(
        job=_job(
            responsibilities=(
                "交付异步任务处理平台",
                "完善工作流自动化",
                "整理和归档项目文档",
            ),
            skill_name="Celery",
        ),
        candidate=CandidateEvidenceProfile(),
    )

    assert report.critical_gaps.index("必需能力：Celery") < report.critical_gaps.index(
        "整理和归档项目文档"
    )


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


def test_explicit_alternative_skills_use_llm_group_and_one_member_satisfies_it() -> (
    None
):
    evidence_id = "evidence_alternative_languages"
    jd_text = (
        "熟悉 Linux、Git 和 Docker；掌握 C++、Java、Python 中任意一种编程语言；"
        "了解 MySQL 与 Redis。"
    )
    job = _job(definition="", responsibilities=(), skill_name=None)
    for index, name in enumerate(
        ("Linux", "Git", "Docker", "C++", "Java", "Python", "MySQL", "Redis")
    ):
        job.version.skills.append(
            SimpleNamespace(
                skill_id=f"skill_{name.casefold().replace('+', 'p')}",
                skill=SimpleNamespace(name=name),
                requirement_type=(
                    RequirementType.PREFERRED.value
                    if name == "C++"
                    else RequirementType.REQUIRED.value
                ),
                evidences=[SimpleNamespace(evidence_id=evidence_id)],
                weight=Decimal("1"),
                confidence=Decimal("1"),
                job_version_skill_id=f"jvs_{index}",
            )
        )
    prompts: dict[str, str] = {}

    class Runtime:
        async def run(self, **kwargs):
            output_name = kwargs["output_type"].__name__
            prompts[output_name] = str(kwargs["prompt"])
            if output_name == "_SkillGroupProposals":
                rendered = json.loads(str(kwargs["prompt"]).split("\n", 1)[1])
                candidate = rendered["candidate_clauses"][0]
                requirement_ids = {
                    item["skill_name"]: item["requirement_id"]
                    for item in candidate["allowed_skills"]
                }
                payload = {
                    "groups": [
                        {
                            "candidate_id": candidate["candidate_id"],
                            "job_evidence_id": candidate["job_evidence_id"],
                            "member_requirement_ids": [
                                requirement_ids["C++"],
                                requirement_ids["Java"],
                                requirement_ids["Python"],
                            ],
                            "minimum_required": 1,
                            "rationale": "原文要求 C++、Java、Python 中任意一种。",
                        }
                    ]
                }
            else:
                rendered = json.loads(str(kwargs["prompt"]).split("\n", 1)[1])
                payload = {"assessments": []}
                for item in rendered["requirements"]:
                    requirement = item["requirement"]
                    episode = item["episodes"][0]
                    payload["assessments"].append(
                        {
                            "requirement_id": requirement["requirement_id"],
                            "verdict": "direct",
                            "confidence": 0.96,
                            "episode_id": episode["episode_id"],
                            "evidence_segment_id": episode["evidence_segment_ids"][0],
                            "proven_fact": "在推荐项目中实际使用 Python 完成交付",
                        }
                    )
            return SimpleNamespace(
                output=kwargs["output_type"].model_validate(
                    payload,
                    context=kwargs["validation_context"],
                ),
                model_name="structured-review-model",
            )

    profile = build_job_success_profile(
        job,
        job_evidence_texts={evidence_id: jd_text},
    )
    candidate_text = "独立使用 Python 开发推荐服务并完成接口交付"
    report = asyncio.run(
        EvidenceMatchingEngine(Runtime()).evaluate(
            job_profile=profile,
            candidate_profile=_candidate(
                candidate_text,
                skill_names=("Python",),
            ),
            source_segments={_SEGMENT: candidate_text},
            skill_map={"skill_python": {"evidence": candidate_text}},
        )
    )

    assert len(report.job_profile.skill_groups) == 1
    group = report.job_profile.skill_groups[0]
    assert set(group.member_skill_names) == {"C++", "Java", "Python"}
    assert group.minimum_required == 1
    assert group.necessity is RequirementNecessity.REQUIRED
    assert report.skill_group_assessments[0].satisfied is True
    assert report.skill_group_assessments[0].matched_skill_count == 1
    assert report.skill_coverage.required_skill_count == 8
    assert report.skill_coverage.required_skill_target_count == 6
    assert report.skill_coverage.required_skill_matched_count == 1
    assert report.skill_coverage.required_skill_effective_matched_count == 1
    assert not any(
        name in report.critical_gaps for name in ("必需能力：C++", "必需能力：Java")
    )
    review_payload = json.loads(
        prompts["_CompactRequirementJudgments"].split("\n", 1)[1]
    )
    assert review_payload["job_evidence_catalog"][0]["text"] == jd_text
    assert review_payload["skill_groups"][0]["minimum_required"] == 1


def test_skill_list_without_choice_language_does_not_create_group() -> None:
    evidence_id = "evidence_language_list"
    job = _job(definition="", responsibilities=(), skill_name=None)
    for index, name in enumerate(("C++", "Java", "Python")):
        job.version.skills.append(
            SimpleNamespace(
                skill_id=f"skill_{index}",
                skill=SimpleNamespace(name=name),
                requirement_type=RequirementType.REQUIRED.value,
                evidences=[SimpleNamespace(evidence_id=evidence_id)],
                weight=Decimal("1"),
                confidence=Decimal("1"),
                job_version_skill_id=f"jvs_{index}",
            )
        )
    runtime = MagicMock()
    runtime.run = AsyncMock()
    profile = build_job_success_profile(
        job,
        job_evidence_texts={
            evidence_id: "熟悉 C++、Java、Python，并具有大型系统开发经验。"
        },
    )

    report = asyncio.run(
        EvidenceMatchingEngine(runtime).evaluate(
            job_profile=profile,
            candidate_profile=CandidateEvidenceProfile(),
            source_segments={},
            skill_map={},
        )
    )

    runtime.run.assert_not_awaited()
    assert report.job_profile.skill_groups == []
    assert report.skill_coverage.required_skill_target_count == 3


@pytest.mark.parametrize(
    ("jd_text", "skill_names"),
    [
        (
            "熟悉 Python/C++ 中至少一种编程语言",
            ("Python", "C++"),
        ),
        (
            "掌握Java/Scala/Python/C++中一种编程语言",
            ("Java", "Scala", "Python", "C++"),
        ),
        (
            "Dart、Flutter、React Native、Ionic、Cordova以上熟练掌握其中一项",
            ("Dart", "Flutter", "React Native", "Ionic", "Cordova"),
        ),
        (
            "掌握一门或多门编程语言，如Python、Java、Go等",
            ("Python", "Java", "Go"),
        ),
    ],
)
def test_real_jd_choice_phrases_create_bounded_group_candidates(
    jd_text: str,
    skill_names: tuple[str, ...],
) -> None:
    evidence_id = "evidence_real_choice_phrase"
    job = _job(definition="", responsibilities=(), skill_name=None)
    for index, name in enumerate(skill_names):
        job.version.skills.append(
            SimpleNamespace(
                skill_id=f"skill_{index}",
                skill=SimpleNamespace(name=name),
                requirement_type=RequirementType.REQUIRED.value,
                evidences=[SimpleNamespace(evidence_id=evidence_id)],
                weight=Decimal("1"),
                confidence=Decimal("1"),
                job_version_skill_id=f"jvs_{index}",
            )
        )
    profile = build_job_success_profile(
        job,
        job_evidence_texts={evidence_id: jd_text},
    )

    candidates = evidence_engine_module._skill_group_candidate_clauses(profile)

    assert len(candidates) == 1
    assert {item["skill_name"] for item in candidates[0]["allowed_skills"]} == set(
        skill_names
    )


@pytest.mark.parametrize("skill_name", ("C/C++", "C / C++"))
def test_c_plus_plus_delivery_satisfies_c_or_c_plus_plus_requirement(
    skill_name: str,
) -> None:
    text = "独立使用 C++ 和 Qt 实现仪器控制、串口通信及系统测试"
    report = _evaluate(
        job=_job(skill_name=skill_name),
        candidate=_candidate(text, skill_names=("C++", "Qt")),
        source_text=text,
    )

    requirement = next(
        item
        for item in report.assessments
        if item.category is RequirementCategory.SKILL
    )

    assert requirement.verdict is RequirementVerdict.DIRECT
    assert requirement.episode_ids
    assert any("C++" in fact for fact in requirement.proven_facts)
    assert f"必需能力：{skill_name}" not in report.critical_gaps


@pytest.mark.parametrize("skill_name", ("CUDA C/C++", "CUDA C / C++"))
def test_c_plus_plus_alone_does_not_satisfy_cuda_programming_requirement(
    skill_name: str,
) -> None:
    text = "独立使用 C++ 和 Qt 实现仪器控制、串口通信及系统测试"
    report = _evaluate(
        job=_job(skill_name=skill_name),
        candidate=_candidate(text, skill_names=("C++", "Qt")),
        source_text=text,
    )

    requirement = next(
        item
        for item in report.assessments
        if item.category is RequirementCategory.SKILL
    )

    assert requirement.verdict is not RequirementVerdict.DIRECT
    assert f"必需能力：{skill_name}" in report.critical_gaps


def test_actual_cuda_c_plus_plus_delivery_satisfies_qualified_requirement() -> None:
    text = "独立使用 CUDA C++ 实现 GPU 图像重建与并行计算"
    report = _evaluate(
        job=_job(skill_name="CUDA C/C++"),
        candidate=_candidate(text, skill_names=("CUDA C++",)),
        source_text=text,
    )

    requirement = next(
        item
        for item in report.assessments
        if item.category is RequirementCategory.SKILL
    )

    assert requirement.verdict is RequirementVerdict.DIRECT
    assert any("CUDA C++" in fact for fact in requirement.proven_facts)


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


_SEGMENT_A = "seg_000000000000000a"
_SEGMENT_B = "seg_000000000000000b"


def _profile_with_delivered_project(
    *,
    parse_run_id: str,
    project_name: str,
    segment_id: str,
    section: str = "project_experience",
) -> CandidateEvidenceProfile:
    text = (
        f"{project_name}：本人实现 Celery 异步任务队列与故障恢复，生产环境支持 3000 QPS"
    )
    return build_candidate_evidence_profile(
        parse_run_id=parse_run_id,
        cleaning_result={
            "segments": [{"segment_id": segment_id, "section": section, "text": text}]
        },
        work_experiences=[],
        project_experiences=[
            {
                "project_name": project_name,
                "description": text,
                "evidence_segment_ids": [segment_id],
            }
        ],
        skills=[{"name": "Celery", "evidence_segment_ids": [segment_id]}],
    )


def test_reviewed_project_without_segment_ids_keeps_original_evidence() -> None:
    """复核后的经历只剩标题和时间，必须继承原始 episode 而不是重建成 0 条。"""

    previous = _profile_with_delivered_project(
        parse_run_id="parse_review",
        project_name="订单异步处理项目",
        segment_id=_SEGMENT_A,
    )
    assert previous.episodes and previous.capability_claims

    reviewed = build_candidate_evidence_profile(
        parse_run_id="parse_review",
        cleaning_result={
            "segments": [
                {
                    "segment_id": _SEGMENT_A,
                    "section": "project_experience",
                    "text": "订单异步处理项目：本人实现 Celery 异步任务队列与故障恢复",
                }
            ]
        },
        work_experiences=[],
        project_experiences=[
            {
                "project_name": "订单异步处理项目",
                "start_date": "2024-01",
                "end_date": "2025-01",
                "role": "后端开发",
            }
        ],
        skills=[{"name": "Celery", "evidence_segment_ids": [_SEGMENT_A]}],
        previous_profile=previous,
    )

    assert reviewed.episodes, "复核未改动的经历必须保留原始 episode"
    assert reviewed.episodes[0].evidence_segment_ids == [_SEGMENT_A]
    assert reviewed.capability_claims
    assert all(
        claim.evidence_segment_ids == [_SEGMENT_A]
        for claim in reviewed.capability_claims
    )


def test_renamed_project_carries_evidence_with_refreshed_title() -> None:
    previous = _profile_with_delivered_project(
        parse_run_id="parse_rename",
        project_name="订单异步处理项目",
        segment_id=_SEGMENT_A,
    )

    reviewed = build_candidate_evidence_profile(
        parse_run_id="parse_rename",
        cleaning_result={
            "segments": [
                {
                    "segment_id": _SEGMENT_A,
                    "section": "project_experience",
                    "text": "订单异步处理项目：本人实现 Celery 异步任务队列与故障恢复",
                }
            ]
        },
        work_experiences=[],
        project_experiences=[
            {"project_name": "订单异步处理项目二期", "role": "后端开发"}
        ],
        skills=[{"name": "Celery", "evidence_segment_ids": [_SEGMENT_A]}],
        previous_profile=previous,
    )

    assert [episode.title for episode in reviewed.episodes] == ["订单异步处理项目二期"]
    assert reviewed.episodes[0].evidence_segment_ids == [_SEGMENT_A]
    assert reviewed.capability_claims


def test_removed_project_is_dropped_from_carried_profile() -> None:
    previous = build_candidate_evidence_profile(
        parse_run_id="parse_remove",
        cleaning_result={
            "segments": [
                {
                    "segment_id": _SEGMENT_A,
                    "section": "project_experience",
                    "text": "订单异步处理项目：本人实现 Celery 异步任务队列与故障恢复",
                },
                {
                    "segment_id": _SEGMENT_B,
                    "section": "project_experience",
                    "text": "技能图谱平台：本人开发 PostgreSQL 数据处理与索引",
                },
            ]
        },
        work_experiences=[],
        project_experiences=[
            {
                "project_name": "订单异步处理项目",
                "description": "本人实现 Celery 异步任务队列与故障恢复",
                "evidence_segment_ids": [_SEGMENT_A],
            },
            {
                "project_name": "技能图谱平台",
                "description": "本人开发 PostgreSQL 数据处理与索引",
                "evidence_segment_ids": [_SEGMENT_B],
            },
        ],
        skills=[],
    )
    assert len(previous.episodes) == 2

    reviewed = build_candidate_evidence_profile(
        parse_run_id="parse_remove",
        cleaning_result={
            "segments": [
                {
                    "segment_id": _SEGMENT_A,
                    "section": "project_experience",
                    "text": "订单异步处理项目：本人实现 Celery 异步任务队列与故障恢复",
                },
                {
                    "segment_id": _SEGMENT_B,
                    "section": "project_experience",
                    "text": "技能图谱平台：本人开发 PostgreSQL 数据处理与索引",
                },
            ]
        },
        work_experiences=[],
        project_experiences=[{"project_name": "订单异步处理项目"}],
        skills=[],
        previous_profile=previous,
    )

    assert [episode.title for episode in reviewed.episodes] == ["订单异步处理项目"]
    assert all(
        _SEGMENT_B not in episode.evidence_segment_ids for episode in reviewed.episodes
    )
    assert all(
        claim.episode_id == reviewed.episodes[0].episode_id
        for claim in reviewed.capability_claims
    )


def test_new_manual_project_finds_evidence_beyond_mislabelled_section() -> None:
    """清洗把项目段落标成 education 时，新增经历仍应全段落兜底检索到证据。"""

    previous = _profile_with_delivered_project(
        parse_run_id="parse_manual",
        project_name="订单异步处理项目",
        segment_id=_SEGMENT_A,
    )
    mislabelled = "seg_000000000000000c"

    reviewed = build_candidate_evidence_profile(
        parse_run_id="parse_manual",
        cleaning_result={
            "segments": [
                {
                    "segment_id": _SEGMENT_A,
                    "section": "project_experience",
                    "text": "订单异步处理项目：本人实现 Celery 异步任务队列与故障恢复",
                },
                {
                    "segment_id": mislabelled,
                    # 清洗结果错把项目段落归入 education。
                    "section": "education",
                    "text": "技能图谱平台：本人实现 FastAPI 后端接口，生产环境上线",
                },
            ]
        },
        work_experiences=[],
        project_experiences=[
            {"project_name": "订单异步处理项目"},
            {"project_name": "技能图谱平台", "source": "manual_review"},
        ],
        skills=[],
        previous_profile=previous,
    )

    assert {episode.title for episode in reviewed.episodes} == {
        "订单异步处理项目",
        "技能图谱平台",
    }
    manual_episode = next(
        episode for episode in reviewed.episodes if episode.title == "技能图谱平台"
    )
    assert manual_episode.evidence_segment_ids == [mislabelled]


def test_unmatched_experience_without_evidence_warns_instead_of_inventing() -> None:
    previous = _profile_with_delivered_project(
        parse_run_id="parse_unmatched",
        project_name="订单异步处理项目",
        segment_id=_SEGMENT_A,
    )

    reviewed = build_candidate_evidence_profile(
        parse_run_id="parse_unmatched",
        cleaning_result={
            "segments": [
                {
                    "segment_id": _SEGMENT_A,
                    "section": "project_experience",
                    "text": "订单异步处理项目：本人实现 Celery 异步任务队列与故障恢复",
                }
            ]
        },
        work_experiences=[],
        project_experiences=[
            {"project_name": "订单异步处理项目"},
            {"project_name": "完全无证据关联的新项目"},
        ],
        skills=[],
        previous_profile=previous,
    )

    assert [episode.title for episode in reviewed.episodes] == ["订单异步处理项目"]
    assert any("没有可绑定" in item for item in reviewed.warnings)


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


def test_structured_llm_reviews_only_ambiguous_redacted_evidence() -> None:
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
                        "verdict": "direct",
                        "confidence": 0.9,
                        "episode_id": episode["episode_id"],
                        "evidence_segment_id": episode["evidence_segment_ids"][0],
                        "proven_fact": "候选人在项目中实际实现任务恢复机制",
                    }
                else:
                    assessment = {
                        "requirement_id": requirement["requirement_id"],
                        "verdict": "no_evidence",
                        "confidence": 1.0,
                    }
                assessments.append(assessment)
            return SimpleNamespace(
                output=kwargs["output_type"].model_validate(
                    {"assessments": assessments},
                    context=kwargs["validation_context"],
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
    rendered = json.loads(prompt.split("\n", maxsplit=1)[1])
    submitted = rendered["requirements"]
    assert rendered["evidence_catalog"]["episodes"]
    assert all("technology_usage" not in item["episodes"][0] for item in submitted)
    assert len(submitted) < len(report.job_profile.requirements)
    assert all(
        item["requirement"]["canonical_skill_name"] != "Celery" for item in submitted
    )
    assert report.evaluator == "structured_llm"
    assert report.model_name == "structured-review-model"
    assert len(report.assessments) == len(report.job_profile.requirements)


def test_evidence_free_requirements_do_not_trigger_model_requests() -> None:
    runtime = MagicMock()
    runtime.run = AsyncMock()

    report = _evaluate(
        job=_job(),
        candidate=CandidateEvidenceProfile(),
        engine=EvidenceMatchingEngine(runtime),
    )

    runtime.run.assert_not_awaited()
    assert len(report.assessments) == len(report.job_profile.requirements)
    assert report.recommendation is InterviewRecommendation.INSUFFICIENT_EVIDENCE


@pytest.mark.parametrize(
    ("configured_effort", "supported_efforts", "expected_effort"),
    [
        (
            ReasoningEffort.MAX,
            (ReasoningEffort.LOW, ReasoningEffort.HIGH, ReasoningEffort.MAX),
            ReasoningEffort.MAX,
        ),
        (
            ReasoningEffort.XHIGH,
            (ReasoningEffort.LOW, ReasoningEffort.XHIGH),
            ReasoningEffort.XHIGH,
        ),
        (
            ReasoningEffort.HIGH,
            (ReasoningEffort.LOW, ReasoningEffort.HIGH),
            ReasoningEffort.HIGH,
        ),
        (ReasoningEffort.MAX, (ReasoningEffort.MAX,), ReasoningEffort.MAX),
    ],
)
def test_matching_honors_configured_reasoning_when_supported(
    configured_effort: ReasoningEffort,
    supported_efforts: tuple[ReasoningEffort, ...],
    expected_effort: ReasoningEffort,
) -> None:
    settings = LLMProfileSettings(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-secret",
        model="stealth/ox-alpha",
        timeout_seconds=60,
        max_retries=2,
        temperature=0,
        reasoning_effort=configured_effort,
        supported_reasoning_efforts=supported_efforts,
    )

    engine = EvidenceMatchingEngine(MagicMock(), settings)

    assert engine._model_settings["extra_body"]["reasoning"]["effort"] == (
        expected_effort.value
    )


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
    resume_repo.get_review = AsyncMock(return_value=None)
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
        SimpleNamespace(rollback=AsyncMock()),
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


class _SemanticEmbeddingProvider:
    def __init__(self, *, failure: bool = False) -> None:
        self.failure = failure
        self.query_calls = 0
        self.document_calls = 0

    async def embed_queries(self, texts):
        self.query_calls += 1
        if self.failure:
            raise RuntimeError("local embedding unavailable")
        return [[1.0, 0.0] for _ in texts]

    async def embed_documents(self, texts):
        self.document_calls += 1
        return [[1.0, 0.0] for _ in texts]

    async def close(self) -> None:
        return None


def test_matching_semantic_retrieval_is_private_recall_only() -> None:
    provider = _SemanticEmbeddingProvider()
    settings = SimpleNamespace(
        matching_semantic_retrieval_mode="active",
        matching_semantic_min_score=0.45,
    )
    candidate = _candidate(
        "使用 Faiss 搭建搜索服务并交付性能报告",
        skill_names=("Faiss",),
    )

    report = _evaluate(
        job=_job(
            definition="建设向量检索平台",
            responsibilities=(),
            skill_name="语义召回",
        ),
        candidate=candidate,
        source_text="使用 Faiss 搭建搜索服务并交付性能报告",
        engine=EvidenceMatchingEngine(None, settings, provider),  # type: ignore[arg-type]
    )

    assert provider.query_calls == 1
    assert provider.document_calls == 1
    assert report.retrieval_metadata == {
        "candidate_evidence_scope": "private_in_memory",
        "semantic_mode": "active",
        "semantic_available": True,
        "semantic_error": None,
        "semantic_authority": "candidate_recall_only",
        "skill_group_candidate_count": 0,
        "skill_group_count": 0,
        "skill_group_error": None,
    }
    skill_requirement = next(
        item
        for item in report.job_profile.requirements
        if item.category is RequirementCategory.SKILL
    )
    episode_id = candidate.episodes[0].episode_id
    payload, _allowed = evidence_engine_module._retrieve_requirement_evidence(
        skill_requirement,
        candidate,
        {_SEGMENT: "使用 Faiss 搭建搜索服务并交付性能报告"},
        semantic_scores={episode_id: 1.0},
    )
    assert [item["episode_id"] for item in payload["episodes"]] == [episode_id]


def test_matching_semantic_failure_falls_back_to_lexical_evidence() -> None:
    provider = _SemanticEmbeddingProvider(failure=True)
    settings = SimpleNamespace(
        matching_semantic_retrieval_mode="active",
        matching_semantic_min_score=0.45,
    )

    report = _evaluate(
        job=_job(),
        candidate=_candidate("维护 PostgreSQL 数据库"),
        source_text="维护 PostgreSQL 数据库",
        engine=EvidenceMatchingEngine(None, settings, provider),  # type: ignore[arg-type]
    )

    assert report.retrieval_metadata["semantic_available"] is False
    assert report.retrieval_metadata["semantic_error"] == "RuntimeError"
    assert "候选证据语义召回不可用，已降级为词法召回" in report.warnings

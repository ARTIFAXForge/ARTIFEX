"""新兴岗位发现 LLM 辅助层（llm_refine）与软技能增量清洗的单测。

LLM 层是可插拔的语义证据层；这里用确定性的 ``FakeStructuredLLMRuntime`` 验证：
1. 增量软词识别与 ``skills_clean`` 的 ``extra_soft_skills`` 回写能正确追加清洗；
2. 候选语义判定（emerging / common_role / heterogeneous_noise）的批协议正确；
3. ``apply_candidate_reviews`` 的保真/剔除/精修语义正确。
"""

from __future__ import annotations

from artifex.core.settings import LLMProfileSettings
from artifex.discovery.llm_refine import (
    CandidateReviewBatch,
    EmergingCandidateReview,
    LLMEmergingRoleRefiner,
    SoftSkillBatchResult,
    apply_candidate_reviews,
)
from artifex.discovery.schema import EmergingRoleCandidateResult, JobListing, ListingSkill
from artifex.discovery.skills_clean import clean_listings, is_soft_skill
from tests.fakes.llm import FakeStructuredLLMRuntime


FIELD = "IT"


def _llm_profile() -> LLMProfileSettings:
    return LLMProfileSettings(
        base_url="https://llm.example.com/v1",
        api_key="test-key",
        model="test-model",
        timeout_seconds=60.0,
        max_retries=1,
        temperature=0.0,
    )


def _listing(job_id: str, skills: list[str]) -> JobListing:
    return JobListing(
        job_id=job_id,
        job_version_id=f"v_{job_id}",
        name=job_id,
        field=FIELD,
        skills=tuple(
            ListingSkill(skill_id=s, name=s, weight=1.0, requirement_type="required")
            for s in skills
        ),
    )


def _candidate(name: str, skills: list[str]) -> EmergingRoleCandidateResult:
    return EmergingRoleCandidateResult(
        name=name,
        field_hint=FIELD,
        summary=f"拟新设岗位「{name}」",
        novelty=1.0,
        coherence=0.5,
        members=(),
        skills=tuple(
            ListingSkill(skill_id=s, name=s, weight=1.0, requirement_type="required")
            for s in skills
        ),
    )


def test_extra_soft_skills_appended_to_cleaning() -> None:
    # 规则黑名单未覆盖的软词，通过增量精洗剔除；技术词不受影响。
    listings = (
        _listing("a", ["Python", "深度专注力"]),
        _listing("b", ["Python", "深度专注力"]),
        _listing("c", ["Python", "深度专注力"]),
    )
    # 默认规则线：不认识的"深度专注力"保留
    assert is_soft_skill("深度专注力") is False
    cleaned_default = clean_listings(listings)
    assert any(s.name == "深度专注力" for s in cleaned_default[0].skills)
    # LLM 增量识别后：追加清洗剔除
    cleaned = clean_listings(listings, extra_soft_skills=frozenset({"深度专注力"}))
    assert not any(s.name == "深度专注力" for listing in cleaned for s in listing.skills)
    # 技术词仍保留
    assert any(s.name == "Python" for listing in cleaned for s in listing.skills)


def test_identify_extra_soft_skills_orchestration() -> None:
    runtime = FakeStructuredLLMRuntime(
        SoftSkillBatchResult(
            items=[
                {"is_soft": True, "reason": "非技术软能力"},
                {"is_soft": False, "reason": "编程语言"},
            ]
        )
    )
    refiner = LLMEmergingRoleRefiner(runtime, _llm_profile(), profile="default")
    listings = (
        _listing("a", ["责任感", "Python"]),
        _listing("b", ["责任感", "Python"]),
    )
    import asyncio

    extra = asyncio.run(refiner.identify_extra_soft_skills(listings))
    assert "责任感" in extra
    assert "Python" not in extra
    # 验证真实调用到运行时（只对"高频未判软"词发一次请求）
    assert runtime.calls and len(runtime.calls) == 1


def test_review_candidates_batch_protocol() -> None:
    runtime = FakeStructuredLLMRuntime(
        CandidateReviewBatch(items=[{"judgement": "common_role", "reasons": "常规算法岗"}]),
    )
    refiner = LLMEmergingRoleRefiner(runtime, _llm_profile(), profile="default")
    candidates = (_candidate("算法工程师-运筹优化", ["Python", "优化求解器"]),)
    import asyncio

    reviews = asyncio.run(refiner.review_candidates(candidates))
    assert len(reviews) == 1
    assert reviews["算法工程师-运筹优化"].judgement == "common_role"


def test_apply_candidate_reviews_filters_and_refines() -> None:
    emerging = _candidate("模仿学习算法工程师", ["强化学习", "模仿学习"])
    common = _candidate("nlp大模型算法工程师", ["深度学习", "PyTorch"])
    heterogeneous = _candidate("数据开发工程师", ["Python", "银行业务"])

    reviews = {
        "模仿学习算法工程师": EmergingCandidateReview(
            judgement="emerging",
            refined_name="模仿学习算法工程师",
            refined_summary="新兴的机器人模仿学习方向。",
            reasons="新方向",
        ),
        "nlp大模型算法工程师": EmergingCandidateReview(
            judgement="common_role", refined_name=None, refined_summary=None, reasons="主流岗位"
        ),
        "数据开发工程师": EmergingCandidateReview(
            judgement="heterogeneous_noise", refined_name=None, refined_summary=None, reasons="异质拼接"
        ),
    }
    kept = apply_candidate_reviews((emerging, common, heterogeneous), reviews)
    assert [c.name for c in kept] == ["模仿学习算法工程师"]
    # 判定缺失候选保守保留
    kept_without_review = apply_candidate_reviews((emerging,), {})
    assert [c.name for c in kept_without_review] == ["模仿学习算法工程师"]

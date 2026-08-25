"""新兴岗位发现的 LLM 辅助层（可插拔，不进入纯管线）。

确定性管线（``run_discovery``）保持无 I/O、可离线复现；本模块在**管线之后**以
结构化 LLM 精修结果，做两件用户可见的增强：

1. **增量软技能识别**：语料里仍有规则黑名单覆盖不到的软性/非技术词（真实 JD
   词汇千变万化）。把"未被规则黑名单判软、却在多岗位 required 重复出现"的高频词
   交给 LLM 判定，命中者回写增量黑名单，再对 ``clean_listings``/``run_discovery``
   追加清洗，压低真实误报。

2. **候选语义判定与精修**：对纯管线产出的每个候选（名称/领域/核心技能/成员岗位），
   让 LLM 判定其是否为**真正的新兴岗位**（组合新颖、招人少、角色新）而非
   -- 常规已熟知角色（如"nlp大模型算法工程师"），或
   -- 异质人工拼接（如"数据开发 + 银行业务 + 云平台运维"无内聚主题）。
   对新成员的候选给出更自然的岗位名与摘要；对非新兴候选给出剔除建议，供人工复核。

LLM 输出均为**后续人工复核的证据**，不会被算法自动回写为事实；判定决定权始终
回归确定性管线的门槛，本层只做"语义 2 评"与拟命名/摘要建议。
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from artifex.core.settings import LLMProfileSettings, Settings
from artifex.discovery.schema import EmergingRoleCandidateResult, JobListing
from artifex.discovery.skills_clean import is_soft_skill
from artifex.llm import (
    LLMUsageAccumulator,
    StructuredLLMRuntime,
    build_llm_model_settings,
)


LLM_REFINE_PROMPT_VERSION = "emerging-role-llm-refine/1.0.0"


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SoftSkillVerdict(_StrictModel):
    """单个软技能识别结果。"""

    is_soft: bool
    reason: str = Field(min_length=1, max_length=200)


class SoftSkillBatchResult(_StrictModel):
    """一轮软技能识别的批量输出。"""

    items: list[SoftSkillVerdict] = Field(min_length=1)


class EmergingCandidateReview(_StrictModel):
    """单个新兴候选的语义判定与精修建议。"""

    judgement: str = Field(pattern=r"^(emerging|common_role|heterogeneous_noise)$")
    refined_name: str | None = Field(default=None, min_length=1, max_length=120)
    refined_summary: str | None = Field(default=None, min_length=1, max_length=400)
    reasons: str = Field(min_length=1, max_length=500)


class CandidateReviewBatch(_StrictModel):
    """一轮候选判定的批量输出。"""

    items: list[EmergingCandidateReview] = Field(min_length=1)


def _resolve_llm_config(
    settings: Settings | LLMProfileSettings,
    profile: str,
) -> LLMProfileSettings:
    return settings if isinstance(settings, LLMProfileSettings) else settings.llm_profile(profile)


class EmergingRoleRefiner(Protocol):
    """可插拔 LLM 精修边界。"""

    model_name: str
    refine_version: str

    async def identify_extra_soft_skills(
        self,
        listings: tuple[JobListing, ...],
    ) -> frozenset[str]: ...

    async def review_candidates(
        self,
        candidates: tuple[EmergingRoleCandidateResult, ...],
    ) -> dict[str, EmergingCandidateReview]: ...


class LLMEmergingRoleRefiner:
    """基于 ``StructuredLLMRuntime`` 的 LLM 精修实现。"""

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        settings: Settings | LLMProfileSettings,
        *,
        profile: str = "default",
    ) -> None:
        llm_config = _resolve_llm_config(settings, profile)
        self.model_name = runtime.model_name
        self.refine_version = f"{LLM_REFINE_PROMPT_VERSION}/{runtime.output_strategy}"
        self._runtime = runtime
        self._retries = llm_config.max_retries
        self._model_settings = build_llm_model_settings(llm_config, temperature=0.0)

    async def identify_extra_soft_skills(
        self,
        listings: tuple[JobListing, ...],
    ) -> frozenset[str]:
        """让 LLM 识别规则黑名单之外的软性/非技术技能词（增量回写黑名单）。

        只采样"真实 required 中出现频次较高、且未被规则黑名单/白名单定死"的词，
        避免噪音与过于明显的词消耗 token。
        """
        counter: Counter[str] = Counter()
        for listing in listings:
            for skill in listing.skills:
                if skill.requirement_type == "required":
                    counter[skill.name] += 1
        # 仅取"规则线尚未判为软技能"（即规则黑名单/白名单都定不了、真正存疑）的高频词，
        # 交给 LLM 做增量判定；已经被规则判软的词（责任心、学习能力…）不回传给 LLM，
        # 避免冗余请求也让"增量"名副其实。
        ambiguous = [
            name
            for name, count in counter.most_common()
            if count >= 2 and not is_soft_skill(name)
        ]
        if not ambiguous:
            return frozenset()

        usage = LLMUsageAccumulator()
        result = await self._runtime.run(
            output_type=SoftSkillBatchResult,
            instructions=(
                "识别岗位 JD 中哪些技能词是**通用软性/非技术能力**（沟通、协作、责任心、"
                "学习、规划、管理、抗压等），而非可考核的技术技能（编程语言、框架、算法、"
                "数据库、云平台、业务术语等）。"
                "对每个词给出 is_soft 布尔与简短 reason。宁可漏判也不要误杀技术词。"
            ),
            prompt=(
                "请判定以下岗位技能词是否为软性/非技术能力：\n"
                + _as_json([{"skill": name} for name in ambiguous])
            ),
            retries=self._retries,
            model_settings=self._model_settings,
            usage=usage,
        )
        extra = frozenset(
            name
            for item, name in zip(result.output.items, ambiguous, strict=False)
            if item.is_soft
        )
        return extra

    async def review_candidates(
        self,
        candidates: tuple[EmergingRoleCandidateResult, ...],
    ) -> dict[str, EmergingCandidateReview]:
        """对每个候选做新兴/常规/异质拼接判定，并给出拟命名与摘要建议。"""
        if not candidates:
            return {}
        payload = [
            {
                "name": candidate.name,
                "field_hint": candidate.field_hint,
                "novelty": candidate.novelty,
                "coherence": candidate.coherence,
                "member_count": len(candidate.members),
                "members": [m.name for m in candidate.members],
                "skills": [
                    {"name": s.name, "type": s.requirement_type}
                    for s in candidate.skills
                ],
            }
            for candidate in candidates
        ]
        usage = LLMUsageAccumulator()
        result = await self._runtime.run(
            output_type=CandidateReviewBatch,
            instructions=(
                "你是劳动市场新兴岗位判别专家。对每个候选判定其是否为**真正的新兴岗位**"
                "（emerging）：技能组合新颖、概念本身是近年新出现的角色、同时在招的样本还少。"
                "若它是已被市场熟知的常规角色（即便个别技能词较少见），判 common_role；"
                "若它只是把几个不相关领域的技能/职能生硬拼在一起、无内聚主题，判"
                " heterogeneous_noise。"
                "仅对 emerging 给出 refined_name（更自然精简的岗位名）与 refined_summary"
                "（2 句以内、讲清该新角色的核心职责与技能）；其余两类这两个字段可留空。"
                "reasons 简述判定依据，须对照候选的 skills 与 members 作答。"
            ),
            prompt=(
                "请判定以下新兴岗位候选（来自聚类 + 新颖度算法）：\n"
                + _as_json(payload)
            ),
            retries=self._retries,
            model_settings=self._model_settings,
            usage=usage,
        )
        reviews = {
            candidate.name: review
            for candidate, review in zip(
                candidates, result.output.items, strict=len(candidates) == 1
            )
        }
        return reviews


def _as_json(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def apply_candidate_reviews(
    candidates: tuple[EmergingRoleCandidateResult, ...],
    reviews: dict[str, EmergingCandidateReview],
) -> tuple[EmergingRoleCandidateResult, ...]:
    """按 LLM 判定应用候选：仅保留判为 ``emerging`` 的，并套用拟命名/摘要。

    纯函数、无 I/O。判定缺失（LLM 失败/跳过）的候选**保守保留**——LLM 层只做
    语义证据，不拥有最终否决权；是否采纳由调用方（人工复核）决定。
    """
    kept: list[EmergingRoleCandidateResult] = []
    for candidate in candidates:
        review = reviews.get(candidate.name)
        if review is None:
            kept.append(candidate)
            continue
        judgement = review.judgement
        if judgement in {"common_role", "heterogeneous_noise"}:
            continue
        if judgement == "emerging":
            kept.append(
                _with_refinements(candidate, review)
            )
        else:  # 未知判定：保守保留
            kept.append(candidate)
    return tuple(kept)


def _with_refinements(
    candidate: EmergingRoleCandidateResult,
    review: EmergingCandidateReview,
) -> EmergingRoleCandidateResult:
    from dataclasses import replace

    name = review.refined_name or candidate.name
    summary = review.refined_summary or candidate.summary
    return replace(candidate, name=name, summary=summary)


__all__ = [
    "CandidateReviewBatch",
    "EmergingCandidateReview",
    "EmergingRoleRefiner",
    "LLMEmergingRoleRefiner",
    "LLM_REFINE_PROMPT_VERSION",
    "SoftSkillBatchResult",
    "SoftSkillVerdict",
    "apply_candidate_reviews",
]

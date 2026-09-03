"""把新颖主题沉淀为一个新兴岗位候选的定义与画像。

候选名称、聚合技能、summary、新颖度/内聚度均为确定性规则聚合，运行结果可复
现；不在此处调用 LLM，便于离线测试。未来如需更自然的岗位定义，可在
``service`` 层以本模块的确定性输出为证据提示 LLM 精修。
"""

from __future__ import annotations

from collections import Counter, defaultdict

from artifex.discovery.cluster import skill_similarity
from artifex.discovery.novelty import cluster_novelty, cluster_required_skills
from artifex.discovery.schema import (
    CandidateSkill,
    EmergingRoleCandidateResult,
    JobListing,
    MemberEvidence,
)


def _top_member_name(members: tuple[JobListing, ...]) -> str:
    """取出现最频繁的岗位名作为候选名；平局取更长更具体的那个。"""
    name_counts = Counter(member.name.strip() for member in members)
    most_common = name_counts.most_common()
    best_name = max(most_common, key=lambda pair: (pair[1], len(pair[0])))[0]
    return best_name


def _field_hint(members: tuple[JobListing, ...]) -> str | None:
    field_counts = Counter(member.field for member in members)
    if not field_counts:
        return None
    return field_counts.most_common(1)[0][0]


# 岗位五要素里职责 / 场景的条数上限，与岗位工具（``agent/tools/jobs.py``）对
# core_responsibilities ≤ 8、application_scenarios ≤ 5 的约束保持一致。
MAX_CANDIDATE_RESPONSIBILITIES = 8
MAX_CANDIDATE_SCENARIOS = 5

_SKILL_REQUIREMENT_TYPES = frozenset({"required", "preferred"})


def _aggregate_skills(
    members: tuple[JobListing, ...],
    *,
    min_members: int,
) -> tuple[CandidateSkill, ...]:
    """按技能聚合权重与覆盖成员数，输出核心技能画像。

    必备 / 加分沿用成员岗位版本上的真实标注：只要有成员把该技能标为 required，
    候选就把它记为必备；只在成员里以 preferred 出现的技能才是候选的加分技能。
    此前按出现频次把低频的必备技能"降级"成加分技能，等于凭空捏造加分集合、
    同时丢掉岗位版本上真实的加分标注。输出先必备后加分，同类内按覆盖成员数、
    平均权重、skill_id 排序，结果确定性可复现。
    """
    weight_sum: dict[str, float] = defaultdict(float)
    count = Counter[str]()
    required_count = Counter[str]()
    ids_by_name: dict[str, str] = {}
    for member in members:
        for skill in member.skills:
            if skill.requirement_type not in _SKILL_REQUIREMENT_TYPES:
                continue
            weight_sum[skill.skill_id] += skill.weight
            count[skill.skill_id] += 1
            if skill.requirement_type == "required":
                required_count[skill.skill_id] += 1
            ids_by_name[skill.skill_id] = skill.name

    skills: list[CandidateSkill] = []
    for skill_id, occurrences in sorted(
        count.items(),
        key=lambda item: (
            0 if required_count[item[0]] else 1,
            -item[1],
            -weight_sum[item[0]],
            item[0],
        ),
    ):
        if occurrences < min_members:
            continue
        skills.append(
            CandidateSkill(
                skill_id=skill_id,
                name=ids_by_name[skill_id],
                requirement_type="required" if required_count[skill_id] else "preferred",
                weight=round(weight_sum[skill_id] / max(occurrences, 1), 4),
                member_count=occurrences,
            )
        )
    return tuple(skills)


def _aggregate_brief(
    members: tuple[JobListing, ...],
    *,
    attribute: str,
    limit: int,
) -> tuple[str, ...]:
    """把成员岗位版本上的职责 / 场景文本聚合成候选的对应要素。

    同一条文本（忽略大小写与空白差异）覆盖的成员越多越靠前；平局按首次出现的
    成员顺序与条目顺序，输出确定性可复现。空白条目丢弃，超过 ``limit`` 截断。
    """
    coverage = Counter[str]()
    first_seen: dict[str, tuple[int, int]] = {}
    display: dict[str, str] = {}
    for member_index, member in enumerate(members):
        seen_in_member: set[str] = set()
        for item_index, raw in enumerate(getattr(member, attribute)):
            text = " ".join(str(raw).split())
            if not text:
                continue
            key = text.casefold()
            if key in seen_in_member:
                continue
            seen_in_member.add(key)
            coverage[key] += 1
            if key not in first_seen:
                first_seen[key] = (member_index, item_index)
                display[key] = text
    ordered = sorted(coverage, key=lambda key: (-coverage[key], first_seen[key]))
    return tuple(display[key] for key in ordered[:limit])


def _summarize(
    name: str,
    members: tuple[JobListing, ...],
    skills: tuple[CandidateSkill, ...],
    novelty: float,
    coherence: float,
) -> str:
    skill_text = "、".join(skill.name for skill in skills[:8]) or "（技能画像待补充）"
    return (
        f"拟新设岗位「{name}」：由 {len(members)} 条新颖岗位概念聚合而来，"
        f"新颖度 {novelty:.2f}、主题内聚度 {coherence:.2f}；核心技能：{skill_text}。"
        "建议结合人工标注入评测集后再决定是否纳入领域字典。"
    )


def define_candidates(
    clusters: tuple[tuple[JobListing, ...], ...],
    *,
    signatures: frozenset[str],
    min_skill_members: int,
    fused_novelties: tuple[float, ...] | None = None,
) -> tuple[EmergingRoleCandidateResult, ...]:
    """为每个新颖分簇生成一个可人工复核的新兴岗位候选。

    ``fused_novelties`` 是筛选阶段计算的融合新颖度（与判新兴的口径一致），
    用于候选排序与展示；不传时退回覆盖先验口径（兼容旧调用方）。
    """
    candidates: list[EmergingRoleCandidateResult] = []
    for index, cluster in enumerate(clusters):
        members = tuple(sorted(cluster, key=lambda item: item.job_id))
        name = _top_member_name(members)
        skills = _aggregate_skills(members, min_members=min_skill_members)
        novelty = (
            fused_novelties[index]
            if fused_novelties is not None and index < len(fused_novelties)
            else cluster_novelty(cluster_required_skills(members), signatures)
        )
        if len(members) > 1:
            pairs = [
                skill_similarity(a, b)
                for i, a in enumerate(members)
                for b in members[i + 1 :]
            ]
            coherence = sum(pairs) / len(pairs)
        else:
            coherence = 1.0
        member_evidence = tuple(
            MemberEvidence(
                job_id=member.job_id,
                job_version_id=member.job_version_id,
                name=member.name,
                field=member.field,
                novelty=round(novelty, 4),
                weight=1.0,
                sort_order=index,
            )
            for index, member in enumerate(members, start=1)
        )
        candidates.append(
            EmergingRoleCandidateResult(
                name=name,
                field_hint=_field_hint(members),
                summary=_summarize(name, members, skills, novelty, coherence),
                novelty=round(novelty, 4),
                coherence=round(coherence, 4),
                members=member_evidence,
                skills=skills,
                core_responsibilities=_aggregate_brief(
                    members,
                    attribute="responsibilities",
                    limit=MAX_CANDIDATE_RESPONSIBILITIES,
                ),
                application_scenarios=_aggregate_brief(
                    members,
                    attribute="application_scenarios",
                    limit=MAX_CANDIDATE_SCENARIOS,
                ),
            )
        )
    return tuple(sorted(candidates, key=lambda c: c.novelty, reverse=True))


__all__ = [
    "MAX_CANDIDATE_RESPONSIBILITIES",
    "MAX_CANDIDATE_SCENARIOS",
    "_aggregate_brief",
    "_aggregate_skills",
    "_field_hint",
    "_summarize",
    "_top_member_name",
    "define_candidates",
]
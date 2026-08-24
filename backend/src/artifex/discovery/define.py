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


def _aggregate_skills(
    members: tuple[JobListing, ...],
    *,
    min_members: int,
) -> tuple[CandidateSkill, ...]:
    """按技能聚合权重与覆盖成员数，输出核心技能画像。"""
    weight_sum: dict[str, float] = defaultdict(float)
    count = Counter[str]()
    ids_by_name: dict[str, str] = {}
    for member in members:
        for skill in member.skills:
            if skill.requirement_type != "required":
                continue
            weight_sum[skill.skill_id] += skill.weight
            count[skill.skill_id] += 1
            ids_by_name[skill.skill_id] = skill.name

    skills: list[CandidateSkill] = []
    required_threshold = len(members) // 2 + 1
    for skill_id, occurrences in sorted(
        count.items(), key=lambda item: (-item[1], -weight_sum[item[0]])
    ):
        if occurrences < min_members:
            continue
        skills.append(
            CandidateSkill(
                skill_id=skill_id,
                name=ids_by_name[skill_id],
                requirement_type="required" if occurrences >= required_threshold else "preferred",
                weight=round(weight_sum[skill_id] / max(occurrences, 1), 4),
                member_count=occurrences,
            )
        )
    return tuple(skills)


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
            )
        )
    return tuple(sorted(candidates, key=lambda c: c.novelty, reverse=True))


__all__ = [
    "_aggregate_skills",
    "_field_hint",
    "_summarize",
    "_top_member_name",
    "define_candidates",
]
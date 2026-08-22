"""新兴岗位发现效果评测。

针对路线图 "评测新兴岗位发现效果"：建立可重复的人工标注评测集（golden），
输出覆盖度、精确率、粒度与稳定性四类指标。

- 精确率（precision）：候选簇中"确认确实新兴"的成员占比，衡量误报率。
- 召回/覆盖（coverage）：golden 中确认为新兴的成员被任一候选簇覆盖的比例。
- 粒度一致性（coherence）：候选簇内平均两两技能相似度，衡量是否过度切分。
- 稳定性（stability）：不同阈值下两次运行簇划分的重叠度（Jaccard），衡量
  对超参数是否鲁棒。

Golden 约定：``mapping[job_id] -> True/False`` 表示该岗位是否被人工判定为
"新兴/尚未标准化"。指标全部为纯函数，便于离线评测与单测。
"""

from __future__ import annotations

from collections.abc import Mapping

from artifex.discovery.schema import EmergingRoleCandidateResult


def member_precision(
    candidates: tuple[EmergingRoleCandidateResult, ...],
    golden: Mapping[str, bool],
) -> float:
    """候选囊括的全部成员中，golden 判为新兴的占比。"""
    total = 0
    hits = 0
    for candidate in candidates:
        for member in candidate.members:
            total += 1
            if golden.get(member.job_id, False):
                hits += 1
    if total == 0:
        return 0.0
    return hits / total


def coverage(
    candidates: tuple[EmergingRoleCandidateResult, ...],
    golden: Mapping[str, bool],
) -> float:
    """golden 中的新兴成员被候选簇覆盖的比例（召回）。"""
    covered = set()
    for candidate in candidates:
        covered.update(member.job_id for member in candidate.members)
    true_emerging = {job_id for job_id, emerging in golden.items() if emerging}
    if not true_emerging:
        return 0.0
    return len(covered & true_emerging) / len(true_emerging)


def mean_intra_coherence(
    candidates: tuple[EmergingRoleCandidateResult, ...],
) -> float:
    """候选簇内聚度均值（来源于定义时的确定性内聚度）。"""
    if not candidates:
        return 0.0
    return sum(candidate.coherence for candidate in candidates) / len(candidates)


def stability(
    baseline: tuple[EmergingRoleCandidateResult, ...],
    second: tuple[EmergingRoleCandidateResult, ...],
) -> float:
    """两次分析覆盖成员集合的 Jaccard 重叠，衡量对阈值/输入的鲁棒性。"""

    def member_set(candidates: tuple[EmergingRoleCandidateResult, ...]) -> frozenset[str]:
        return frozenset(
            member.job_id for candidate in candidates for member in candidate.members
        )

    base = member_set(baseline)
    subs = member_set(second)
    if not base and not subs:
        return 1.0
    union = base | subs
    if not union:
        return 1.0
    return len(base & subs) / len(union)


__all__ = [
    "coverage",
    "mean_intra_coherence",
    "member_precision",
    "stability",
]
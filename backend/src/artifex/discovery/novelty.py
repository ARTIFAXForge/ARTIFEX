"""新兴岗位发现的新颖度评估（信号一：与"既有领域典型画像"的覆盖度）。

设计要点：仅靠语料内部的 Jaccard 会产生"对称陷阱"——无论是移除既有岗位还是
新兴岗位，另一方都会被误判为新颖。因此引入**频次先验**：一个已发布领域的"典型
画像"由该领域*出现频次达到一定占比*的必需技能构成（多数派技能）；一个新兴主题
之所以"新"，是其技能画像很少被任何既有领域的典型画像所覆盖。

新颖度在**主题（簇）**级别计算：先按技能/标题相似度把语料聚成主题，再衡量
该主题的必需技能并集被"领域典型画像并集"覆盖的比例。实现均为纯函数，不含 I/O。
"""

from __future__ import annotations

import math
from collections import Counter

from artifex.discovery.schema import JobListing


def build_field_profiles(
    listings: tuple[JobListing, ...],
) -> dict[str, Counter[str]]:
    """按领域聚合必需技能，返回 领域 -> 技能计数。"""
    counter_by_field: dict[str, Counter[str]] = {}
    size_by_field: dict[str, int] = {}
    for listing in listings:
        counter_by_field.setdefault(listing.field, Counter()).update(
            listing.required_skill_ids()
        )
        size_by_field[listing.field] = size_by_field.get(listing.field, 0) + 1
    return counter_by_field


def build_field_signatures(
    listings: tuple[JobListing, ...],
    *,
    signature_share: float,
) -> frozenset[str]:
    """每领域的典型技能 = 出现频次占比 >= signature_share 的必需技能，取并集。"""
    counter_by_field = build_field_profiles(listings)
    size_by_field: Counter[str] = Counter()
    for listing in listings:
        size_by_field[listing.field] += 1

    signatures: set[str] = set()
    for field, counter in counter_by_field.items():
        field_size = size_by_field[field]
        if field_size <= 0:
            continue
        min_count = max(2, math.ceil(signature_share * field_size))
        signatures.update(skill for skill, count in counter.items() if count >= min_count)
    return frozenset(signatures)


def cluster_required_skills(
    members: tuple[JobListing, ...],
) -> frozenset[str]:
    """主题成员必需技能的并集（去重）。"""
    union: set[str] = set()
    for member in members:
        union.update(member.required_skill_ids())
    return frozenset(union)


def cluster_novelty(
    required_skills: frozenset[str],
    signatures: frozenset[str],
) -> float:
    """主题新颖度 = 1 - 必需技能被领域典型画像覆盖的比例。

    无技能画像或主题无必需技能时返回 1.0（缺少先验 = 报告潜在新兴），保持保守。
    """
    if not required_skills:
        return 1.0
    covered = len(required_skills & signatures) / len(required_skills)
    return 1.0 - covered


def screen_novel_clusters(
    clusters: tuple[tuple[JobListing, ...], ...],
    signatures: frozenset[str],
    *,
    novelty_threshold: float,
    min_cluster_members: int,
) -> tuple[tuple[JobListing, ...], ...]:
    """按新颖度阈值与最小成员数筛出新兴主题。"""
    kept: list[tuple[JobListing, ...]] = []
    for cluster in clusters:
        if len(cluster) < min_cluster_members:
            continue
        novelty = cluster_novelty(cluster_required_skills(cluster), signatures)
        if novelty >= novelty_threshold:
            kept.append(cluster)
    return tuple(kept)


def build_pairwise_cooccurrence(
    listings: tuple[JobListing, ...],
) -> dict[frozenset[str], int]:
    """统计整个语料中"必需技能对"的共现次数（按单条岗位逐条累加）。

    组合新颖（协同信号）的数据基础：某个技能组合（技能对）在语料中出现的次数越少，
    越说明该组合是"新组合"。对应评估报告中的 M-组合新颖方向，归因于 OECD/JSA 技能
    关系网络、SkiLLens(EACL 2026) 实体系、Pimentel et al.(2014) 组合新颖。此处为可
    离线复现的确定性实现。

    **口径说明（务必与 :func:`cluster_pair_novelty` 配套理解）**：按**单条岗位**逐条
    累加——一个技能对只要在 ≥ ``established_threshold`` 条**岗位**中共现即视为"已确立"。
    这与评测脚本 ``m_pair_novelty`` 的"按主题去重"口径**不同**：生产端聚类会把相似岗位
    并入同一大主题，若按主题去重，一个大主题内的常见技能对会被误判为"新"，因此本实现
    采用按岗位条数的更稳健口径；代价是"同一新兴主题内多条高度相似岗位共享的新组合"
    更可能被更快视为已确立（更保守、漏检多一点，但几乎不误报），属有意的权衡而非缺陷。
    """
    cooccurrence: dict[frozenset[str], int] = {}
    for listing in listings:
        skills = sorted(listing.required_skill_ids())
        for i in range(len(skills)):
            for j in range(i + 1, len(skills)):
                pair = frozenset((skills[i], skills[j]))
                cooccurrence[pair] = cooccurrence.get(pair, 0) + 1
    return cooccurrence


def _theme_pairs(members: tuple[JobListing, ...]) -> frozenset[frozenset[str]]:
    """一个主题内部"去重必需技能对"集合（组合新颖判定的最小单元）。"""
    skills = sorted(cluster_required_skills(members))
    pairs: set[frozenset[str]] = set()
    for i in range(len(skills)):
        for j in range(i + 1, len(skills)):
            pairs.add(frozenset((skills[i], skills[j])))
    return frozenset(pairs)


def cluster_pair_novelty(
    members: tuple[JobListing, ...],
    cooccurrence: dict[frozenset[str], int],
    *,
    established_threshold: int = 2,
) -> float:
    """主题组合新颖度 = 主题内技能对中，未被"确立"的比例。

    判定口径与评测方向 ``m_pair_novelty`` 同源（见 :func:`build_pairwise_cooccurrence`
    的口径说明）：技能对在语料中出现的**岗位条数** ≥ ``established_threshold``（默认 2）
    即视为"已确立组合"，条数不足视为"新组合"。对"用常见词重新组合出新角色"的深藏新兴
    有强判别力，补足纯覆盖先验的盲区。阈值越高越保守（更少主题被判新）。
    """
    if established_threshold < 1:
        raise ValueError("established_threshold 必须 >= 1")
    pairs_in_theme = _theme_pairs(members)
    if not pairs_in_theme:
        return 0.0
    novel = sum(
        1
        for pair in pairs_in_theme
        if cooccurrence.get(pair, 0) < established_threshold
    )
    return novel / len(pairs_in_theme)


def combined_novelty(
    coverage_novelty: float,
    pair_novelty: float,
    *,
    weight: float,
) -> float:
    """融合覆盖先验新颖度与组合新颖度。

    - coverage_novelty：与领域典型画像的覆盖差异（现实现）；
    - pair_novelty：技能组合的相对新颖（补"常见词新组合"盲区）；
    - weight：pair_novelty 的权重；weight=0 退化为纯覆盖先验，weight=1 退化为纯组合新颖。
    """
    if weight <= 0:
        return coverage_novelty
    if weight >= 1:
        return pair_novelty
    return (1.0 - weight) * coverage_novelty + weight * pair_novelty


__all__ = [
    "build_field_profiles",
    "build_field_signatures",
    "build_pairwise_cooccurrence",
    "cluster_novelty",
    "cluster_pair_novelty",
    "cluster_required_skills",
    "combined_novelty",
    "screen_novel_clusters",
]
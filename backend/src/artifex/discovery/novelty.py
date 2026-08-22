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


__all__ = [
    "build_field_profiles",
    "build_field_signatures",
    "cluster_novelty",
    "cluster_required_skills",
    "screen_novel_clusters",
]
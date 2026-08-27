"""把新颖岗位聚类成新兴岗位候选主题。

采用确定性的**完全连接（complete-linkage）贪心聚类**：

- 连接条件为乘法门控 ``skill_similarity × (1 + title_ratio × title_similarity)``：
  标题相似只能在技能本身就相似时**增强**置信度，不能在技能毫不相干时单独把两个
  岗位连起来（旧实现 ``max()`` 的 OR 语义会让"前端/后端工程师"这类仅标题相近的
  常规岗位连边，是过度合并的主要来源之一）。
- 合并两个簇要求**跨簇任意两成员**的相似度都达到阈值（完全连接），从根上阻断
  "A~B、B~C 相似但 A~C 不相似"的单连接（single-linkage）链式合并。
- 全流程确定性（同分边按索引序处理），离线结果可复现，不依赖随机聚类库。
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from difflib import SequenceMatcher
from itertools import combinations
from typing import AbstractSet

from artifex.discovery.schema import JobListing


_EXACT_PAIR_LIMIT = 512
_MAX_PAIR_CANDIDATES = 128
_PAIR_POOL_MULTIPLIER = 4


def skill_similarity(a: JobListing, b: JobListing) -> float:
    """两个岗位必需技能集合的加权 Jaccard 相似度。

    权重 = 技能在岗位必需项中的 weight；只对比必需技能，避免偏软技能干扰。
    """
    set_a = a.required_skill_ids()
    set_b = b.required_skill_ids()
    if not set_a and not set_b:
        return 0.0
    overlap = 0.0
    for skill_id in set_a & set_b:
        overlap += a.required_weight(skill_id) + b.required_weight(skill_id)
    union = 0.0
    for skill_id in set_a | set_b:
        union += a.required_weight(skill_id) + b.required_weight(skill_id)
    if union <= 0:
        return 0.0
    return overlap / union


def title_similarity(a: JobListing, b: JobListing) -> float:
    """归一化岗位名的编辑相似度。"""
    return SequenceMatcher(
        None,
        a.name.strip().lower(),
        b.name.strip().lower(),
    ).ratio()


def cluster_similarity(a: JobListing, b: JobListing, *, title_ratio: float) -> float:
    """综合相似度：技能相似度为主，标题相似度做乘法增强（门控）。

    旧实现 ``max(skill, title_ratio * title)`` 的 OR 语义等价于"任一路过线即连边"，
    门槛被实质降低且标题路可完全豁免技能证据；改为乘法门控后标题只能放大已有的
    技能相似度：技能毫不相干时综合相似度恒为 0，绝不会连边。

    性能：技能无交集的对直接返回 0.0（跳过标题编辑距离计算）——语料中大多数
    岗位对技能不相交，标题 SequenceMatcher 是全对计算的主要开销。
    """
    if not (a.required_skill_ids() & b.required_skill_ids()):
        return 0.0
    return skill_similarity(a, b) * (1.0 + title_ratio * title_similarity(a, b))


def cluster_listings(
    listings: tuple[JobListing, ...],
    *,
    min_pair_similarity: float,
    title_ratio: float,
    semantic_candidate_pairs: AbstractSet[tuple[str, str]] | None = None,
) -> tuple[tuple[JobListing, ...], ...]:
    """完全连接贪心聚类：把全部岗位聚成"两两相似度都达阈值"的主题。

    算法（确定性）：
    1. 预计算全部岗位对的相似度，筛出达到 ``min_pair_similarity`` 的边，按
       (相似度降序, 索引升序) 排序；
    2. 依次处理每条边：若两端点分属不同簇，且**跨簇任意两成员**相似度都达到
       阈值（完全连接），才合并两簇；否则放弃该边；
    3. 最终每个簇内任意两成员的相似度都 >= 阈值，链式合并被结构性阻断。

    不过滤成员数（是否保留由新颖度筛选决定），保证每个主题都可被后续打分。
    """
    items = list(listings)
    if not items:
        return ()
    n = len(items)

    sim: dict[tuple[int, int], float] = {}
    edges: list[tuple[float, int, int]] = []
    for i, j in _candidate_pairs(items, semantic_candidate_pairs):
        value = cluster_similarity(items[i], items[j], title_ratio=title_ratio)
        sim[(i, j)] = value
        if value >= min_pair_similarity:
            edges.append((value, i, j))
    edges.sort(key=lambda edge: (-edge[0], edge[1], edge[2]))

    cluster_of = list(range(n))  # 成员 -> 簇代表（代表 = 簇内最小索引）
    members: dict[int, list[int]] = {i: [i] for i in range(n)}

    for _value, i, j in edges:
        a, b = cluster_of[i], cluster_of[j]
        if a == b:
            continue
        # 完全连接检查：跨簇任意两成员都必须达到阈值
        if any(
            sim.get((min(x, y), max(x, y)), 0.0) < min_pair_similarity
            for x in members[a]
            for y in members[b]
        ):
            continue
        if a > b:
            a, b = b, a
        for x in members[b]:
            cluster_of[x] = a
        members[a].extend(members[b])
        del members[b]

    clusters = [
        tuple(items[x] for x in sorted(rep_members))
        for rep_members in members.values()
    ]
    return tuple(
        sorted(
            clusters,
            key=lambda cluster: min(member.job_id for member in cluster),
        )
    )


def _candidate_pairs(
    items: list[JobListing],
    semantic_candidate_pairs: AbstractSet[tuple[str, str]] | None = None,
) -> tuple[tuple[int, int], ...]:
    """Return exact pairs for small corpora and bounded skill-blocked pairs at scale."""

    if len(items) <= _EXACT_PAIR_LIMIT:
        return tuple(combinations(range(len(items)), 2))

    skill_sets = [item.required_skill_ids() for item in items]
    buckets: dict[str, list[int]] = defaultdict(list)
    for index, skill_ids in enumerate(skill_sets):
        for skill_id in skill_ids:
            buckets[skill_id].append(index)

    pairs: set[tuple[int, int]] = set()
    index_by_job_id = {item.job_id: index for index, item in enumerate(items)}
    for left_job_id, right_job_id in semantic_candidate_pairs or ():
        left_index = index_by_job_id.get(left_job_id)
        right_index = index_by_job_id.get(right_job_id)
        if left_index is None or right_index is None or left_index == right_index:
            continue
        pairs.add(tuple(sorted((left_index, right_index))))
    pool_limit = _MAX_PAIR_CANDIDATES * _PAIR_POOL_MULTIPLIER
    for left_index, skill_ids in enumerate(skill_sets):
        pool: set[int] = set()
        ordered_skills = sorted(skill_ids, key=lambda value: (len(buckets[value]), value))
        for skill_id in ordered_skills:
            bucket = buckets[skill_id]
            start = bisect_right(bucket, left_index)
            remaining = len(bucket) - start
            budget = pool_limit - len(pool)
            if remaining <= 0 or budget <= 0:
                continue
            step = max(1, (remaining + budget - 1) // budget)
            for position in range(start, len(bucket), step):
                pool.add(bucket[position])
                if len(pool) >= pool_limit:
                    break
            if len(pool) >= pool_limit:
                break
        ranked = sorted(
            pool,
            key=lambda right_index: (
                -len(skill_ids & skill_sets[right_index]),
                items[right_index].job_id,
                right_index,
            ),
        )[:_MAX_PAIR_CANDIDATES]
        pairs.update((left_index, right_index) for right_index in ranked)
    return tuple(sorted(pairs))


__all__ = [
    "cluster_listings",
    "cluster_similarity",
    "skill_similarity",
    "title_similarity",
]

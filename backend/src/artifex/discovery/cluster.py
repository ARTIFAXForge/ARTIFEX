"""把新颖岗位聚类成新兴岗位候选主题。

采用确定性的连通分量（union-find）对技能画像 / 标题相似度超过阈值的岗位建立
连接，保证离线结果可复现；不依赖任何非确定性聚类库或随机种子。
"""

from __future__ import annotations

from difflib import SequenceMatcher

from artifex.discovery.schema import JobListing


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
    """综合相似度：技能相似度为主，标题相似度加权。"""
    return max(
        skill_similarity(a, b),
        title_ratio * title_similarity(a, b),
    )


class _UnionFind:
    """路径压缩 + 按秩合并的最小并查集。"""

    def __init__(self, size: int) -> None:
        self._parent = list(range(size))
        self._rank = [0] * size

    def find(self, x: int) -> int:
        while self._parent[x] != x:
            self._parent[x] = self._parent[self._parent[x]]
            x = self._parent[x]
        return x

    def union(self, x: int, y: int) -> None:
        root_x, root_y = self.find(x), self.find(y)
        if root_x == root_y:
            return
        if self._rank[root_x] < self._rank[root_y]:
            self._parent[root_x] = root_y
        elif self._rank[root_x] > self._rank[root_y]:
            self._parent[root_y] = root_x
        else:
            self._parent[root_y] = root_x
            self._rank[root_x] += 1


def cluster_listings(
    listings: tuple[JobListing, ...],
    *,
    min_pair_similarity: float,
    title_ratio: float,
) -> tuple[tuple[JobListing, ...], ...]:
    """按综合相似度连通分量，把全部岗位聚成主题。

    不过滤成员数（是否保留由新颖度筛选决定），保证每个主题都可被后续打分。
    """
    items = list(listings)
    if not items:
        return ()
    union_find = _UnionFind(len(items))
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if (
                cluster_similarity(items[i], items[j], title_ratio=title_ratio)
                >= min_pair_similarity
            ):
                union_find.union(i, j)

    groups: dict[int, list[JobListing]] = {}
    for index, item in enumerate(items):
        groups.setdefault(union_find.find(index), []).append(item)
    clusters = [tuple(group) for group in groups.values()]
    return tuple(
        sorted(
            clusters,
            key=lambda cluster: min(member.job_id for member in cluster),
        )
    )


__all__ = [
    "cluster_listings",
    "cluster_similarity",
    "skill_similarity",
    "title_similarity",
]
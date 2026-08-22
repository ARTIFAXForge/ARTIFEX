"""新兴岗位发现的纯编排：聚类主题 -> 领域典型画像覆盖度新颖度筛选 -> 候选定义。

所有步骤均无 I/O、可复现，便于离线单测与评测；DB 读写由
:class:`artifex.discovery.service.EmergingRoleService` 承担。
"""

from __future__ import annotations

from artifex.discovery.cluster import cluster_listings
from artifex.discovery.define import define_candidates
from artifex.discovery.novelty import (
    build_field_signatures,
    build_pairwise_cooccurrence,
    cluster_novelty,
    cluster_pair_novelty,
    cluster_required_skills,
    combined_novelty,
)
from artifex.discovery.schema import (
    DiscoveryAnalysisResult,
    EmergingRoleCandidateResult,
    JobListing,
)


ANALYSIS_VERSION = "emerging-role-discovery/1.2"
DEFAULT_NOVELTY_THRESHOLD = 0.5
DEFAULT_SIGNATURE_SHARE = 0.4
DEFAULT_MIN_PAIR_SIMILARITY = 0.2
DEFAULT_TITLE_RATIO = 0.35
DEFAULT_MIN_CLUSTER_MEMBERS = 1
DEFAULT_MIN_SKILL_MEMBERS = 1
DEFAULT_PAIR_NOVELTY_WEIGHT = 0.5


def run_discovery(
    listings: tuple[JobListing, ...],
    *,
    novelty_threshold: float = DEFAULT_NOVELTY_THRESHOLD,
    signature_share: float = DEFAULT_SIGNATURE_SHARE,
    min_pair_similarity: float = DEFAULT_MIN_PAIR_SIMILARITY,
    title_ratio: float = DEFAULT_TITLE_RATIO,
    min_cluster_members: int = DEFAULT_MIN_CLUSTER_MEMBERS,
    min_skill_members: int = DEFAULT_MIN_SKILL_MEMBERS,
    pair_novelty_weight: float = DEFAULT_PAIR_NOVELTY_WEIGHT,
) -> DiscoveryAnalysisResult:
    """对岗位概念语料执行一轮新兴岗位发现，返回分析结果与指标。

    ``pair_novelty_weight`` 控制"组合新颖"信号（技能对共现）的权重：把它与
    领域画像覆盖先验做加权融合，用于识别"用常见技能重新组合"的新兴角色（该盲区
    为覆盖先验单独无法覆盖）。
    """
    clusters = cluster_listings(
        listings,
        min_pair_similarity=min_pair_similarity,
        title_ratio=title_ratio,
    )
    signatures = build_field_signatures(listings, signature_share=signature_share)
    cooccurrence = build_pairwise_cooccurrence(listings)
    novel_clusters = _screen_novel_clusters_fused(
        clusters,
        signatures,
        cooccurrence,
        novelty_threshold=novelty_threshold,
        min_cluster_members=min_cluster_members,
        pair_novelty_weight=pair_novelty_weight,
    )
    candidates: tuple[EmergingRoleCandidateResult, ...] = define_candidates(
        novel_clusters,
        signatures=signatures,
        min_skill_members=min_skill_members,
    )
    return DiscoveryAnalysisResult(
        analysis_version=ANALYSIS_VERSION,
        novelty_threshold=novelty_threshold,
        min_cluster_members=min_cluster_members,
        listed_count=len(listings),
        novel_count=sum(len(cluster) for cluster in novel_clusters),
        cluster_count=len(novel_clusters),
        candidates=candidates,
    )


def _screen_novel_clusters_fused(
    clusters: tuple[tuple[JobListing, ...], ...],
    signatures: frozenset[str],
    cooccurrence: dict[frozenset[str], int],
    *,
    novelty_threshold: float,
    min_cluster_members: int,
    pair_novelty_weight: float,
) -> tuple[tuple[JobListing, ...], ...]:
    """按融合新颖度（覆盖先验 + 组合新颖）与最小成员数筛出新兴主题。

    组合新颖采用与 :func:`build_pairwise_cooccurrence` / :func:`cluster_pair_novelty`
    一致的**按岗位条数**口径：某技能对累计出现在 ≥ ``established_threshold`` 条岗位
    即视为"已确立组合"。该口径比"按主题去重"在成簇的大主题上更稳健（避免大主题内常见
    技能对被误判为新），代价是同一新兴主题内多条高度相似岗位共享的新组合会更快被视为
    已确立（更保守、几乎不误报）——详见 novelty 模块的权衡说明。
    """
    kept: list[tuple[JobListing, ...]] = []
    for cluster in clusters:
        if len(cluster) < min_cluster_members:
            continue
        coverage = cluster_novelty(cluster_required_skills(cluster), signatures)
        pair = cluster_pair_novelty(cluster, cooccurrence)
        novelty = combined_novelty(
            coverage,
            pair,
            weight=pair_novelty_weight,
        )
        if novelty >= novelty_threshold:
            kept.append(cluster)
    return tuple(kept)


def total_candidate_members(analysis: DiscoveryAnalysisResult) -> int:
    """全部候选覆盖的成员岗位总数（用于覆盖率分母 / 指标）。"""
    return sum(len(candidate.members) for candidate in analysis.candidates)


__all__ = [
    "ANALYSIS_VERSION",
    "DEFAULT_MIN_CLUSTER_MEMBERS",
    "DEFAULT_MIN_PAIR_SIMILARITY",
    "DEFAULT_MIN_SKILL_MEMBERS",
    "DEFAULT_NOVELTY_THRESHOLD",
    "DEFAULT_PAIR_NOVELTY_WEIGHT",
    "DEFAULT_SIGNATURE_SHARE",
    "DEFAULT_TITLE_RATIO",
    "run_discovery",
    "total_candidate_members",
]
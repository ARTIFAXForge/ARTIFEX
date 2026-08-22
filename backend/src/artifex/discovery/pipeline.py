"""新兴岗位发现的纯编排：聚类主题 -> 领域典型画像覆盖度新颖度筛选 -> 候选定义。

所有步骤均无 I/O、可复现，便于离线单测与评测；DB 读写由
:class:`artifex.discovery.service.EmergingRoleService` 承担。
"""

from __future__ import annotations

from artifex.discovery.cluster import cluster_listings
from artifex.discovery.define import define_candidates
from artifex.discovery.novelty import build_field_signatures, screen_novel_clusters
from artifex.discovery.schema import (
    DiscoveryAnalysisResult,
    EmergingRoleCandidateResult,
    JobListing,
)


ANALYSIS_VERSION = "emerging-role-discovery/1.1"
DEFAULT_NOVELTY_THRESHOLD = 0.5
DEFAULT_SIGNATURE_SHARE = 0.4
DEFAULT_MIN_PAIR_SIMILARITY = 0.2
DEFAULT_TITLE_RATIO = 0.35
DEFAULT_MIN_CLUSTER_MEMBERS = 1
DEFAULT_MIN_SKILL_MEMBERS = 1


def run_discovery(
    listings: tuple[JobListing, ...],
    *,
    novelty_threshold: float = DEFAULT_NOVELTY_THRESHOLD,
    signature_share: float = DEFAULT_SIGNATURE_SHARE,
    min_pair_similarity: float = DEFAULT_MIN_PAIR_SIMILARITY,
    title_ratio: float = DEFAULT_TITLE_RATIO,
    min_cluster_members: int = DEFAULT_MIN_CLUSTER_MEMBERS,
    min_skill_members: int = DEFAULT_MIN_SKILL_MEMBERS,
) -> DiscoveryAnalysisResult:
    """对岗位概念语料执行一轮新兴岗位发现，返回分析结果与指标。"""
    clusters = cluster_listings(
        listings,
        min_pair_similarity=min_pair_similarity,
        title_ratio=title_ratio,
    )
    signatures = build_field_signatures(listings, signature_share=signature_share)
    novel_clusters = screen_novel_clusters(
        clusters,
        signatures,
        novelty_threshold=novelty_threshold,
        min_cluster_members=min_cluster_members,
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


def total_candidate_members(analysis: DiscoveryAnalysisResult) -> int:
    """全部候选覆盖的成员岗位总数（用于覆盖率分母 / 指标）。"""
    return sum(len(candidate.members) for candidate in analysis.candidates)


__all__ = [
    "ANALYSIS_VERSION",
    "DEFAULT_MIN_CLUSTER_MEMBERS",
    "DEFAULT_MIN_PAIR_SIMILARITY",
    "DEFAULT_MIN_SKILL_MEMBERS",
    "DEFAULT_NOVELTY_THRESHOLD",
    "DEFAULT_SIGNATURE_SHARE",
    "DEFAULT_TITLE_RATIO",
    "run_discovery",
    "total_candidate_members",
]
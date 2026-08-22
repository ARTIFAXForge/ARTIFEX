"""新兴岗位发现的纯编排：聚类主题 -> 领域典型画像覆盖度新颖度筛选 -> 候选定义。

所有步骤均无 I/O、可复现，便于离线单测与评测；DB 读写由
:class:`artifex.discovery.service.EmergingRoleService` 承担。
"""

from __future__ import annotations

from artifex.discovery.cluster import cluster_listings
from artifex.discovery.define import define_candidates
from artifex.discovery.novelty import (
    build_field_signature_map,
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


ANALYSIS_VERSION = "emerging-role-discovery/1.3"
# 新颖度阈值：max(覆盖新颖, 组合新颖) >= 0.65 判新兴。0.5 时"2 成员碎片撞车
# 1 个长尾技能"即可凑出 pair=0.5 恰好过线（碎片误报）；真新兴的 max 信号
# 通常 >= 0.67（跨领域新组合）或含全新技能（覆盖信号高），0.65 有足够富余。
DEFAULT_NOVELTY_THRESHOLD = 0.65
# 领域画像门槛：技能在领域内出现占比达到该值即入画像。0.4 对真实语料过严
# （主题核心技能通常只占领域 20-30%），画像过小会让常规主题的覆盖新颖度虚高；
# 0.15 兼顾"多主题常规技能入画像"与"仅 2-3 条出现的新兴技能不入画像"。
DEFAULT_SIGNATURE_SHARE = 0.15
# 聚类门槛：加权 Jaccard（乘法标题门控后）低于 0.35 的岗位对不足以并簇。
# 旧值 0.2 意味着"两个各 5 技能的岗位仅共享 1 个技能"即连边，是链式合并根源。
DEFAULT_MIN_PAIR_SIMILARITY = 0.35
DEFAULT_TITLE_RATIO = 0.35
# 粗细分层聚类的细化门槛：母簇（粗聚类 0.35）自身不过新颖线时，才在簇内用
# 更高门槛细化——被常规簇吞并、分数被稀释的新兴子簇由此重新独立出来单独评分。
# 母簇自身过线则不细化（渐进演化的新兴主题成员相似度天然 < 1.0，强制细化会
# 把它们拆散而漏检）。细化门槛须显著高于粗门槛以完成"常规/新兴"分离，但过高
# 会切碎渐进新兴：0.65 是评测验证的平衡点。
DEFAULT_REFINE_SIMILARITY = 0.65
# 市场萌芽证据：至少 2 家相似岗位同时在招才构成"新岗位正在出现"的信号，
# 单条岗位（哪怕技能很新）不构成市场证据，只算噪声。
DEFAULT_MIN_CLUSTER_MEMBERS = 2
# 成熟规模上限：超过该规模的簇是已成熟的常规主题（应由领域字典收录），
# 不属于"新兴发现"的范畴；把大簇继续判新会放大误报。
DEFAULT_MAX_CLUSTER_MEMBERS = 5
DEFAULT_MIN_SKILL_MEMBERS = 1
DEFAULT_PAIR_NOVELTY_WEIGHT = 0.5


def run_discovery(
    listings: tuple[JobListing, ...],
    *,
    novelty_threshold: float = DEFAULT_NOVELTY_THRESHOLD,
    signature_share: float = DEFAULT_SIGNATURE_SHARE,
    min_pair_similarity: float = DEFAULT_MIN_PAIR_SIMILARITY,
    title_ratio: float = DEFAULT_TITLE_RATIO,
    refine_similarity: float = DEFAULT_REFINE_SIMILARITY,
    min_cluster_members: int = DEFAULT_MIN_CLUSTER_MEMBERS,
    max_cluster_members: int = DEFAULT_MAX_CLUSTER_MEMBERS,
    min_skill_members: int = DEFAULT_MIN_SKILL_MEMBERS,
    pair_novelty_weight: float = DEFAULT_PAIR_NOVELTY_WEIGHT,
) -> DiscoveryAnalysisResult:
    """对岗位概念语料执行一轮新兴岗位发现，返回分析结果与指标。

    ``pair_novelty_weight`` 控制"组合新颖"信号（技能对共现）的参与方式：
    与领域画像覆盖先验做 **max 融合**（互补信号取强，避免线性加权把弱信号
    稀释成系统性漏检），用于识别"用常见技能重新组合"的新兴角色（该盲区
    为覆盖先验单独无法覆盖）。weight 仅作退化开关：<=0 纯覆盖先验，
    >=1 纯组合信号。
    """
    coarse_clusters = cluster_listings(
        listings,
        min_pair_similarity=min_pair_similarity,
        title_ratio=title_ratio,
    )
    signatures = build_field_signatures(listings, signature_share=signature_share)
    signature_map = build_field_signature_map(listings, signature_share=signature_share)
    cooccurrence = build_pairwise_cooccurrence(listings)
    novel_clusters, fused_scores = _screen_novel_clusters_fused(
        coarse_clusters,
        signatures,
        signature_map,
        cooccurrence,
        novelty_threshold=novelty_threshold,
        min_cluster_members=min_cluster_members,
        max_cluster_members=max_cluster_members,
        pair_novelty_weight=pair_novelty_weight,
        refine_similarity=refine_similarity,
        title_ratio=title_ratio,
    )
    candidates: tuple[EmergingRoleCandidateResult, ...] = define_candidates(
        novel_clusters,
        signatures=signatures,
        min_skill_members=min_skill_members,
        fused_novelties=fused_scores,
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
    coarse_clusters: tuple[tuple[JobListing, ...], ...],
    signatures: frozenset[str],
    signature_map: dict[str, frozenset[str]],
    cooccurrence: dict[frozenset[str], int],
    *,
    novelty_threshold: float,
    min_cluster_members: int,
    max_cluster_members: int,
    pair_novelty_weight: float,
    refine_similarity: float,
    title_ratio: float,
) -> tuple[tuple[tuple[JobListing, ...], ...], tuple[float, ...]]:
    """按融合新颖度（覆盖先验 + 组合新颖）与成员数区间筛出新兴主题。

    **条件粗细分层**：母簇自身过线（规模与新颖度都达标）则直接作为候选，不做
    细化——渐进演化的新兴主题成员相似度天然低于 1.0，强制细化会把它们拆散而
    漏检；母簇不过线时才在簇内用更高门槛（``refine_similarity``）细化，把被
    常规簇吞并、分数被稀释的新兴子簇重新分离出来单独评分。

    组合新颖采用对级多数派 + 领域画像对先验 + leave-one-out 外部共现口径（见
    :func:`artifex.discovery.novelty.cluster_pair_novelty`）。成员数区间
    ``[min_cluster_members, max_cluster_members]`` 编码"市场萌芽规模"先验：
    过小无市场证据、过大已是成熟主题。

    返回 (新颖簇, 融合新颖度)，后者与簇一一对应，供候选定义展示同口径分数。
    """

    def _fused(cluster: tuple[JobListing, ...]) -> float:
        coverage = cluster_novelty(cluster_required_skills(cluster), signatures)
        pair = cluster_pair_novelty(cluster, cooccurrence, signature_map=signature_map)
        return combined_novelty(coverage, pair, weight=pair_novelty_weight)

    kept: list[tuple[JobListing, ...]] = []
    scores: list[float] = []
    for cluster in coarse_clusters:
        if not (min_cluster_members <= len(cluster) <= max_cluster_members):
            # 规模外的簇（过小无市场证据 / 过大已是成熟主题）：细化后仍可能藏有
            # 规模达标的新兴子簇（如被大常规簇吞并的新兴），交给 refine 分支处理
            sub_clusters = _refine(cluster, refine_similarity, title_ratio)
        else:
            fused = _fused(cluster)
            if fused >= novelty_threshold:
                kept.append(cluster)
                scores.append(fused)
                continue
            sub_clusters = _refine(cluster, refine_similarity, title_ratio)
        for sub in sub_clusters:
            if not (min_cluster_members <= len(sub) <= max_cluster_members):
                continue
            fused = _fused(sub)
            if fused >= novelty_threshold:
                kept.append(sub)
                scores.append(fused)
    return tuple(kept), tuple(scores)


def _refine(
    cluster: tuple[JobListing, ...],
    refine_similarity: float,
    title_ratio: float,
) -> tuple[tuple[JobListing, ...], ...]:
    """簇内用更高门槛细化（簇太小则原样返回）。"""
    if len(cluster) < 2:
        return (cluster,)
    return cluster_listings(
        cluster,
        min_pair_similarity=refine_similarity,
        title_ratio=title_ratio,
    )


def total_candidate_members(analysis: DiscoveryAnalysisResult) -> int:
    """全部候选覆盖的成员岗位总数（用于覆盖率分母 / 指标）。"""
    return sum(len(candidate.members) for candidate in analysis.candidates)


__all__ = [
    "ANALYSIS_VERSION",
    "DEFAULT_MAX_CLUSTER_MEMBERS",
    "DEFAULT_MIN_CLUSTER_MEMBERS",
    "DEFAULT_MIN_PAIR_SIMILARITY",
    "DEFAULT_MIN_SKILL_MEMBERS",
    "DEFAULT_NOVELTY_THRESHOLD",
    "DEFAULT_PAIR_NOVELTY_WEIGHT",
    "DEFAULT_REFINE_SIMILARITY",
    "DEFAULT_SIGNATURE_SHARE",
    "DEFAULT_TITLE_RATIO",
    "run_discovery",
    "total_candidate_members",
]
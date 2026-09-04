"""新兴岗位发现：定向生成并发布新岗位（LLM + 证据门控）。

模块结构：
- :mod:`artifex.discovery.schema`   不可变领域对象
- :mod:`artifex.discovery.novelty`  技能画像新颖度
- :mod:`artifex.discovery.cluster`  新颖岗位聚类
- :mod:`artifex.discovery.define`   候选岗位定义生成
- :mod:`artifex.discovery.pipeline` 纯编排（分析层，被定向生成复用）
- :mod:`artifex.discovery.job_generator` 定向生成并发布服务
"""

from artifex.discovery.pipeline import (
    ANALYSIS_VERSION,
    DEFAULT_MIN_CLUSTER_MEMBERS,
    DEFAULT_MIN_PAIR_SIMILARITY,
    DEFAULT_NOVELTY_THRESHOLD,
    DEFAULT_PAIR_NOVELTY_WEIGHT,
    DEFAULT_TITLE_RATIO,
    run_discovery,
)
from artifex.discovery.schema import (
    DiscoveryAnalysisResult,
    EmergingRoleCandidateResult,
    JobListing,
    ListingSkill,
)

__all__ = [
    "ANALYSIS_VERSION",
    "DEFAULT_MIN_CLUSTER_MEMBERS",
    "DEFAULT_MIN_PAIR_SIMILARITY",
    "DEFAULT_NOVELTY_THRESHOLD",
    "DEFAULT_PAIR_NOVELTY_WEIGHT",
    "DEFAULT_TITLE_RATIO",
    "DiscoveryAnalysisResult",
    "EmergingRoleCandidateResult",
    "JobListing",
    "ListingSkill",
    "run_discovery",
]

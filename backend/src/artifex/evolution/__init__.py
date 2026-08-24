"""既有岗位能力演化。

模块结构：
- ``capability_schema`` / ``capability_engine``：独立、确定性的岗位能力画像主链；
- ``context_classifier``：只注释低频歧义事件，不改变画像决策；
- ``schema`` / ``detect`` / ``pipeline``：旧时序契约的只读兼容层；
- ``service``：分析、候选评审与不可变画像发布编排。
"""

from artifex.evolution.capability_engine import analyze_role_capabilities
from artifex.evolution.capability_schema import (
    CapabilityEvolutionConfig,
    CapabilityProfileAnalysis,
    PostingObservation,
    ProfileItemCandidate,
)

from artifex.evolution.pipeline import (
    ANALYSIS_VERSION,
    DEFAULT_EMERGENCE_SHARE,
    DEFAULT_FALSE_DISCOVERY_RATE,
    DEFAULT_MIN_SHARE_CHANGE,
    DEFAULT_MIN_WINDOW_POSTINGS,
    DEFAULT_PRESENCE_SHARE,
    DEFAULT_Z_CRITICAL,
    diff_skill_profile,
)
from artifex.evolution.schema import (
    EvolutionAnalysisResult,
    JobSkillTimeline,
    SkillChange,
    SkillShare,
)

__all__ = [
    "ANALYSIS_VERSION",
    "CapabilityEvolutionConfig",
    "CapabilityProfileAnalysis",
    "DEFAULT_EMERGENCE_SHARE",
    "DEFAULT_FALSE_DISCOVERY_RATE",
    "DEFAULT_MIN_SHARE_CHANGE",
    "DEFAULT_MIN_WINDOW_POSTINGS",
    "DEFAULT_PRESENCE_SHARE",
    "DEFAULT_Z_CRITICAL",
    "EvolutionAnalysisResult",
    "JobSkillTimeline",
    "PostingObservation",
    "ProfileItemCandidate",
    "SkillChange",
    "SkillShare",
    "analyze_role_capabilities",
    "diff_skill_profile",
]

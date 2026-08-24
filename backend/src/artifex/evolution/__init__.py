"""既有岗位能力动态更新：识别既有岗位技能需求的新增/删除/修改，并生成更新说明。

模块结构：
- :mod:`artifex.evolution.schema`     不可变领域对象（时序画像、技能变化单元）
- :mod:`artifex.evolution.detect`     检测算法（两比例 z 检验的统计变化判定）
- :mod:`artifex.evolution.pipeline`   纯编排（时序分窗 -> 逐技能变化检测）
- :mod:`artifex.evolution.service`    面向 API 的服务编排（含只读视图）
"""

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
    "DEFAULT_EMERGENCE_SHARE",
    "DEFAULT_FALSE_DISCOVERY_RATE",
    "DEFAULT_MIN_SHARE_CHANGE",
    "DEFAULT_MIN_WINDOW_POSTINGS",
    "DEFAULT_PRESENCE_SHARE",
    "DEFAULT_Z_CRITICAL",
    "EvolutionAnalysisResult",
    "JobSkillTimeline",
    "SkillChange",
    "SkillShare",
    "diff_skill_profile",
]

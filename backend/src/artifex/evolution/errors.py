"""岗位能力演化的稳定领域错误。"""

from __future__ import annotations

from artifex.evolution.service_types import EvolutionReadiness


class JobEvolutionJobNotFoundError(LookupError):
    """请求引用的岗位不存在。"""


class JobEvolutionRunNotFoundError(LookupError):
    """请求引用的演化运行不存在。"""


class JobEvolutionNotReadyError(RuntimeError):
    """真实数据未通过统计就绪度门禁。"""

    def __init__(self, readiness: EvolutionReadiness) -> None:
        super().__init__("岗位演化数据尚未达到分析条件")
        self.readiness = readiness


class JobEvolutionSemanticReviewUnavailableError(RuntimeError):
    """LLM 语义审核不可用，禁止保存未经审核的演化结果。"""


class JobEvolutionAnalysisConflictError(RuntimeError):
    """分析期间岗位版本变化，禁止保存基于过期快照的结果。"""


class JobEvolutionApprovalConflictError(RuntimeError):
    """审批状态、变化集合或幂等请求发生冲突。"""


class JobOptimizationNotFoundError(LookupError):
    """要优化的既有岗位不存在。"""


class JobOptimizationLLMUnavailableError(RuntimeError):
    """LLM 未生成合格完整版本；调用方不得自动降级发布。"""


class JobOptimizationNoRelevantTrendsError(ValueError):
    """当前岗位没有能由真实证据支持的相关技术趋势。"""


__all__ = [
    "JobEvolutionApprovalConflictError",
    "JobEvolutionAnalysisConflictError",
    "JobEvolutionJobNotFoundError",
    "JobEvolutionNotReadyError",
    "JobEvolutionRunNotFoundError",
    "JobEvolutionSemanticReviewUnavailableError",
    "JobOptimizationLLMUnavailableError",
    "JobOptimizationNoRelevantTrendsError",
    "JobOptimizationNotFoundError",
]

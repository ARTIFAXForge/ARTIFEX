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


class JobEvolutionApprovalConflictError(RuntimeError):
    """审批状态、变化集合或幂等请求发生冲突。"""


__all__ = [
    "JobEvolutionApprovalConflictError",
    "JobEvolutionJobNotFoundError",
    "JobEvolutionNotReadyError",
    "JobEvolutionRunNotFoundError",
]

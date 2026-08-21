"""Agent 三大离线平面（观测/发布/评测）的只读查询服务。

将 ``observability`` 与 ``rollout`` 库封装为可供 HTTP 层直接调用的轻量查询
接口，避免路由直接读写文件、并让数据源路径保持可控：

- :meth:`AgentOperationQueryService.observation_summary` 聚合
  ``runtime/agent-observations`` 下所有 usage 记录，返回
  ``ObservationSummary.to_dict()``；
- :meth:`AgentOperationQueryService.rollout_state` 读取指定 workspace 的放量
  状态，返回 stage/updated_at/updated_by/reason 的 DTO 字典。

数据源路径在构造时注入默认值（相对 backend 工作目录），**不接受用户输入**，
保证端点只读且路径可控、可被 Settings 或测试改写。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from artifex.agent.observability import (
    CostCalculator,
    ObservationAggregator,
    PriceTable,
    PriceTableError,
    UsageRecordReader,
)
from artifex.agent.rollout import (
    RolloutPolicyError,
    RolloutStage,
    RolloutStateStore,
    WorkspaceRolloutState,
)


class AgentOperationQueryService:
    """对 Agent 观测与发布平面提供只读查询。"""

    def __init__(
        self,
        observations_dir: Path | None = None,
        price_table_path: Path | None = None,
        rollout_state_path: Path | None = None,
    ) -> None:
        # 默认路径相对 backend 工作目录，构造时固定注入，不暴露给请求方。
        self._observations_dir = observations_dir or Path(
            "../runtime/agent-observations"
        )
        self._price_table_path = price_table_path or Path(
            "../configs/agent_prices.yaml"
        )
        self._rollout_state_path = rollout_state_path or Path(
            "../runtime/agent-rollout/state.jsonl"
        )

    async def observation_summary(self) -> dict[str, object]:
        """聚合所有 usage 记录文件，返回观测摘要字典。

        目录不存在或无 ``*.jsonl`` 文件时返回全零的空摘要，不抛错。
        """
        calculator = CostCalculator(self._load_price_table())
        paths = (
            sorted(self._observations_dir.glob("*.jsonl"))
            if self._observations_dir.exists()
            else []
        )
        reader = UsageRecordReader(paths)
        summary = ObservationAggregator(
            iter(reader.iter_records()),
            calculator,
        ).summarize()
        return summary.to_dict()

    async def rollout_state(self, workspace_id: str) -> dict[str, object]:
        """读取指定 workspace 的放量状态 DTO 字典。

        无记录时 ``RolloutStateStore.get`` 返回默认 shadow 阶段，一类返回。
        状态文件缺失或损坏时不抛 500，而是回退到默认 shadow 阶段（与
        :meth:`observation_summary` 的健壮口径一致）。
        """
        try:
            store = RolloutStateStore(self._rollout_state_path)
            state = store.get(workspace_id)
        except RolloutPolicyError:
            state = WorkspaceRolloutState(
                workspace_id=workspace_id,
                stage=RolloutStage.SHADOW,
                updated_at=datetime.now(UTC),
                updated_by="system",
                reason="rollout state 文件缺失或损坏，返回默认 shadow 阶段",
            )
        return {
            "workspace_id": state.workspace_id,
            "stage": state.stage.value,
            "updated_at": state.updated_at.isoformat(),
            "updated_by": state.updated_by,
            "reason": state.reason,
        }

    def _load_price_table(self) -> PriceTable:
        """加载价格表；缺失或非法时回退到空表，保证聚合不中断。"""
        if not self._price_table_path.exists():
            return PriceTable.empty()
        try:
            return PriceTable.from_yaml(self._price_table_path)
        except PriceTableError:
            return PriceTable.empty()


__all__ = ["AgentOperationQueryService"]
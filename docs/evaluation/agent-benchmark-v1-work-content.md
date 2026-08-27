# ARTIFEX Agent Benchmark V1 工作内容

## 任务边界

本次按实施方案完成 Phase 1 最小 Replay Benchmark：Benchmark 负责 case 组织、Fixture、执行编排、Trace 结果归一化、断言、指标、JSON/JSONL/Markdown artifact 和报告。Agent Runtime、Planner、Tool Registry、Capability、Approval、SafeToolExecutor、Checkpoint 等继续使用 ARTIFEX 现有实现。

SEAGym-main 源码调研结论：复用了 `TaskIndex` 的 JSON 加载与校验思想、`SplitManifest` 的重复/交叉校验、`ArtifactLayout` 的运行目录思想、`MetricRegistry` 的注册计算方式，以及 `ExecutionEngine` 的批量编排/报告模式；未引入 Harbor、E2B、Trainer 或第二套 Runtime。

## 已实现内容

- `agent_benchmark/models.py`：BenchmarkCase、Expected、Context、统一 Result、Config。
- `dataset.py` / `split.py`：严格 JSONL 加载、重复 ID 检查和 split 校验。
- `fixtures.py` / `replay/`：参数规范化哈希、路径越界保护、严格 LLM/Tool Replay 接口；缺少 fixture 直接失败。
- `runtime_adapter.py`：唯一 Runtime 适配 seam；生产调用方应注入 `AgentRunEngine` 或 `DurableAgentGraphRunner` 的公共调用。
- `result_collector.py` / `assertions.py`：终态、必需/禁止 Tool、调用次数、错误码、最终答案、Safety/Approval/重复动作断言。
- `metrics/`：成功率、安全违规率、Tool recall、步骤/调用效率、P95 延迟等 Phase 1 指标。
- `artifacts.py` / `report.py` / `orchestrator.py`：逐 case 编排、统一结果 JSONL、指标 JSON、Markdown 报告和 baseline/candidate 字段。
- `tools/run_agent_benchmark.py`：严格 Replay CLI；未提供适配器或 Replay 结果不会偷偷调用 Live API。
- `benchmarks/agent/datasets/`：Tool Selection、Clarification 和历史 Regression 固定样例，后续可按同一 Schema 扩充至方案建议的 40 cases。

## 执行链路

`BenchmarkCase -> BenchmarkOrchestrator -> AgentRuntimeAdapter -> ARTIFEX Agent Runtime -> Planner/Safety/Registry/Executor/Events -> ResultCollector -> Assertions/Metrics -> JSONL/JSON/Markdown`。

Replay 只替换模型响应和业务 Tool 后端；安全边界、审批绑定、workspace scope、Receipt 和 Runtime 仍由 ARTIFEX 真实链路负责。

## 验收与运行

```text
cd D:\827\ARTIFEX\backend
uv run ruff check src/artifex/agent_benchmark tools/run_agent_benchmark.py
uv run pytest tests/unit/test_agent_benchmark.py
uv run python tools/run_agent_benchmark.py --dataset ../benchmarks/agent/datasets --adapter <module>:<factory> --output ../outputs/agent-benchmark
```

产物：`task_results.jsonl`、`metrics.json`、`config.json`、`report.md`。相同 Dataset、Config、Seed 和 Replay Fixture 时，结果记录应保持确定性。

## 未纳入本阶段

Phase 2 的 worker restart、Durable checkpoint resume、lease fence、cancel fence、duplicate event/action 压测，Phase 3 Live Benchmark、预算控制和 Phase 4 SEAGym 式多 Evaluation Point 尚未在本次扩展。现有 `agent/evaluation` 文本评测平面也未被替换；Benchmark 是独立的 Agent Trace 评测面。

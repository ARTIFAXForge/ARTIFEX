# ARTIFEX Agent Benchmark V1

Phase 1 使用严格 Replay。JSONL case 描述输入、环境、允许/禁止行为、终态和断言；运行结果写入 JSONL，指标写入 JSON，报告写入 Markdown。

CLI 必须通过 `--adapter module:function` 注入 ARTIFEX 现有 `AgentRunEngine` 或 `DurableAgentGraphRunner` 的适配器。Replay 只替换 LLM/Tool 后端，不绕过 Runtime、Tool Registry、安全边界、审批或 Receipt。

示例：

```text
cd backend
uv run python tools/run_agent_benchmark.py --dataset ../benchmarks/agent/datasets --adapter my_adapter:build --output ../outputs/agent-benchmark
```

没有 replay 记录时应失败；不得回退到 Live API。`outputs/` 运行产物不作为固定数据集提交。

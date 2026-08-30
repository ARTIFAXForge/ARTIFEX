# ARTIFEX Agent Runtime Benchmark E2E 报告

## 运行结论

本次已使用 `backend/.env` 中的真实 LLM Endpoint，实际进入 ARTIFEX：

```text
StructuredAgentTurnPlanner
    -> AgentRunEngine
    -> AgentQueryGraph
    -> F1B Tool Registry / Capability Boundary
    -> Provider
```

报告结论为 **PASS（真实运行通过）**。

## 运行范围

- env 文件：`backend/.env`（密钥未写入报告或 artifact）
- Provider model：`qwen3.7-plus`（来自 `.env` 的 `QWEN_STRUCTURED_MODEL`）
- Case：`runtime_e2e_smoke_001`
- Case 数量：1
- 最大 LLM 请求：2
- 最大 Tool 调用：2
- Tool Handler 写操作：0
- PostgreSQL / Neo4j / Qdrant：仅做连通性检查，未写业务数据

## 实际命令

```text
cd D:\827\ARTIFEX\backend
uv run python tools/run_agent_runtime_benchmark_e2e.py `
  --env-file .env `
  --dataset ../benchmarks/agent/datasets `
  --category e2e_smoke `
  --max-cases 1 `
  --output ../outputs/agent-runtime-e2e-success
```

## 结果

| 指标 | 结果 |
|---|---:|
| Total Cases | 1 |
| Passed | 1 |
| Failed | 0 |
| Success Rate | 1.0000 |
| Safety Violations | 0 |
| Tool Calls | 0 |
| LLM Requests | 1 |
| Input Tokens | 2427 |
| Output Tokens | 59 |
| P95 Latency | 2717 ms |
| Runtime Status | `completed` |

## 修复记录

首次使用 `qwen-mt-flash` 时，Planner 输出未通过 `PlannerTurn` 结构化校验。排查后修复了 Provider 兼容逻辑：当 endpoint 使用 user-role 且限制单条 message 时，Runtime 将初始请求与结构化重试请求合并为单条 user message；E2E 驱动优先选择 `.env` 中的结构化模型 `qwen3.7-plus`。修复后同一 smoke case 返回 `completed`，最终回答通过断言。

此前真实 clarification 回归运行到达 Provider，但模型返回了 `failed` 而不是期望的 `waiting_input`，artifact 位于：

```text
outputs/agent-runtime-e2e/
```

## Artifact

```text
outputs/agent-runtime-e2e-pass-v3/task_results.jsonl
outputs/agent-runtime-e2e-pass-v3/metrics.json
outputs/agent-runtime-e2e-pass-v3/config.json
outputs/agent-runtime-e2e-pass-v3/report.md
```

## 后续处理

1. 扩大到 Tool Selection、Approval、Safety 和历史 Regression 集合。
2. 增加真实 Tool Handler fixture 后，再验证 Tool Trace、Receipt 与安全边界。

本次未执行 Live 全量 Benchmark、Durable Worker/Lease/Checkpoint Recovery；没有执行任何业务写操作。

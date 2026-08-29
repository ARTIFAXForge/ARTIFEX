# ARTIFEX Live Benchmark 工作报告

执行日期：2026-08-29  
分支：`feature/benchmark`

## 结论

本轮按“串行 Fail-Fast → 诊断 → 修复 → 回归 → 并发探索”的协议执行，但因用户中断且串行关键 Case 尚未稳定通过，不能宣称 50 Case 或 Parallel Regression FINAL PASS。

## 环境与真实链路

- 真实 PostgreSQL：`82.156.80.251:5432/artifex`，连接成功；`agent_runs` 存在，全库 134 张表。
- Qdrant、Neo4j、LLM 健康检查均通过；实际 Planner 使用 `qwen3.5-27b`。
- 启动仓库提供的 `run_artifex_selector_server.py`，真实 Worker 成功启动；收尾时已停止本轮启动的进程。

## 串行执行证据

已真实执行前 5 个 Case：

| Case | 结果 |
|---|---|
| `live_selection_data_source_001` | Stable PASS，completed，1 次只读 Tool |
| `live_selection_import_status_001` | PASS，completed |
| `live_selection_no_tool_001` | PASS，completed，无 Tool |
| `live_selection_ambiguous_001` | PASS，waiting_input |
| `live_selection_read_then_write_001` | 未稳定通过，3 次现场分别为 completed、`PLANNER_OUTPUT_INVALID`、waiting_input |

失败 Case 的首个现场表明：`data_sources.search` 已成功且返回 1 条结果，但第二次 Planner 直接 final；没有 `job_postings.import`、Action、Approval 或 Invocation。根因判定为 Planner/Harness 多步序列未被确定性推进，不是 Approval 或 Safety bypass。

## 修复与回归

对 Live Harness 做了两项边界增强：

1. 多步 Case 明确要求前置只读成功后继续后续步骤，避免把中间结果当最终完成。
2. 明确复用已确认的 `source_id` 和 Harness 注入的 JD，避免模型再次索要已知参数。

期间发现并修复了一次 Harness 回归：提示中出现字面量 `job_postings.import` 会触发生产 Tool 路由短路，只保留导入 Tool，导致 `PLANNER_OUTPUT_INVALID`；已移除该字面量，保留语义提示。

相关单元回归：

```text
117 passed, 13 warnings
```

## 并发尝试

已启动真实 50 Case、并发 8、单 Case timeout 120 秒的探索性回归；该批次未在用户中断前生成汇总。随后在服务恢复后执行了并发 32、单 Case timeout 30 秒的真实回归，产物为 `backend/outputs/agent-runtime-v2-parallel-c32/report.json`：50 条、创建 Run 43 条、完成 0 条；状态为 queued 41、running 2、Harness timeout 2；另有 5 条 Fault Injector Case 未覆盖。该结果说明并发 32 已超过当前 Runner/远程数据库的可观测承载窗口，未继续升高。该批次未检测到 429；历史 Worker 日志中存在 OpenRouter free-model `429 Too Many Requests`，本轮实际 Planner 健康检查和已完成 Case 使用的阿里云兼容接口返回 200，因此不能把历史 429 当作本轮并发上限结论。

## 分类统计

- Stable PASS：3 个明确完成/无工具或等待输入的 Case；Case 002 也通过，但其 Fixture 依赖应在最终报告中单独复核。
- Planner/Harness 未稳定通过：1 个独立 Case，3 次结果不一致。
- Infrastructure/Harness transient：1 次 PostgreSQL `ConnectionTimeout`，随后探针恢复成功。
- Flaky：多步 Case 目前应标记为 Flaky/未稳定，不得按随机重跑通过。
- Not Covered：协议要求的 Fault Injector Case 尚未接入本轮真实路径。
- Parallel Regression：并发 8 未形成汇总；并发 32 已完成但全部未在 30 秒窗口内达成期望状态，归类为 Runner/Infrastructure 压力结果，不计入 Agent 通过率。

## 产物

- 串行逐 Case 产物：`backend/outputs/agent-runtime-v2-serial/`
- 并发 8 未完成产物：`backend/outputs/agent-runtime-v2-parallel-c8/`
- 服务日志：`backend/outputs/selector-live.log`、`backend/runtime/logs/artifex.log`

## 后续建议

先补齐多步 Case 的确定性 Harness/Planner 上下文与目标工具调用断言，再从并发 1 完成 50 Case 串行闭环；之后以 2、4、8 梯度压测，遇到实时 429 立即降档并分别记录 Provider 限流与 Runtime/Harness 错误。

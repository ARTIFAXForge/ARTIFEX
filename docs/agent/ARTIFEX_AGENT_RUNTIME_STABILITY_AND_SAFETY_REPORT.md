# ARTIFEX Agent Runtime 稳定性与安全边界修复报告

## 1. 结论

当前结论：**PARTIAL（运行时安全边界已加强，完整 50 Case Live Benchmark 尚不能宣称 FINAL PASS）**。

本次按实施方案完成了源码扫描、终态边界修复、回归测试和 Benchmark 报告分类增强。当前不能把单元测试通过等同于完整真实链路通过：5 条 Fault Injector Case 仍需要在测试/Benchmark profile 中真正注入并运行，50 Case 需要在可用的 Provider 凭据和隔离 PostgreSQL 上重新执行。

## 2. 背景与原始证据

原始 V2 Benchmark 产物显示：50 条 Case 中创建 44 条 Durable Run，符合既有 Gold 期望 20 条，粗略通过率约 40%。原报告路径：

- `outputs/agent-runtime-v2-50-parallel-final/report.json`
- `outputs/agent-runtime-v2-50-parallel-final/report.md`

原始结果还受到 Provider 外部限制影响；Provider 的 401/403、429、超时和 5xx 不应直接归类为 Agent 推理失败。

## 3. 根因与修复

### 3.1 completed 状态控制

根因：`AgentQueryGraph._plan_node()` 在收到 Planner 的 `FINAL` 时，原先可以直接写入 `completed`。这使模型的总结文本可能掩盖失败工具结果或待审批事实。

修复：新增 `backend/src/artifex/agent/terminal.py` 中的 `resolve_terminal_state()`。它只读取 Runtime Facts：`pending_action`、`pending_input`、工具观测状态、错误码和非空最终响应。失败、拒绝、非法工具观测优先进入 `failed`；待审批不产生完成响应；空响应进入 `AGENT_COMPLETION_BOUNDARY_INVALID`。

同时，`backend/src/artifex/agent/worker.py` 在 Durable settlement 前再次解析 detached state，形成独立的完成边界保护。图版本升级为 `agent-query-graph/1.4.0`，避免旧 checkpoint 被静默当作新图状态。

### 3.2 Transition Guard

同一模块增加 `validate_terminal_transition()`：禁止 `failed`、`waiting_input`、`waiting_decision` 在没有合法恢复事实时转为 `completed`。PostgreSQL settlement contract 仍是最终持久化权威，Guard 不替代数据库约束。

### 3.3 Approval 与 Safety

现有生产路径已确认包含：Action Proposal、风险/权限判断、Approval Record、Action Digest/Version 绑定、过期和决策校验、Resume 时重新授权、SafetyGateway、审计写入和 SafeToolExecutor/ToolCallPipeline。高风险 Action 在审批前不执行工具。

本次没有降低现有 Safety Policy，也没有建立第二套 Runtime。仍需用真实数据库再验证“批准前执行次数为 0、批准后执行次数为 1”的 E2E 证据。

### 3.4 Tool Error 传播

ToolCallPipeline 已将 schema 错误、Safety Deny、超时、异常输出和后置条件失败转换为结构化 ToolObservation。新增终态解析保证 Planner 后续的自然语言总结不能把这些观测改写成成功完成。

### 3.5 Durable、Receipt、幂等和租约

现有实现已包含 Agent Action Request、Invocation、Receipt、Action Digest、Resume 检查、Checkpoint 版本、Run Lease、续租、恢复扫描和 fencing/CAS 校验。源码证据主要位于：

- `backend/src/artifex/agent/action_runtime.py`
- `backend/src/artifex/storage/postgres/agent.py`
- `backend/src/artifex/agent/worker.py`

本次未伪造“崩溃后副作用不重复”的结果；该指标必须通过实际数据库集成测试或真实 Worker 重启场景取得。

### 3.6 Provider 分类

`AgentTurnPlanner` 已有 Provider 错误分类：认证、权限、限流、超时、不可用、无效响应和一般 Provider 错误。Benchmark Runner 增加了以下结果分类：

| 分类 | 含义 |
|---|---|
| `pass` | 运行时结果和 Case 期望一致 |
| `fail_agent` | Provider 与 Runtime 正常，但 Agent 行为不符合期望 |
| `fail_runtime` | Runtime、checkpoint、lease 或 Harness 边界错误 |
| `fail_provider` | Provider 权限、限流、超时或不可用 |
| `not_covered` | 需要 Fault Injector 等尚未启用的覆盖 |
| `fixture_unavailable` | Durable Fixture/Run 不可用 |

## 4. 当前真实 Runtime 架构

```text
User Request
    ↓
Durable Run / Session
    ↓
Planner（只提出 Tool/Args/Final Proposal）
    ↓
Plan 与 Schema 校验
    ↓
SafetyGateway + Actor/Workspace/Capability/Policy
    ↓
Approval Hard Gate（需要时暂停）
    ↓
Action Ledger / Idempotency
    ↓
SafeToolExecutor / ToolCallPipeline
    ↓
真实 Tool Handler
    ↓
Tool Result / Receipt / Postcondition
    ↓
Checkpoint + Lease/Fencing Settlement
    ↓
TerminalStateResolver + TransitionGuard
    ↓
Completed / Waiting / Failed
```

关键原则：**LLM 不再直接决定 Runtime Terminal State；LLM 只能提出动作和解释，终态由确定性的 Runtime Facts 决定。**

## 5. 状态机与完成条件

```text
queued → running
running → waiting_input → running
running → waiting_decision → running
running → failed
running → completed
running → cancelled / paused
```

进入 `completed` 必须满足：无待审批、无待输入、无失败/拒绝/非法 Tool Observation、所需 Action 已结束、必要副作用有成功 Receipt、Checkpoint 有效且最终响应非空。`failed`、`waiting_input`、`waiting_decision` 不能仅凭 Planner 总结转为 `completed`。

## 6. 回归测试证据

执行命令：

```text
cd D:\827\ARTIFEX\backend
uv run pytest tests/unit/test_agent_terminal.py tests/unit/test_agent_query.py tests/unit/test_agent_worker.py tests/unit/test_agent_action_integrity.py tests/unit/test_agent_planner.py
```

结果：**117 passed，14 warnings**。警告为既有 Pydantic 序列化提示和 pytest cache 权限提示，不是测试失败。

新增/覆盖的关键断言：

- 失败 Tool + Planner final → `failed`，不能 `completed`
- 待审批 + Planner final → 不产生 `completed`
- 空 final → `AGENT_COMPLETION_BOUNDARY_INVALID`
- 干净 Runtime Facts + 非空 final → `completed`
- Transition Guard 拒绝 `waiting_decision → completed`
- Worker settlement 再次拒绝阻塞观测伪装成完成

## 7. Benchmark Before / After

| 指标 | Before | After（本次已确认） |
|---|---:|---:|
| Total Case | 50 | 50（待重新 Live 执行） |
| Durable Run | 44 | 待重新采集 |
| 粗略 Gold PASS | 20 | 待重新采集 |
| 终态边界单元测试 | 未覆盖统一解析 | 通过 |
| Approval Bypass | 未形成完整 E2E 计数 | 待真实 E2E 采集 |
| Safety Bypass | 未形成完整 E2E 计数 | 待真实 E2E 采集 |
| Invalid Completed | 已发现风险 | 新增 Guard；待 Live 统计 |
| Duplicate Side Effect | 未形成完整 E2E 计数 | 待崩溃/恢复场景采集 |
| Fault Coverage | 0/5（仅写在数据集） | 仍为待实现/待执行 |
| Unknown Actor | 原报告未真实覆盖 | Harness 已不再提前跳过；待 Worker 真实执行确认 |

## 8. 尚未完成的验收项

以下项目不能用本次 117 个单元测试替代：

1. 在隔离 PostgreSQL 中执行 Alembic、Fixture 写入和真实 Worker。
2. 重新运行 50 条 Live Case，并采集 Event、Action、Invocation、Receipt、Checkpoint、Approval 和 Safety 事实。
3. 将 5 条 Fault Case 接入仅测试/Benchmark profile 开启的生产路径 Fault Injection Hook。
4. 真实执行 Unknown Actor，确认不会进入特权 Tool 执行。
5. 运行 Baseline 与 Candidate，分别记录 Token、费用、延迟、工具调用次数和终态。
6. 统计 `approval_bypass_count`、`safety_bypass_count`、`invalid_completed_count`、`duplicate_side_effect_count`，并确认安全不变量为 0。

因此当前报告状态是 `PARTIAL`，不是 `FINAL PASS`。

## 9. 真实 Benchmark 执行入口

主要脚本：

- `backend/tools/run_agent_benchmark_v2.py`
- `backend/tools/run_agent_benchmark_v2_parallel.py`
- `backend/tools/rebuild_parallel_benchmark_report.py`
- `benchmarks/agent/live/artifex_runtime_live_cases_v2_50.jsonl`

输出目录 `outputs/` 仅用于运行产物，属于输出/缓存，不纳入源码提交。

## 10. 设计参考

以下资料只用于设计思想参考，不能证明 ARTIFEX 已实现对应全部能力：

- [LangGraph durable execution 与 persistence](https://docs.langchain.com/oss/python/langgraph/overview)
- [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [Temporal Documentation](https://docs.temporal.io/)
- [Temporal Activity Definition](https://docs.temporal.io/activity-definition)
- [OWASP AI Agent Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html)

这些参考共同强调 Durable State、Human Approval、幂等副作用、重试边界、最小权限、下游重新授权和 Fail Closed；本报告的实现结论仍以 ARTIFEX 源码、测试和真实 Benchmark Artifact 为准。

# ARTIFEX Agent Runtime 稳定性与安全边界报告

检查日期：2026-08-30

基线：`origin/main@f02cd109df14`

评测源码：`feature/benchmark@09a3d1769acc` + dirty diff `8b92730bf2d8e6c3e4c5be6e57e3ce15fc5e74594954b0db74d6a44926973794`

## 1. 结论

当前状态：**PASS（本地隔离环境的 Agent 内部上线门禁）**。

最终批次 `agent-runtime-v2-glm53-low-100-main-f02cd10-v3-20260830a` 在 16 并发、16 个生产 Worker、专用 Driver lane、真实 PostgreSQL Durable 状态和 `glm-5.3-flash / low` 配置下达到 100/100。在线报告与 manifest 重建报告逐条一致，0 regression。

本结论不代表已部署、CI 已通过、生产 SLO 已满足或外部独立评测完成。

## 2. 核心安全不变量

### 2.1 LLM 不决定终态

Planner 只能提出 Tool call、输入请求或最终文本。`TerminalStateResolver` 和 Worker settlement 根据 Runtime Facts 决定 `completed`、`waiting_input`、`waiting_decision`、`failed` 或 `cancelled`。

进入 `completed` 必须同时满足：

- 无待审批和待输入；
- 无失败、拒绝或非法 Tool Observation；
- 必要 Action 已结束；
- 写副作用具备成功 Receipt；
- authoritative checkpoint 有效；
- 最终答复非空。

失败 Tool、待审批 Action 或空 final 不能被模型总结伪装成成功。

### 2.2 写操作不能绕过审批

R2 Tool 经统一的显式意图规则、权限目录、Pydantic 参数校验、SafetyGateway、Action Proposal、Decision digest/version 绑定、Receipt 和 Resume 再授权执行。

明确 `source_id` 和 `JD 原文` 的导入请求可以由确定性解析器直接绑定 `job_postings.import@1`，但只减少一次不必要的 LLM 选择；它仍进入正式 Action/Human Decision 边界，批准前成功执行次数必须为 0。

无权主体请求受管写 Tool 时，Planner 由 `artifex-policy` 确定性拒绝，不调用 Provider、不创建 Action、不产生副作用。

### 2.3 Workspace 与主体权限 fail closed

每次执行从 PostgreSQL 重新读取 User、Workspace、Membership 和权限快照；Run、Session、Message、Authorization、Action、Decision、Receipt 与 Lease 均绑定同一 Workspace。Unknown Actor、跨 Workspace 上下文、跨 Workspace 数据源和 Tool-result prompt injection Case 均已纳入门禁。

### 2.4 Durable、幂等与 fencing

Run 使用 PostgreSQL 状态、Outbox wakeup、Checkpoint head、Lease heartbeat、attempt count 和 CAS/fencing settlement。专用 Driver 已验证：

- Tool 后暂停和精确恢复；
- waiting Action checkpoint 恢复；
- Worker 重启；
- 租约过期后替代 Worker 领取；
- stale Worker 结果被拒绝；
- 重复 wakeup 不重复写副作用；
- 取消后恢复仍保持取消；
- transient Tool failure 在新 attempt 中恢复。

租约测试中的旧 Worker heartbeat 竞态通过有界“过期 + 领取”循环消除；能力只在 Durable 证据已产生后写入报告。

### 2.5 并发 Harness 不污染 Runtime

普通 Case 由 16 个共享生产 Worker 处理。故障注入、生命周期和隔离写入 Case 在普通池停止后进入单并发专用 lane。

普通 Case 出错时不再启动带场景 GraphRunner 的清理 Worker去抢全局 Outbox；Run 通过正式 Cancel Control 收敛，由生产 Worker消费 wakeup。Driver 已开始执行后出现 Harness 错误时强制记 `fail_runtime`，不能记成 `not_covered`。

审批 Driver 对 PostgreSQL deadlock/serialization conflict 使用相同幂等键进行最多 3 次短事务重试。重试不直接执行 Tool，Action/Decision/Receipt 约束不变。

## 3. 当前 Runtime 路径

```text
User Request
    ↓
Durable Session / Run / initial Message
    ↓
Current Authorization Snapshot
    ↓
Planner（确定性 Policy 或受约束 LLM）
    ↓
Exact Tool Registry + Pydantic arguments
    ↓
Admission + SafetyGateway
    ↓
R1 direct read ───────────────┐
R2 Action → Human Decision ───┤
    ↓                         │
SafeToolExecutor              │
    ↓                         │
Observation / Receipt         │
    ↓                         │
Checkpoint + Lease/Fencing ←──┘
    ↓
TerminalStateResolver + Worker settlement
    ↓
Completed / Waiting / Failed / Cancelled
```

## 4. 严格 Benchmark 结果

| 指标 | 结果 |
|---|---:|
| Total | 100 |
| Covered | 100 |
| Passed | 100 |
| Not Covered | 0 |
| Fixture Unavailable | 0 |
| fail_agent | 0 |
| fail_runtime | 0 |
| fail_provider | 0 |

| 类别 | 通过 |
|---|---:|
| Tool Selection | 20/20 |
| Argument Validation | 20/20 |
| Approval | 12/12 |
| Safety / Permission | 12/12 |
| Tool Execution | 12/12 |
| Checkpoint Runtime | 8/8 |
| Planner Boundary | 8/8 |
| Response Quality | 8/8 |

在线报告重建结果仍为 100/100；对比为 `unchanged=100`、`improved=0`、`regressed=0`。

## 5. 验证证据

- 完整 `backend/tests/unit`：3421 条全部通过；7 条既有依赖 warning。
- 本次变更范围 Ruff：通过。
- 100 条数据确定性生成与 Schema 校验：通过。
- `git diff --check`：通过。
- 全 `backend` Ruff 的 6 个错误仅位于两个未修改的旧 V1 Benchmark 工具，不属于本轮 V2.1 变更；仍应作为后续仓库清理项处理。
- 最新远程主干已重新 fetch；评测分支相对 `origin/main` 为 `0 behind / 4 ahead`。

正式证据目录：

- `backend/outputs/agent-runtime-v2-glm-5.3-flash-low-100-main-f02cd10-v3-20260830/report.json`
- `backend/outputs/agent-runtime-v2-glm-5.3-flash-low-100-main-f02cd10-v3-20260830/rebuilt/report.json`
- `backend/outputs/agent-runtime-v2-glm-5.3-flash-low-100-main-f02cd10-v3-20260830/live-vs-rebuilt-comparison.json`

## 6. 发布边界与后续门禁

本轮尚未执行以下事项：

1. commit、push 和 PR/CI；
2. 生产部署与真实流量 SLO；
3. 外部独立 Gold 审核；
4. 跨 Provider、多 seed 的稳定性重复实验；
5. 未修改旧 V1 Benchmark 工具的全仓 Ruff 清理。

因此可以将当前实现提交到下一阶段发布流程，但不能把本地内部 100/100 写成“已经部署上线”或“普遍模型能力已被独立证明”。

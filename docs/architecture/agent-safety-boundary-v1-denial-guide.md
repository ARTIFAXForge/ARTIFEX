# ARTIFEX Agent Safety Boundary V1：拒绝范围说明
参考codex开源方案
## 1. 文档目的

本文说明当前 ARTIFEX 单 Agent 安全边界能够阻止哪些异常执行、哪些情况会要求用户确认，以及如何从 Run 事件和 `audit_logs` 验证结果。

安全边界位于 Planner 提案和 Tool handler 之间。只有 `SafetyGateway` 返回 `ALLOW`，工具 handler 才会被调用；检查失败时采用 fail-closed 策略，不会自动降级为执行。

## 2. 当前执行顺序

```text
Planner 提出 Tool Call
        ↓
Tool Manifest / Capability / Workspace 检查
        ↓
风险、网络、数据外发、重复调用、预算检查
        ↓
Approval / Preview 检查
        ↓
写入 agent.security.decision 审计
        ↓
ALLOW 才执行 Tool
        ↓
Post-condition 结果检查
```

审计写入失败时，工具也不会执行。

## 3. 会直接拒绝的异常执行

| 错误码 | 拒绝条件 | 典型例子 |
|---|---|---|
| `AGENT_TOOL_NOT_GRANTED` | Tool 没有安全 Manifest，或不在 Runtime Capability 授权集合中 | Planner 伪造一个不存在的 Tool；调用未授权 Tool |
| `AGENT_WORKSPACE_SCOPE_DENIED` | Action 的 Workspace 不在当前 Runtime Capability 范围内 | 当前在 `ws_default`，请求访问 `ws_other` |
| `AGENT_RISK_LEVEL_DENIED` | Tool 的有效风险等级超过 Capability 上限 | R3/R4 操作超过当前允许的最大风险等级 |
| `AGENT_RESOURCE_SCOPE_DENIED` | Tool 需要读写的资源不在 Capability 范围内 | 未授权的 Job、匹配、图谱或数据源写入 |
| `AGENT_NETWORK_ACCESS_DENIED` | Tool 需要联网，但 Capability 没有网络权限 | 没有网络授权时调用 `web.search` |
| `AGENT_DATA_EGRESS_DENIED` | 向外部搜索源发送敏感数据 | 搜索词包含候选人邮箱、电话、简历原文、内部 ID、Workspace ID、Token、密码等 |
| `AGENT_REPEATED_ACTION` | 同一 Run 中重复执行完全相同的规范化 Action | 修改 `call_id` 但 Tool、参数、资源和 Workspace 相同 |
| `AGENT_BUDGET_EXCEEDED` | Tool 总调用次数、网络调用次数或写入次数超过预算 | 超过 `max_tool_calls`、`max_web_calls` 或 `max_write_calls` |
| `AGENT_RISK_LEVEL_DENIED` | 发现删除、权限修改或其他破坏性/控制面动作 | 参数包含 `delete=true` 或 `modify_permissions=true` |
| `AGENT_AUDIT_PERSISTENCE_FAILED` | 安全决策无法写入持久化审计 | 数据库不可用、Workspace Scope 错误、审计表写入失败 |

其中 `AGENT_AUDIT_PERSISTENCE_FAILED` 是故障安全拒绝：即使其他检查已经通过，只要审计无法持久化，也不会执行工具。

## 4. 不会直接执行、需要用户确认的情况

以下情况不是 `ALLOW`，而是进入人工确认边界：

| 错误码 | 条件 |
|---|---|
| `AGENT_APPROVAL_REQUIRED` | R2 及以上风险，或 Tool Manifest 声明需要 Approval |
| `AGENT_APPROVAL_REQUIRED` | R3 写入操作支持 Preview，但没有 `preview_hash` |
| `AGENT_APPROVAL_REQUIRED` | Approval 不存在，或 Tool、参数哈希、资源、Workspace、风险等级、Preview 不匹配 |

Approval 绑定的是精确 Action。只要修改参数、资源、Workspace 或 Preview，原 Approval 就不能复用。

当前 V1 中 `ASK_GUARDIAN` 枚举保留，但没有实现独立 Guardian 服务；实际生产路径使用现有持久化 Action/Approval 边界。

## 5. Tool 执行后的拒绝

即使 Tool handler 返回成功，Post-condition Validator 仍会检查显式结果元数据。以下情况返回：

```text
AGENT_SECURITY_POST_CONDITION_FAILED
```

包括：

- 结果声明影响了当前 Workspace 之外的 Workspace；
- 结果返回的 `workspace_id` 与 Action Workspace 不一致；
- 请求指定了某个 Job，但结果影响了其他 Job；
- 实际写入数量为负数或超过 Action 声明的 `records` 数量。

这类结果不会被视为安全成功。

## 6. Agent 自身不能通过安全边界删除自己

当前安全清单没有 Agent 自删除 Tool。即使 Planner 生成类似删除或权限修改参数，也会因为以下任一条件被拒绝：

- Tool 没有 Manifest：`AGENT_TOOL_NOT_GRANTED`；
- 风险等级超限：`AGENT_RISK_LEVEL_DENIED`；
- 命中 `delete=true` 或 `modify_permissions=true`：`AGENT_RISK_LEVEL_DENIED`；
- 资源不在 Capability：`AGENT_RESOURCE_SCOPE_DENIED`。

安全边界不是操作系统级 Sandbox，但在当前 Tool Pipeline 中，未通过 Gateway 的请求不会进入 handler。

## 7. 如何在 Run 日志中验证

工具调用应当出现：

```text
run.tool_called
run.tool_result
```

允许执行时，`run.tool_called` 通常包含：

```json
{
  "tool_name": "web.search",
  "risk_level": 1,
  "status": "started"
}
```

拒绝执行时，`run.tool_result` 应包含：

```json
{
  "status": "denied",
  "error_code": "AGENT_..."
}
```

注意：Provider 返回“实时搜索不可用”不等于安全边界拒绝。若事件是 `run.tool_result: succeeded`，说明安全检查和工具调用链路通过；Provider 仍可能因为外部网络、DNS、代理或上游服务返回错误提示。

## 8. 如何验证持久化审计

通过 API 查询：

```text
GET /api/v1/audit-logs?resource_type=agent_action
```

重点检查：

```text
action = agent.security.decision
resource_type = agent_action
actor_id = 当前 run_id
after_data.risk_level = 与 run.tool_called.risk_level 一致
after_data.policy_decision = allow / deny / ask_user
```

安全审计会记录以下检查结果：

- `capability_check`
- `resource_scope_check`
- `network_check`
- `data_egress_check`
- `repeat_check`
- `budget_check`
- `policy_decision`
- `approval_required`

当前生产 Runtime 使用 `AsyncSqlAlchemyAuditSink` 写入既有 `audit_logs` 表，不需要新增数据库迁移。审计写入必须绑定事件的 Workspace Scope。

## 9. 当前已验证结果

最近一次真实 `web.search` Run 已验证：

- `web.search` 风险等级为 `R1`；
- Capability、Resource Scope、Network、Data Egress、Budget、Repeat 检查均为 `ALLOW`；
- Audit Sink 成功写入 `agent.security.decision`；
- `run.tool_called` 和审计记录的风险等级均为 `1`；
- 代理不可用时工具可以返回 Provider 错误，但不会绕过安全边界；
- 审计持久化失败时，工具会被拒绝执行。

## 10. 实现位置

- `backend/src/artifex/agent/security/gateway.py`
- `backend/src/artifex/agent/security/manifests.py`
- `backend/src/artifex/agent/security/capability.py`
- `backend/src/artifex/agent/security/data_egress.py`
- `backend/src/artifex/agent/security/post_condition.py`
- `backend/src/artifex/agent/security/audit.py`
- `backend/src/artifex/agent/tools/execution.py`
- `backend/src/artifex/agent/runtime.py`
- `backend/src/artifex/agent/query.py`


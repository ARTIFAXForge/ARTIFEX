# ARTIFEX Agent Safety Boundary V1 工作说明

> 历史工作报告：本文记录 Safety Boundary V1 当次实现、当次 52 项定向测试以及当时未执行的 E2E，
> 不代表 2026-08-28 当前全仓测试状态。当前运行时模式、25 个精确 Tool、Decision/Receipt 和未交付项
> 以 [Agent 运行时规格](./agent-runtime-spec.md) 为准。

## 1. 任务边界

本次按《ARTIFEX Agent Safety Boundary V1 建设方案》执行，目标是把 Planner 的“想做什么”和 Runtime 的“允许做什么”分离。没有重写 Planner、WebSearch、GraphRAG、Matching、Job Import，也没有引入 OS Sandbox 或 LLM Guardian。

仓库已有 `ToolSpec`、`ToolRegistry`、`ToolAdmissionService`、持久化 Action/Approval、预算和 Action Integrity。本次补充了一个 persistence-neutral 的确定性安全边界层，并将其接入现有 `ToolCallPipeline`，不替换已有持久化协议。

## 2. 已完成内容

### Runtime-owned Capability

`AgentCapability` 位于 `artifex.agent.security.capability`，包含：

- 授权 Tool、读写资源和 workspace 范围；
- `NetworkPolicy` 与网络 allowlist；
- 默认拒绝候选人姓名、电话、邮箱、简历原文、内部 ID、凭证外发；
- 最大风险等级、Tool/Web/写入预算；
- bulk、delete、permission-change 开关；

Capability 是宿主 Runtime 提供的不可变快照，`ToolActionRequest` 不包含授予权限的字段。

### Tool Security Manifest 与风险

`ToolSecurityManifest` 将 Tool 名称与安全策略分离，并为当前 ARTIFEX Tool 提供初始清单。`RiskEvaluator` 会根据参数对覆盖、删除、全量、批量写入进行风险升级，不能降低 Manifest 的默认风险。

### Action canonicalization 与 Approval Binding

`canonical_arguments()` 和 `action_fingerprint()` 对 JSON 参数排序并生成稳定指纹，因此不同 `call_id` 或参数顺序不会掩盖重复 Action。

`ApprovalBinding` 绑定 Tool、规范化参数哈希、目标资源、风险、workspace scope、preview hash 和 approval ID。参数或范围改变后，旧 Approval 不匹配。

Action 指纹同时包含 Tool、规范化参数、目标资源和 workspace；R3 且支持 Preview 的操作没有 `preview_hash` 时不能进入批准执行路径。

### Safety Gateway

`SafetyGateway.evaluate_action()` 依次执行：

1. Manifest 存在与 Tool granted 检查；
2. workspace、读写资源范围检查；
3. 网络策略与 WebSearch 数据外发检查；
4. 参数相关风险分类；
5. 重复 Action 与预算检查；
6. destructive/control-plane 操作拒绝；
7. 精确 Approval 检查；
8. 最终只返回 `ALLOW`、`DENY` 或 `ASK_USER`（保留 `ASK_GUARDIAN` 枚举位，但 V1 不实现 Guardian）。

拒绝是 fail-closed 的，不能被后续步骤升级为允许。

### Safe Tool Executor、Post-condition 与审计

`SafeToolExecutor` 是统一执行接缝：只有 Gateway 返回 `ALLOW` 才会调用 handler。生产运行时创建 `ToolCallPipeline` 时注入 `SafetyGateway` 和 Runtime-owned `AgentCapability`，Planner 提案先经过 Gateway，再进入已有 Schema、Admission 和持久化 Action 路径。

`DefaultPostConditionValidator` 对显式结果元数据检查 workspace、Job scope 和写入数量；越界统一返回 `AGENT_SECURITY_POST_CONDITION_FAILED`。`AuditEvent`/`AuditSink` 记录结构化安全决定，不记录原始 secret 或敏感参数。生产 Runtime 已注入 `AsyncSqlAlchemyAuditSink`，每次 Gateway 决策通过短事务写入现有 `audit_logs`；审计持久化失败时返回 `AGENT_AUDIT_PERSISTENCE_FAILED` 并阻断 Tool 执行。

## 3. 重要文件

- `backend/src/artifex/agent/security/capability.py`
- `backend/src/artifex/agent/security/manifests.py`
- `backend/src/artifex/agent/security/fingerprints.py`
- `backend/src/artifex/agent/security/approval.py`
- `backend/src/artifex/agent/security/data_egress.py`
- `backend/src/artifex/agent/security/risk.py`
- `backend/src/artifex/agent/security/gateway.py`
- `backend/src/artifex/agent/security/post_condition.py`
- `backend/src/artifex/agent/security/audit.py`（含 SQLAlchemy Audit Sink）
- `backend/src/artifex/agent/execution/safe_tool_executor.py`
- `backend/src/artifex/agent/tools/execution.py`（现有 ToolCallPipeline 的 Gateway 接入）
- `backend/src/artifex/agent/runtime.py`（Runtime Capability 注入）
- `backend/tests/unit/test_agent_safety_boundary.py`

另外将公共 `RiskLevel` 补充为 `R4`，用于表示禁止自主执行的控制面/破坏性动作；现有 Tool Contract 的 R0–R3 约束保持不变。

## 4. 验证结果

已运行：

```text
backend/.venv/Scripts/python.exe -m pytest \
  tests/unit/test_agent_tools.py \
  tests/unit/test_agent_query.py \
  tests/unit/test_agent_action_integrity.py \
  tests/unit/test_agent_safety_boundary.py
52 passed

backend/.venv/Scripts/ruff.exe check \
  src/artifex/agent/security \
  src/artifex/agent/execution \
  tests/unit/test_agent_safety_boundary.py
passed
```

覆盖的安全证明包括：未授权 Tool 拒绝、只读自动允许、WebSearch 邮箱/电话外发拒绝、精确审批、Preview Hash、审批参数变更失效、重复 Action、workspace 越界、Post-condition 越界拒绝、SafeToolExecutor 在拒绝时不调用 handler、现有 ToolCallPipeline 的 Gateway 接入和审计事件生成。

## 5. 当前集成边界与后续工作

现有生产 Agent 仍通过已有的 `ToolCallPipeline → ToolAdmissionService → PostgresToolActionPort` 执行持久化 Action；这条路径已有自己的审批、预算、检查点和 Action Integrity 合同。本次在 Pipeline 前置接入了 Gateway，并由宿主 Runtime 注入 Capability；Gateway 的 `ASK_USER` 继续交给现有持久化 Action/Approval 边界处理，避免重复建设审批存储。

因此，本轮已完成单 Agent Safety Boundary 的核心实现、现有 Tool Pipeline 接入、Post-condition 和现有 Audit 表适配，并完成可执行证明；真实四组 Agent E2E 仍未在本地环境执行。

一次扩大到 `test_agent_runtime.py` 的回归运行未能启动测试主体：本地 `.venv` 缺少既有的 `crawl4ai` 依赖，7 个 Runtime 测试在构造测试 Fixture 时失败；这与本次安全边界断言无关。针对性 Agent 回归测试已独立通过。

## 6. 工作区说明

开始任务时已有用户修改 `backend/uv.lock`，本次未触碰或覆盖该文件；未执行提交、推送或合并操作。

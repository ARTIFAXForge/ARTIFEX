# ARTIFEX Agent 运行时规格

> 文档性质：**Living Spec**。本文件定义当前 ARTIFEX Agent 的跨层运行时边界、
> 安全不变量和维护规则；它不是产品路线图，也不以计划替代实现。
>
> 最后按代码核对：2026-08-28，`origin/main@6ae554d`。核对范围包括 `backend/src/artifex/agent/`、
> `backend/src/artifex/models/agent*.py`、`contracts/api/openapi.yaml` 与当前
> Alembic head。实现状态必须在每次 Agent 改动后重新核对，不能复用本文的日期或
> 历史测试数量。
>
> 历史架构取舍见 [Agent 基础框架](./agent-foundation-framework.md)，产品路线图见
> [Agent 实施方案](./agent-implementation-plan.md) 与
> [Agent 集成报告](./agent-integration-report.md)。若它们与本文件的“当前运行时”
> 章节冲突，以本文件和当前代码为准。

## 1. 规范等级与维护方式

不同问题由不同工件拥有权威，不能以本文件复制或覆盖它们：

| 问题 | 权威工件 | 本文件的作用 |
| --- | --- | --- |
| 对外 HTTP 路径、状态码、请求/响应形状 | `contracts/api/openapi.yaml` | 标明 Agent API 的边界和变更同步规则 |
| 已注册的 FastAPI 行为 | `backend/src/artifex/api/routers/agent.py` | 说明哪些静态契约已真正启用 |
| 持久字段、约束与租户关系 | SQLAlchemy model + Alembic migration | 归纳不可违反的数据不变量 |
| Tool/Decision/Graph 运行行为 | `backend/src/artifex/agent/` | 归纳执行、恢复和授权边界 |
| 产品愿景、未来工作包 | 架构方案和路线图 | 只能标为“计划”，不能写为运行时能力 |

维护 Agent 时，先改拥有该事实的代码/契约/迁移，再同步本文件；至少复核以下问题：

1. 是否新增或改变了 Agent API、状态、Tool、Decision source、持久对象或 Worker 行为。
2. 是否更新了静态 OpenAPI、Pydantic 模型、数据库约束、示例与测试中的同一枚举。
3. 是否把“契约已预留”误写成“生产运行时已启用”。
4. 是否为新的副作用补足了真实事务、幂等、Receipt、重放和撤权测试。

## 2. 当前可用范围

| 能力 | 当前状态 | 说明 |
| --- | --- | --- |
| Session、Run、监督会话、消息和事件 | 已实现 | 全部 Workspace 隔离，Run 归创建者所有。 |
| Worker、Outbox、Run lease、fencing、Checkpoint 恢复 | 已实现 | Worker 只在短事务中 claim/续租/结算；图执行期间不持有请求 Session。 |
| 结构化追问 | 已实现 | `waiting_input` 绑定 input ID、版本和权威 checkpoint 版本。 |
| 正式 Action/Decision/Receipt | 已实现 | R2 Tool 先生成不可变 Action，再等待正式 Decision。 |
| 生产 Tool Registry | 已实现，25 个精确 Tool | 当前 `F1B_TOOL_REGISTRY` 注册 20 个 R1 只读 Tool 与 5 个 R2 Action Tool；不存在 wildcard 或动态发现。 |
| 人工审批 | 已启用 | `ask_me` 下只允许当前 Run 创建者提交 Human approve/deny。 |
| AI 审批 | 契约已预留，运行时未启用 | AI 是正式 Decision Actor，不是建议者；但尚无 Authority/Grant 和 `review_for_me` 执行链。 |
| `review_for_me` / `full_access` | 未启用 | 请求 API、运行时 capability 与执行 Grant 均未放开。 |
| 观测与 rollout 查询 | 已实现，只读 | HTTP 只读本机观测汇总和 Workspace rollout 状态；它们不是当前 Tool 授权来源。 |
| `matching.create_match@1` | 已接入 | 绑定已发布 JobVersion、成功 ResumeParseRun 和审批预览摘要；批准后只创建派生匹配分析记录。 |
| `job_postings.import@1` | 已接入 | 绑定现有 DataSource 版本；批准后创建 ImportTask，后续复用现有 ImportWorker。审批摘要不含原始 JD。 |
| `graphs.generate_job@1` | 已接入 | 绑定精确已发布 JobVersion；批准后只在事务中投递 `job.published` Outbox，Neo4j 写入由 GraphSyncWorker 完成。 |
| `jobs.search@1` | 已接入，只读 | 按精确 ID、名称包含匹配、领域、级别和技能组合查询已发布 JD；Neo4j 只生成新鲜图谱候选，PostgreSQL 复核最终版本并返回有界安全投影。 |
| 其他目录/状态/智能读 Tool | 已接入，只读 | 覆盖数据源、领域、技能、质量、状态、演化、图谱、导入、来源发现、匹配、推荐、成长路径、简历、新兴岗位、生态趋势、评测和 WebSearch 的有界投影。 |
| `emerging_jobs.analyze@1` | 已接入 | 这是第 5 个 R2 Tool；批准后创建分析运行和候选记录，不直接创建或发布正式 `Job`。 |

## 3. 运行模型

```mermaid
flowchart LR
    Client["Agent Client"] --> API["/api/v1/agent"]
    API --> Control["RunControlService\nSession / Run / Supervision"]
    Control --> Outbox["Outbox wakeup"]
    Outbox --> Worker["AgentWorker\nlease + fencing"]
    Worker --> Runner["DurableAgentGraphRunner"]
    Runner --> Graph["AgentQueryGraph\nplan -> tool -> observe -> plan"]
    Graph --> Input["interrupt: waiting_input"]
    Graph --> Action["R2: ToolInvocation + ActionRequest"]
    Action --> Decision["Human Decision"]
    Decision --> Worker
    Graph --> Tool["ToolCallPipeline"]
    Tool --> Receipt["domain write + ToolReceipt + RunEvent"]
    Graph --> Checkpoint[("Fenced Checkpoint")]
```

运行时遵守以下规则：

- 外部请求不能携带可信的 `workspace_id`、actor、权限或授权快照；API 从当前会话和
  Workspace Header 注入它们。
- Graph state 只保存 JSON-safe 的运行数据、ID、摘要和预算。它不保存 ORM 对象、
  长期授权结论、隐藏思维过程或原始敏感材料。
- 每次 Planner 与 Tool 边界前，运行时从数据库重新读取当前 Workspace、用户、成员资格
  和 RBAC。Checkpoint 中的授权快照仅用于审计，不能越过后续撤权。
- Checkpoint 恢复只从 Run 的权威 head 精确读取；不得把 saver 的“latest”当作恢复依据。
- Worker 丢失 lease、取消或 fence 失败时必须停止该 attempt，失权 attempt 不能发布
  权威 checkpoint、写业务结果或结算成功。

### 3.1 Run 与监督状态

`AgentRun` 的受控状态为：

```text
queued -> running
running -> waiting_input | waiting_decision | paused | completed | failed | manual_repair | cancelling
waiting_input -> queued | paused | cancelling
waiting_decision -> queued | paused | cancelling
paused -> queued | cancelling
cancelling -> cancelled
```

`completed`、`failed`、`manual_repair` 与 `cancelled` 是终态。`AgentSupervisionSession`
与 Run 一对一，且同一时刻只能保留一个 pending boundary：Input 或 Action，不能同时存在。
暂停、恢复、取消以及输入/Decision 都通过短事务写状态、RunEvent 和 Outbox；HTTP 请求不
直接执行图或 Tool。

### 3.2 Message、Event 与 Checkpoint 的职责

| 对象 | 保存内容 | 不可替代的职责 |
| --- | --- | --- |
| `AgentMessage` | 用户输入、结构化问题/回答、最终助手消息 | 交互内容和内容 hash |
| `AgentRunEvent` | 安全摘要、状态迁移、Action/Receipt 引用 | 可观察事实和事件链 |
| Checkpoint | 图游标、pending boundary、预算 | 精确恢复执行位置 |
| `AgentWorkspaceEventStream` | Workspace 全局 `stream_sequence` | 恢复页与 WebSocket 下行游标 |

Event 与 WebSocket 绝不下发隐藏思维链、原始 Tool 参数或原始 Tool 输出。

## 4. Tool 规格与准入

每个 Tool 必须用精确 `(name, version)` 注册，并冻结：输入/输出 Schema hash、业务权限、
允许模式、Decision source allowlist、风险等级、impact class、副作用边界、幂等策略、
对账策略、并发策略、超时、单 Run 调用上限和安全投影策略。禁止 wildcard、动态发现、
任意 URL、任意 shell、未审查 MCP 或把 handler 暴露给模型直接调用。

准入顺序固定为：

```text
canonical input -> exact Tool registry -> Schema validation -> current RBAC
-> deterministic risk classification -> mode/Decision route -> execute or Action wait
```

| 风险级别 | 准入结果 |
| --- | --- |
| R0/R1 | 仅在当前权限与 capability 上限内直接执行；无副作用。 |
| R2 | 先持久化 Invocation 和 ActionRequest；等待正式 Human 或已启用的 AI Decision。 |
| R3 | 一律拒绝，不得注册进当前生产执行边界。 |
| 分类失败、Schema 失败、权限缺失、超出 capability | fail-closed，返回明确错误 Observation。 |

### 4.1 当前生产 Tool

| Tool | 风险/执行 | 必需权限 | 版本、幂等与输出边界 |
| --- | --- | --- | --- |
| `data_sources.create@1` | R2，本地事务，串行 | `agent.run` + `data.manage` | Invocation key；URL 不得含凭据、query 或 fragment；review view 只含受限安全摘要。 |
| `matching.create_match@1` | R2，本地事务，串行 | `agent.run` + `analysis.run` | 固定 JobVersion 与 ResumeParseRun；同一 Action 只创建一条派生分析结果，且明确 `employment_decision=false`。 |
| `job_postings.import@1` | R2，本地事务，串行 | `agent.run` + `data.manage` | 单次 1–20 条、单条最多 100,000 字；固定 DataSource 版本；Action 摘要只保留内容 hash/长度，不复制原始 JD；批准后只创建 ImportTask。 |
| `graphs.generate_job@1` | R2，本地事务，串行 | `agent.run` + `knowledge.rebuild` | 固定已发布 JobVersion 与内容 hash；批准后原子写 `job.published` Outbox + Receipt，返回 `queued` 不表示 Neo4j 已完成。 |
| `emerging_jobs.analyze@1` | R2，本地事务，串行 | `agent.run` + `catalog.edit` | 创建一次 `emerging-role-discovery/1.5` 分析运行和候选记录；不创建正式岗位，也不是岗位发布审批。 |
| `data_sources.search@1`、`fields.search@1`、`skills.search@1`、`jobs.search@1` | R1，无副作用，并行读 | `agent.run` + 各自数据/目录读权限 | 返回有界业务投影；岗位候选可由 Neo4j 召回，但 PostgreSQL 必须复核 Workspace、发布版本和权限。 |
| `jobs.quality@1`、`jobs.status@1`、`jobs.evolution.get@1`、`ecosystem.trends@1` | R1，无副作用，并行读 | `agent.run` + 目录/数据读权限 | 只读质量、状态、兼容演化分析和缓存生态趋势；不得据此绕过岗位生成/优化接口的证据门禁。 |
| `graphs.get_job@1`、`graphs.get_field@1` | R1，无副作用，并行读 | `agent.run` + 图谱读权限 | 返回有界岗位/领域图谱；读取成功不等于投影已刷新。 |
| `imports.status@1`、`source_discovery.runs@1`、`evaluations.get@1` | R1，无副作用，并行读 | `agent.run` + 对应数据/评测读权限 | 查询真实任务、发现运行和评测状态；`queued/running` 不解释为业务完成。 |
| `matching.search@1`、`recommendations.get@1`、`learning_paths.get@1` | R1，无副作用，并行读 | `agent.run` + 分析读权限 | 读取已持久化的匹配和成长结果，不作录用决策。 |
| `resumes.search@1`、`resumes.profile@1` | R1，无副作用，并行读 | `agent.run` + 简历读权限 | 返回受限候选人投影；不向 Planner 暴露无关个人信息或原始全文。 |
| `emerging_jobs.candidates@1` | R1，无副作用，并行读 | `agent.run` + `catalog.read` | 查询分析候选列表/详情；候选状态不等于正式岗位状态。 |
| `web.search@1` | R1，外部网络读，并行执行 | `agent.run` + `data.read` | 只读有界 `title/url/snippet/source` 元数据，带 SSRF 防护；不落库，搜索摘要不作为正式事实。 |

五个 R2 Tool 的 ToolSpec 都允许 Human、AI 正式 Decision，但当前 runtime capability 只启用
Human；AI Authority/Grant 尚未启用。全部 R1 只读 Tool 都没有 Decision source，授权通过后直接执行。

`jobs.search@1` 采用 Claude Code 式“小目录、强类型、服务端执行”边界，不向 Planner 暴露
SQL/Cypher。`job_ids`、`name_query`、`field_codes`/`field_query`、`levels`、
`skill_ids`/`skill_names` 各筛选组之间为 AND；同一列表内为 OR。多技能默认要求全部命中，
也可显式选择 `skill_match=any`；技能关系可限定 `required`、`preferred` 或 `any`。
`limit` 为 1–20，至少提供 ID、名称、领域或技能之一，级别不能单独触发全目录扫描。
技能名称先按 PostgreSQL canonical name/alias 精确解析，无法解析的 ID/名称会随空结果或
有效候选一起返回。结果只包含已发布 JobVersion 的 2,000 字定义摘要、最多 8 条职责、
5 个场景和 40 个技能摘要，并标明截断状态与实际命中条件。

在 Planner 给出 R2 ToolCall 后，`AutomaticToolDecisionService` 还会检查当前用户消息是否明确
要求相应业务动作。创建数据源、人岗匹配、JD 导入、岗位图谱生成和新兴岗位分析都必须有明确动作意图；
否定句、教程询问、查询句不会自动进入 Action。这只是意图护栏，**不等于审批**；通过后
仍必须经过正式 R2 Action Decision。

`matching.create_match@1` 在提议阶段解析当前已发布 JobVersion 与最新成功的
ResumeParseRun，并把两个精确版本、内容 hash 和审批预览 hash 固化进 Action。执行阶段在
同一事务中重新读取并锁定这些版本，重新计算预览；任一内容或摘要漂移都会 fail closed。
成功写入的 `MatchResult` 保存 Action ID、JobVersion、ResumeParseRun、算法版本和 Tool 精确
版本，且数据库保证同一 Action 最多创建一条业务结果。

`job_postings.import@1` 在提议阶段读取当前 Workspace DataSource，把 source ID、状态、
trust level、`updated_at` 和内容 hash 固化到 Action。批准后在同一外层事务内重验并锁定
DataSource，调用现有 ImportService 创建 ImportTask、Raw/CleanedPosting 与 TaskItem，再与
成功 Receipt 和 RunEvent 一起提交；ImportWorker 继续负责后续抽取，不在 Agent 节点内跑
LLM。

`graphs.generate_job@1` 在提议与执行阶段都只接受当前已发布 JobVersion，并把岗位定义、
技能关系和抽取修订投影的摘要绑定到 Action。执行成功的线性化点是 `job.published` Outbox
与 ToolReceipt 的同事务提交；GraphSyncWorker 消费事件并写 Neo4j，因此 Tool 返回
`status=queued`，不能被前端解释成图谱已完成。

`emerging_jobs.analyze@1` 只执行确定性候选分析并保存 `emerging_role_*` 记录。它不调用
`generateAndPublishEmergingRole`，也不会把候选转成正式 `JobVersion`；当前正式新岗位的直接发布
仍由岗位库产品接口独立负责。Agent 对这个 R2 Tool 的 Human Decision 是“是否运行一次写库分析”，
不是“是否批准发布岗位”。

## 5. Action、Decision 与 Receipt

副作用链路必须保持如下关系：

```text
ToolInvocation (immutable exact call_id)
  -> ActionRequest (immutable input/action digest)
  -> ActionDecision (append-only, one current decision)
  -> ToolReceipt (one successful receipt per Action)
```

执行前必须同时满足：

1. 当前 Run、Supervision 和 RunLease fence 仍属于本 Worker attempt。
2. Invocation、Action、Decision 的 Workspace、Run、Tool 精确版本、输入摘要和 Action
   摘要一致，且 Decision 未过期、未失效。
3. 运行发起者在执行瞬间仍拥有 `agent.run` 与 Tool 所需业务权限。
4. Action 是当前 Decision 指向的待执行/批准动作，且没有可重放的 Receipt。

本地 Tool 的业务写入、成功 Receipt 和 Tool Event 必须在同一个数据库事务中提交。重试首先
读取现有 Receipt；同一 Action 的成功执行最多一次。失败的 ToolResult 也必须作为
Observation 回填同一 Graph 轨迹，不能绕过模型循环或把失败伪装成成功。

当前公开 API 只提供 Human Decision：`approve` 或 `deny`，要求 Action version、
Action SHA-256 digest 和 `Idempotency-Key`。AI 的 `approve` / `deny` 仍是正式的目标能力，
但只有在 DecisionAuthority、ModeGrant、RunDecisionGrant、AI review input/evidence、
服务端检查和执行前重验均落地后才可启用。

## 6. 外部 API 与访问边界

静态契约位于 `contracts/api/openapi.yaml`，路径相对于 `/api/v1`：

| 类别 | 已实现路径 |
| --- | --- |
| Session / Run | `POST /agent/sessions`、`POST /agent/sessions/{session_id}/runs`、`GET /agent/runs/{run_id}` |
| 交互输入 | `GET /agent/sessions/{session_id}/messages`、`POST /agent/runs/{run_id}/messages` |
| 控制 | `POST /agent/runs/{run_id}/pause`、`resume`、`cancel` |
| Action | `GET /agent/actions/{action_id}`、`POST /agent/actions/{action_id}/decision` |
| 事件 | `GET /agent/runs/{run_id}/events`、`GET /agent/events`、`WS /agent/events` |
| 运行运维 | `GET /agent/operations/observation`、`GET /agent/operations/rollout` |

所有 Agent HTTP 与 WebSocket 路由都要求当前 Workspace 的 `agent.run`，不接受 API key；
Action Decision 还会从不可变 Action 中读取并重验该 Tool 的精确业务权限，例如
`data_sources.create@1` 与 `job_postings.import@1` 要求 `data.manage`，
`matching.create_match@1` 要求 `analysis.run`，`graphs.generate_job@1` 要求
`knowledge.rebuild`，`jobs.search@1` 要求 `catalog.read`。Run 创建、输入回答、Action Decision 与
pause/resume/cancel 都必须携带 `Idempotency-Key`。创建 Run、Decision、提交回答成功时返回
`202`，表示命令已持久化并唤醒 Worker，不表示 Tool 已在 HTTP 请求内执行完毕。

## 7. 观测、发布与失败处理

- `GET /agent/operations/observation` 只聚合本机 `runtime/agent-observations` 的 usage
  记录；没有记录时返回零值，不向客户端泄露 provider 明细。
- `GET /agent/operations/rollout` 只读取本机 rollout 状态；无状态或状态文件损坏时回退
  `shadow`。当前该状态是观测/发布辅助信息，**不是** ToolAdmission 或权限的权威输入。
- rollout policy 规划阶段为 `shadow -> ask_me -> review_for_me -> full_access`。后两阶段
  不因存在 policy 类或只读 API 而自动开启运行时模式。
- retry、恢复上限、lease 丢失和不可恢复状态统一进入 Run 结算或 `manual_repair`；恢复前
  必须重新取得 lease 和精确 checkpoint head。

## 8. 新增或修改 Tool 的准入清单

在合并新的 Agent Tool 前，以下项目必须同时完成：

1. **契约**：精确 name/version、Pydantic 输入/输出、所有安全字段和 Schema digest。
2. **授权**：所需 RBAC、资源/用途校验、风险分类器、模式和 Decision source 的精确
   allowlist。
3. **副作用**：R2/R3 的 Action/Decision/Receipt、幂等键、并发/超时、对账与失败语义；
   外部副作用还需要 provider idempotency、dispatch intent 与 reconciliation。
4. **持久化**：必要的 model、Alembic、复合 Workspace/Run 外键和数据库唯一约束。
5. **执行**：在 Application Service 内完成业务写；不得从 Tool handler 直接持有 HTTP
   Session、绕过 Worker 或直接调用数据库。
6. **公开契约**：若暴露新 API，同步 OpenAPI、examples、Pydantic schema、Router 和
   route inventory 测试。
7. **验证**：覆盖成功、拒绝、撤权、digest/版本篡改、重复请求、并发/lease 丢失、失败
   回滚和隔离 PostgreSQL 重放。

## 9. 当前未交付项

以下均不能因设计文档、类定义或 rollout 枚举存在而被视为生产能力：

- AI Authority/Grant、AI review request/evidence、AI Decision commit 和 `review_for_me`。
- `full_access` 的短期执行授权和自动执行边界。
- AI/Policy Decision 下的细粒度资源用途 Grant，以及录用、淘汰、Offer、薪资等 R3 决策边界。
- 通用 RAG、长期记忆、开放式子 Agent、任意 MCP/URL/Shell Tool。
- 前端审批卡、前端 Agent 工作台全流程和目标部署库的最终验收。

## 10. 与 Claude Code 的结构映射

本实现参考 Claude Code 的“显式 query loop、精确 ToolCall ID、权限闸门、ToolResult 回填”
结构，但不复用其本地文件/Shell/MCP 信任模型：

| Claude Code 语义 | ARTIFEX 对应物 | ARTIFEX 的额外限制 |
| --- | --- | --- |
| `tool_use_id` | Run 内唯一 `call_id` / `AgentToolInvocation` | 不允许跨 Run 重绑。 |
| `canUseTool` | `ToolAdmissionService` + 当前 RBAC 重验 | 未通过即 fail-closed。 |
| `tool_result` | `ToolObservation` + `ToolReceipt` | 结果回填 Graph；业务副作用另有持久回执。 |
| Ask / permission mode | `waiting_input`、`waiting_decision`、`ask_me` | HTTP 只落命令/Decision，Worker 执行。 |
| query loop | `AgentQueryGraph` | 受预算、checkpoint、lease 与 Workspace 隔离约束。 |

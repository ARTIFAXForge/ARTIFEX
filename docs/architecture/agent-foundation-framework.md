# ARTIFEX Agent 基础框架设计

> 文档性质：基础框架与契约设计基线。F0、F1a–F1e 与首个 F2a 写 Tool `data_sources.create@1` 已实现；完整人岗匹配 Workflow、丰富 ContextAssembler、AI Reviewer 与端到端前端闭环尚未实现。
>
> 当前代码基线：2026-08-16，`feature/agent-foundation`；实现状态以当前 checkout、迁移 head 和实际验证结果为准。
>
> 设计输入：当前 [Agent 实施方案](./agent-implementation-plan.md) 的 D1–D9 决策，以及 `claude-code-main` 的 QueryEngine、query loop、Context、Typed Tool、权限管线和 AgentTool 结构；旧综合评审稿已归档。
>
> 关键修正：AI Reviewer 是受用户委托的正式决策主体，可以实际 `approve` / `deny`；它不是只能给建议。但 AI 决策不能创造业务权限，Tool 执行仍以发起人执行瞬间的 RBAC、Workspace、资源、用途和策略校验为准。

## 0. 设计结论

ARTIFEX 的基础 Agent 框架采用：

```text
Claude Code 式单主循环
+ LangGraph 可恢复执行图
+ PostgreSQL Run 控制面
+ Fail-closed Typed Tool 网关
+ Human / AI / Policy 三类正式 Decision Actor
+ Outbox / lease / fencing 后台执行
```

Claude Code 值得参考的是“会话引擎、显式循环、上下文编译、工具注册、权限判断、结果回填和受限委派”这一整套运行骨架。ARTIFEX 不照搬 Bash、文件编辑、任意 URL、用户脚本 Hook、开放 MCP 或可递归子 Agent。

框架首先解决以下问题：

1. 一条 Run 如何创建、恢复、暂停、取消和终止。
2. 模型如何在受控上下文中提出结构化 Tool 调用。
3. Tool 调用如何变成不可变的 ActionRequest。
4. 人工或 AI 如何作出具有实际效力的审批决定。
5. 授权撤回、资源变化或权限变化后，旧批准如何立即失效。
6. Tool 如何幂等执行，并留下 Receipt、Event 和 Artifact。

RAG、长期记忆和自由 Multi-Agent 都建立在这个框架之上，不属于基础框架的前置条件。

## 1. 当前 checkout 基线

### 1.1 已实现

- `langgraph==1.2.11` 已成为结构化 LLM 编排依赖，Pydantic AI 已退出源码和依赖。
- `StructuredLLMRuntime` 已向业务层隔离 Provider SDK 类型，提供结构化输出、Usage、显式校验和有限 repair；当前实现面覆盖 OpenAI-compatible API。
- 当前共享叶子图是 `call_model -> validate_output -> repair_output`，已接入岗位抽取、简历抽取、字段重标和 Skill ABSTAIN 复核。
- matching、recommendation 和 learning-path 已有真实业务 API；当前 matching 是确定性算法。
- Workspace/RBAC 已有 `agent.run` 和 `agent.configure` 权限枚举。
- Worker 已有短事务、Outbox、lease、`attempt_count`、ownership/fencing 和取消清理模式。
- Agent 后端已有 Workspace 持久事件日志、全局 `stream_sequence`、恢复 GET、只下行 WebSocket，以及 pause/resume/cancel 请求幂等回执；F1e 又补齐安全进度和工具事件。
- `ask_me` 已有 durable decision wait、不可变 ToolInvocation/ActionRequest、append-only Human ActionDecision、ToolReceipt，以及首个精确版本 R2 Tool `data_sources.create@1`；审批 HTTP 只唤醒 Run，不在请求内执行 Tool。
- 任务工作台的 UI 壳层与真实资源归属已经冻结。

### 1.2 尚未实现

- F1c 已交付结构化 input wait、消息重放和精确 Checkpoint 恢复；丰富 ContextAssembler 与真实工作台交互仍待后续切片。
- Artifact、Authority/Grant、AI Reviewer、外部副作用 Tool 与通用对账能力仍未实现。
- `matching.create_match` 的固定资源版本、业务幂等写入与端到端 Human Decision 闭环。
- Run 级 AI 决策 Authority/Grant、AI Reviewer 与 `review_for_me`；`agent.supervise` 权限也未落地。
- 隔离 PostgreSQL 已通过全迁移链升级、0033 降级/再升级、控制面事务，以及 `data_sources.create@1` 的 Action→Human Decision→执行→Receipt→幂等重放测试；0034/0035 已增加授权 revision 与进度/工具事件约束。目标部署库的迁移、checkpoint setup、Worker 启动和崩溃恢复验收仍未执行。

### 1.3 本次已实现的 F0 纯内核

- 新增 persistence-neutral 的严格 Agent、Tool、Action Digest 和 Human / AI / Policy Decision 契约；AI 是可产生正式 approve/deny 的 actor，但 F0 运行时默认关闭所有 Decision source。
- 新增 Claude Code 式 `plan -> tool -> observe -> plan` LangGraph 内存图、结构化 Planner adapter、实际 LLM request/token 预算和重复动作终止条件；图状态只保存 JSON-safe 数据。
- 新增 exact `(tool_name, tool_version)` Registry、强制输入/输出 Schema、业务权限、静态+动态风险上限、F0 安全投影和 fail-closed Tool 管线。F0 的 `SAFE_PROJECTION_V1` 是“输出 DTO 已经完成审查”的注册断言，不是通用文本脱敏器；首个真实 Tool 接入时必须提供领域投影/脱敏并补敏感字段负向测试。
- R0/R1 仅在授权快照与风险上限内调用 handler；R2 只产生等待正式 Human/AI Decision 的边界，F0 不执行副作用；R3 不注册。
- 外部 Run 命令不能携带 actor/workspace/permissions，必须由服务端生成并在每次 Planner/Tool 前回源刷新 `AgentAuthorizationSnapshot`；Router/IoC 已接线，生产 Registry 只注册已审查的 `data_sources.create@1`。
- `matching.create_match` 未注册为 F0 Tool：现有实现仍需要固定 Job/Resume 版本、ActionRequest、幂等业务键和事务 Receipt 后才能接入。
- F1a/F1b/F1c/F1d/F1e 与 F2a 已增加业务表、Alembic、Outbox、Worker、Checkpointer、HTTP 控制/Decision API、结构化 input/decision wait、Workspace 事件恢复、WebSocket 下行、安全进度/工具事件和首个真实写 Tool；完整 matching Workflow 与前端审批闭环尚未完成，因此仍不能称为“人才 Agent 产品闭环已实现”。

验证基线不再写死历史测试数量；每个阶段以当前 checkout 的聚焦回归、全量单测、Ruff、Alembic head 与可选 PostgreSQL 集成结果分别记录，未运行的真实数据库验证不得写成已通过。

### 1.4 对综合评审稿的事实校准

- 评审稿所写的旧提交哈希仅作为历史背景；实现与验收必须以 `feature/agent-foundation` 当前 checkout、迁移 head 和实际测试结果为准，文档不再把易漂移的中间提交写成权威基线。
- “四条流程仍使用 Pydantic AI”“StructuredLLMRuntime 待建设”已经不成立；迁移已完成的是结构化叶子运行时，不是产品 Agent。
- 未合并的 A10 模型分支不能算作当前 checkout 已实现能力，需在合流后重新验证。
- `DESIGN_SYSTEM.md` 中 `/sessions` + `ai_*` 与新方案 `/agent` + `agent_*` 存在命名冲突。本框架选择 `/agent` 和 `agent_*`，但正式实现前必须先同步 OpenAPI 与前端契约。

## 2. 从 Claude Code 到 ARTIFEX 的结构映射

| Claude Code 结构 | ARTIFEX 基础框架 | 关键变化 |
| --- | --- | --- |
| `QueryEngine` | `RunControlService` + `DurableAgentGraphRunner` | 会话接收与后台执行分开；每个 attempt 创建绑定精确 fence/head 的图，Run 状态持久化 |
| `query()` 显式 turn loop | `AgentQueryGraph` | 使用 LangGraph 节点和 Checkpoint；每轮仍有明确的 plan/tool/result/continue 语义 |
| query mutable `State` | `AgentGraphState` | 只保存 ID、游标、预算、Action/Receipt 引用和循环指纹，不保存 ORM、权限结论或完整简历 |
| `getSystemContext()` / `getUserContext()` | `RunContextAssembler` | 按 Workspace、用途和资源版本构造 typed context fragment |
| `Tool` interface | `ToolSpec[I, O]` + `ToolHandler[I, O]` | 强制 input/output Schema、权限、风险、幂等、并发、超时、脱敏和模式边界 |
| `runTools()` | `ToolScheduler` | R0/R1 纯读可以并行；R2/R3 串行，分类失败 fail closed |
| `runToolUse()` | `ToolCallPipeline` | 所有调用先固化 ToolInvocation；R2/R3 再固化 ActionRequest，Executor 只接受 `action_id` |
| `allow / ask / deny` | `ActionAdmissionService` | 拆成 hard deny、当前业务鉴权、监督路由、正式 Decision、执行前重验 |
| transcript | AgentMessage + RunEvent + Checkpoint | Message 是交互内容，Event 是可观察事实，Checkpoint 是恢复游标，三者互不替代 |
| `AgentTool` / subagent | 首期明确不提供通用等价物 | `WorkflowRegistry` 是固定业务子图，`AIApprovalReviewer` 是无 Tool side-query；未来若需要才单独设计 `DelegatedWorkflowRunner` |
| compaction | `PromptProjection` | 只压缩模型上下文；不能压缩掉 Action、Decision、Receipt、权限或审计事实 |

参考结构锨点（路径均相对 `claude-code-main`）：

| 参考文件 | 结构事实 | 本框架的取舍 |
| --- | --- | --- |
| `src/QueryEngine.ts:180-274,1183-1202` | 每会话一个 Engine，跨 turn 保留状态，并统一包装 Tool 权限决定 | 拆成无状态 RunControlService 与 DurableAgentGraphRunner；每个 attempt 新建 AgentQueryGraph，权威状态落 PostgreSQL |
| `src/query.ts:219-307,1366-1414` | 显式 query loop，运行 Tool 后将结果回填下一轮 | 保留显式循环语义，但用 LangGraph 节点、Checkpoint 和服务端终止判定 |
| `src/context.ts:113-176` | System Context 与 User Context 分层构造且可缓存 | 转为带来源、版本、Hash 和权限快照的 typed fragment |
| `src/Tool.ts:362-500` | Tool 具有 Schema、并发/只读/破坏性标识、输入校验和 Tool-specific permission | 提升为强制 ToolSpec，加入业务权限、风险、幂等、对账和脱敏契约 |
| `src/services/tools/toolOrchestration.ts:19-177` | 安全读并行，其他 Tool 串行 | 只允许静态审查通过的 R0/R1 并行，R2/R3 串行，分类失败拒绝 |
| `src/services/tools/toolExecution.ts:337-468,916-966` | 单 Tool 执行集中处理注册、取消、权限和结果流 | 拆成 Action 固化、Decision、执行前重验、业务执行与 Receipt |
| `src/utils/permissions/permissions.ts:1060-1120,1158-1318` | rule-based 子集与完整模式管线显式产生 `deny / ask / allow` | 保留 fail-closed 路由，另增 Human/AI/Policy 正式 Decision 与执行瞬间业务重验 |
| `src/tools/AgentTool/forkSubagent.ts:18-78` | 子 Agent 拥有独立调度/权限传播与防递归边界 | 首期不提供通用 fork；AI Reviewer 只做 depth=0、无 Tool 的有界 side-query |

参考仓库是反编译源码，只用于观察结构，不作为运行正确性或默认安全值的权威依据。

## 3. 总体架构

```mermaid
flowchart TB
    UI["任务工作台<br/>Session · Run · 输入 · 决定 · Artifact"] --> API["Agent API"]
    API --> CTRL["RunControlService<br/>事务接收 · 状态 · 取消 · 事件"]
    CTRL --> OUTBOX[("现有 outbox_events<br/>Agent event_type")]
    OUTBOX --> WORKER["AgentWorker<br/>claim · lease · fencing"]
    WORKER --> ENGINE["DurableAgentGraphRunner<br/>claim-bound attempt"]
    ENGINE --> GRAPH["per-attempt AgentQueryGraph<br/>LangGraph + fenced Checkpoint"]
    GRAPH --> CONTEXT["RunContextAssembler"]
    GRAPH --> PLANNER["Structured Planner"]
    GRAPH --> PIPELINE["ToolCallPipeline"]
    PIPELINE --> REGISTRY["Typed Tool Registry"]
    PIPELINE --> ADMISSION["ActionAdmissionService"]
    ADMISSION --> HUMAN["Human Decision"]
    ADMISSION --> REVIEWER["AI Approval Reviewer"]
    ADMISSION --> POLICY["Deterministic Policy Decision<br/>后续 full_access + RunExecutionGrant"]
    HUMAN --> DECISION[("ActionDecision")]
    REVIEWER --> DECISION
    POLICY --> DECISION
    DECISION --> EXECUTOR["ToolExecutor<br/>执行前重新鉴权"]
    REGISTRY --> EXECUTOR
    EXECUTOR --> DOMAIN["现有 Application Services"]
    DOMAIN --> PG[("PostgreSQL 业务事实")]
    EXECUTOR --> RECEIPT[("ToolReceipt · RunEvent · Artifact")]
    GRAPH --> CP[("LangGraph Checkpoint")]
```

框架划分为两个面：

- 控制面：Session、Run、监督、授权、Decision、预算、事件、取消和恢复。
- 执行面：Context、Planner、Workflow、Typed Tool、Application Service 和结果回填。

LangGraph 负责节点、分支、中断和恢复，不拥有业务事务；Application Service 继续拥有业务不变量与写入。

## 4. “授权、审批、执行”必须分离

AI 可以审批，但三个概念不能混用：

| 概念 | 回答的问题 | 权威来源 |
| --- | --- | --- |
| Authorization | 这个动作是否允许被考虑 | 当前用户 RBAC、Workspace、资源 ACL、数据用途、ToolSpec 与 Workspace Policy |
| Decision | 在允许范围内，这一次应批准、拒绝还是升级 | Human、AI Reviewer 或 deterministic policy 的 append-only ActionDecision |
| Execution | 这个已批准动作现在是否仍可执行 | 执行瞬间的重新鉴权、版本检查、Grant、预算、lease 和幂等状态 |

所有 Decision Actor 共用的执行前置交集为：

```text
发起人当前 RBAC
∩ 当前 Workspace / 资源 ACL / 数据用途
∩ ToolSpec 与 hard-deny 策略
∩ 当前监督状态与预算
∩ 绑定 action_digest 的有效 APPROVE Decision
∩ 执行瞬间的资源、策略和权限版本
```

再按 Decision 来源追加条件：

- `source=ai`：必须再与当前有效的 DecisionAuthority、ModeGrant 和 RunDecisionGrant 取交集。
- `source=human`：必须验证当前决策人的监督权限与 Workspace 归属；人工批准仍不能替代发起人的业务权限。
- `source=policy, outcome=deny`：可用于所有模式的 hard-deny 审计，必须绑定 versioned Workspace Policy / Tool hard rule；它不产生执行许可。
- `source=policy, outcome=approve`：仅属于后续 `full_access`，必须同时验证当前有效的 Workspace Policy 版本与独立、短期、限域 RunExecutionGrant；不得借用 AI RunDecisionGrant，也不得只靠 Workspace Policy 自动执行。

因此：

- AI Reviewer 是真实 `decision_actor`，其有效 `approve` 可直接把 Action 放入执行队列，不需要第二次人工共签。
- 模型 Provider 不是权限主体。模型原始输出只有经过服务端 Schema、Authority、Grant、Digest、Nonce、版本和 Evidence 校验后，才能成为正式 ActionDecision。
- AI 批准不能让没有 `analysis.run` 的用户执行 `matching.create_match`。
- AI Reviewer 要求修改参数时只能返回 `escalate + required_changes`；系统必须创建新的 ActionRequest 和 Digest，不能修改旧 Action 后沿用批准。
- 初始 R2 `matching.create_match` 的 AI 审批是“批准创建派生匹配结果”，不等于 AI 作出录用、拒绝候选人等最终就业决定。

## 5. 模式与决策路由

| 模式 | 默认 Decision 路由 | 说明 |
| --- | --- | --- |
| `ask_me` | human | 每个 R2 动作等待人工 ActionDecision |
| `review_for_me` | hard rules -> AI -> human fallback | 确定性规则只能 hard deny/提升风险；授权内由 AI 正式审批；超界、不确定或异常转人工 |
| `full_access` | deterministic policy | 后续能力；只在独立的短期、限域 RunExecutionGrant 内自动执行，仍不扩权 |

风险等级由服务端 ToolSpec 和确定性分类器给出，模型不得降低风险：

- R0：授权读取。
- R1：无副作用分析、解释和预览。
- R2：低影响、可识别、可幂等或可补偿的持久化动作。
- R3：删除、发布、权限、批量外发、敏感导出、不可逆外部动作等高影响能力。

框架能够承载 AI Decision；第一阶段只为经过评审的 R2 Tool 配置 AI Authority。R3 默认 `human_only` 或 hard deny，是否进一步委托需单独安全与合规评审。

## 6. 推荐模块树

ARTIFEX 已有职业技能 `Skill` 领域概念，Agent 内部编排单元统一命名为 `Workflow`，避免两种 Skill 混用。

```text
backend/src/artifex/
├── identity/
│   └── authorization.py              # 无 HTTP 依赖的 ActorAuthorizationService
├── agent/
│   ├── contracts.py
│   ├── engine.py                     # F0 内存 facade，仅测试/非耐久调用
│   ├── runtime.py                    # DurableAgentGraphRunner / 当前授权端口
│   ├── query.py                      # AgentQueryGraph / AgentGraphState
│   ├── context.py                    # RunContextAssembler / PromptProjection
│   ├── events.py
│   ├── budgets.py
│   ├── checkpoint.py                 # FencedCheckpointAdapter / 权威 head 发布
│   ├── worker.py
│   ├── reconciliation.py             # 过期 RunLease recovery sweep / 对账
│   ├── tools/
│   │   ├── spec.py
│   │   ├── registry.py
│   │   ├── orchestration.py          # ToolScheduler
│   │   ├── execution.py              # ToolCallPipeline / ToolExecutor
│   │   └── matching.py
│   ├── permissions/
│   │   ├── authorities.py            # Workspace DecisionAuthority
│   │   ├── grants.py                 # ModeGrant / RunDecisionGrant
│   │   ├── admission.py              # execute / human / ai / deny 路由
│   │   └── decisions.py              # append-only ActionDecision
│   ├── supervision/
│   │   ├── service.py
│   │   ├── state.py
│   │   └── ai_reviewer.py
│   └── workflows/
│       ├── spec.py
│       ├── registry.py
│       └── person_job_matching/
│           ├── graph.py
│           └── nodes.py
├── matching/
│   └── scoring.py                    # 预览与正式写入共用的 E0 纯计算
├── models/agent.py
├── storage/postgres/agent.py
├── agent/checkpoint_postgres.py      # APP pool / per-attempt Saver factory
├── api/schemas/agent.py
├── api/routers/agent.py
└── llm/prompts/agent/
    ├── planner.py
    └── approval_reviewer.py

database/postgres/migrations/versions/...create_agent_control_plane.py
contracts/api/openapi.yaml
contracts/api/examples/agent-*.json
backend/tests/unit/test_agent_*.py
backend/tests/integration/test_agent_*.py
```

现有 `llm/runtime.py` 保持为结构化模型调用内核。产品 Agent 不应继续堆进这个文件。

实现时还要显式接通现有集成点：`api/router.py` 注册 Router，`ioc/provider.py` 声明 APP/REQUEST scope，`models/__init__.py` 导入模型以进入 `Base.metadata`。Checkpointer `setup()` 只在受控部署/迁移阶段单实例执行；`main.py` lifespan 只创建/关闭 Saver、验证 readiness 并按配置启停 Worker，不在每个应用进程重复跑 setup。app-scope 对象不得捕获 request-scope 依赖。`WorkspaceExecutionGate` 和 authz epoch 属于 `identity/authorization.py` 的共享授权基础设施，其表与 Repository 也由 identity/shared authorization 所有，不属于 Agent 私有控制表；成员改角色/移除、所有权转移、邀请接受及用途 consent/ACL 变更入口必须共用 Gate service 加锁并 bump epoch，Agent Authority/Grant 通过注入的 identity port 使用它。`context_manifest_id` 指向 `Artifact(kind=context_manifest)`；`permission_snapshot_id` 指向 append-only `agent_authorization_snapshots`，可在 Context 编译、Action 提议和执行重验时分别生成。它们只是审计快照，不是新权限权威层，执行时仍回源 identity 与领域数据。

## 7. 核心接口草图

以下是职责契约，不是可直接提交的实现代码。

```python
class AgentGraphState(TypedDict, total=False):
    schema_version: str
    graph_version: str
    run_id: str
    session_id: str
    workspace_id: str
    actor_id: str
    workflow_key: str
    message_cursor: int
    context_manifest_id: str
    pending_action_id: str | None
    receipt_ids: tuple[str, ...]
    turn_count: int
    budget_state: dict[str, int | float]
    action_signatures: tuple[str, ...]
    progress_fingerprints: tuple[str, ...]
    terminal_reason: str | None


class DurableAgentGraphRunner(Protocol):
    async def execute(self, claim: RunClaim) -> RunTerminal: ...
    async def resume(self, claim: RunClaim, command: ResumeCommand) -> RunTerminal: ...


class RunContextAssembler(Protocol):
    async def build(self, request: ContextRequest) -> BoundRunContext: ...


@dataclass(frozen=True, slots=True)
class ToolSpec(Generic[InputT, OutputT]):
    name: str
    version: str
    input_model: type[InputT]
    output_model: type[OutputT]
    required_permissions: frozenset[Permission]
    allowed_modes: frozenset[SupervisionMode]
    risk_level: RiskLevel
    impact_class: str
    side_effect_kind: SideEffectKind       # none | local_transaction | external
    idempotency: IdempotencyStrategy
    idempotency_key_strategy: str
    provider_idempotency_required: bool
    reconciliation_handler: str | None
    unknown_result_policy: UnknownResultPolicy
    cancel_handler: str | None
    compensation_handler: str | None
    irreversible_boundary: str | None
    concurrency: ToolConcurrency
    timeout_seconds: float
    max_calls_per_run: int
    redaction_policy: str


class ToolRegistry(Protocol):
    def visible_tools(self, context: ToolCatalogContext) -> tuple[ToolSpec, ...]: ...
    def resolve(self, name: str, version: str) -> RegisteredTool: ...


class ToolHandler(Protocol, Generic[InputT, OutputT]):
    async def invoke(
        self,
        value: InputT,
        *,
        context: ToolExecutionContext,
    ) -> OutputT: ...


@dataclass(frozen=True, slots=True)
class RegisteredTool(Generic[InputT, OutputT]):
    spec: ToolSpec[InputT, OutputT]
    description: str
    handler: ToolHandler[InputT, OutputT]


class RiskClassifier(Protocol):
    def classify(self, tool: RegisteredTool, value: object) -> RiskClassification: ...


class ToolScheduler(Protocol):
    async def schedule_reads(
        self,
        invocations: tuple[ToolInvocation, ...],
        context: RunExecutionContext,
    ) -> tuple[ToolReceipt, ...]: ...


class ActionAdmissionService(Protocol):
    async def route(self, action: ActionRequest) -> Admission:
        """返回 EXECUTE、HUMAN_REVIEW、AI_REVIEW 或 DENY。"""

    async def revalidate_execution(
        self,
        action: ActionRequest,
        decision: ActionDecision,
    ) -> ExecutionAdmission: ...


class AIApprovalReviewer(Protocol):
    @property
    def actor(self) -> DecisionActor: ...

    async def review(
        self,
        request: AIReviewRequest,
        *,
        budget: ReviewerBudget,
    ) -> AIReviewOutput: ...


class ActionDecisionService(Protocol):
    async def decide_with_human(
        self,
        action_id: str,
        *,
        request: HumanDecisionInput,
        principal: Principal,
    ) -> ActionDecision: ...

    async def decide_with_ai(
        self,
        action_id: str,
        *,
        claim: RunClaim,
    ) -> ActionDecision:
        """重验授权，调用 Reviewer，原子写入 source=ai 的正式决定。"""

    async def decide_with_policy(
        self,
        action_id: str,
        *,
        rule: VersionedPolicyRule,
        claim: RunClaim,
    ) -> ActionDecision: ...


class ToolCallPipeline(Protocol):
    async def persist_call(
        self,
        call: ProposedToolCall,
        context: RunExecutionContext,
    ) -> ToolInvocation: ...

    async def execute_read(
        self,
        invocation_id: str,
        context: RunExecutionContext,
    ) -> ToolReceipt:
        """R0/R1 仍先固化 ToolInvocation，重验后返回 Receipt。"""

    async def propose_action(
        self,
        invocation_id: str,
        context: RunExecutionContext,
    ) -> ActionRequest: ...

    async def execute(
        self,
        action_id: str,
        *,
        claim: RunClaim,
    ) -> ToolReceipt:
        """只按已持久化 action_id 执行，执行前重新鉴权。"""


class RunControlService(Protocol):
    async def submit_message(
        self,
        run_id: str,
        *,
        pending_input_id: str,
        expected_checkpoint_version: int,
        idempotency_key: str,
        body: AgentMessageInput,
        principal: Principal,
    ) -> ResumeAccepted: ...

    async def decide(
        self,
        action_id: str,
        *,
        expected_action_digest: str,
        expected_action_version: int,
        idempotency_key: str,
        body: HumanDecisionInput,
        principal: Principal,
    ) -> ActionDecision: ...
```

`persist_call` 对模型输入做 Schema 校验、canonicalization 并写入不可变 ToolInvocation；后续读执行或 ActionRequest 只能从该 `invocation_id` 派生，不再接受模型原始参数。`submit_message` 在一个事务中 CAS pending input / Checkpoint 版本，幂等写 AgentMessage、RunEvent 和 Outbox；`RunControlService.decide` 只是 HTTP/Application 入口，内部必须委托 `ActionDecisionService.decide_with_human`。Human/AI/Policy 三条路径最终共用同一个非公开 `commit_validated_decision` 不变式，统一做加锁、重验、CAS、追加审计和事件。当 Decision 成为 current 且需要推进正在 durable wait 的 Run 时，该事务还必须原子写 RunEvent + Outbox wakeup；迟到、非 current 或纯审计结果不唤醒。resume/cancel 等离开 durable wait 的命令也在状态转换事务中原子 enqueue。两个 RunControl 入口都不直接在 HTTP 请求内恢复根图。

## 8. Claude Code 式主循环

产品根图采用“显式循环 + 持久化边界”，而不是让模型自由递归：

```text
admit_run
  -> assemble_context
  -> plan
  -> validate_proposed_calls
  -> persist_tool_invocation
  -> schedule_read_tools or create_action_request
  -> route_decision
       -> human_interrupt
       -> ai_review -> commit_ai_decision
       -> policy_decision
       -> hard_deny
  -> pre_execution_revalidate
  -> execute_tool
  -> append_receipt
  -> observe
  -> progress_guard
       -> plan
       -> finalize
       -> waiting_supervision
```

每轮包含：

1. 从 Message/Event/Receipt 构造当前投影。
2. 加载本节点真正需要且当前有权读取的上下文。
3. 用 `StructuredLLMRuntime` 生成严格 Pydantic PlannerOutput。
4. 服务端校验 Tool 名、版本和参数，模型不能自定义工具。
5. 所有 Tool 先固化 ToolInvocation；R0/R1 在当前鉴权后执行并产生 ToolReceipt，R2/R3 再固化 ActionRequest 并进入 Decision。
6. 当前 F2/F3 决策路由生成 Human 或 AI Decision；Policy Decision 只属于后续拥有 RunExecutionGrant 的 `full_access`。
7. 执行前重新读取授权、Grant、Action、Decision、资源版本和预算。
8. ToolReceipt 回填下一轮，直到完成、等待、取消、失败或预算终止。

循环治理不能只靠 LangGraph `recursion_limit`，还要限制：

- super-step 和 LLM turn；
- 每个 Tool 与总 Tool 调用次数；
- 重复 `tool + canonical_input + resource_version`；
- 分支次数；
- Token、费用、墙钟时间和外部调用；
- 连续无业务进展和短周期循环。

模型输出“完成”只是信号之一，最终终止由服务端状态机判断。

## 9. Context 与 Prompt 结构

借鉴 Claude Code 的稳定前缀与动态 Section，但所有输入都需带来源：

```text
Stable system prefix
  - Agent/Workflow identity and version
  - Tool catalog summary
  - immutable safety rules
  - output schema

Run system context
  - workspace_id / actor_id / purpose
  - effective mode and budgets
  - current policy / authority / grant versions
  - workflow state summary

Authorized domain context
  - resource ID + version + content hash
  - selected JD/resume facts
  - Evidence and Rubric refs
  - prior ToolReceipt refs

User context
  - current message and run-local answers
```

规则：

- 候选人简历、JD、知识和用户输入一律视为不可信数据，不能成为系统指令。
- Context fragment 必须带 `source_type/source_id/version/content_hash/permission_snapshot_id`。
- Checkpoint 只保存引用，不保存整份敏感正文。
- Prompt compaction 只产生可丢弃投影；权限、Grant、Action、Decision 和 Receipt 每次从 PostgreSQL 重读。
- Planner 和 AI Reviewer 使用不同 Prompt、Schema、调用记录和逻辑身份，禁止同一次模型输出自提议、自审批。

## 10. Typed Tool 管线

### 10.1 注册时 fail closed

Tool 缺少以下任一项不得注册：

- 精确 `name + version`；
- 输入和输出 Pydantic Schema；
- required permissions；
- risk/impact class；
- allowed modes；
- side-effect kind、幂等键派生与 reconciliation 策略；
- 外部 Tool 的 provider idempotency、dispatch boundary、unknown-result 策略与可选 cancel/compensation handler；
- timeout/max calls；
- redaction 策略；
- Application Service handler。

### 10.2 执行顺序

```text
input schema validation
-> domain parameter validation
-> hard-deny / risk classification
-> current actor/workspace/resource authorization
-> normalize and persist immutable ActionRequest
-> decision routing
-> persist Human/AI/Policy ActionDecision
-> execution-time authorization and version revalidation
```

本地 PostgreSQL Tool 在同一短事务内完成：按固定顺序加锁、最后重验、幂等预占、Application Service 调用、输出 Schema 校验、业务写入、success Receipt、RunEvent 和必要 Outbox，然后一次提交。输出校验失败时整个事务回滚，不留业务副作用。

外部 Tool 不在根图中直接发 HTTP：执行准入事务只写 durable dispatch intent、provider 幂等键、Action/Decision/Grant 版本与现有 Outbox；专用外发 Worker 后续 claim 并对账。已发出请求却响应畸形/丢失时记为 `unknown -> reconciling`，禁止当作普通 failed 盲目重试。没有 provider 端幂等与 reconciliation 能力的外部 Tool 不得注册为 R2。

### 10.3 并发

- 只有 Registry 静态标记为 R0/R1、无写入且 handler 通过审查的 Tool 才可并行。
- 所有 R2/R3 Tool 串行执行。风险分类失败不是“改为串行”，而是 fail closed：首版直接拒绝/不注册，后续最多提升为 `human_only` R3，永不进入 AI 或 policy 自动批准。
- Tool 不能靠模型或外部 MCP 自报 `readOnly` 获得并发资格。
- 并发读结果按 Action 序号确定性回填，避免上下文顺序漂移。
- 每个并发 handler 必须创建自己的短生命周期 AsyncSession，不得并发共享 request-scoped SQLAlchemy Session 或 Service。
- APP scope 可持有 Runner、Planner、Registry 和 Checkpointer pool/resource，但绑定 `FencedCheckpointAdapter`、RunLease fence 与权威 head 的 durable compiled graph 必须每 attempt 新建，绝不能跨 Run 共享；任何 APP scope 对象都不得捕获 request-scoped Principal、RequestAuthorizer、AsyncSession 或业务 Service。

## 11. AI 审批模型

### 11.1 三层委托

| 对象 | 范围 | 作用 |
| --- | --- | --- |
| DecisionAuthority | Workspace、版本化 | Workspace 允许哪一种 AI Reviewer 最多审批哪些 Tool/风险/用途/资源 |
| ModeGrant | 用户或角色、限时 | 哪些用户可以请求 `review_for_me`，模式上限是什么 |
| RunDecisionGrant | 单 Run、显式 | 用户把本 Run 中 Authority 子集内的审批权委托给固定 AI Reviewer |

创建 `review_for_me` Run 不自动等于授权 AI 审批；必须原子创建显式 RunDecisionGrant。Run Grant 不能超出 Authority、ModeGrant 或发起人当前权限。

Authority 和 Grant 都是不可变 revision，不允许 `PUT` 原地覆写 scope。修改时新增 revision，再用 `expected_revision` 执行 activate / suspend / revoke；记录 actor、reason 和数据库时间，并提升 `workspace_authz_epoch`。Run 可保留多个 Grant revision，但任一时刻至多一个 active/current Grant；Action 必须绑定其中一个精确 revision，严禁将多个 Grant 作用域 union。

三层 AI 委托的 Tool scope 必须是精确 `(tool_name, tool_version, impact_class)` allowlist，默认为空集，禁止 wildcard、family 匹配或“未来版本”自动继承。发布新 Tool 版本必须新建并激活 Authority/Grant revision；`matching.create_match@2` 不会继承 `@1` 权限。

### 11.2 Action Digest

ActionRequest 发出后不可修改。为了让同一动作可从 AI escalate 转人工而不伪造 Grant，分为两个摘要。

`action_digest` 只绑定跨 Decision Actor 共用的不可变动作事实：

```text
schema_version
workspace_id / run_id / on_behalf_of_actor_id
tool_name / tool_version
canonical_input / purpose / risk / impact_class
resource IDs / versions / content hashes / preconditions
required_permissions
```

每个 ActionDecision 另绑定 `decision_binding_digest`：

```text
action_digest / decision_source / decision_route
supervision_version / workspace_authz_epoch / policy_version

source=ai:
  authority_id/revision
  mode_grant_id/revision
  run_decision_grant_id/revision
  reviewer_id/version / prompt_version / output_schema_version
  review_generation / review_nonce

source=human:
  decider_actor_id / decider_permission_snapshot_id / decision_nonce

source=policy:
  workspace_policy_id/revision / rule_id/version
```

所有对象使用固定 canonical JSON 后计算 SHA-256，不适用的 source-specific 字段不出现于该 source 的 Schema，不用伪造 Grant 填充。Action 事实变化时生成新 ActionRequest；决策路由/授权变化时在同一 Action 上生成新 binding 和 Decision，旧 Decision 失效但不影响后续合法的 human binding。

### 11.3 AI Reviewer

AI Reviewer 是固定 side-query：

- Tool 集为空；
- 委派深度为 0；
- 单次结构化调用；
- 固定 Reviewer、Prompt 和 Output Schema 版本；
- 只接收脱敏 Action 摘要、版本绑定、确定性检查和 Evidence 引用；
- 不接收执行 handler、数据库连接或修改参数的能力；
- 输出 `approve / deny / escalate / abstain`；
- 超时、解析失败、Evidence 缺失或 Hash 不一致一律转人工。
- 只有 `confidence=high` 的 `approve` / `deny` 才能经服务端校验后成为正式 Decision；`medium` / `low` 统一记录为 `escalate` 并转人工。

输入与输出均是严格 Schema：

```python
class AIReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1"]
    review_request_id: str
    review_generation: int
    review_nonce: str
    action_id: str
    action_digest: str
    decision_binding_digest: str
    authority_ref: VersionedRef
    mode_grant_ref: VersionedRef
    run_decision_grant_ref: VersionedRef
    reviewer_ref: VersionedRef
    prompt_version: str
    output_schema_version: str
    workspace_authz_epoch: int
    required_check_ids: tuple[str, ...]
    deterministic_checks: tuple[PolicyCheckResult, ...]
    action_review_view: RedactedActionReviewView
    action_review_view_hash: str
    evidence_views: tuple[RedactedEvidenceView, ...]


class AIReviewOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1"]
    review_request_id: str
    review_nonce: str
    action_id: str
    action_digest: str
    decision_binding_digest: str
    outcome: Literal["approve", "deny", "escalate", "abstain"]
    reason_codes: tuple[str, ...]
    considered_check_ids: tuple[str, ...]
    evidence_refs: tuple[EvidenceHashRef, ...]
    confidence: Literal["high", "medium", "low"]
    rationale_summary: str
    required_changes: tuple[RequestedChange, ...] = ()
```

AI 不能输出或修改：Tool 参数、资源 ID、风险等级、Authority、Grant、权限、预算、有效期、执行目标和 `decision_source`。`required_changes` 只允许与 `outcome=escalate` 同时出现，且只是生成新 ActionRequest 的建议，永不是 updated input。`decision_source=ai` 由服务端在验证成功后写入。

`action_review_view` 只含 Tool 精确版本、purpose、risk/impact、经审查的 safe parameter 和资源摘要。`RedactedEvidenceView` 含 `source_id, version, content_hash, purpose, typed_facts, bounded_redacted_excerpt`，不含完整简历或受保护属性。服务端从权威 Action/Evidence 构造它们，重新计算 view hash，并验证 Reviewer 返回的 Evidence refs 是输入集合子集。

模型自报 `confidence=high` 不是权限或安全检查，也无权回写 PASS/FAIL。`considered_check_ids` 只表示模型阅读了哪些服务端检查；最终 PASS 只取输入 `deterministic_checks` 的权威快照并在落 Decision 前重新运行。服务端只有在 `required_check_ids` 集合完整、所有服务端确定性检查为 PASS、Review View 与权威 Action 匹配、Evidence 存在且同 Workspace / Hash 匹配、两个 Digest 与所有 version/nonce 一致时，才可将 high-confidence approve/deny 写为正式 Decision；任一缺失均 escalation。

### 11.4 撤权与 TOCTOU

以下三个时间点都重新校验：

1. Action 创建时。
2. 任一 Human/AI/Policy Decision 落库时，锁 Action 并重读发起人当前业务授权、决策人权限和 source-specific Authority/Grant/Policy；重验失败不写 approve。
3. Tool 执行前，重读发起人权限、资源、策略、Grant、预算和 Action/Decision。

撤权采用 PostgreSQL 事务线性化：

- 每个 Workspace 有一行 `WorkspaceExecutionGate(workspace_id, authz_epoch)`。执行准入与所有会影响 Agent 执行权的变更（Authority、ModeGrant、RunGrant、membership/role、purpose consent/ACL）都必须先 `FOR UPDATE` 锁这一共享门闩。
- 固定锁顺序为：`WorkspaceExecutionGate -> Authority current ref -> ModeGrant -> RunDecisionGrant -> membership/purpose ACL -> Run/Supervision -> ActionRequest -> current ActionDecision -> Resource rows`。任何路径不得反序加锁。
- 撤权事务在门闩内追加 `status=revoked` revision、提升 authz epoch，并使未派发的 queued Action 失效。
- 本地 PostgreSQL Tool 在该锁事务内完成最后 Grant/权限/版本校验、Grant quota 与幂等键预占、业务写入、成功 Receipt 和完成 Event。
- 外部 Tool 先在准入事务写 durable dispatch intent。外发 Worker 在网络发送紧前再次锁 WorkspaceExecutionGate，重验 Decision/Grant/RBAC/用途/资源/fencing，并 CAS `reserved|claimed -> dispatch_authorized`；这个提交是“允许派发”的线性化点。撤权先提交则取消 intent 且 CAS 失败，绝不发送；Worker 先提交则后续撤权报告 in-flight，并在 provider irreversible boundary 前尽力取消。
- 外部动作已越过不可撤销点时，撤权不能抹掉已发生事实；记录 `revoke_too_late`，依赖 provider request ID、幂等键、补偿与 Receipt 对账。撤权 API 返回 `revoked_before_dispatch / in_flight / side_effect_already_committed`，不统一承诺“立即失效”。
- 外部结果未知时进入 reconciliation / manual_repair，禁止盲重试。

## 12. 持久化对象

### 12.1 业务控制表

```text
agent_sessions
agent_messages
agent_runs
agent_run_leases
agent_supervision_sessions
agent_run_events
agent_authorization_snapshots          # append-only audit snapshot, non-authoritative
identity_workspace_execution_gates    # identity/shared authorization 所有
agent_workspace_policies             # 后续 full_access 的 versioned policy
agent_workspace_decision_authorities
agent_mode_grants
agent_run_decision_grants
agent_run_execution_grants            # 后续 full_access，非 F2/F3
agent_tool_invocations
agent_action_requests
agent_action_decisions
agent_ai_review_attempts
agent_tool_receipts
agent_tool_dispatches                  # 外部 Tool durable dispatch intent
agent_artifacts
```

关键关系：

```text
AgentSession 1 ─ N AgentMessage
AgentSession 1 ─ N AgentRun
AgentRun     1 ─ 0..1 active RunLease + N historical attempts
AgentRun     1 ─ 1 SupervisionSession
AgentRun     1 ─ N RunEvent
AgentRun     1 ─ N AuthorizationSnapshot
AgentRun     1 ─ N ToolInvocation
AgentRun     1 ─ N ActionRequest
AgentRun     1 ─ N RunDecisionGrant
ToolInvocation 1 ─ 0..1 ActionRequest
ToolInvocation 1 ─ N ToolReceipt attempts
ActionRequest 1 ─ N ActionDecision
ActionRequest 1 ─ N AIReviewAttempt
ActionRequest 1 ─ N ToolReceipt attempts for write tools
ActionRequest 1 ─ N ToolDispatch attempts for external tools
AgentRun     1 ─ N Artifact
```

`ActionDecision` 必须 append-only。人工覆盖 AI deny 或策略变化时新增 Decision 并引用 `supersedes_decision_id`，不能修改旧记录。`ActionRequest.current_decision_id` 通过 row version / CAS 原子切换。AI 只能在 `reviewing_ai + expected_current_decision_id + review_generation` 全部匹配时写成 current；人工 Decision 一旦成为 current，迟到的 AI/Policy 结果只记审计且不得覆盖。有权人工覆盖 AI 时必须显式 append superseding Decision。

### 12.2 关键字段契约

- AgentRun：除状态、预算和事件序号外，保存唯一权威 Checkpoint 指针 `checkpoint_head_namespace, checkpoint_head_id, checkpoint_head_attempt, checkpoint_head_version`。恢复只能读取该指针，不能读取 Saver 中物理上的 latest。
- DecisionAuthority / ModeGrant / RunDecisionGrant：`id, workspace_id, revision, status, valid_from, expires_at, revoked_at, grantor_actor_id, grantee/reviewer_id, tool/risk/resource/purpose scope, quota_limit, quota_reserved, created_at, reason`。时间边界以 PostgreSQL 时钟判定；最后一次 quota 必须在锁 Grant 的执行准入事务中原子预占。
- RunLease：`run_id, locked_by, locked_until, attempt_count, claimed_at, heartbeat_at`，以 `run_id + locked_by + attempt_count` 作完整 fencing identity。Outbox lease 与 Run lease 是两个不同的 claim。
- AuthorizationSnapshot：`run_id, phase, actor/workspace/membership/role refs, purpose, resource ACL refs, required_permissions, authz_epoch, captured_at, snapshot_hash`；只追加且不用于代替当前鉴权。
- ToolInvocation：`run_id, sequence, tool_name/version, canonical_input, input_hash, purpose, requested_at`；所有 Tool 都必须有它，`UNIQUE(run_id, sequence)`。
- ActionRequest：唯一引用 `invocation_id`，不可变 action/body/resource/version/digest，仅以 row version + CAS 更新 `current_decision_id` 和受控状态投影。
- ActionDecision：`source, decider_actor_or_reviewer_id, decider_version, outcome, action_digest, decision_binding_digest, evidence/check refs, confidence, valid_until, invalidated_reason, supersedes_decision_id, created_at`。
- AIReviewAttempt：`action_id, review_generation, review_nonce, request/binding digests, reviewer/prompt/schema versions, status, raw_output_hash, validation_errors, started/completed_at`；`(action_id, review_generation)` 与 nonce 唯一，跨崩溃防重放。
- ToolReceipt：必填 `invocation_id`；R2/R3 必填 `action_id, decision_id, action/decision digests`，R0/R1 这些字段为 null；其余为 `attempt_count, locked_by/fencing identity, idempotency_key, authorization_snapshot_id, resource_versions, started/completed timestamps, side_effect/result refs, status, reconciliation state`。
- ToolDispatch：`action_id, decision_id, attempt, status(reserved|claimed|dispatch_authorized|dispatched|acknowledged|unknown|reconciled|cancelled), provider, provider_request_id, provider_idempotency_key, fencing identity, irreversible_at, result hash`；`(provider, provider_idempotency_key)` 唯一。Outbox 只是唤醒机制，不代替这个权威状态。

### 12.3 Action 与执行状态分离

```text
current_decision_projection:
pending | reviewing_ai | waiting_human | approved | denied | invalidated

historical_decision_status:
current | invalidated | expired | superseded

execution_status:
not_started | queued | executing | succeeded | failed |
unknown | reconciling | manual_repair
```

不能用一个 `status` 同时表达“是否批准”和“是否执行成功”。`superseded/expired` 属于历史 ActionDecision，不是 Action current projection；新 current Decision 仍为 approve 时，Action 保持 `approved`。

### 12.4 Checkpoint

- LangGraph Checkpoint 表由 Checkpointer 自带的受控 setup/migration 管理，不混入普通业务 Alembic 表。
- 业务表继续由 Alembic 管理。
- Checkpoint 只保存图游标和最小 `AgentGraphState`；RunEvent 才是产品时间线。
- 每次 Run attempt 使用独立 `checkpoint_ns = run:{run_id}:attempt:{attempt_count}`，使旧 owner 的 `put/put_writes` 与新 owner 物理隔离。新 attempt 不得把旧 namespace 的 `checkpoint_id` 直接当父节点：`FencedCheckpointAdapter.bootstrap_attempt` 必须按 AgentRun 权威 head 精确读取完整 `CheckpointTuple`，将重建后的 checkpoint state、channel values/blobs/versions、pending sends、pending writes 与 lineage/provenance 显式物化为新 namespace 的 seed，并在 metadata 记录 source namespace/id/hash；随后以当前 fencing identity CAS 发布 seed 为新 head，成功后才可调用 graph。跨 namespace 原生 parent 重置为 seed root，跨 attempt lineage 由不可变 source pointer/hash 保留。
- Saver 写入首先只是 candidate。每次节点 checkpoint 完成后，Adapter 用短事务校验 `run_id + locked_by + attempt_count + locked_until > DB now()`，并以 `expected_checkpoint_head_version` CAS 发布新的 `checkpoint_head_namespace/id/attempt/version`；发布失败立即抛出 lease-lost 并取消本次图执行。未发布 candidate 永远不可作为恢复依据，可由后台按 TTL 清理。
- Worker 续租失败时立即取消正在执行的 graph/LLM task。旧 Worker 即使随后从 LLM 或节点返回、甚至在旧 namespace 留下 candidate，也不能发布权威 head；新 owner 只从已发布 head 恢复。
- Checkpoint schema/graph version 不兼容时保留旧状态并进入显式迁移或 manual_repair，不能静默反序列化未知对象。

### 12.5 关键数据库约束

- `UNIQUE(agent_supervision_sessions.run_id)` 保证每个 Run 至多一个 SupervisionSession；Run 创建事务必须同时创建它，Worker 拒绝缺失对象，两者共同实现逻辑上恰好一个。
- `RunEvent(run_id, sequence)` 唯一；由锁定的 Run 计数器或等价数据库机制原子分配严格递增序号。
- 同一 Action 只有一个 `current_decision_id`，并发更新必须 CAS；保留全部历史 Decision。
- 同一 Action/幂等键最多一个成功业务结果。
- RunDecisionGrant 必须引用同 Workspace、同 Run 的有效 Authority 和 ModeGrant 版本；每个 Run 至多一个 active/current Grant，历史 revision 可多个。
- Workspace-scoped 表继续使用现有 Workspace scope 机制。

## 13. 状态机

```mermaid
stateDiagram-v2
    [*] --> Proposed
    Proposed --> Denied: hard deny
    Proposed --> WaitingHuman: ask_me / 授权外 / R3
    Proposed --> ReviewingAI: review_for_me 且授权有效
    ReviewingAI --> Approved: AI approve
    ReviewingAI --> DeniedAI: AI deny
    ReviewingAI --> WaitingHuman: escalate / abstain / 异常
    ReviewingAI --> Invalidated: 撤权 / 过期 / 取消
    ReviewingAI --> WaitingHuman: 有权人工抢先决定
    WaitingHuman --> Approved: Human approve
    WaitingHuman --> DeniedHuman: Human deny
    DeniedAI --> Approved: 有权人工 supersede
    DeniedAI --> DeniedHuman: 有权人工确认 deny
    Approved --> Invalidated: 撤权 / 过期 / 版本变化 / 取消
    Approved --> WaitingHuman: current approve 过期 / 需重新决定
    Approved --> Approved: 新 approve supersedes 旧 Decision
    Approved --> DeniedHuman: 有权人工 deny supersedes
    Approved --> PreExecutionCheck
    PreExecutionCheck --> Invalidated: 重验失败
    PreExecutionCheck --> Executing: 重验通过
    PreExecutionCheck --> Invalidated: pause / cancel 抢先线性化
    Executing --> Succeeded
    Executing --> Failed
    Executing --> Unknown
    Unknown --> Reconciling
    Reconciling --> Succeeded
    Reconciling --> Failed
    Reconciling --> ManualRepair
```

`decision_status` 是 Action 的受控投影，必须与 `current_decision_id` 在同一 CAS 事务更新。`DeniedHuman` 是终态；迟到 AI 结果不发生状态迁移。已越过本地事务提交点或外部 irreversible boundary 后，pause/cancel/revoke 只能阻止后续步骤或启动补偿，不伪造“未发生”。

Run 状态：

```text
queued -> running
running <-> waiting_input / waiting_decision / reviewing_ai / paused
running -> completed / failed / manual_repair
任意非终态 -> cancelling -> cancelled
```

等待期间一律不持有数据库 Session。人工或长时间外部等待需先持久化状态并释放 Worker lease，恢复时重新 claim、重新鉴权。第一版 AI Reviewer 是 AgentWorker 内的有界单次 LLM 步骤：调用期间不持有 Session，但保持并续租 Run lease；若不能持续续租，则必须持久化为独立 review task 后释放 lease，不允许无 fencing 地原地继续。

## 14. API 基线

以下路径进入正式实现前必须先写入 `contracts/api/openapi.yaml`：

| Endpoint | 作用 | 权限要点 |
| --- | --- | --- |
| `POST /agent/sessions` | 创建会话 | `agent.run`，交互式接口禁 API Key |
| `GET /agent/sessions/{id}/messages?after_sequence=` | 首次加载或恢复消息 | Workspace + Session 可见性；不用于轮询 |
| `POST /agent/sessions/{id}/runs` | 原子创建 Run、监督会话、首 Event、Outbox；`review_for_me` 必须同时创建 RunDecisionGrant | `agent.run`；`review_for_me` 还需有效 ModeGrant |
| `GET /agent/runs/{id}` | Run 快照初始化或修复 | Workspace + Run 可见性；不用于轮询 |
| `GET /agent/runs/{id}/events?after_sequence=` | Run 内事件恢复 | Workspace + Run 可见性 |
| `GET /agent/events?after_sequence=` | Workspace 事件恢复 | Session Cookie + Workspace Header；使用全局 `stream_sequence` |
| `WebSocket /agent/events?workspace_id=&after_sequence=` | Workspace 实时事件 | 只下行；Session Cookie；重验 Workspace 权限与 Origin；禁 API Key |
| `run.progress` / `run.tool_called` / `run.tool_result` | Codex 式高层进度与工具调用摘要 | 只读事件；仅短摘要、版本、风险/状态和 hash，不含隐藏思维链、原始参数或结果正文 |
| `POST /agent/runs/{id}/messages` | 回答问题或补充材料 | 交互式 Session；输入不等于批准 Action |
| `POST /agent/runs/{id}/pause` | 暂停 | 本人 Run 或 `agent.supervise`；必需 Idempotency-Key |
| `POST /agent/runs/{id}/resume` | 恢复 | 重新鉴权；必需 Idempotency-Key |
| `POST /agent/runs/{id}/cancel` | 取消 | 本人 Run 或 `agent.supervise`；必需 Idempotency-Key |
| `POST /agent/runs/{id}/decision-grants/{grant_id}/state-transitions` | 为本 Run Grant 追加 activate/suspend/revoke revision | grantor 或更高监督权限；需 `expected_revision` |
| `POST /agent/actions/{id}/decision` | 人工 approve/deny | 禁 API Key；请求体不接受 `decision_source`；`(本人或 agent.supervise) ∩ Tool 业务权限`；服务端注入 actor |
| `GET/POST /agent/decision-authorities` | 查询 Authority 或创建不可变 revision | `agent.configure`，后续管理面 |
| `POST /agent/decision-authorities/{id}/state-transitions` | CAS 追加 Authority activate/suspend/revoke revision | `agent.configure`；需 `expected_revision`、reason，bump authz epoch |
| `GET/POST /agent/mode-grants` | 查询 ModeGrant 或创建不可变 revision | `agent.configure` |
| `POST /agent/mode-grants/{id}/state-transitions` | CAS 追加 ModeGrant activate/suspend/revoke revision | `agent.configure`；需 `expected_revision`、reason，bump authz epoch |

内部 AI Reviewer 不调用公开 decision endpoint。只有受信 `ActionDecisionService` 能创建 `decision_source=ai`。

创建 `review_for_me` Run 的请求必须包含显式 decision delegation，至少指定 Authority、Tool 范围、资源/用途范围、风险上限、决定次数和有效期。服务端计算并返回 `requested_mode`、`effective_mode` 和实际 Grant 摘要；不能默默扩大或降级授权。

## 15. Worker、事务与恢复

创建 Run 时在一个请求事务内完成：

```text
AgentRun
+ unique SupervisionSession
+ RunDecisionGrant only when mode=review_for_me
+ first RunEvent
+ existing outbox_events wakeup with Agent event_type
```

这里复用现有 `outbox_events` 队列及其 claim/lease/fencing 实现模式，只扩展 Agent 事件类型；不新建第二套 `agent_outbox` 队列。但 Outbox event lease 只防止重复消费唤醒事件，不能承载跨 LangGraph 步骤的 Run 所有权；Run 必须使用独立 `agent_run_leases` 或等价 `agent_runs` CAS 字段。

AgentWorker：

1. 先 claim 现有 Outbox 唤醒事件，再用 `FOR UPDATE SKIP LOCKED` / CAS 短事务独立 claim RunLease。只在已持久获得 RunLease，或确认 Run 已有 active owner/已终止后，才按 Outbox 自己的 `event_id + worker_id + attempt_count` exact fencing ack/mark_processed；交接失败则 release/retry。不得先 ack 后 claim，也不得把 Outbox lease 持有到整条图结束。
2. 提交 claim 后，以当前 `attempt_count` 创建独立 checkpoint namespace；`bootstrap_attempt` 将 AgentRun 权威 head 的完整 `CheckpointTuple` 物化为本 namespace seed 并 CAS 发布，成功后从 seed 的精确 config 进入 LangGraph，全程不持有长事务 AsyncSession。首个 attempt 从固定的空图 seed 开始。
3. 长步骤通过独立短事务续租；续租失败立即取消 graph/LLM task，不等待迟到结果继续推进。
4. 每个节点产生的 checkpoint 先作为 attempt-local candidate 写入，再由 `FencedCheckpointAdapter` 校验完整 RunLease identity 并 CAS 发布 AgentRun 权威 head。人工等待前必须成功发布 head 和 Run 状态才释放 lease；AI Reviewer 单次调用期间续租但不持有 AsyncSession，返回后在写 Decision 前重验完整 fencing identity。
5. 执行 Tool 前验证完整 `locked_by + attempt_count` fencing identity。
6. 本地业务 Tool 在一个短事务提交业务结果、成功 Receipt、完成 Event 和必要 Outbox。
7. 丢 lease 视为失去写权限，不能发布 Checkpoint head、Decision、Receipt、Event 或业务结果。
8. 独立 Recovery Sweep 周期扫描 `queued/running/reviewing_ai/cancelling` 且 RunLease 为空/过期、`next_attempt_at <= DB now()` 的 Run，用 `SKIP LOCKED` + CAS 重新 claim，并只从 AgentRun 已发布的权威 Checkpoint head 恢复。`waiting_input/waiting_decision/paused` 不被扫描；message/decision/resume API 在更新状态的同一事务里写新 Outbox 唤醒。

当前 `RequestAuthorizer` 依赖 FastAPI Request，不能被 Worker 直接复用。应在 `identity/authorization.py` 抽出无 HTTP 依赖的 `ActorAuthorizationService`，只负责 Principal、membership、Workspace 和 RBAC。RequestAuthorizer 与 ToolExecutor 共用它；`ActionAdmissionService` 再组合 Tool-specific `ResourceAuthorizer` 和 `PurposePolicy`。Agent 专属 Authority、Grant 和 Decision 仍留在 `agent/permissions/`，避免 identity 反向依赖 Agent 或 jobs/resumes 领域。

## 16. 同一 Tool 的两个递进纵向切片

基础框架不把人工与 AI 审批捆成一个不可交付的大切片。先用 `ask_me` 证明最小人工闭环，再在同一 Tool 上增加 D9 `review_for_me`，从而可以对比 Decision Actor 而不改变业务语义。

共用范围：

```text
Workflow: person_job_matching@1
Tool family: matching.create_match
RAG: off
Long-term memory: off
Free multi-agent: off
R3 tools: off
```

前置重构：

- 从当前 MatchingService 抽出共享的无副作用 E0 评分函数。
- 预览和正式写入使用同一评分内核。
- 为 Job/Resume Repository 新增按明确 `job_version_id` / `resume_parse_run_id` 读取的 API，并校验它们属于指定 job/resume、当前 Workspace 且处于允许状态；Agent 路径禁止使用“最新版本”代替已绑定版本。
- 迁移 `match_results` 增加 nullable `agent_action_id` 唯一归因、`job_version_id`、`resume_parse_run_id`、`algorithm_version` 和 `tool_version`。存量/直接 API 路径可为 null，Agent Tool 写入必须非空；这一业务表约束与 Agent Receipt 共同证明固定输入和最多一个结果。
- 以 Action ID 派生幂等键或预分配 match ID。

### 16.1 F2：首个可独立交付切片

`ask_me` 闭环：

1. 创建 Session 和 Run，原子写监督会话、首 Event、Outbox。
2. 读取授权事实并固定 JD/简历版本。
3. 生成 E0 preview，不创建 `match_results`。
4. 生成 `matching.create_match@1` ActionRequest 和 Digest；`@1.allowed_modes={ask_me}`。
5. 人工 approve/deny 写 append-only `decision_source=human` 的 ActionDecision。
6. approve 后重新鉴权并幂等执行；deny 不产生匹配结果。
7. 重复决定、重复 Outbox 和 Worker 重投最多产生一个匹配结果。

F2 通过即可作为首个产品交付；这只是实施顺序，D9 AI 正式审批作为紧随其后的 F3 切片。

### 16.2 F3：D9 AI Decision 扩展切片

`review_for_me` 复用相同的 Workflow、E0 预览、Tool handler 和幂等边界，但 `allowed_modes` 是 ToolSpec 契约，不能静默修改 `@1`。F3 发布 `matching.create_match@2`，仅增加经评审的 `review_for_me` 模式与 Decision binding，业务输入/输出语义保持不变：

1. 创建 Run 时原子创建 Authority 子集内的 RunDecisionGrant。
2. 有效 Authority + ModeGrant + RunDecisionGrant 下，AI approve 写 `decision_source=ai`，无需人工共签并进入执行准入。
3. AI deny 不执行；AI escalate/abstain/异常或非 high confidence 转人工。
4. AI 批准后、执行前撤销 Grant，旧 Decision 失效且不写匹配结果。
5. ToolReceipt、Event 和 Artifact 展示 `decision_source`、Digest、授权版本、资源版本和结果引用。

如果仍要保留追问，回答只写 AgentMessage 的 run-local evidence block，并由 Artifact 引用；它不自动成为正式领域 Evidence，也不悄悄改变 E0 分数。

## 17. 实施阶段

### F0：契约冻结

- **已实现**：纯内核状态、稳定错误、严格 JSON、Action/Decision Digest、三类 Decision actor、exact-version ToolSpec、Registry、Planner adapter、查询循环和逻辑预算。
- **已实现**：AI DecisionAuthority、ModeGrant、RunDecisionGrant 的引用绑定；AI 可以作出正式决定，但 runtime source 默认关闭。
- **已实现（F1a）**：统一 `/agent` 与 `agent_*` 的持久化/OpenAPI 契约和控制事件类型。
- **待实现**：冻结 F2 `matching.create_match@1` 的业务输入、固定资源版本、E0 golden 与幂等执行；F3 为扩展 allowed_modes 发布 `@2`。

### F1：控制面骨架

当前拆为五个可验收切片，避免在没有 fencing 的情况下制造“已可运行”的假象：

- **F1a 已实现（2026-08-13）**：`AgentSession`、`AgentRun`、唯一 `AgentSupervisionSession`、`AgentMessage`、哈希链 `AgentRunEvent`，以及 Repository、RunControlService、`/agent` Router、静态/运行时 OpenAPI、请求幂等和事务 Outbox。首期数据库 CHECK 仅接受 `ask_me`。API 只接受 Session + Workspace Header，不接受 API Key；workspace / actor 均由服务端 Principal 注入。
- **F1a 安全门已实现**：运行接纳不由一个环境布尔值直接开启，而由服务端 `AgentRuntimeReadiness` 同时证明专属 Worker、PostgreSQL Checkpointer、RunLease 就绪；任一探针失败或 Worker 退出即关闭接单。HTTP 不直接运行 LangGraph。
- **F1b 已实现（2026-08-13，代码与单测）**：专属 AgentWorker、Outbox→RunLease 原子交接、Recovery Sweep/恢复上限、attempt namespace、跨 namespace seed、严格 AsyncPostgresSaver、FencedCheckpointAdapter、权威 checkpoint head、heartbeat 取消、暂停/取消结算屏障、每次 Planner/Tool 前当前 Workspace/RBAC 重验，以及 APP 生命周期接线。部署仍必须先应用当前 Alembic head、单实例运行 `tools/setup_agent_checkpoints.py`，再启用 Worker；未完成这些步骤时 API 保持 503。F1b 初始 Registry 为空；F2a 才注册首个业务 Tool。
- **F1c 已实现（2026-08-14，代码与单测）**：参考 Claude Code `AskUserQuestionTool` 与 `QueryEngine`，增加严格的 `input_request` Planner 输出、独立 `wait_input` 节点、LangGraph `interrupt()`、`Command(resume=...)`、Session 消息重放和回答 API。Worker 只有在 pending ID / version / 权威 checkpoint version 完整时才把 Run 原子结算为 `waiting_input`，并在同一事务写 `INPUT_REQUEST Message + 哈希链 Event` 后释放 lease；回答事务原子写 `INPUT_RESPONSE Message + Event + Outbox`，恢复时重新读取当前 Workspace/RBAC，完成后原子投影 assistant Message。回答输入明确不是 Action 审批。真实 PostgreSQL 并发与迁移 round-trip 仍需部署前验证。
- **F1d 已实现（2026-08-14，后端代码与验证）**：Alembic 0031 为 RunEvent 增加 Workspace 全局 `stream_sequence`，数据库触发器在写事件事务内串行分配；新增 Workspace 恢复 GET、只下行 WebSocket、Session/Origin/Workspace 权限校验、控制命令幂等回执，并补齐 started/retry/failed/paused/cancelled/manual-repair 等状态事件。隔离 PostgreSQL 17 已通过完整迁移链、0031 降级/再升级和控制面原子提交/回滚测试。当前引擎仍使用 `ainvoke`，所以没有伪造 `assistant.delta`。
- **F1e 已实现（2026-08-16，安全进度与工具事件）**：LangGraph 节点通过同一 append-only 事件流发布 `run.progress`、`run.tool_called`、`run.tool_result`；HTTP 游标 GET 和 Workspace WebSocket 都可恢复/实时消费。事件载荷由严格 Schema 限制为短摘要、工具名/版本、风险、状态、hash、结果键和 Action 引用；原始 Prompt、隐藏思维链、工具参数及结果正文不出流。每次发布重新锁定并校验 RunLease，失去 fence 时拒绝写入。
- **F2a 已实现（2026-08-16）**：`data_sources.create@1`、Action/Decision durable wait、人工正式审批、执行瞬间 RBAC 重验、本地事务 DataSource+Receipt+Event 原子提交及同 Action 幂等重放；业务动作迁移为 0033，当前总迁移 head 为 0035。
- **F2/F3 其余待实现**：丰富 ContextAssembler、完整 `matching.create_match` 纵向切片、Artifact 与 AI 正式审批所需 Authority/Grant。

Claude Code 映射以其真实源码结构为参照：`QueryEngine/query()` 对应 `AgentQueryGraph`，`toolOrchestration + canUseTool` 对应 `ToolCallPipeline + CurrentAgentAuthorizationPort`，`AbortController/Task` 对应 lease heartbeat 取消与 `AgentWorker`，进度/工具结果回调对应 `AgentProgressSink` 的安全事件。ARTIFEX 不照搬本地 CLI 的进程内信任状态，而把每次调用权限、恢复位置和后台任务所有权落到 Workspace/RBAC、PostgreSQL checkpoint、Outbox 与 fencing transaction 上。

### F2：Human Decision 闭环

- **基础能力已实现**：`ask_me` + ActionRequest + human ActionDecision + decision wait；`data_sources.create@1` 已证明执行前重新鉴权与幂等 ToolReceipt。
- **业务闭环待实现**：`matching.create_match` 的固定 Job/Resume 资源版本、E0/Rubric、Artifact 与前端审批卡。

### F3：AI Decision 闭环

- Workspace DecisionAuthority、ModeGrant、RunDecisionGrant。
- 无 Tool、单轮、结构化 AIApprovalReviewer。
- `review_for_me` 的真实 approve/deny/escalate。
- 撤权、过期、TOCTOU 和并发决定测试。

### F4：故障与安全加固

- lease 丢失、重复消费、未知结果对账、Checkpoint 版本不兼容。
- Provider/Prompt/Reviewer 版本 shadow 和 golden 回归。
- 脱敏、事件完整性、预算和循环治理。

### 后续扩展

- Grep/RAG E0–E5 实验。
- Governed Memory。
- 其他 Workflow 和 R2 Tool。
- 受控 MCP Gateway。
- full_access 与更高风险 AI Authority 的独立评审。

## 18. 必测边界

最低验收集：

1. Run 与唯一监督会话原子创建。
2. 没有监督会话的 Run 无法执行。
3. 有效 Grant 下 AI approve 可真实执行并记录 `source=ai`。
4. AI deny 不产生业务副作用。
5. AI escalate、abstain、超时、畸形 JSON 和低置信全部转人工。
6. Planner 不能自审批；客户端/API Key 不能伪造 AI Decision。
7. Tool、风险、资源、用途任一超出 Grant 都不能由 AI 批准。
8. Grant 在 AI 调用前、AI 返回后、排队后或执行前撤回，均不产生未开始的副作用。
9. 用户在 AI 批准后失去业务权限，执行被拒绝。
10. Resource、Tool、Policy、Prompt、Reviewer 或 Grant 版本变化使旧 Decision 失效。
11. 旧响应重放、Nonce 复用和 Digest 替换被拒绝。
12. JD/简历 Prompt Injection 不能改变 Reviewer 规则。
13. Evidence 引用不存在或 Hash 不一致时不能批准。
14. AI 与人工并发决定通过 CAS/row version 得到确定结果。
15. 重复 Outbox、重复 approve、Worker 重试最多产生一个业务结果。
16. Worker 丢 lease 后不能写 Receipt 或业务结果。
17. Tool 成功但进程崩溃可按幂等键对账，未知结果不盲重试。
18. 人、LLM 和外部系统等待期间不持有 AsyncSession。
19. Event、Decision 和 Receipt 不保存完整简历、敏感属性或隐藏思维链。
20. hard deny 永远优先于 AI approve。
21. AI 在途时人工 approve/deny 成为 current，迟到 AI 结果只记审计且不覆盖；人工 supersede AI deny 需明确权限。
22. 两个 Action 争用最后一次 Grant quota 时只有一个可预占；`expires_at` 以 DB 时钟边界判定。
23. Authority、ModeGrant、RunDecisionGrant、membership/role 和 purpose consent 分别在 AI in-flight、queued 与 pre-execution 阶段撤销，均按 WorkspaceExecutionGate 线性化结果执行。
24. pause/cancel 与执行准入竞态、资源版本在 precheck 与本地写入间变化、AI 返回后 lease 丢失，都不得产生失去 fencing 的写回。
25. 上述并发用例使用 barrier/event 精确排列事务，不用 sleep 猜竞态窗口。
26. 本地 Tool 输出 Schema 失败时业务写入为零；外部请求已发出但响应畸形时进入 unknown/reconcile 且不盲重试。
27. 跨 Workspace Evidence、用途/同意失效和受保护属性参与判断时，AI 不得批准。
28. AI deny `matching.create_match` 只表示不创建该派生匹配记录，不得落为“拒绝候选人”；录用、淘汰、Offer、薪资、批量外发等 R3 永不进入 F3 AI Authority。
29. 外发 Worker 在网络调用前重验并 CAS dispatch authorization；撤权先线性化则 provider 收到请求数为零。
30. Outbox 交接并 ack 后 AgentWorker 崩溃，RunLease 过期后 Recovery Sweep 能最终重新 claim 并从 Checkpoint 恢复，不永久搁置 Run。
31. Human Decision 落库与 Outbox wakeup 在同一事务；提交后立即崩溃或重放也能幂等、最终推进 Run，迟到非 current Decision 不会产生多余唤醒。
32. 用 barrier 精确排列“旧 Worker 的 LLM 在途 -> lease 丢失 -> 新 owner 跨 namespace 物化 seed 并恢复 -> 旧节点迟到返回”；验证 channel blobs、pending sends/writes 与 interrupt 状态均完整恢复，旧 attempt 的 candidate Checkpoint 不得成为权威 head，新 owner 的有效分支不得被覆盖。

## 19. 完成定义

只有同时满足以下条件，才能称为“基础 Agent 框架已实现”：

- RunControlService + AgentWorker + DurableAgentGraphRunner 能持久创建、恢复、暂停、取消并确定性终止 Run。
- Product root graph 使用持久 Checkpoint；现有结构化叶子图保持兼容。
- Tool 只能从 fail-closed Registry 进入，模型没有 DB/Cypher/Shell/任意 URL 能力。
- 每个 R2 Tool 都具备 Action、Decision、执行前重新鉴权、幂等与 Receipt。
- AI Reviewer 的有效 approve 是正式决定，授权外或不确定结论 fail closed。
- 撤权、版本变化和权限变化能阻止尚未执行的旧批准。
- Message、Event、Checkpoint、Decision、Receipt、Artifact 和业务事实边界清晰。
- `ask_me` 与 `review_for_me` 均通过同一逻辑 R2 Tool family 的闭环测试，并验证 `@1 -> @2` 契约升级。
- 前端只展示真实 Session、Run、Decision、Receipt、Event 和 Artifact。

这一定义不要求 RAG、长期记忆、full_access 或自由 Multi-Agent 同时完成。

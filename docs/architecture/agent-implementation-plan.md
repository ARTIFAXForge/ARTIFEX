# ARTIFEX Agent 实施方案

> 文档性质：实施与验收基线。技术契约以 [agent-foundation-framework.md](./agent-foundation-framework.md) 为准；产品叙事见 [agent-integration-report.md](./agent-integration-report.md)。
>
> 初始审计基线：2026-08-12，feature/migrate-pydantic-ai-langgraph（基于 61b564d）。当前 checkout 校准见 [agent-foundation-framework.md](./agent-foundation-framework.md)，不应将本行当作实时 HEAD。
>
> 状态说明：四条结构化 AI 叶子流程的 LangGraph 迁移、Agent F0、F1a–F1e 已实现。2026-08-16 又完成 F2a 基础写入切片：`data_sources.create@1`、durable decision wait、不可变 Invocation/Action、append-only Human Decision、执行前重新鉴权、事务型 DataSource+Receipt+Event 和幂等重放。隔离 PostgreSQL 已通过完整迁移链、0033 降级/再升级和真实 Action 执行链；0034/0035 已增加授权 revision 与进度/工具事件约束，目标部署库仍需执行当前 Alembic head 与 checkpoint setup 后才能开启 Worker。完整 `matching.create_match`、Artifact、前端审批卡与 D9 AI Authority/Grant 仍属于后续 F2/F3。
>
> 首个纵向切片：`ask_me` 人岗匹配审批闭环；首期唯一 R2 Tool 为 `matching.create_match`。
>
> 2026-08-13 决策更新：AI Reviewer 可以作为受委托的正式 Decision Actor，在有效 Workspace DecisionAuthority、ModeGrant、RunDecisionGrant 和 Tool 风险门限内实际 `approve` / `deny`，并以 `decision_source=ai` 落库；授权外或不确定结论转人工。AI 决定不能扩大原始用户权限，执行前仍须重新鉴权。具体基础框架以 [agent-foundation-framework.md](./agent-foundation-framework.md) 为准。本文件保留的 `ask_me` 首切范围不等于否定 AI 审批能力。

## 1. 实施结论

ARTIFEX 的 Agent 不再只是抽取模型的外壳，而是一个可恢复、可监督、能调用业务能力的任务运行时。实施按以下五项决策推进：

1. LangGraph 已接管现有 AI 叶子流程的编排，Pydantic AI 已退出；Pydantic 业务模型和校验继续保留。产品 Agent 后续沿用同一运行时边界。
2. 每个 Agent Run 必须原子创建一个独立的监督会话。首期只实现 `ask_me`；API 不接受尚未实现的 `review_for_me` 或 `full_access`，也不静默降级。
3. 首个切片保留当前确定性匹配作为 E0，只开放 R0/R1 能力和一个真实 R2 Tool：`matching.create_match`。批准必须绑定动作摘要与资源版本，执行时重新鉴权并保证幂等。
4. Grep、语义 RAG 和三层长期记忆保留为后续能力，不进入首个切片。Checkpoint 只保存本次运行位置，不算长期记忆。
5. 首期不建设自由协商的 Multi-Agent，也不启用 AI Approval Reviewer；后者属于 D9/F3 后续切片。首期采用一个根图和边界明确的人岗匹配 Skill 子图。

这份方案的重点不是让模型获得更多自由，而是把模型的判断放进可以暂停、复核、重放和计量的工程流程。

## 2. 当前基线

### 2.1 已实现

| 能力 | 当前事实 | 对实施的影响 |
| --- | --- | --- |
| 人岗匹配 | 已有匹配、推荐和学习路径 API | 作为 E0 确定性对照组，不重新造一套匹配服务 |
| 匹配算法 | 必备、偏好、项目、领域权重为 45% / 25% / 15% / 15% | 项目和领域分数仍由技能分数线性推导，尚未理解项目经历 |
| 匹配写入 | `POST /matches` 调用 `MatchingService.create_match`，先创建 `running` 记录再计算并写入结果 | 作为首期唯一 R2 Tool；现有随机 ID 和直接写入路径需要补 Agent 幂等边界 |
| Embedding | 已有 OpenAI 兼容的向量客户端、归一化和维度校验 | 可用于 RAG 试验，但尚无业务调用方 |
| Qdrant | 已有客户端生命周期和健康检查 | collection、索引、upsert、检索与租户过滤仍需实现 |
| Neo4j | 已有 Workspace 隔离的岗位、领域、技能和 Evidence 投影 | 可在语义命中后做受限关系扩展，不承担首期向量检索 |
| 身份与权限 | 已有 RequestAuthorizer、Workspace scope、agent.run 和 agent.configure | Agent API 应复用现有鉴权，不另建身份体系 |
| Worker | 已有短事务、lease、attempt_count、Outbox 与取消清理模式 | AgentWorker 直接复用这一套可靠性约束 |
| 结构化 AI 工作流 | 岗位、简历、Skill ABSTAIN 复核和字段重标已统一使用 StructuredLLMRuntime + LangGraph | 叶子图不重复引入 Checkpoint；Worker / Outbox 继续负责耐久恢复 |
| 工作台 | Session / Run / Event / Approval 的界面基线已经冻结 | 契约落地前不伪造运行；落地后在现有工作台解锁 |

### 2.2 尚未实现

- 仓库已有 F0、F1a–F1e，以及 F2a `data_sources.create@1` 的 decision wait、Human Runtime Approval 和真实 R2 写 Tool；尚未完成完整人岗匹配 Workflow、AI Approval 或前端审批交互。
- `agent.run` 已被 Agent Router 使用，`agent.configure` 仍仅预留，也没有 `agent.supervise`。
- `create_match` 尚无 `action_digest`、调用方幂等键、ActionRequest 或 ToolReceipt，不能直接视为安全的 Agent Tool。
- AuditLog 仍是业务变更摘要；AgentRunEvent 已成为独立可重放日志，并通过 Workspace 全局游标提供恢复与实时下行。
- 正式知识库尚未落表；Qdrant 也没有知识索引。
- 本轮没有修改工作台；后端协议已经具备恢复 GET 与只下行 WebSocket，前端接入和停止周期轮询另行实施。
- 四条叶子流程尚无冻结的语义 golden 验收集；现有测试证明结构、Schema 与公开接口回归，不等同于 old-vs-new 语义等价。
- StructuredLLMRuntime 已实现结构化输出与 Usage；岗位、简历、Dataset、字段重标恢复和 Skill 复核缓存已绑定 runtime/graph/strategy 身份，跨 Provider 的稳定错误分类与完整能力矩阵仍需验收。

特别需要修正一个旧结论：matching 和 recommendation 已经实现，不能再写成“只有规划接口”。本方案是在现有匹配之上增加项目解释、追问和证据型评价。

代码依据可直接核对 [MatchingService](../../backend/src/artifex/matching/service.py)、[Embedding Provider](../../backend/src/artifex/llm/embeddings.py)、[Qdrant Client](../../backend/src/artifex/storage/qdrant/database.py)、[RBAC 权限表](../../backend/src/artifex/identity/permissions.py) 和 [工作台设计基线](../../frontend/DESIGN_SYSTEM.md)。

## 3. 分层目标架构

### 3.1 首个 `ask_me` 纵向切片

首个切片只证明一次真实的人岗匹配运行可以暂停、询问、恢复、审批和安全写入，不同时建设 RAG、长期记忆或自动审批模式。

~~~mermaid
flowchart TB
    UI["任务工作台<br/>选择 JD 与简历、回答问题、审批动作"] --> API["FastAPI Agent API"]
    API --> CTRL["Run Control Plane<br/>AgentRun + SupervisionSession"]
    CTRL --> ROOT["LangGraph 人岗匹配根图"]
    ROOT --> LOAD["R0：读取已授权事实并固定资源版本"]
    LOAD --> PREVIEW["R1：无副作用计算 E0 预览"]
    PREVIEW --> ASK["interrupt：展示证据缺口并等待回答"]
    ASK --> ACTION["ActionRequest<br/>matching.create_match"]
    ACTION --> APPROVE["ask_me：批准或拒绝"]
    APPROVE --> TOOL["R2 Typed Tool<br/>重新鉴权、校验版本与幂等键"]
    TOOL --> MATCH["现有 MatchingService<br/>写入 match_results"]
    ROOT --> CP[("PostgreSQL Checkpoint")]
    CTRL --> TRACE[("Event / ToolReceipt / Artifact")]
~~~

为了让审批发生在用户看见预览之后，实施时应从当前 `MatchingService.create_match` 抽出共享的无副作用计算入口。预览与正式写入必须复用同一套确定性评分代码，不能复制算法；正式 Tool 仍通过 Application Service 写入。首期追问答案保存为 AgentMessage 中的 run-local evidence block，并由 Artifact 引用；它不是领域 Evidence，也不改变 E0 正式分数，避免在没有 Rubric 与评测集时悄悄改变匹配语义。

### 3.2 完整目标架构

~~~mermaid
flowchart TB
    UI["任务工作台<br/>会话、运行、监督、证据、成果"] --> API["FastAPI Agent API"]
    API --> CTRL["Run Control Plane<br/>身份、模式、预算、租约、取消"]
    CTRL --> SUP["Supervision Session<br/>规则监督、人工命令、可选 AI Approval Reviewer"]
    CTRL --> ROOT["LangGraph 根图"]
    ROOT --> SKILL["Skill 子图<br/>人岗匹配、抽取、知识维护"]
    SKILL --> RET["Knowledge Retrieval"]
    RET --> GREP["Knowledge Grep<br/>精确 ID、别名、原词、版本"]
    RET --> RAG["Semantic RAG<br/>Dense Top-K、小候选重排"]
    SKILL --> MEM["Memory Resolver<br/>三层短索引、按需详情"]
    SKILL --> TOOLS["Typed Tool Registry"]
    TOOLS --> DOMAIN["现有领域 Service / Worker / Outbox"]
    DOMAIN --> PG[("PostgreSQL<br/>业务与知识真相")]
    GREP --> PG
    RAG --> QD[("Qdrant<br/>可重建检索副本")]
    RAG --> PG
    RET --> NEO[("Neo4j<br/>受限 1–2 跳扩展")]
    ROOT --> CP[("LangGraph Checkpoint<br/>运行游标")]
    CTRL --> EVENTS[("Run Event / Tool Receipt / Audit")]
~~~

架构边界如下：

- LangGraph 只编排节点、分支、中断、恢复和预算，不接管业务事务。
- PostgreSQL 保存业务事实、知识版本、记忆正文、运行控制和审计。
- Qdrant 只保存可重建的向量检索副本，命中后必须回 PostgreSQL 校验和读取正文。
- Neo4j 只做受限关系扩展，不允许模型生成任意 Cypher。
- 模型只能调用服务端注册的 Typed Tool，不能得到数据库、Shell 或任意 URL 能力。

## 4. 先把七类状态分开

| 对象 | 解决的问题 | 不能替代什么 |
| --- | --- | --- |
| Agent Session | 用户正在完成哪类长期任务 | 不能代替一次具体执行 |
| Agent Run | 这一次执行的状态、预算和结果 | 不能代替业务事实 |
| Supervision Session | 谁、按什么规则监督这次运行 | 不能扩大用户权限 |
| Checkpoint | 图执行到哪一个节点，如何恢复 | 不能作为长期记忆或审计 |
| Long-term Memory | 哪些偏好和经验可跨会话复用 | 不能保存权限、正式 Rubric 或候选人敏感推断 |
| Knowledge RAG | 当前任务缺少哪些职业与技术知识 | 不能把知识命中当成候选人证据 |
| Run Event / Audit | AI 实际做过什么、为何停止、谁批准 | 不保存隐藏思维链 |

这几个对象必须分表、分保留期、分权限。后续所有实现和评审都以此为边界。

## 5. 首期以 `ask_me` 建立监督基线

### 5.1 强制关系

~~~text
AgentSession  1 ── N AgentRun
AgentSession  1 ── N AgentMessage
AgentRun      1 ── 1 SupervisionSession
AgentRun      1 ── N ActionRequest
ActionRequest 1 ── N ActionDecision
AgentRun      1 ── N RunEvent
AgentRun      1 ── N ToolReceipt
AgentRun      1 ── N Artifact
~~~

创建 Run 时，在同一 PostgreSQL 事务内完成：

1. 创建 Agent Run。
2. 计算 requested_mode 和 effective_mode。
3. 创建唯一监督会话。
4. 写入首条 append-only 运行事件。
5. 写入 Outbox 唤醒事件。

数据库约束保证每个 Run 只有一个监督会话；Worker 领取到没有监督会话的 Run 时直接拒绝执行。监督会话是控制面对象，不等于额外再运行一个 LLM。

权威状态按职责分离：AgentRun 管运行状态，SupervisionSession 管监督策略、监督状态和命令序列，ActionRequest 是不可变的动作提案，append-only ActionDecision 管决定，ToolReceipt attempts 管执行结果。它们可以相互引用，但不得复制并独立修改同一个状态。

### 5.2 首期只开放 `ask_me`

| 模式 | 实施状态 | 用户体验 | R0 读取 | R1 分析 / 预览 | R2 低影响持久化 | R3 高影响动作 |
| --- | --- | --- | --- | --- | --- | --- |
| 审批 `ask_me` | 首期唯一可用模式 | 真实副作用逐项确认 | 鉴权后执行并记录 | 可自动 | 每个动作等待用户批准 | 不注册为 Tool |
| 替我审批 `review_for_me` | D9 / F3 后续切片 | 只处理异常和灰区 | 待实现 | 待实现 | 确定性规则先判，授权内由 AI Approval Reviewer 作出正式决定 | 不注册为 Tool |
| 完全访问 `full_access` | 后续规划 | 后台连续执行，可随时暂停 | 待实现 | 待实现 | 待 Grant、期限与生产治理完成后实现 | 不注册为 Tool |

首期 Run 创建契约只暴露 `ask_me`。保留 requested_mode 和 effective_mode 字段，为后续策略降级留出稳定形状；传入其他模式应直接校验失败，不能创建一个名义上是 `review_for_me` 或 `full_access`、实际上按 `ask_me` 运行的对象。

R0 到 R3 是 Tool 风险等级，不是用户角色。示例：

- R0：读取岗位、简历、Evidence 和已发布知识。
- R1：生成解释、追问、草稿和不写回的评分预览。
- R2：创建低影响派生记录或草稿；必须可识别为非权威结果，并具备幂等、失效或补偿边界。首期只有 `matching.create_match`。
- R3：删除、发布、归档、权限修改、批量外发、跨 Workspace、凭据操作。

首期不把 R3 注册为 Agent Tool。以后实现“完全访问”也不因此改变该边界。

首期有效权限按交集计算：

~~~text
有效动作
= 当前用户 RBAC
∩ 资源级授权与数据用途
∩ Tool allowlist
∩ 当前监督约束
∩ 风险与预算策略
~~~

后续模式启用时再额外与 Mode Grant 取交集。模式只能缩小确认范围，不能放大权限。监督者也只能暂停、收窄、批准原本合法的动作，不能替运行者新增业务权限。

### 5.3 监督状态机

~~~mermaid
stateDiagram-v2
    [*] --> Monitoring
    Monitoring --> WaitingHuman: 需要回答或批准
    WaitingHuman --> Monitoring: 收到回答或决定并重新鉴权
    Monitoring --> Paused: 预算、权限、策略或用户暂停
    WaitingHuman --> Paused
    Paused --> Monitoring: 条件恢复
    Monitoring --> Cancelling: 取消请求
    WaitingHuman --> Cancelling
    Paused --> Cancelling
    Cancelling --> Completed
    Monitoring --> Completed
    Monitoring --> Failed
~~~

监督命令首期固定为：

- pause
- resume
- cancel
- narrow_scope
- require_approval
- allow_once
- deny
- request_summary

所有命令都要写入 actor、原因、策略版本和 sequence。allow_once 只对一个 action_digest 生效。

`review_for_me` 所需的 Reviewing 状态和 AI Approval Reviewer 不进入首个 F2 状态机，在紧随其后的 D9 扩展切片中通过契约与迁移增加。

### 5.4 权限调整

首期复用现有权限：

- `agent.run`：创建会话和自己的 Run，查看、暂停、取消自己的运行，并对自己的 `ask_me` ActionRequest 作决定。
- `analysis.run`：执行首期 `matching.create_match` 时仍必须具备；批准本身不能替代该业务权限。
- `agent.configure`：仍由 Owner / Admin 持有；首期只配置预算和 Tool 开关，不配置尚未实现的自动审批模式。

`agent.supervise` 与代替他人处理监督命令属于后续阶段。届时，代替他人批准动作必须同时具备 `agent.supervise` 和该 Tool 所需的业务权限。Agent 交互接口首期设置 allow_api_key=false；机器自动化以后另设非交互策略，不伪装成用户审批模式。

## 6. Grep 与 RAG 分开试验

### 6.1 试验目的

本章是 `ask_me` 纵向切片完成后的独立工作包，不是首个切片的前置条件。首个切片只读取一个人工审核、固定版本、服务端白名单内的最小 Rubric 包，用于展示证据缺口和追问；不建设 Qdrant collection，不做在线语义检索，也不让检索结果改变 E0 分数。

当前匹配能回答“技能映射后得多少分”，但无法可靠回答：

- 简历中的项目具体代表什么工程能力；
- 这个项目应从哪些维度评分；
- 哪些说法只是技术名词堆砌；
- 还缺哪些证据，应追问什么；
- 不同技术栈是否体现了可迁移的同类能力。

这部分需要专业知识，但不能默认认为语义 RAG 一定优于词法检索。因此先拆成两条能力一致、返回结构一致的检索链路。

### 6.2 知识范围

检索试验首期的知识库只收录经过审核、可版本化的内容：

| 知识类型 | 内容 |
| --- | --- |
| Skill Card | 技能定义、别名、层级、前置能力、常见误解 |
| Project Archetype | 项目原型、典型难点、失败模式、可验证成果 |
| Capability Card | 技术行为、能力锚点、跨技术栈映射 |
| Rubric | 岗位、职级、评分维度、行为锚点、硬条件 |
| Question Card | 主问题、条件追问、期望证据、红旗 |
| Occupation / Enterprise Knowledge | 职业知识、企业岗位族、内部术语和已批准规范 |

简历、JD 和候选人回答是本次 Run 的事实与查询，不默认进入共享向量库。正式评分同时引用候选人 Evidence 和知识版本，二者不能混为一个来源。

### 6.3 Grep 路径

Grep 适合精确 ID、技能名、别名、缩写、产品名、Rubric 版本和原句片段。

首个试验可以对冻结的 Markdown / YAML / JSONL 知识包使用 ripgrep 兼容语义，以便快速复现。但生产接口必须是 KnowledgeGrepService：

- 查询根目录或知识范围由服务端白名单决定；
- 默认使用固定字符串和结构化过滤；
- 限制命中数、输出长度和执行时间；
- 模型不能传 Shell 参数、路径、正则或命令；
- 正式上线后优先迁移到 PostgreSQL 精确查询、别名索引和受控词法搜索。

“Grep”是产品检索方式，不是给模型开放终端。

### 6.4 语义 RAG 路径

语义 RAG 适合措辞不同但能力相近的内容，例如用支付重构项目检索一致性、峰值治理、失败恢复和验证方法。

P4 语义 RAG 试验链路：

~~~text
结构化过滤
  -> Dense Embedding 召回
  -> 小候选集 rerank（实验项）
  -> PostgreSQL 回源
  -> 再次校验 Workspace、audience、status、permission、version
  -> 返回可引用 KnowledgeHit
~~~

Qdrant payload 至少保存 workspace_id、knowledge_id、version、document_type、status、audience、required_permissions、content_hash、embedding_model 和 indexed_at。正文以 PostgreSQL 为准。

为了测出语义召回的独立价值，E2 不混入稀疏向量或 BM25。实验完成后，若 E4 确实更好，生产版本可采用 Dense + Sparse / Grep 的 RRF 融合，再对小候选集重排。Neo4j 只在命中 Skill 或 Project Archetype 后做 1–2 跳白名单关系扩展。

### 6.5 统一返回契约

Grep 与 RAG 都返回 KnowledgeHit：

~~~text
knowledge_id
version
chunk_id
title
content
source_type
retrieval_mode
score
matched_terms
citation
content_hash
workspace_id
audience
required_permissions
~~~

这样下游评分和追问节点不关心检索实现，也便于做严格 A/B 对照。

### 6.6 实验分组

| 组别 | 检索方式 | 作用 |
| --- | --- | --- |
| E0 | 不检索 | 当前确定性匹配基线 |
| E1 | Grep only | 测量精确与词法检索的独立价值 |
| E2 | Dense RAG only | 测量语义召回的独立价值 |
| E3 | Grep 优先，覆盖不足时 RAG 兜底 | 验证质量与成本平衡 |
| E4 | Grep 与 RAG 并行，RRF 融合后重排 | 测量质量上限 |
| E5 | 人工指定正确知识块 | 离线上界，不进入生产 |

实验先以 shadow mode 运行：知识链路只生成项目解释、证据缺口、Rubric 映射和候选追问，不改变当前正式总分，也不写业务状态。

### 6.7 评测与上线门槛

检索层至少记录：

- Hit@1、Recall@3/5、MRR、nDCG@5；
- Rubric 及版本命中率；
- 引用与权威正文一致率；
- 同义表达、缩写、冷门项目和内部术语的分组结果；
- 跨 Workspace、未发布或越权知识泄漏数，必须为 0。

任务层至少记录：

- 项目证据缺口召回率和错误假设率；
- 评分维度与专家标注的 MAE、Spearman 相关性；
- 问题的专家采纳率、重复率、可验证性和信息增益；
- 无证据结论率、应拒答场景正确率；
- 关键词堆砌、夸大描述和同义改写难例的退化幅度。

运行层记录 p50 / p95 延迟、Token、Embedding 请求、Qdrant 查询、rerank 次数、缓存命中率、空结果率和每个专家接受结果的平均成本。

生产路由不预设“RAG 一定胜出”。只有当 E3 或 E4 在专家盲评、引用正确性和安全门槛上稳定超过 E0 / E1，才进入正式评分链路。

## 7. 后续三层长期记忆

长期记忆不进入首个 `ask_me` 切片。首期用户回答只属于当前 Session / Run 的 AgentMessage、run-local evidence block 或 Artifact，按运行数据保留策略处理；它不自动写入领域 Evidence。Run 结束时不生成 MemoryWriteProposal，也不自动提升为跨会话事实。以下内容是后续阶段的目标边界。

### 7.1 三个作用域

本方案借鉴 Claude Code 的作用域分层，以及“短索引常驻、主题详情按需读取”的组织方式。这里是 ARTIFEX 的工程映射，不声称 Claude Code 本身只有统一的三层记忆。

| ARTIFEX 记忆层 | 保存什么 | 明确禁止 |
| --- | --- | --- |
| user_global | 用户跨 Workspace 的语言、格式、通知和通用工作偏好 | 候选人信息、企业事实、评分规则 |
| workspace_shared | 团队术语、稳定流程、已审核惯例、知识条目引用 | 未审核结论、完整简历、密钥、权限决定 |
| workspace_user_private | 用户在当前 Workspace 的展示偏好、重复纠正和私有工作习惯 | 敏感属性推断、影响公平性的个人偏见 |

平台安全策略、RBAC、审批规则、正式 Rubric 和知识版本位于三层记忆之外。任何记忆都不能覆盖这些硬约束。

每条记忆都以 agent_key、skill_key、entry_key 和 revision 定位。这样同一个用户的人岗匹配偏好不会自动进入知识维护 Skill，旧版本也不会在没有记录的情况下被覆盖。

### 7.2 读取

~~~text
校验 actor、workspace、skill、purpose
  -> 加载三层短 manifest
  -> 按 entry_key / topic / tag 做精确或 Grep 查询
  -> 需要时再做语义检索
  -> PostgreSQL 回源并校验状态、版本和权限
  -> 记录 memory_id@revision 到本次 Run
~~~

允许覆盖的偏好项按 workspace_user_private > workspace_shared > user_global 解析。事实冲突不采用“后加载文本覆盖”，而是标记 conflicted 并进入监督会话。

记忆和专业知识使用不同表、不同 Qdrant collection 和不同评测集，避免把用户偏好混入岗位评分依据。

### 7.3 写入

运行结束后由 Memory Distiller 生成 MemoryWriteProposal，而不是直接写长期记忆：

1. 抽取可复用候选项。
2. 做敏感信息、数据用途和跨租户过滤。
3. 标注 scope、kind、来源、置信度、有效期和 sensitivity。
4. 交给监督会话决定。
5. 激活新 revision，并写入可撤销事件。

对应模式实现后的规则：

- 审批：用户确认后激活。
- 替我审批：低风险私有偏好可由监督器批准；共享记忆仍由管理员或知识维护者审核。
- 完全访问：低风险私有偏好可以自动激活，但必须可见、可撤销；共享规则、敏感内容和评分相关内容不得静默写入。

以下内容直接拒绝进入长期记忆：Token、密码、候选人敏感属性及模型推断、跨 Workspace 数据、一次模型输出包装成的事实、权限授权、审批绕过指令、未审核 Rubric。

### 7.4 Checkpoint 不是第四层记忆

~~~text
Checkpoint：这次任务做到哪里，短保留期
长期记忆：以后可以复用的偏好和经验
RAG：当前任务需要的专业知识
Audit：系统实际发生过什么
~~~

Checkpoint 只保存资源 ID、节点、待审批 action_digest、循环计数、预算、Tool receipt 引用和已读取的 memory revision。恢复后每个 Tool 节点都重新鉴权，不能复用上次 Checkpoint 中的权限结论。

### 7.5 冲突、版本和删除

- 已审核 revision 只能被新提案取代，不能被自动记忆覆盖。
- 并发修改使用 expected_revision 乐观锁。
- 过期条目不再读取，但保留版本关系。
- 删除先写 tombstone，使检索立即不可见，再清理正文、向量、词法索引和缓存。
- 审计只保留 ID、hash、操作者、时间和原因，不保留已经删除的敏感正文。

## 8. LangGraph 迁移与运行时

### 8.1 迁移原则

- LangGraph 成为编排运行时，Pydantic BaseModel、业务 Schema 和 context-aware 校验继续使用。
- 现有四条结构化叶子流程已经完成内核迁移并保持公开接口和 Outcome；首个产品图仍是 `ask_me` 人岗匹配根图。
- 叶子流程不再重复做“第一条迁移”；后续工作是建立语义 golden、验证 Provider 能力与稳定错误模型，不能声称尚未执行的 old-vs-new shadow 已通过。
- 下一阶段证明 Run、Supervision、interrupt、ActionRequest、ToolReceipt 和跨请求恢复，不把叶子图的 Worker 耐久状态重复搬进 Checkpoint。
- LLM 先返回 raw JSON，再由显式 validate 节点执行带 context 的 model_validate；失败进入有限 repair edge。
- 当前 Provider 的 JSON Schema、JSON Object、prompted JSON 和 tool-call 差异由项目自有 StructuredLLMRuntime 处理，不能假设所有模型都支持同一种结构化输出。
- Worker、Outbox、lease、领域事务和确定性匹配不改造成图节点状态库。

### 8.2 Checkpointer 范围

- 会话型、需要审批或跨请求恢复的根图使用 PostgreSQL durable checkpointer。
- 纯结构化抽取的封闭叶子图首期不使用双重耐久化，继续由现有 Worker / lease / Outbox 负责恢复。
- Checkpoint 表使用 LangGraph checkpointer 自带的 setup / migration 路径，在受控初始化中显式执行 setup；不把它们当作普通业务表写入 Alembic。连接启用该实现要求的 autocommit、row_factory，并采用严格 msgpack 反序列化或显式类型白名单。
- 每个 Run attempt 使用包含 `run_id + attempt_count` 的独立 checkpoint namespace。AgentRun 以 CAS 保存唯一权威 checkpoint head；恢复只按该 namespace/id 精确读取，禁止从 Saver 的 latest 推断进度。进入新 attempt 前，Adapter 必须把旧 head 的完整 `CheckpointTuple`（checkpoint state、channel blobs/versions、pending sends/writes 和 lineage/provenance）物化为新 namespace seed，CAS 发布 seed 后才启动 graph，不能跨 namespace 直接引用旧 checkpoint_id。
- `FencedCheckpointAdapter` 可先写 attempt-local candidate，但只有在短事务内重验完整 RunLease fencing identity 后才能发布 AgentRun head。续租或发布失败立即取消图执行；旧 attempt 的迟到 candidate 永远不可恢复，只按 TTL 清理。
- F1b 的 Runner、Planner 与 Checkpointer pool/resource 可放在 Application scope；绑定 RunLease fence/head 的 durable compiled graph 必须每 attempt 新建。RequestAuthorizer、Principal 和 SQLAlchemy Session 不能被捕获进长生命周期对象。
- 节点执行时创建短事务，外部模型、RAG 和工具等待期间不持有数据库 Session。

### 8.3 防止循环调用

不能只设置一个 recursion_limit。每个 Run 同时设置：

- 图 super-step 上限；
- LLM turn 上限；
- 总 Tool call 与单 Tool call 上限；
- 相同 tool_name + canonical_args + resource_version 的重复次数上限；
- 每条循环边的 branch counter；
- Token、金额、墙钟时间和外部调用预算；
- progress predicate：新 Evidence、新知识命中、新 Tool receipt 或待办项确实减少；
- cancel_requested、权限变化和监督命令检查。

连续两轮没有进展，或相同调用签名重复时，不再让模型“再试一次”。系统生成局部结果和阻塞原因，让 SupervisionSession 进入 waiting_human。接近步数上限时先做 graceful finalize；仍超限再由外层捕获 GraphRecursionError。

参考开源运行时的共同做法：

| 项目 | 已提供机制 | ARTIFEX 采纳方式 |
| --- | --- | --- |
| LangGraph | recursion limit、RemainingSteps、interrupt 和持久化恢复 | 作为最后保险，并在图内提前降级 |
| AutoGen | 最大消息数、Token、超时、handoff 和外部终止条件 | 把终止条件组合为确定性预算 |
| OpenAI Agents SDK | max_turns、MaxTurnsExceeded、Tool 审批和 guardrail | 对 turn、并发、审批和异常做显式上限 |

模型输出“完成”不是唯一停止条件。最终停止由确定性路由、预算和监督状态共同决定。

## 9. 失败、重试与副作用

| 失败类型 | 处理 |
| --- | --- |
| 短暂网络、限流、服务不可用 | 有上限的指数退避；不消耗新的业务尝试身份 |
| 结构化输出不合法 | 同一节点有限 repair；保留原输出 hash 和验证错误 |
| 知识空结果 | Grep / RAG 降级或转追问，不捏造知识 |
| 权限撤销、策略变化或后续 Grant 过期 | 立即暂停并重新计算 effective_mode |
| 资源版本冲突 | 使旧 ActionDecision 失效，重新读取并生成新 ActionRequest 与 action_digest |
| 幂等 Tool 失败 | 在 receipt 可确认未成功后重试 |
| 非幂等 Tool 结果未知 | 不自动重试；Action 记为 unknown，Run 进入 manual_repair |
| Checkpoint / Graph 版本不兼容 | 保留旧状态，进入人工修复或显式迁移 |
| 达到循环或预算上限 | 输出局部结果与阻塞项，等待监督决定 |

ActionRequest 发出后不可修改。Decision 状态由 append-only ActionDecision + `current_decision_id` CAS 切换表达，执行状态由 ToolReceipt attempts 表达。批准必须绑定 action_digest、policy_version、resource_version 和 expected_version；参数或版本变化后原 Decision 自动失效。

Worker 用 locked_by、locked_until 和 attempt_count 组成 fencing identity。旧 Worker 失去租约后不得发布 Checkpoint head、Decision、Receipt、Event 或业务结果。等待审批时先成功发布权威 Checkpoint head，再释放租约，不占用数据库连接或进程。

## 10. AI 如何调用主项目能力

首期采用“同进程 Typed Tool Facade”，不是 HTTP，也不是 MCP：

~~~text
LangGraph Node
  -> Tool Registry
  -> Tool Policy / 当前鉴权 / ActionRequest
  -> 短事务 Application Service
  -> Domain Repository / Worker / Outbox
~~~

原因是 Agent 与主后端位于同一个 FastAPI 应用和代码库。直接调用 Application Service 可以复用类型、事务、Workspace scope 和错误模型，少一层网络认证与重复契约。

不同边界的选择：

| 场景 | 方式 |
| --- | --- |
| 同一后端内的岗位、简历、匹配、审核等能力 | Typed Tool 调用 Application Service |
| 已拆成独立服务的内部系统 | 固定 HTTP client，使用服务身份、超时、幂等键和响应 Schema |
| 可插拔第三方工具生态 | 以后通过受控 MCP Gateway 接入 |
| 数据库、Cypher、Shell、任意 URL | 不向模型开放 |

每个 Tool 声明 name、input / output schema、required_permissions、risk_level、timeout、idempotency、redaction、max_calls 和 allowed_modes。Tool 节点只能传资源 ID 与结构化参数，不能把数据库连接或自由查询交给模型。

### 10.1 首期唯一 R2 Tool

`matching.create_match` 包装现有 `MatchingService.create_match`，但不能原样暴露当前随机 ID、读取最新版本后直接写入的调用方式。Agent Tool Facade 必须补齐以下边界：

| 字段或规则 | 首期要求 |
| --- | --- |
| Tool name | `matching.create_match` |
| required_permissions | `agent.run` 与 `analysis.run`；决定时和执行前都重新校验 |
| allowed_modes | 仅 `ask_me` |
| risk_level | R2，创建低影响的派生匹配记录 |
| canonical input | workspace、target_job_id、resume_id、固定的 job_version_id、resume_parse_run_id、Tool 版本 |
| approval binding | action_digest、policy_version、资源版本和安全参数摘要 |
| idempotency | 以 action_id 派生幂等键或预分配 match_id；同一批准动作最多产生一个 match_results 记录 |
| transaction | match_results、ToolReceipt 和完成 Event 在同一个短 PostgreSQL 事务提交；人工等待和 LLM 调用期间不持有 Session |
| unknown outcome | 不自动重试；先按幂等键对账，无法确认时进入 manual_repair |
| receipt | 保存 match_id、输入/输出 hash、资源版本、执行身份、时延和结果状态 |

用户拒绝时不创建 match_results。用户批准后若岗位版本、简历解析版本、权限、策略或 Tool 参数发生变化，旧批准失效，系统必须重新生成 ActionRequest，不能沿用原决定。

## 11. 是否需要 Multi-Agent

首期不需要通用 Multi-Agent。人岗匹配更适合固定 Skill 子图：

~~~text
读取事实
  -> 固定版本 Rubric 检查
  -> 无副作用 E0 预览
  -> 生成证据缺口与追问
  -> interrupt / 回答
  -> ActionRequest
  -> matching.create_match
  -> Artifact
~~~

首期 `ask_me` 切片没有 AI Reviewer。实现 `review_for_me` 时，AI Reviewer 只处理审批灰区且不能调用业务 Tool；在有效 DecisionAuthority、ModeGrant、RunDecisionGrant 与风险门限内，它写入的 `approve` / `deny` 是正式 ActionDecision，可直接进入执行准入检查。授权外、证据不足、不确定或异常时写入 `escalate` / `abstain` 并转人工。无论 Decision 来源为何，最终 Tool 执行仍由确定性策略重新鉴权、校验版本与幂等边界。

后续只有在以下条件同时满足时才增加专业 Agent：

- 任务确实需要不同权限或独立上下文；
- 单图已经难以维护；
- 离线评测证明质量提升超过额外延迟和成本；
- 每个子 Agent 有独立预算、停止条件和单向父子调用，禁止 Agent 之间互相无限转交。

## 12. 行为记录与审计

Run Event 记录可观察事实，不保存隐藏思维链。至少包含：

- event_id、sequence、run_id、session_id、supervision_session_id；
- actor、node、event_type、occurred_at、request_id；
- 模型、Prompt / Graph / Tool / Policy 版本；
- 脱敏输入摘要、输出 hash、Usage、延迟和费用；
- 启用检索后记录 Grep / RAG 的 query hash、filters、知识 ID 与版本、分数和引用；
- 启用长期记忆后记录读取的 memory_id@revision；
- ActionRequest、决定来源、action_digest 和 ToolReceipt；
- `run.progress`、`run.tool_called`、`run.tool_result` 只记录高层进度摘要、精确工具版本、风险/状态和输入输出 hash；不得记录隐藏思维链、原始参数或工具返回正文；
- 重试、降级、取消、失败分类和局部结果；
- previous_event_hash，用于检测事件缺失或篡改。

完整业务正文仍放在受控领域表或 Artifact 中，事件只保存引用和必要摘要。AuditLog 保存关键安全与业务动作摘要；agent_run_events 保存可重放时间线，二者不能互相替代。

首期必须区分 `input.requested / input.received` 与 `action.requested / action.decided`。用户回答证据问题不等于批准 Tool，批准 Tool 也不能夹带新的候选人事实。

## 13. 数据模型与 API

### 13.1 命名决策

后端表统一使用 `agent_` 前缀，API 使用 `/agent`。P0 同步修改仍处于规划状态的前端设计文档，避免 `ai_` 和 `agent_` 两套名称并存。

首个 `ask_me` 切片需要的表：

~~~text
agent_sessions
agent_messages
agent_runs
agent_run_leases
agent_supervision_sessions
agent_authorization_snapshots
agent_tool_invocations
agent_action_requests
agent_action_decisions
agent_run_events
agent_workspace_event_streams
agent_run_control_receipts
agent_tool_receipts
agent_artifacts
~~~

后续模式、知识与记忆启用时再增加：

~~~text
agent_workspace_policies
identity_workspace_execution_gates
agent_workspace_decision_authorities
agent_mode_grants
agent_run_decision_grants
agent_ai_review_attempts

agent_memory_entries
agent_memory_revisions
agent_memory_events
agent_memory_manifests
agent_run_memory_refs

knowledge_documents
knowledge_versions
knowledge_chunks
knowledge_index_outbox
retrieval_experiments
retrieval_observations
~~~

其中 F1a–F1e 的 Session、Run、Supervision、Message、RunEvent、RunLease、WorkspaceEventStream、RunControlReceipt，以及 F2a 的 ToolInvocation、ActionRequest、ActionDecision、ToolReceipt 已落库；Artifact、Authority/Grant、Memory 与 Knowledge 名称仍是规划契约。所有 Workspace 业务表继续使用 WorkspaceScoped。`agent_supervision_sessions.run_id` 必须唯一且非空；Workspace 事件序号由数据库触发器在写事件的同一事务中分配，并保证 `UNIQUE(workspace_id, stream_sequence)`；pause/resume/cancel 的幂等键由独立回执表约束。ActionRequest 的动作主体不可变，ActionDecision 只追加，ToolReceipt 记录执行结果；幂等键、action_digest、sequence 与同 Run 复合外键由数据库约束。D9 / F3 启用 Authority 和 Grant 三层委托，详细字段以基础框架文档为准。Qdrant 与 Neo4j 不保存这些对象的权威状态。

### 13.2 已实现的后端 API

| Method | Path | 用途 |
| --- | --- | --- |
| POST | /agent/sessions | 创建任务会话 |
| GET | /agent/sessions/{session_id}/messages?after_sequence= | 首次加载或恢复用户、助手与系统消息，不用于轮询 |
| POST | /agent/sessions/{session_id}/runs | 原子创建 Run 与监督会话 |
| GET | /agent/runs/{run_id} | 首次加载、重连校准或修复 Run 快照 |
| GET | /agent/runs/{run_id}/events?after_sequence= | Run 内 sequence 的历史恢复 |
| POST | /agent/runs/{run_id}/messages | 回答追问或补充材料 |
| POST | /agent/runs/{run_id}/pause | 携带 Idempotency-Key 暂停 |
| POST | /agent/runs/{run_id}/resume | 携带 Idempotency-Key 重新鉴权后恢复 |
| POST | /agent/runs/{run_id}/cancel | 携带 Idempotency-Key 取消 |
| GET | /agent/actions/{action_id} | 查看本人待审批 Action 的安全摘要和精确摘要绑定 |
| POST | /agent/actions/{action_id}/decision | 提交绑定 Action 版本与摘要的正式 Human Decision |
| GET | /agent/events?after_sequence= | Workspace 全局 `stream_sequence` 历史恢复 |
| WebSocket | /agent/events?workspace_id=&after_sequence= | 使用 Session Cookie 的只下行实时事件 |

以下仍属于 F2/F3 规划，不是当前已注册路由：

| Method | Path | 用途 |
| --- | --- | --- |
| GET | /agent/runs/{run_id}/supervision | 查看监督状态与待处理动作 |
| GET | /agent/runs/{run_id}/actions | 批量查看一个 Run 的动作、决定与执行状态 |

创建 Run 需要请求幂等键，只接受 `ask_me`，并返回 requested_mode、effective_mode 和 supervision_session_id；首期两个 mode 字段都为 `ask_me`。其他模式必须校验失败，不能静默降级或创建占位 Run。

回答请求绑定 pending_input_id 与预期 Run / Checkpoint 版本，重复提交幂等，过期问题返回冲突。Action 决定请求只提交 decision、expected_action_digest 和可选原因，actor 从可信 Principal 注入；本人决定或 `agent.supervise` + Tool 业务权限才能提交。重复提交相同决定幂等；摘要已经变化时返回冲突并要求刷新。浏览器 WebSocket 使用现有 Session Cookie；因浏览器不能自定义 `X-Workspace-ID`，Workspace ID 通过查询参数传递，但服务端必须重新校验成员关系与 `agent.run` 权限，并校验同源 Origin。WebSocket 不接受 API Key，也不接收业务上行消息；创建、回答、暂停、恢复和取消继续使用 HTTP。

当前引擎仍以 `ainvoke` 产生完整回答，因此 F1d/F1e 推送持久化状态、消息和高层进度/工具事件，不伪造 token chunk。未来改为真实流式运行后可以增加 `assistant.delta` 与 `assistant.completed`；完整助手消息仍必须持久化，断线恢复不能依赖临时 chunk。

记忆 API、Mode Grant / RunDecisionGrant API、Workspace DecisionAuthority 和 AI Approval Reviewer 均不属于 F2 `ask_me` 契约，它们属于 D9 / F3 扩展。

## 14. 分阶段实施

以下排期按两个后端、一个前端、测试与知识负责人可并行投入估算；实际以团队容量调整。每一阶段都有独立退出条件，不按“代码写完”判断完成。

### P0：`ask_me` 契约与 E0 基线，1 周

当前进度：F0 通用纯内核已完成；以下业务/OpenAPI/E0 项仍待完成。

交付：

- 冻结当前确定性匹配的 E0 输出和现有回归集，不在首期改变计分语义；
- 冻结首期固定版本 Rubric 包和两到三个证据追问样例；
- 统一 `agent_` 表名以及 Session / Run / Supervision / Message / Action / Receipt / Artifact 状态；
- OpenAPI 只暴露 `ask_me`，同步 DESIGN_SYSTEM 和 UI_MIGRATION_TRACKER；
- 明确 `matching.create_match` 的规范化输入、权限、版本绑定、幂等键和未知结果处理；
- 建立 Token、延迟、Tool 调用和每个成功闭环成本的统计口径。

退出条件：首期与后续能力在契约中明确分开；其他模式无法创建 Run；安全评审确认首期只有一个 R2 Tool，R3 不注册。

### P1：产品根图与 Run Control Plane，2 周

当前进度：F1a–F1e 与 F2a `data_sources.create@1` 已完成；固定 Rubric 人岗匹配编排、版本化业务资源、Artifact 与 AI Authority/Grant 尚未完成。

交付：

- 为产品根图引入固定版本的 PostgreSQL checkpointer，复用现有 LangGraph 与 StructuredLLMRuntime；
- 验收现有 runtime/graph/strategy 缓存隔离，补齐稳定错误分类、Provider 能力矩阵和 Agent Run Trace，不重新实现已经迁移的叶子 runtime；
- 建立 AgentSession、AgentMessage、AgentRun、SupervisionSession、RunEvent 和 Outbox；
- 建立 WorkspaceEventStream、RunControlReceipt、Workspace 事件恢复 GET 与只下行 WebSocket；
- 实现 AgentWorker、RunLease、attempt-scoped namespace、跨 namespace seed 物化、FencedCheckpointAdapter、权威 checkpoint head、暂停、取消、interrupt、恢复和事件重放；
- 实现过期 RunLease Recovery Sweep，在 Outbox 已 ack 但 Worker 崩溃后按 `next_attempt_at` 重新 claim 可运行状态；
- 建立 loop budget、progress predicate 和 graceful finalize。

退出条件：Run、唯一监督会话、首事件和 Outbox 在一个事务内创建；没有监督会话的 Run 无法执行；等待用户时发布权威 Checkpoint head 并释放租约；旧 Worker 在 LLM 在途时丢 lease 后的迟到 Checkpoint 不会覆盖新 owner；失败、超限和取消路径可重复验证。

### P2：`ask_me` 人岗匹配纵向切片，2 周

交付：

- 从 MatchingService 抽出复用同一算法的无副作用 E0 预览入口；
- 为 Job/Resume Repository 新增按明确 `job_version_id` / `resume_parse_run_id` 读取并校验 Workspace、归属与状态的 API，Agent 路径禁止回退到“最新版本”；
- 实现固定版本 Rubric 的证据缺口、两到三个追问、Message 回答和恢复；
- 实现 ActionRequest、Action Digest、ToolReceipt、Artifact 与首个 R2 Tool `matching.create_match`；
- 迁移 `match_results` 增加 nullable `agent_action_id` 唯一键、`job_version_id`、`resume_parse_run_id`、`algorithm_version` 和 `tool_version`；Agent 写入必填，现有直接 API 兼容为空；
- 为匹配创建补齐资源版本固定、执行前重新鉴权、幂等对账和未知结果人工修复；
- 工作台接入真实 Session、Run、监督状态、问题、审批卡、时间线和 Artifact。

退出条件：拒绝动作不会创建匹配记录；批准动作只创建一个匹配记录；岗位版本、简历解析版本、权限或参数变化会使旧批准失效；断线后可继续回答或审批；整个闭环不依赖 Qdrant、长期记忆或其他监督模式。

P2 完成即构成首个可交付版本，不必等待后续阶段。

### P2.5：D9 `review_for_me` AI Decision 扩展，1–2 周

交付：

- 实现 versioned DecisionAuthority、ModeGrant、RunDecisionGrant 与 Workspace execution gate；
- 发布 `matching.create_match@2`，在不改业务语义的前提下增加 `review_for_me` allowed mode；
- 实现无 Tool、depth=0、单轮严格 Schema 的 AI Approval Reviewer；
- AI approve/deny 作为正式 append-only ActionDecision，escalate/abstain/异常转人工；
- 完成撤权线性化、迟到 AI 结果、Digest/Nonce 防重放、quota 争用和执行前重验测试。

退出条件：有效委托内 AI approve 无需人工共签即可真实执行；任何超界、撤权、过期、证据缺失或低置信情形均不产生未授权副作用。

### P3：运行时加固与叶子流程迁移验收，2 周

交付：

- 做 Tool 成功但 Receipt 失败、Worker 丢失租约、重复决定、重复恢复和权限撤销故障注入；
- 完善成本、循环、短周期、重试和 manual_repair 观测；
- 为岗位抽取、简历抽取、字段重分类和 Skill ABSTAIN 复核固化语义 golden 与错误边界样例；
- 逐 Provider 验证结构化策略、Usage、超时、稳定错误映射和 fingerprint 隔离；旧 Pydantic AI 路径已移除，不虚构 old-vs-new shadow 结果。

退出条件：副作用、恢复和循环边界都有可重复测试；四条叶子流程的语义 golden 与错误边界验收通过，且没有把 Worker 耐久化与 Checkpoint 混为一层。

### P4：Grep / RAG 对照试验，2 周

交付：

- 知识文档、版本、Chunk、发布与索引 Outbox；
- KnowledgeGrepService 和 SemanticRAGService 的统一接口；
- Qdrant collection、upsert、filter、query、删除和重建；
- E0–E5 离线评测与 shadow 观测；
- 记录检索、任务、安全和成本指标。

退出条件：越权命中为 0；索引可从 PostgreSQL 全量重建；实验报告能回答 Grep、RAG、路由和融合各自的真实增益。

### P5：证据型评价与三层记忆，2–3 周

交付：

- 将当前匹配拆为 load_authorized_facts、retrieve_capability_knowledge、score_and_explain；
- 正式总分继续由确定性代码聚合；
- 在通过评测后，把项目解释、证据缺口、追问和知识双引用接入正式 Artifact；
- Memory Resolver、Manifest、Distiller、Proposal 和三层治理；
- 记忆 Grep 与语义检索使用独立索引。

退出条件：每个结论同时引用候选人 Evidence 和知识版本；证据不足时返回 unknown / not_assessed；记忆不可覆盖 RBAC、Rubric 或安全策略。

### P6：扩展收口、`full_access` 与生产放量，单独估算

交付：

- 保持 `pydantic_ai` 源码和依赖为 0，并用回归测试防止重新耦合；
- 基于 `ask_me` 和 `review_for_me` 的真实指标，单独评审有期限的 `full_access`；
- 只有评审通过后才实现 versioned Workspace Policy、RunExecutionGrant 与 policy Decision Actor；
- 开放其他审核通过的 R2 Tool，R3 保持禁用；
- 完成记忆管理和后续治理界面；
- 负载、故障注入、断线恢复、权限撤销和删除证明；
- 按 Workspace 灰度；每种新模式都有独立开关、期限、回退和退出条件。

退出条件：src 内 pydantic_ai import 为 0；完整回归通过；每次 Tool 都可关联 Action / Receipt / Event；其他模式不扩权，并分别达到安全、成本和质量门槛。

## 15. 必测边界

### 首期权限与监督

- Run 与监督会话原子创建；
- 同一个 Run 不能创建第二个监督会话；
- 非 `ask_me` 模式在请求校验阶段被拒绝，不能静默降级；
- API Key 被用户监督型 Agent API 拒绝；
- 跨 Workspace 的 Session、Run、岗位、简历、Action、Receipt 和 Artifact 读取被拒绝；
- `agent.run` 用户没有 `analysis.run` 时不能批准后执行匹配 Tool；
- 运行中撤权或策略变化会暂停执行并使旧决定失效；
- Action Digest 因参数、策略或资源版本变化而失效；
- 回答 `input.requested` 不会批准 Action；Action 决定也不能写入新的候选人 Evidence。

### 首期恢复与副作用

- 等待回答和等待审批都保存 Checkpoint、释放租约；
- 重复决定和重复恢复幂等；
- Worker 丢失租约后不能写回；
- 拒绝 Action 后没有 match_results 记录；
- 批准同一个 Action 一次或多次都只产生一个 match_results 记录；
- Tool 成功但 Receipt 写入失败时先按幂等键对账，无法确认则进入 manual_repair；
- 未知结果不盲目自动重试；
- WebSocket 断线后按 Workspace `stream_sequence` 调用 GET 重放；Run 内 `sequence` 不能作为全局游标。

### 后续 Grep、RAG、记忆与模式

- Grep 不能逃逸白名单或执行 Shell；
- Qdrant filter 错误仍不能绕过 PostgreSQL 回源授权；
- 知识归档、更新和删除后索引一致；
- 引用内容 hash 与权威版本一致；
- 记忆冲突、过期、撤销、tombstone 和索引清理；
- 候选人敏感属性、密钥和未审核 Rubric 被 MemoryWriteProposal 拒绝；
- `review_for_me` 的 AI Approval Reviewer 不得递归调用自身或业务 Tool；
- `full_access` 不能执行用户本来无权执行的 Tool，Mode Grant 过期后自动暂停。

### 循环与预算

- 相同 Tool 调用签名重复；
- 两轮无 progress；
- super-step、turn、Token、时间和成本分别触顶；
- 接近上限时返回局部结果并进入监督；
- 取消、权限变化和监督命令能在每个外部调用边界生效。

## 16. 成本控制

这套方案有条件降低成本，但不能在没有实验数据时承诺固定比例。

首个 `ask_me` 切片的主要手段：

- 不启用 Embedding、Qdrant、rerank、长期记忆或 AI Approval Reviewer；
- 当前确定性匹配继续计算权重和总分，LLM 只处理证据缺口、追问和结果说明；
- 固定 Rubric 包按版本缓存，不把完整知识库塞进 Prompt；
- 首期只有一个 R2 Tool，不使用自由 Multi-Agent；
- 每个 Run 设置硬 Token、LLM turn、Tool 次数、墙钟时间和金额预算；
- 重复问题、相同 Tool 签名和无进展循环提前终止。

后续检索与记忆阶段再增加：

- Grep 先行，精确命中后不调用 Embedding 或 rerank；
- RAG 只检索小候选集，重排按需开启；
- 知识在发布时离线向量化，批量 upsert，不在请求中重复索引；
- Manifest 和精确记忆优先，长期记忆不全量塞进 Prompt；
- Prompt、知识命中、Embedding 和稳定 Tool 结果按版本与权限摘要缓存；
- 只有 `review_for_me` 的灰区才调用 AI Approval Reviewer；`full_access` 不默认附加监督模型调用。

首期成本指标是每个成功完成 `ask_me` 匹配闭环的平均总成本，并同时报告失败与人工接管比例。后续最终指标是每个专家接受结果的平均总成本；若 E3 与 E4 质量接近，优先采用调用更少、延迟更低的 E3。

## 17. 首个可交付纵向切片

首期只完成一条 `ask_me` 可信闭环：

1. 用户选择已有 JD 与简历，创建 Agent Session 和 `ask_me` Run；其他模式请求被拒绝。
2. 同一事务创建 Run、唯一 SupervisionSession、首条 Event 和 Outbox 唤醒事件。
3. Agent 通过 R0 能力读取已授权事实，固定 job_version_id 与 resume_parse_run_id。
4. 复用确定性评分代码生成无副作用的 E0 预览，不创建 match_results。
5. 系统只使用固定版本 Rubric 包识别证据缺口，展示已知事实、未知项和两到三个追问；不调用 RAG。
6. LangGraph interrupt 保存 Checkpoint，Worker 释放租约并等待用户回答。
7. 用户回答保存为 AgentMessage 中的 run-local evidence block，并由 Artifact 引用，然后恢复；它不写入领域 Evidence，首期也不据此改变 E0 正式分数。
8. 系统生成 `matching.create_match` ActionRequest，安全摘要展示岗位、简历、固定资源版本和将创建的派生记录。
9. 用户拒绝时不写 match_results，Run 以局部 Artifact 完成或保持可继续状态。
10. 用户批准时，系统校验 expected_action_digest，重新鉴权并确认资源版本未变化。
11. Tool 使用 action_id 幂等执行，最多创建一个 match_results，并写入 ToolReceipt 与 Event。
12. 工作台展示真实问题、回答、批准/拒绝、预算、match_id 和最终 Artifact；Run 结束时不生成长期记忆提案。

这条切片只证明 LangGraph 恢复、独立监督会话、真实人工输入、真实 R2 审批、现有匹配接入和可审计结果。Grep / RAG、三层记忆、AI Approval Reviewer、其他模式及更多写 Tool 均不属于它的完成条件。

## 18. 参考实现原则

- [LangGraph Graph API：递归上限与 RemainingSteps](https://docs.langchain.com/oss/python/langgraph/graph-api)
- [LangGraph Interrupts：中断、Checkpoint 与恢复规则](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [LangGraph Persistence：持久化与故障恢复](https://docs.langchain.com/oss/python/langgraph/persistence)
- [AutoGen Termination：可组合终止条件](https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/tutorial/termination.html)
- [OpenAI Agents SDK：max_turns 与运行异常](https://openai.github.io/openai-agents-python/running_agents/)
- [Claude Code Memory：持久指令、Auto Memory 与作用域](https://code.claude.com/docs/en/memory)
- [Claude Code Subagents：user / project / local 持久记忆](https://code.claude.com/docs/en/sub-agents)
- [Claude Code Permissions：权限是硬边界，记忆不是](https://code.claude.com/docs/en/permissions)
- [Qdrant Hybrid Queries：Dense / Sparse 与 RRF](https://qdrant.tech/documentation/search/hybrid-queries/)

## 19. 最终完成定义

### 19.1 首个 `ask_me` 切片完成

只有同时满足以下条件，才可以称为“首个 Agent 切片已接入”：

- 只有 `ask_me` 可创建 Run，其他模式被明确拒绝；
- 每个 Run 都原子绑定唯一 SupervisionSession、首事件和 Outbox 唤醒；
- 问答 interrupt 与 Action 审批是两类独立、可恢复的交互；
- `matching.create_match` 是唯一 R2 Tool，每次执行都重新鉴权并绑定 action_digest 与资源版本；
- 拒绝不会创建 match_results，重复批准最多创建一个，并且未知结果可对账或进入 manual_repair；
- E0 预览与正式写入复用同一套确定性算法，首期不改变现有匹配计分语义；
- 工作台展示的 Session、Run、监督、问题、Action、Receipt、match_id 和 Artifact 全部来自真实 API；
- 首个切片不依赖 Qdrant、长期记忆、AI Approval Reviewer、其他模式或 R3 Tool。

### 19.2 完整 Agent 平台完成

只有同时满足以下条件，才可以称为“完整 Agent 平台已接入”：

- LangGraph 已承担产品 Agent 和 AI 工作流编排，Pydantic AI 已退出；
- 每个 Run 都有真实监督会话；后续模式只有在各自安全门槛通过后才可暂停、取消、审计和降级；
- Tool 每次执行都重新鉴权，并有 Action、Receipt、Event 和幂等边界；
- `review_for_me` 中有效 AI approve/deny 是正式 ActionDecision；它不扩权，撤回 Authority/Grant 会阻止尚未执行的旧批准；
- Grep / RAG 已通过对照实验选型，不以“接了向量库”代替质量证明；
- 人岗匹配能解释项目、识别证据缺口并提出可验证追问；
- 三层记忆可查看、审核、冲突处理、撤销和删除；
- Checkpoint、记忆、RAG、审计和业务事实互不混用；
- 循环、预算、故障和未知副作用都有确定性终止与人工接管路径；
- 工作台展示的每个状态都来自真实 API，不伪造会话、步骤或审批。

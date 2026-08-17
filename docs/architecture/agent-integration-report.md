# ARTIFEX 人才智能 Agent 与 LangGraph 迁移方案

> 2026-08-14 更新：四条结构化 AI 叶子流程已从 Pydantic AI 迁移到 LangGraph；结构与公开 API 回归已通过，语义 golden 基线、Provider 能力矩阵和稳定错误模型仍待专项验收。实施范围与验收以 [agent-implementation-plan.md](agent-implementation-plan.md) 为准；本文只保留产品 Agent 的背景与首期取舍。
>
> 文档性质：架构与产品方案
>
> 代码基线：2026-08-16，`feature/agent-foundation` 当前 checkout
>
> 状态说明：F1a–F1e 已实现；截至 2026-08-16，F2a 又交付 `data_sources.create@1`、Action/Decision durable wait、Human 正式审批和 ToolReceipt 幂等执行。完整人岗匹配、Artifact、AI Authority/Grant、RAG 与前端产品闭环仍为待实现内容。
>
> 阅读方式：汇报重点看方案摘要、人岗匹配案例、权限、价值与路线图；运行时契约和详细验收请转读基础框架与实施方案，不在本文重复维护。

## 1. 方案摘要

ARTIFEX 下一阶段应建设面向招聘和职业发展的“人才智能 Agent”。首个可交付场景选择 `ask_me` 人岗匹配：系统复用现有确定性匹配生成 E0 预览，用固定版本 Rubric 识别证据缺口并追问，随后由用户批准或拒绝唯一的 R2 动作 `matching.create_match`。首个切片不启用在线 RAG、长期记忆、AI Reviewer 或其他监督模式；AI Reviewer 属于后续 D9/F3 切片。

> 2026-08-13 决策更新：AI Reviewer 可以作为受委托的正式 Decision Actor，在有效 Workspace DecisionAuthority、ModeGrant、RunDecisionGrant 和 Tool 风险门限内实际批准或拒绝 Action；授权外或不确定结论转人工。它不能扩张发起人的业务权限，执行前仍必须重新鉴权。具体结构以 [agent-foundation-framework.md](./agent-foundation-framework.md) 为准。

本方案包含四项核心决策。

| 议题 | 建议 | 原因 |
| --- | --- | --- |
| 产品定位 | 建设人才智能 Agent，人岗匹配作为首个用户级 Skill | 现有抽取能力已经解决“读出字段”，下一步价值在于解释、追问、评价和执行 |
| Agent 运行时 | 全面迁移到 LangGraph，保留 Pydantic 领域模型 | LangGraph 更适合表达中断、恢复、工具调用、预算和长期状态；Pydantic 继续承担业务校验 |
| RAG 定位 | 作为 `ask_me` 切片之后的独立对照试验 | 首个切片只加载服务端白名单内的固定 Rubric 包；RAG 只有通过离线评测后才进入产品链路 |
| 权限模型 | 首期只开放 `ask_me`，用户权限决定能力上限 | 其他监督模式待首期真实指标与独立安全评审后再设计和实现 |

本方案采用明确的职责分工：LangGraph 编排流程，业务服务保存事实并执行动作，固定版本 Rubric 规定首期追问边界，确定性代码计算 E0 正式结果，权限系统控制可执行范围。RAG 是后续知识试验，不是首个产品闭环的依赖。

### 1.1 本次需要确认的事项

汇报结束后，建议先确认三件事：

1. LangGraph 是否作为 ARTIFEX 唯一的 Agent 和 AI 工作流编排运行时。
2. 首个 `ask_me` 切片的固定 Rubric、两到三个追问样例和唯一 R2 Tool 契约由谁审核。
3. 是否确认在线 RAG、长期记忆、`review_for_me` 和 `full_access` 不进入首个切片，后续按独立评测与安全评审决定。

## 2. 现状评估与迁移决策

### 2.1 当前 AI 能力

项目已经在岗位抽取、简历抽取、Skill ABSTAIN 复核和字段重分类四条流程中使用项目自有 StructuredLLMRuntime 和 LangGraph，完成结构化输出、上下文校验与有界修复。F1a–F1e 已提供持久 Run、监督、RunLease、精确 Checkpoint、恢复 Worker、结构化追问、事件下行和安全进度/工具事件；F2a 已用 `data_sources.create@1` 打通 Action/Decision/Receipt 的首条真实写链路。代码职责见 [Agent 基础框架](./agent-foundation-framework.md)，迁移验收见 [Agent 实施方案](./agent-implementation-plan.md)。

产品规划要求工作流能够识别证据不足、向用户追问、跨进程恢复，并在授权后安全写回结果。首个切片会把这些步骤显式拆成业务状态图，同时保留现有领域校验；知识检索放到后续对照试验。Provider 差异和模型预算已进入项目自有运行时，稳定错误分类仍待补齐和验收。

### 2.2 可直接复用的基础

ARTIFEX 已有多项基础能力可以继续使用：

- Pydantic 领域模型、JSON Schema、Evidence allowlist 和上下文校验。
- Workspace、RBAC、认证、领域服务和统一依赖注入。
- Prompt 版本、Provider 请求适配和容量限制；岗位、简历、Dataset、字段重标恢复与 Skill 复核缓存已绑定 runtime、graph 和结构化输出策略身份。
- PostgreSQL 事务、Worker lease、Outbox 和短事务模式。
- Neo4j 的 Workspace 隔离关系投影。
- Qdrant 客户端生命周期和健康检查。

这些能力继续分别负责业务校验、权限、事务和基础设施。LangGraph 只承担 AI 工作流的编排和恢复。

### 2.3 规划能力与已实现能力的边界

以下内容目前仍处于规划状态：

- 仓库已有 Agent Router、持久 Run、Checkpoint、结构化 input/decision wait、AgentWorker，以及只含 `data_sources.create@1` 的审查型生产 Tool Registry；完整 matching Workflow 与 AI Approval 尚未实现。
- matching 和 recommendation 已有 Router、Service 与公开 API；尚未接入可中断、可审批的产品 Agent 根图。
- Qdrant 已有客户端生命周期、健康检查和 OpenAI-compatible embedding 基础；尚未建设产品级 collection、upsert、Workspace filter、检索调用方和索引 Worker。
- RBAC 的 `agent.run` 已用于 Agent Router/Service；`agent.configure` 仍为后续配置入口预留。
- Resume 主要按 Workspace 隔离，面向候选人开放前仍需补充候选人主体、上传者、用途同意和删除证明等资源级约束。

下一阶段是在现有确定性 matching/recommendation 能力之上增加可恢复追问、人工审批、动作摘要和审计闭环，而不是重新实现一套匹配 Service。RAG、证据型新评分与长期记忆属于后续独立工作包。

## 3. 产品定位与首期范围

### 3.1 Agent 解决的业务问题

简历和 JD 抽取回答“材料里写了什么”，人才 Agent 继续完成三类工作：

- 解释项目经历与岗位能力之间的关系；
- 识别证据缺口并提出针对性问题；
- 按指定 Rubric 形成评价，并在授权范围内执行后续动作。

这三类工作都需要连续状态、专业知识、定向追问和受控行动。

### 3.2 Skill 规划

| Skill | 主要结果 | RAG 使用方式 | 计划 |
| --- | --- | --- | --- |
| 简历理解 | 经 Evidence 约束的人才事实和项目画像 | 遇到陌生项目、技能或行业术语时使用 | 迁移现有能力 |
| 岗位理解 | 职责、能力要求、职级和验证标准 | 加载职业、岗位与职级知识 | 扩展现有能力 |
| 人岗匹配 | E0 预览、差距、已知项与未知项 | 首期精确加载固定版本 Rubric，不调用在线 RAG | 首个 `ask_me` 纵向切片 |
| 项目解释与追问 | 项目含义、未知点、追问和预期证据 | 首期只使用审核过的固定 Rubric 与两到三个问题样例 | 首期纳入匹配流程 |
| 结构化面试 | 统一主问题、条件追问和逐项评分 | 加载面试量规与审核问题库 | 后续 |
| 职业发展 | 能力差距、岗位迁移和实践路径 | 使用技能前置关系和职业路径知识 | 后续 |
| 数据与审核运维 | 导入诊断、证据摘要、重试或操作草案 | 通常精确查询，不依赖 RAG | 辅助 Skill |
| 知识维护 | Rubric、问题卡、技能卡的审核与发布 | 管理知识体系本身 | 首个切片之后的独立工作包 |

根图只负责识别意图、检查权限、分配预算和路由 Skill。专业任务进入边界明确的子图，避免一个 Agent 挂载大量工具后自由探索。

## 4. 首个可交付场景：`ask_me` 人岗匹配

### 4.1 业务流程

~~~mermaid
flowchart LR
    A["读取已授权的简历与岗位事实"] --> B["复用现有算法生成 E0 预览"]
    B --> C["加载固定版本 Rubric"]
    C --> D["展示已知项、未知项与两到三个追问"]
    D --> E["interrupt 并等待回答"]
    E --> F["保存 run-local evidence block"]
    F --> G["生成 matching.create_match ActionRequest"]
    G --> H{"用户决定"}
    H -->|"拒绝"| I["结束且不写业务记录"]
    H -->|"批准"| J["重新鉴权并校验 action_digest 与资源版本"]
    J --> K["幂等调用 MatchingService"]
    K --> L["保存 ToolReceipt 与 Artifact"]
~~~

首期 E0 预览和正式写入复用现有确定性匹配算法。固定 Rubric 只用于展示证据缺口和组织追问；用户回答保存为本次 Run 的 evidence block，不写入领域 Evidence，也不改变 E0 计分语义。证据型新评分必须经过后续独立语义评测后才能进入正式结果。

### 4.2 贯穿案例

假设简历中写道：

> 参与支付系统重构，引入 Kafka 和 Redis，吞吐量提升三倍。

这句话确认了候选人的自述内容，但还不足以支持“具备高级分布式系统能力”的结论。首个切片不会在线检索项目原型或技能卡，而是精确加载服务端白名单内的固定版本 Rubric，再整理出三类信息：

- 已知事实：项目涉及支付、Kafka、Redis，材料声称吞吐量提升三倍。
- 待验证假设：可能涉及异步化、缓存、峰值压力和一致性问题。
- 关键缺口：个人职责、方案选择、测量口径、消息重复与乱序、失败恢复、缓存一致性和上线故障。

随后使用首期冻结的少量追问样例：

1. 你具体负责哪一部分，哪些方案由你决定？
2. 三倍提升的基线、压测方法和峰值指标是什么？
3. 消息重复、乱序或消费失败时，怎样保证业务正确性？

回答只成为本次 Run 的 evidence block，不自动升级为候选人的领域 Evidence，也不改变 E0 正式分数。系统将问题、回答和固定 Rubric 版本写入 Artifact，供用户在决定是否执行 `matching.create_match` 前复核。

### 4.3 用户看到的结果

以“分布式一致性”维度为例，追问前的结果卡可以是：

| 项目 | 内容 |
| --- | --- |
| 当前状态 | not_assessed，证据不足，暂不计分 |
| 候选人证据 | 简历片段：使用 Kafka 和 Redis，吞吐量提升三倍 |
| 评价依据 | backend-senior@2.1 要求说明一致性边界、失败处理和验证方式 |
| 已知缺口 | 个人职责、重复与乱序处理、补偿机制、压测口径 |
| 下一步 | 优先追问消费失败时如何保证业务正确性 |

候选人回答后，首期结果卡更新已知项、未知项和回答摘要，并继续展示 E0 预览、固定 Rubric 版本与缺失证据。知识双引用和新等级/置信度属于后续证据型评价，不是首个切片的完成条件。

后续证据型评价若通过独立评测，可以按四组组织岗位 Rubric 的维度和行为锚点：

| 评分组 | 主要内容 | 规则 |
| --- | --- | --- |
| 硬性条件 | 资格、地点、语言、合规要求 | 只读取明确事实，不允许模型推断 |
| 专业能力 | 核心技能、技术深度、方案取舍和可迁移性 | Evidence 映射到岗位与职级行为锚点 |
| 项目交付 | 项目复杂度、个人职责、质量可靠性和业务结果 | 同时检查个人行动、难度、验证方式和结果 |
| 证据质量 | 证据覆盖、冲突、反证和缺失项 | 缺失记为 unknown 或 not_assessed，不直接记 0 分 |

后续目标结果按维度展示差距、候选人证据、知识依据、未知项和建议追问，支持逐项复核；首个切片只交付 E0 预览、固定 Rubric 缺口、run-local 回答和动作审批 Artifact。

## 5. 总体架构

下图是包含后续知识与多 Skill 能力的目标架构。首个 `ask_me` 切片只落地人岗匹配根图、Run/Checkpoint、固定 Rubric 读取和一个受控 Tool，不依赖 Qdrant、Neo4j 检索或多 Skill 路由。

~~~mermaid
flowchart TB
    UI["Agent 工作台 / SSE"] --> API["FastAPI Agent API"]
    API --> CONTROL["运行控制<br/>身份、模式、预算、租约、取消"]
    CONTROL --> ROOT["LangGraph 根图"]
    ROOT --> SKILL["技能子图<br/>匹配、简历、岗位、面试、职业发展"]
    SKILL --> KNOW["知识服务<br/>Rubric、技能、项目、问题卡"]
    SKILL --> TOOL["受控业务工具"]
    KNOW --> PGK[("PostgreSQL<br/>知识版本真相")]
    KNOW --> QD[("Qdrant<br/>混合语义检索")]
    KNOW --> NEO[("Neo4j<br/>有界关系扩展")]
    TOOL --> DOMAIN["领域服务 / Worker / Outbox"]
    DOMAIN --> PGB[("PostgreSQL<br/>业务事实")]
    ROOT --> CHECK[("Checkpoint<br/>游标与中断状态")]
    GUARD["贯穿全流程<br/>Workspace、RBAC、审批、审计"] -.-> CONTROL
    GUARD -.-> SKILL
    GUARD -.-> TOOL
~~~

架构边界可以概括为四点：

- LangGraph 负责任务节点、分支、interrupt、恢复和循环预算。
- Structured LLM Runtime 已处理 Provider 适配、结构化输出与 Usage；稳定、可跨 Provider 复用的错误分类仍是待实现验收项。
- 知识服务提供专业依据，领域服务负责业务规则、事务、幂等和正式写入。
- Workspace、RBAC、审批和审计贯穿运行控制、知识检索与工具执行。

运行控制、Checkpoint 和业务数据分别保存不同状态：

| 数据层 | 保存内容 |
| --- | --- |
| Agent Run Control Plane | actor、workspace、模式、预算、租约、图版本、取消和运行状态 |
| LangGraph Checkpoint | 当前节点、最小状态、interrupt 和恢复游标 |
| Domain Tables | 简历、岗位、Evidence、评价结果和业务状态 |

Checkpoint 只承担图执行恢复。审计记录和业务事务分别进入对应的数据层；敏感正文放在已有受控存储或短期加密 Artifact 中，图状态只保存资源引用、内容 hash 和必要的脱敏摘要。

## 6. RAG 知识体系与使用边界

### 6.1 RAG 在 ARTIFEX 中的作用

本章描述 `ask_me` 首个切片之后的目标知识能力，不是首个切片的前置条件。RAG 用于补充模型缺少的职业和技术知识；简历、JD、候选人回答和任务状态仍从业务系统精确读取，不默认写入共享知识向量库。

知识体系主要包含六类内容：

| 知识组 | 典型内容 | 用途 |
| --- | --- | --- |
| 职业与技能 | 职业定义、技能本体、前置能力、相邻技能 | 解释岗位要求和技能迁移 |
| 项目与技术 | 项目原型、技术能力卡、常见难点、失败模式 | 理解项目经历并发现关键缺口 |
| 评价标准 | 岗位和职级 Rubric、行为锚点、硬性条件 | 形成一致、可版本化的评价方法 |
| 面试知识 | 审核过的主问题、条件追问、预期证据和评分说明 | 生成可控的追问与面试流程 |
| 企业与职业发展 | 企业岗位族、内部技术栈、职业路径和实践建议 | 支持内部匹配和发展建议 |
| 合规规则 | 招聘公平性、隐私、地区法规和知识许可 | 约束知识使用和结果表达 |

外部知识可参考 [O*NET](https://www.onetcenter.org/content.html)、[ESCO](https://esco.ec.europa.eu/en/about-esco/what-esco) 等公开职业体系。[SFIA 的商业使用许可](https://sfia-online.org/en/about-sfia/licensing-sfia/using-and-licensing-sfia)需要单独核对，未完成版权和用途审核的内容不能进入生产知识库。

### 6.2 什么时候使用 RAG

| 使用级别 | 代表场景 | 处理方式 |
| --- | --- | --- |
| 必须精确加载，不走 RAG | 首个 `ask_me` 切片的固定 Rubric、正式对象 ID 与资源版本 | 从受控数据源按 ID 和版本读取 |
| 后续条件使用 RAG | 陌生项目、冷门技能、行业术语、职业路径和能力迁移 | 独立评测通过后，先判断知识缺口，检索后仍不确定则追问或 abstain |
| 不使用 | 用户权限、任务状态、对象 ID、硬性条件计算、正式总分、写操作结果 | 调用受控 Service 或确定性代码 |

```mermaid
flowchart LR
    A["读取已授权的简历与岗位事实"] --> B["复用现有算法生成 E0 预览"]
    B --> C["加载固定版本 Rubric"]
    C --> D["展示已知项、未知项与两到三个追问"]
    D --> E["interrupt 并等待回答"]
    E --> F["保存 run-local evidence block"]
    F --> G["生成 matching.create_match ActionRequest"]
    G --> H{"用户决定"}
    H -->|"拒绝"| I["结束且不写业务记录"]
    H -->|"批准"| J["重新鉴权并校验 action_digest 与资源版本"]
    J --> K["幂等调用 MatchingService"]
    K --> L["保存 ToolReceipt 与 Artifact"]
```评价不能让模型自由决定是否加载 Rubric。对应节点是固定的必经步骤，并记录 rubric_id 和 rubric_version。

### 6.3 检索方案

后续 P4 先把 Grep 与 Dense RAG 作为独立链路对照，测量语义召回的独立价值；只有融合方案在专家盲评中稳定获益后，生产版本才考虑 Dense + Sparse / Grep 的 RRF。Neo4j 只在命中 Skill 或 Project Archetype 后沿关系白名单扩展 1～2 跳，最终由 PostgreSQL 回填正式知识对象。结构化统计、状态和 ID 查询继续使用 PostgreSQL 或 Neo4j typed query。

Text2Cypher 与开放式 Agentic RAG 放入后续评估。数据流、索引和删除方案见 [Agent 实施方案](./agent-implementation-plan.md) 的 RAG 试验章节。

### 6.4 双引用与可信度

评价结果需要区分两类引用：

- 候选人证据引用：简历片段、作品材料或候选人回答，说明“关于这个人的事实来自哪里”。
- 知识与标准引用：技能卡、项目原型、Rubric 或问题卡，说明“为什么这样解释和评价”。

有知识依据但缺候选人证据时，系统只能提出问题，不能把常见做法当作候选人的真实经历。有候选人证据但缺正式 Rubric 时，可以给出描述性分析，不能输出正式匹配分。

### 6.5 权限、隐私与公平性

知识对象需要携带 audience、required_permissions、resource_scope、purpose、workspace_id、status 和 version。候选人、招聘者、面试官和知识审核员看到的内容可以不同，Qdrant payload filter 只是第一层，PostgreSQL 回填时仍需再次鉴权。

候选人私有材料默认只在当前 Run 中使用，不长期向量化。正式评价还应做到：

- 排除受保护属性和明显代理变量；
- 将缺失证据与负面证据分开；
- 保存评分标准、模型、知识和索引版本；
- 支持删除、重建索引和提供删除证明；
- 对不同群体开展结果差异和追问差异评测。

## 7. 权限设计与主项目调用

### 7.1 三项独立判定

Agent 执行每个动作前，分别完成授权、审批和运行准入。

授权边界：

> 可执行能力 = 用户权限 ∩ Workspace 策略 ∩ 资源 ACL ∩ Tool 策略 ∩ 数据用途

审批策略决定一个已授权动作由谁确认；运行准入检查预算、截止时间、容量、租约和取消状态。三者的失败原因不同，也需要分别记录。

### 7.2 目标模式与首期边界

首期 Run 创建契约只接受 `ask_me`，传入 `review_for_me` 或 `full_access` 必须直接校验失败，不能静默降级。下表是后续模式的目标权限边界，不代表这些模式已实现或进入首期。“完全访问”也不提供数据库、Shell、任意网络或跨 Workspace 能力；R3 Tool 始终不注册。

| 模式 | 读操作 | 低风险可逆写操作 | R3 高风险动作 |
| --- | --- | --- | --- |
| `ask_me`（首期唯一模式） | 可按策略直接执行 | 逐次询问 | 不注册 |
| `review_for_me`（后续候选） | 规则先判，边界场景交给独立 AI Reviewer | 在显式授权、Tool 风险门限和版本绑定内，Reviewer 可写入正式 `decision_source=ai` 的批准或拒绝 | 授权外、R3 或不确定结论转人工；Reviewer 不能扩权 |
| `full_access`（后续候选） | 在用户既有权限内直接执行 | 可直接执行并完整审计 | 仍受强制人工审批和 denylist 约束 |

若后续安全评审允许实现 `full_access`，只有具备 agent.configure 且 Workspace 策略允许的用户才能选择。模式应绑定 Run 或短期会话并设置有效期；用户权限撤销、资源范围变化或策略升级后，运行必须停止自动执行并回到人工确认，不能沿用旧授权结论。

`review_for_me` 若进入后续实现，将由独立 AI Reviewer 处理，具体边界如下：

- 先执行确定性规则；在 `review_for_me` 中规则只能 hard deny 或提升风险，不能绕过用户 RunDecisionGrant 作 policy auto-approve。
- Reviewer 只查看脱敏后的动作摘要、风险、目的、Evidence 引用和策略，不持有业务 Tool。
- Reviewer 在有效 DecisionAuthority、ModeGrant 与 RunDecisionGrant 内可以作出具有执行效力的 `approve` / `deny`；服务端验证后以 `decision_source=ai` 追加写入 ActionDecision。
- Reviewer 无法扩大权限，也不能批准跨租户、敏感导出、删除等不在 Authority 内的动作。
- 审查超时、异常、证据缺失或结论不确定时，fail closed 为 `escalate` 并转人工，不把技术故障伪造成 AI deny。
- 批准绑定 Action Digest；工具名、参数、资源版本或策略版本变化后必须重新审批。

### 7.3 Agent 如何调用主项目

| 场景 | 推荐协议 | 说明 |
| --- | --- | --- |
| Agent 与 FastAPI 位于同一后端 | 进程内 Typed Application Tool | 直接复用 Service、DTO、鉴权和事务，首期默认选择 |
| Agent 独立部署为内部服务 | 内部 HTTP API | 使用短期委托令牌，服务端重新鉴权 |
| 外部 Agent Host 或合作方接入 | MCP 适配器 | 复用同一 Tool 定义，不作为内部默认协议 |
| 数据库、Cypher、Shell、任意 URL | 不暴露给模型 | 只能由经过审核的领域工具封装 |

业务实现保持一份，进程内、HTTP 和 MCP 只是不同适配器。Tool 返回结构化结果和 resource_version，不返回 ORM 对象、数据库连接或内部异常堆栈。

执行链路为：

~~~text
模型输出结构化 ProposedAction
  → 确定性节点校验 action_id 和参数 Schema
  → 映射为已注册的 ToolCall
  → 根据当前用户和 Workspace 做参数级授权
  → 计算风险与审批路径
  → 检查预算、租约和取消状态
  → 调用 Application Service
  → 在短事务中再次鉴权
  → 使用 idempotency key 执行
  → 保存 receipt、审计事件和资源版本
~~~

审批可能跨请求恢复，因此 Checkpoint 中只保存 actor_id、workspace_id、run_id 和资源 ID。Tool 节点恢复后重新创建短 session 并重新鉴权，不能沿用上次请求的权限结论。

## 8. 可靠性、审计与 Multi-Agent

### 8.1 循环控制

LangGraph 的 recursion limit 只是一层保护。生产环境还需要同时限制业务出口、迭代次数、费用、时间和重复动作。

| 控制层 | 主要限制 | 触发后的结果 |
| --- | --- | --- |
| 业务出口 | 完成、等待用户、需要审批、证据不足、策略拒绝 | 进入明确的终态或 interrupt |
| 图预算 | 节点步数、模型调用、Tool 调用、RAG 次数、修复次数 | 停止继续扩展 |
| 资源预算 | token、费用、墙钟时间、结果大小 | 返回预算终止原因 |
| 无进展检测 | 动作签名、业务进展指纹和有限窗口周期检测 | 终止并输出重复原因 |
| 外部控制 | 用户取消、管理员 kill、租约丢失、截止时间 | Worker 停止后续节点 |

循环治理同时检查图步数、调用次数、时间、费用、重复动作和外部取消。基础设施 RetryPolicy 单独计数，不参与业务无进展判断；预算、测试门槛和开源参考见 [Agent 实施方案](./agent-implementation-plan.md) 的必测边界与成本章节。

### 8.2 失败恢复

失败先分类，再决定重试、降级或转人工。

| 失败类型 | 处理方式 |
| --- | --- |
| 限流、超时、短暂网络错误 | 指数退避并限制次数；必要时切换已批准的降级模型 |
| 结构化输出不合格 | 显式 validate 节点失败后进入有限 repair |
| 业务校验失败 | 不盲目重试，回到补证据、换计划或转人工 |
| 权限或策略拒绝 | 立即停止，不更换 Tool 绕过 |
| 知识不足 | 检索、追问或 abstain |
| Tool 结果未知 | 先查询幂等 receipt，再决定是否补偿或重试 |
| Worker 崩溃 | 从 checkpoint 恢复，同时重新验证租约、权限和预算 |
| 图版本不兼容 | 固定旧图完成，或进入人工迁移流程 |
| 无进展 | 终止并保存重复指纹、最后有效结果和建议动作 |

interrupt 节点只负责暂停，副作用在恢复后的独立节点执行。Checkpoint 只能保证流程位置可恢复，业务副作用的一致性仍依赖幂等键、receipt、短事务和 Outbox。

### 8.3 AI 行为记录

系统记录可观察的决定和动作，不保存隐藏思维过程。记录分为运行上下文、模型调用、知识检索、审批与工具执行、终止与恢复五类。`run.progress`、`run.tool_called`、`run.tool_result` 是 Codex 式高层进度事件，只保存短摘要、工具版本、风险/状态和 hash，不保存原始 Prompt、隐藏思维链、工具参数或工具结果正文。原始检索 query 可能包含简历隐私，只保存脱敏摘要和 hash；确需复盘时，通过短期加密 Artifact 引用。具体事件与持久化边界见 [Agent 基础框架](./agent-foundation-framework.md) 第 12 节。

四类存储各自承担不同职责：

| 存储 | 用途 |
| --- | --- |
| Checkpoint | 恢复当前图执行 |
| Run Trace | 复盘一次运行发生了什么 |
| Security Audit | 证明谁在何时访问或修改了什么 |
| Domain Record | 保存正式评价和业务状态 |

Prompt、原始简历和模型正文按数据分类决定是否留存，并设置脱敏、加密、访问权限和 TTL。Security Audit 采用 append-only 写入和连续事件序号，Tool receipt 与审计 Outbox 在同一业务事务中提交；日志不能通过异常信息或 Trace 泄露候选人材料。

### 8.4 Multi-Agent 取舍

首期采用一个 `ask_me` 人岗匹配根图，不建设自由群聊式 Multi-Agent。后续增加 Skill 子图或并行评分时，所有分支仍须共享同一任务、证据集、预算和退出条件。

AI Reviewer 不进入旧版 `ask_me` 首切；基础框架在人工审批闭环后增加 `review_for_me` 验证。它不得读取无关候选人材料，也不得持有业务 Tool；其授权内批准是真实 ActionDecision，授权外或不确定结论转人工。

其他领域 Agent 只有在评测证明质量、时延或成本收益后再引入，并保持固定的星型拓扑和一层委派深度。具体准入条件见 [Agent 实施方案](./agent-implementation-plan.md) 的 Multi-Agent 章节。

## 9. 业务价值、成本与验收

### 9.1 能解决的问题

| 现有问题 | 方案提供的能力 |
| --- | --- |
| 看到技术名词就凭常识评价 | 用项目原型、技能卡和岗位 Rubric 解释，再决定是否追问 |
| 项目描述缺乏个人职责和验证数据 | 自动识别缺口，提出高信息量问题 |
| 不同招聘者的评价标准不一致 | 使用版本化行为锚点，并保存证据和标准引用 |
| 匹配分无法解释 | 分维度输出候选人证据、知识依据、未知项和反证 |
| Agent 可能越权或误操作 | 权限上限、审批策略、运行准入和 Tool 二次鉴权共同约束 |
| 长任务失败后只能重来 | checkpoint、interrupt、幂等 receipt 和 Worker 租约支持恢复 |

### 9.2 方案的差异化设计

这套方案和普通聊天 Agent 的差别主要体现在四点：

1. 候选人事实和评价知识分别引用，避免用通用知识替代个人证据。
2. 发现关键证据不足时先追问，再完成正式评分。
3. 模型负责解释和证据映射，正式权重、硬条件与写操作交给确定性代码。
4. 每次结果绑定模型、Prompt、Rubric、知识和索引版本，便于复现与审计。

### 9.3 成本影响

LangGraph 本身不会降低模型费用。建设初期还会增加 checkpoint、知识整理、embedding、rerank、评测和双跑成本。节省主要来自流程控制和人工修订时间下降。

| 成本来源 | 降本方法 |
| --- | --- |
| 模型调用 | 简单抽取使用小模型；精确查询不走模型；并行前预留总预算；相同输入使用租户安全缓存 |
| RAG | 小候选集、按需关系扩展、离线 embedding、增量索引、低价值场景不 rerank |
| 循环与失败 | 有界 repair、无进展停止、事件唤醒替代轮询、失败从 checkpoint 恢复 |
| 人工流程 | 统一 Rubric、自动找缺口、减少无效面试问题和重复复核 |

缓存键必须包含 workspace、purpose、resource/version hash、prompt、model、graph、rubric、knowledge snapshot 和权限摘要，避免跨租户或跨用途复用。

成本评估不能只看单次 token。建议跟踪：

> 每份被接受的评价成本 = 模型 + embedding + rerank + 存储 + 失败重试 + 人工修订

同时观察人工修改时长、追问有效率、评价接受率、恢复成功率和每个正式维度的证据覆盖率。

### 9.4 核心验收指标

| 范畴 | 首期验收重点 |
| --- | --- |
| 迁移 | 四条叶子流程的结构、公开 API 与 Outcome 回归已通过；语义 golden 基线、Provider 能力矩阵和稳定错误模型仍待专项验收 |
| 业务质量 | E0 预览与正式写入复用现有确定性算法；固定 Rubric 只识别缺口和组织追问，不在首期改变计分语义 |
| RAG | 不属于首个闭环；后续试验需证明 Workspace 隔离、引用正确性和相对 Grep/E0 的独立增益 |
| 安全 | 首期只有 `ask_me`；审批摘要与实际 ToolCall 一致，恢复后重新鉴权，拒绝不会产生业务写入 |
| 可靠性 | 循环、限流、崩溃、重复投递、Tool 结果未知和图升级均有可验证处理 |
| 成本 | 记录完整 token、费用、检索和人工修订成本，并与现有流程进行同口径比较 |

## 10. 实施路线

技术迁移和产品建设并行推进，在明确的验收点汇合。

| 阶段 | 主要工作 | 退出条件 |
| --- | --- | --- |
| 迁移底座（结构迁移已完成） | Structured LLM Runtime、最小 LangGraph、四条旧流程、健康检查与 DI | 源码和依赖中 pydantic_ai 为 0，结构与公开 API 回归通过；语义等价和稳定错误模型单列验收 |
| 首个产品闭环 | Agent Run、Checkpoint、`ask_me`、固定 Rubric 追问和唯一 R2 Tool `matching.create_match` | 可暂停恢复；拒绝不写入；批准只幂等创建一个匹配；不依赖 RAG 或其他模式 |
| 后续试验与受控上线 | Grep/RAG 对照、证据型评价、长期记忆及其他模式的独立评审 | 每项分别通过越权、质量、恢复、副作用和成本门槛后才接入 |

完整的 M0～M5 技术里程碑见 [Agent 实施方案](./agent-implementation-plan.md) 的分阶段实施章节。

### 10.1 建议立即启动的工作包

下一步并行启动两个范围明确、可独立验收的工作包：

#### 工作包 A：叶子流程迁移验收与运行时收口

- 保持四条现有叶子流程统一走项目自有 StructuredLLMRuntime 与 LangGraph。
- 验收 Provider 能力矩阵和现有 runtime/graph/strategy 缓存隔离，补齐稳定错误模型。
- 固化可重复的语义 golden 集；当前只确认结构与公开 API 回归，不能把它写成旧新语义等价已通过。
- 继续用测试阻止 pydantic_ai 重新进入源码或依赖。

#### 工作包 B：`ask_me` 人岗匹配纵向切片

- F2a 前置能力已完成：不可变 Invocation/Action、正式 Human Decision、Receipt、执行前重新鉴权和 `data_sources.create@1` 本地事务写入。
- 建立 AgentSession、Run、SupervisionSession、Checkpoint、事件与 Outbox。
- 复用现有 MatchingService 生成 E0 预览，精确加载固定 Rubric 并展示两到三个追问。
- 实现 `ask_me` ActionRequest、action_digest、重新鉴权、幂等 `matching.create_match` 与 ToolReceipt。
- API 明确拒绝其他模式；首个闭环不建设 Qdrant、在线 RAG、长期记忆或 AI Approval Reviewer。

工作包 B 通过即形成首个可交付版本，不等待 RAG 或其他监督模式。工作包 A 的未完成验收项必须如实展示，不能用结构/API 回归替代语义等价结论。

本次评审请确认：LangGraph 是否作为唯一编排运行时；首期固定 Rubric 与问题样例由谁审核；`ask_me` 与唯一 R2 Tool 契约是否接受安全评审。RAG、长期记忆和其他模式另行立项。

---

## 技术细节索引

本报告只保留产品定位、首期范围、关键取舍和汇报路线，不再复制完整的技术契约、数据模型和测试清单。需要实施时按以下权威边界阅读：

- [Agent 基础框架](./agent-foundation-framework.md)：运行时边界、Tool/Decision 契约、授权、持久化、状态机、API 和恢复规则。
- [Agent 实施方案](./agent-implementation-plan.md)：当前基线、阶段计划、RAG/记忆后续工作、成本和验收矩阵。
- [前端设计基线](../../frontend/DESIGN_SYSTEM.md) 与 [UI 迁移追踪](../UI_MIGRATION_TRACKER.md)：前端命名和入口；其中 `/sessions`/`ai_*` 与 `/agent`/`agent_*` 的冲突尚未裁决，见下方“当前未裁决的冲突”。

### 当前未裁决的冲突

1. 后端公共契约已经统一为 `/agent`、`agent_*`，并增加 `/agent/events` 的恢复 GET 与只下行 WebSocket；前端已接入 HTTP 游标恢复、WebSocket 重连和 `run.progress` / `run.tool_called` / `run.tool_result` 安全摘要展示。
2. `ask_me` 首期明确不启用 AI Reviewer，但 D9/F3 设计允许受委托的 AI Reviewer 形成正式 `approve`/`deny`。这是阶段范围差异，不是同一阶段的实现结论；后续文档必须继续同时标注“首期关闭、后续可实现”。

当前事实摘要：

| 范围 | 当前状态 |
| --- | --- |
| LangGraph 叶子流程 | 已迁移；语义 golden、Provider 能力矩阵和稳定错误模型仍需专项验收 |
| Agent F0/F1a/F1b/F1c/F1d/F1e | 纯内核、持久控制面、可恢复执行骨架、结构化 input wait/消息恢复、Workspace 事件恢复与 WebSocket 下行、安全进度和工具事件已实现 |
| F2a Action/Decision、真实业务 Tool | `data_sources.create@1` 的 Human Decision 与幂等 Receipt 链已实现；完整 matching 产品闭环未实现 |
| RAG、长期记忆、`review_for_me`、`full_access` | 后续独立评测和安全评审，不属于首个 `ask_me` 切片 |
| PostgreSQL Agent 验收 | 隔离库已通过全迁移链、0033 downgrade/upgrade、控制面提交/回滚和首个 Tool 审批执行重放；0034/0035 的授权 revision 与进度/工具事件已通过静态/单元验证；目标库迁移、checkpoint setup 与 Worker 并发/恢复仍待部署验收 |

这份报告中的“已实现”只表示当前代码和单测已有对应路径；不能把静态 OpenAPI、架构草图或结构回归当作线上可用或语义质量已证明。

## 参考资料

- [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)
- [LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- [LangGraph Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [O*NET Content Model](https://www.onetcenter.org/content.html)
- [ESCO](https://esco.ec.europa.eu/en/about-esco)

# ARTIFEX 人才智能 Agent 与 LangGraph 迁移方案

> 2026-08-12 更新：四条结构化 AI 叶子流程已从 Pydantic AI 迁移到 LangGraph，结构与公开 API 回归已通过；语义 golden 基线、Provider 能力矩阵和稳定错误模型仍待专项验收。实施范围与验收以 [agent-implementation-plan.md](agent-implementation-plan.md) 为准。本文保留产品 Agent 的后续架构背景。
>
> 文档性质：架构与产品方案
>
> 代码基线：2026-08-12 当前工作区
>
> 状态说明：正文中的“现状”已经代码核对；截至 2026-08-13，F1a 控制面与 F1b 可恢复执行骨架已实现。后文目标方案中 durable wait、Action/Decision、真实 Tool、RAG 与产品闭环仍为待实现内容。
>
> 阅读方式：15～20 分钟汇报建议重点讲方案摘要、人岗匹配案例、总体架构、RAG、权限、价值与路线图；现状细节、可靠性和技术附录用于会后阅读与答疑。

## 1. 方案摘要

ARTIFEX 下一阶段应建设面向招聘和职业发展的“人才智能 Agent”。首个可交付场景选择 `ask_me` 人岗匹配：系统复用现有确定性匹配生成 E0 预览，用固定版本 Rubric 识别证据缺口并追问，随后由用户批准或拒绝唯一的 R2 动作 `matching.create_match`。首个切片不建设在线 RAG、长期记忆、AI Reviewer 或其他监督模式。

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

项目已经在岗位抽取、简历抽取、Skill ABSTAIN 复核和字段重分类四条流程中使用项目自有 StructuredLLMRuntime 和 LangGraph，完成结构化输出、上下文校验与有界修复。F1a/F1b 已提供持久 Run、监督、RunLease、精确 Checkpoint 与恢复 Worker；可审批的 durable wait、Action/Decision 与真实业务 Tool 尚未完成。完整代码映射见附录 A.1。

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

- 仓库已有 Agent Router、持久 Run、Checkpoint、空生产 Tool Registry 与 AgentWorker；尚无 Approval/Receipt、durable input/decision wait 或真实业务 Tool。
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

Text2Cypher 与开放式 Agentic RAG 放入后续评估。完整的数据流、索引和删除方案见附录 B。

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

循环治理同时检查图步数、调用次数、时间、费用、重复动作和外部取消。基础设施 RetryPolicy 单独计数，不参与业务无进展判断；具体预算和开源实现对比见附录 D。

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

系统记录可观察的决定和动作，不保存隐藏思维过程。记录分为运行上下文、模型调用、知识检索、审批与工具执行、终止与恢复五类。原始检索 query 可能包含简历隐私，只保存脱敏摘要和 hash；确需复盘时，通过短期加密 Artifact 引用。具体事件字段和保留策略见附录 C.4。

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

其他领域 Agent 只有在评测证明质量、时延或成本收益后再引入，并保持固定的星型拓扑和一层委派深度。具体准入条件见附录 D.5。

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

完整的 M0～M5 技术里程碑见附录 A.7。

### 10.1 建议立即启动的工作包

下一步并行启动两个范围明确、可独立验收的工作包：

#### 工作包 A：叶子流程迁移验收与运行时收口

- 保持四条现有叶子流程统一走项目自有 StructuredLLMRuntime 与 LangGraph。
- 验收 Provider 能力矩阵和现有 runtime/graph/strategy 缓存隔离，补齐稳定错误模型。
- 固化可重复的语义 golden 集；当前只确认结构与公开 API 回归，不能把它写成旧新语义等价已通过。
- 继续用测试阻止 pydantic_ai 重新进入源码或依赖。

#### 工作包 B：`ask_me` 人岗匹配纵向切片

- 建立 AgentSession、Run、SupervisionSession、Checkpoint、事件与 Outbox。
- 复用现有 MatchingService 生成 E0 预览，精确加载固定 Rubric 并展示两到三个追问。
- 实现 `ask_me` ActionRequest、action_digest、重新鉴权、幂等 `matching.create_match` 与 ToolReceipt。
- API 明确拒绝其他模式；首个闭环不建设 Qdrant、在线 RAG、长期记忆或 AI Approval Reviewer。

工作包 B 通过即形成首个可交付版本，不等待 RAG 或其他监督模式。工作包 A 的未完成验收项必须如实展示，不能用结构/API 回归替代语义等价结论。

本次评审请确认：LangGraph 是否作为唯一编排运行时；首期固定 Rubric 与问题样例由谁审核；`ask_me` 与唯一 R2 Tool 契约是否接受安全评审。RAG、长期记忆和其他模式另行立项。

---

## 技术附录

## 附录 A：LangGraph 全面迁移设计

### A.1 当前工作流与迁移结果

| 当前工作流 | 代码位置 | 迁移结果 | 保留的业务边界 |
| --- | --- | --- | --- |
| 岗位抽取 | [job_posting.py](../../backend/src/artifex/extraction/job_posting.py) | StructuredLLMRuntime + LangGraph 有界修复 | Evidence、发布 Field、技能 canonicalization 与 Outcome |
| 简历抽取 | [resume.py](../../backend/src/artifex/extraction/resume.py) | StructuredLLMRuntime + LangGraph 有界修复 | 候选技能、Evidence、覆盖校验与确定性 fuse |
| Skill ABSTAIN 复核 | [skill_abstain_reviewer.py](../../backend/src/artifex/ontology/skill_abstain_reviewer.py) | LangGraph 批次调用和 Usage 累计 | 预算、缓存、并发、Outbox 分页与部分失败 |
| 字段重分类 | [field_relabel.py](../../backend/src/artifex/evaluation/field_relabel.py) | LangGraph 批次结构化分类 | JSONL resume、批次 ID 校验与 usage 分摊 |

当前依赖固定为 langgraph 1.2.11、openai 2.45.0 和 pydantic 2.13.4；运行时位于 [llm/runtime.py](../../backend/src/artifex/llm/runtime.py)，请求适配集中在 [llm/model.py](../../backend/src/artifex/llm/model.py)。

已经满足的结构迁移条件：

- backend/src 内 pydantic_ai import 为 0。
- backend/pyproject.toml 和 backend/uv.lock 移除 pydantic-ai。
- Pydantic BaseModel、领域 Schema、JSON Schema 和上下文校验继续保留。
- LangGraph 是唯一工作流编排运行时。
- 模型协议由项目自有 StructuredLLMRuntime 统一，不让 LangChain Model 类型穿透领域层。
- 原有公开业务接口和 Outcome 尽量保持不变，降低 Worker 与测试的连带改动。

当前尚不能声称迁移后的语义质量已完成专项验收。仍需固化语义 golden 集，逐个验证 Provider 能力，补齐稳定错误模型，并持续回归缓存对 runtime、graph 与结构化输出策略的隔离。已有测试证明结构、Schema 边界和公开 API 没有明显回归，不替代语义质量验收。

底层传输使用 openai.AsyncOpenAI，LangGraph 负责状态编排。封闭叶子图不安装 PostgreSQL Checkpointer；需要 interrupt 和跨请求恢复的产品根图仍需单独评估并固定 langgraph-checkpoint-postgres。

### A.2 结构化 LLM Runtime

建议的框架无关接口包括：

~~~python
class StructuredLLMRuntime(Protocol):
    async def run(
        self,
        *,
        output_type: type[BaseModel],
        instructions: str,
        prompt: str,
        validation_context: dict[str, object] | None = None,
        retries: int = 0,
        model_settings: Mapping[str, object] | None = None,
    ) -> StructuredLLMResponse: ...
~~~

StructuredLLMResponse 至少包含 raw_dict、raw_text、usage、provider_request_id、model、strategy 和 latency。

首期业务动作也复用 generate 接口：模型按 ProposedAction Schema 返回 action_id、参数和理由摘要，确定性节点完成领域校验，再把 action_id 映射为 Tool Registry 中的固定工具。这样，Provider 即使不支持原生 tool calling，也能走同一条授权和审计链路。原生 tool_call 只作为通过兼容性与安全测试后的可选优化，不改变 Tool 的权限边界。

Provider 能力按实际测试维护。各家 OpenAI-compatible 服务的结构化输出行为不能视为一致：

| 能力 | 使用条件 | 失败后的处理 |
| --- | --- | --- |
| native_json_schema | Provider 能严格遵循 JSON Schema | 进入显式 validate |
| json_object | 只保证合法 JSON | validate 业务 Schema |
| prompted_json | 不可靠支持 response_format | Prompt 约束 + JSON 解析 + validate |
| native_tool_call | Provider 工具调用稳定且通过能力测试 | 记录能力；首期默认链路不依赖 |
| unverified | 尚未完成能力测试 | 不进入生产路由 |

现有 12 个模型后端需要按这个能力矩阵逐一验证。能力测试至少覆盖额外字段、required、enum、nullable、嵌套数组、长上下文、超时、Usage 和错误映射。

### A.3 结构化叶子图

岗位、简历、Skill 复核和字段重分类使用统一叶子图模板：

~~~mermaid
flowchart LR
    A["准备初始状态"] --> B["call_model"]
    B --> C["validate_output\nJSON parse + Pydantic + domain"]
    C -->|"通过"| D["返回 Outcome"]
    C -->|"可修复"| E["repair_output"]
    E --> B
    C -->|"超出预算"| F["StructuredOutputError"]
~~~

模型返回 raw dict 后，在 validate 节点显式执行 Pydantic model_validate，并传入当前工作流需要的 context：

- 岗位抽取：合法 Evidence、已发布 Field 和技能标准化约束。
- 简历抽取：候选技能、Evidence 和覆盖约束。
- 字段重分类：批次允许的 ID 与 Field。

结构化校验失败只允许有限 repair。岗位技能 canonicalization 已改为 StructuredOutputRetry，并进入同一有界修复分支。

### A.4 两类持久化策略

| 图类型 | 持久化方式 | 原因 |
| --- | --- | --- |
| 封闭结构化叶子图 | 可使用 checkpointer=False | 现有 Import/Resume/Skill Worker 已通过 lease、Outbox 和短事务管理耐久状态 |
| 会话、追问和审批根图 | AsyncPostgresSaver | 需要跨请求 interrupt、人工恢复和长期游标 |

Compiled graph 可以位于应用生命周期，但不能捕获 Dishka REQUEST scope 的 AsyncSession、Principal 或 RequestAuthorizer。每次 Tool 节点都重新创建短 session，从 run 中读取 actor_id 和 workspace_id 后重新鉴权。

### A.5 Run 与 Checkpoint 对账

Run Control Plane 和 Checkpoint 分别维护运行治理状态与图游标，生产环境需要显式对账：

1. Worker 使用 compare-and-set 领取 AgentRun，生成 lease_generation 和 fencing token。
2. 每次 attempt 使用包含 `run_id + attempt_count` 的独立 checkpoint namespace；只有持有有效租约的 Worker 可以调用 graph。由于 `AsyncPostgresSaver` 不能把另一个 namespace 的 checkpoint_id 直接作为父节点，`FencedCheckpointAdapter.bootstrap_attempt` 必须从权威 head 精确读取完整 `CheckpointTuple`，把 checkpoint state、channel blobs/versions、pending sends/writes 与 lineage/provenance 显式物化为当前 namespace 的 seed，CAS 发布 seed 后才启动 graph。
3. 后续 `AsyncPostgresSaver` 写入的是 attempt-local candidate。`FencedCheckpointAdapter` 随后在短事务内重验 `run_id + locked_by + attempt_count + locked_until`，并以 expected head version CAS 发布 AgentRun 的权威 `checkpoint_head_namespace/id/attempt/version`。
4. 恢复只按 AgentRun 已发布的精确 head 读取，禁止读取 Saver latest，也禁止对账 Worker根据未发布 candidate 反向推进 Run。candidate 写入后、head 发布前崩溃时重做节点；幂等键与 Receipt 保护业务副作用。
5. 续租或 head 发布失败立即取消 graph/LLM task。旧 Worker 的迟到写即使留在旧 namespace，也不可覆盖新 owner；未发布 candidate 只按 TTL 清理。
6. 若 Run 显示运行中但 head 未推进，检查租约；过期后重新领取，从已发布 head 开启新 attempt。Run 状态投影落后时，只能基于已发布 head、RunEvent 和 fencing identity 对账。
7. 领域副作用通过 idempotency key、Receipt 和 Outbox 对账，不能只看 checkpoint。
8. 图版本或 state schema 不兼容时进入 manual_repair，不自动猜测迁移。

业务表继续由 Alembic 管理；Checkpointer 表由 langgraph-checkpoint-postgres 自带的迁移维护。根据[官方 AsyncPostgresSaver 实现](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-postgres/langgraph/checkpoint/postgres/aio.py)，部署初始化需要在受控的单实例步骤中显式执行 await checkpointer.setup()；就绪检查再确认迁移完成，避免多个 Worker 启动时争抢建表。

手工创建 psycopg 连接时配置 autocommit=True 和 row_factory=dict_row；使用官方 from_conn_string 时也要通过集成测试确认连接池行为。Checkpointer 使用独立的受限数据库角色；若放入独立 schema，需要固定并验证所有连接的 search_path。

根据 [LangGraph Checkpoint 安全公告](https://github.com/langchain-ai/langgraph/security/advisories/GHSA-g48c-2wqr-h844)，生产环境启用 LANGGRAPH_STRICT_MSGPACK=true，或为序列化器显式设置 allowed_msgpack_modules 白名单；不启用 pickle fallback。Checkpoint store 按完整性敏感数据管理，并定义 TTL、归档、加密、删除和凭证轮换流程。

### A.6 待完成的迁移验收事项

- 持续验证 JobPostingExtractor.extract、ResumeExtractor.extract 和 Reviewer 的公开签名与 Outcome。
- 验证 raw_response 的框架无关、带版本 envelope 可以被已有数据集导出读取。
- 已完成：岗位、简历、Dataset、字段重标恢复和 Skill 复核缓存绑定 runtime_version、graph_version 与 structured_output_strategy；后续逐 Provider 回归该隔离边界。
- 健康检查继续通过 StructuredLLMRuntime 发出最小请求。
- 补齐并验收 LLMTimeoutError、LLMRateLimitError、LLMTransportError、LLMInvalidOutputError 和 LLMBudgetExceededError 等稳定分类。
- 建立冻结的语义 golden 集和可重复评测；旧 Pydantic AI 路径已移除，不能再把尚不存在的双跑结果写成已完成 shadow 证据。

### A.7 详细里程碑

| 阶段 | LangGraph 与平台轨 | 人岗匹配与知识轨 | 退出条件 |
| --- | --- | --- | --- |
| M0 结构迁移（已完成） | 四条叶子流程迁移、健康检查与 DI 调整、Pydantic AI 移除 | 保持现有 matching/recommendation Service 与 API | 四条叶子流程统一走 LangGraph，结构与公开 API 回归通过 |
| M1 迁移验收 | 固化语义 golden 集、Provider 能力、稳定错误模型并回归现有 fingerprint 隔离 | 冻结 E0 匹配输出、固定 Rubric 与追问样例 | 有可重复的语义、时延和成本基线；不把结构回归写成语义等价 |
| M1.5 F1a 控制面（已完成） | 五张 Agent 表、Repository/Service、七个 `/agent` API、哈希链事件、幂等与事务 Outbox | 只冻结 `ask_me` 控制契约，不注册真实业务 Tool | Session/只读控制面可用；执行设施未就绪时创建与恢复 Run 必须 503 |
| M1.6 F1b 执行骨架（代码与单测已完成） | AsyncPostgresSaver、RunLease/Recovery、attempt fencing、精确 checkpoint、Worker、逐外部调用重新鉴权与运行探针 | Tool Registry 保持为空 | Alembic 0030 + 显式 checkpoint setup + Worker 三项就绪后才接单；旧 owner 不能发布权威 head |
| M2 `ask_me` 产品根图 | ContextAssembler、输入/Decision durable wait、消息恢复和事件结果投影 | 接入 E0 预览和 run-local evidence block | 一次运行可等待用户并恢复，且不依赖 RAG |
| M3 首个产品闭环 | Action Digest、重新鉴权、幂等 Tool、Receipt 和审计 | 接入唯一 R2 Tool `matching.create_match` | 拒绝不写入；批准只创建一个匹配；其他模式被 API 拒绝 |
| M3.5 D9 AI Decision | DecisionAuthority、ModeGrant、RunDecisionGrant、execution gate 和 AI Approval Reviewer | 发布 `matching.create_match@2`，业务语义不变 | 授权内 AI approve/deny 是正式 Decision；撤权、超界或不确定时不产生副作用 |
| M4 知识试验 | Grep/RAG 统一契约、Workspace 隔离和 shadow 观测 | 评测项目解释、证据缺口和引用质量 | 相对 E0/Grep 的增益通过专家盲评后才进入产品链路 |
| M5 扩展 | 收敛图版本、保留期、性能和运维 | 单独评审证据型评价、记忆和 `full_access` | 每项新能力达到独立安全、质量和成本门槛 |

## 附录 B：RAG 知识与索引设计

### B.1 知识对象

知识以完整对象作为基本索引单元，避免把一个行为锚点或问题卡任意切断。长文档先整理为可审核的知识对象，再按语义段落生成检索文本。

建议的核心对象：

- OccupationProfile：职业、职责、任务和常见环境。
- SkillCard：定义、前置能力、相邻技能、熟练度证据和反例。
- ProjectArchetype：项目目标、常见约束、技术挑战、规模指标和失败模式。
- TechnicalCapabilityCard：某技术在真实项目中的典型用途、取舍和验证方式。
- RoleCompetencyProfile：岗位族、职级、能力维度和要求。
- AssessmentRubric：criterion、行为锚点、权重、硬性条件和证据要求。
- QuestionCard：触发条件、主问题、追问、预期证据、风险和适用岗位。
- CareerPath：岗位迁移、技能前置和实践建议。
- PolicyCard：许可、隐私、公平性和地区适用边界。

### B.2 关键元数据

每个知识对象至少包含：

- knowledge_id、type、version、status、effective_from、effective_to；
- workspace_id、scope、audience、required_permissions、purpose；
- occupation_refs、skill_refs、project_type_refs、level_refs、industry_refs；
- locale、region、source_uri、license、reviewer、approved_at；
- content_hash、embedding_model、index_version；
- sensitivity、pii_class、deletion_state。

正式 Rubric 使用精确 ID 和版本加载。语义检索只用于补充技能解释、项目知识和相关问题，不用于“猜出最接近的评分标准”。

### B.3 检索架构

~~~mermaid
flowchart LR
    Q["项目 Evidence 或评价问题"] --> FILTER["Workspace、用途、受众、版本过滤"]
    FILTER --> HYBRID["Qdrant<br/>dense + sparse"]
    HYBRID --> RERANK["小候选集 rerank"]
    RERANK --> EXPAND["Neo4j<br/>按关系白名单扩展 1～2 跳"]
    EXPAND --> HYDRATE["PostgreSQL<br/>回填正式知识对象"]
    HYDRATE --> ANSWER["带版本和引用的上下文"]
~~~

检索过程：

1. PostgreSQL 保存知识对象、审核状态、版本和权限，是权威来源。
2. Qdrant 同时进行稠密和稀疏召回，使用 RRF 合并；候选集较小时再 rerank。
3. Neo4j 从已召回的语义锚点出发，只沿批准的关系做 1～2 跳扩展。
4. 最终内容从 PostgreSQL 回填，避免把向量索引中的过期文本当成正式知识。

### B.4 索引发布与删除

建议使用 Outbox 驱动索引：

1. 领域专家提交知识草稿。
2. 审核发布后，PostgreSQL 生成不可变版本和 knowledge_published 事件。
3. Index Worker 生成 sparse/dense 表示，upsert Qdrant，并更新 Neo4j 投影。
4. 成功后记录 index_version、向量模型、内容 hash 和 receipt。
5. 更新或撤回知识时产生新事件，不在原版本上静默覆盖。
6. 删除时先禁止新检索，再删除 Qdrant 与 Neo4j 投影，并保存删除证明。

检索只允许 status=published 且版本有效的知识。索引 lag、失败和不一致要有独立监控。

### B.5 角色可见性

| 角色 | 可见知识 | 主要限制 |
| --- | --- | --- |
| 候选人 | 公开技能解释、个人评价依据和适合公开的问题说明 | 不显示内部风险规则、标准答案或其他候选人数据 |
| 招聘者 | 岗位 Rubric、项目与技能知识、评价解释 | 受岗位、Workspace 和用途限制 |
| 面试官 | 已分配岗位的问题卡和评分锚点 | 只读当前面试所需内容 |
| 知识审核员 | 草稿、来源、许可和评审记录 | 需要专门配置权限 |
| 管理员 | 发布、撤回和索引运维元数据 | 不因管理权限自动获得候选人内容访问权 |

### B.6 RAG 评测

至少建立四类评测集：

- 检索：Recall@K、MRR、nDCG、版本命中、Workspace 与 audience 隔离。
- 项目理解：关键缺口召回率、错误假设率、追问信息增益。
- 评分：Evidence 对齐、Rubric 锚点一致性、缺证据 abstain 和人工接受率。
- 系统：索引新鲜度、删除传播、延迟、费用和降级可见性。

检索命中率只说明找到了相关内容。最终评测还要检查结论是否同时有候选人证据和有效知识依据。

## 附录 C：权限、Tool 与审计细节

### C.1 Tool 注册

每个 Tool 建议声明：

- name、version、description；
- input_schema、output_schema；
- required_permissions、allowed_resource_types；
- risk_level、approval_policy；
- idempotency_strategy、timeout、max_result_bytes；
- pii_class、egress_policy、audit_level；
- retry_policy、compensation_strategy。

Tool 列表在进入模型上下文前按 actor、workspace、purpose 和资源范围裁剪。执行时再次做参数级鉴权，防止模型构造未授权 ID。

### C.2 风险分级

| 风险级别 | 示例 | 默认策略 |
| --- | --- | --- |
| R0 | 读取当前用户已获授权的摘要 | 可直接执行并记录 |
| R1 | 生成草案、保存个人偏好 | 按 Workspace 策略执行 |
| R2 | 写回评价、创建任务、推进可逆状态 | 需要用户确认或规则允许的代审批 |
| R3 | 删除、批量导出、外发敏感数据、不可逆变更 | 强制人工审批；denylist 动作不注册为 Tool |

审批摘要和实际动作通过 Action Digest 绑定。摘要至少覆盖 tool、规范化参数 hash、资源 ID 与版本、actor、workspace、purpose、risk、policy_version、过期时间和 nonce。

首期 denylist 至少包括删除 Workspace、修改凭证、修改成员或角色权限、跨 Workspace 操作和批量外发候选人敏感数据。即使用户本人具备相应管理权限，这些动作也不进入 Agent Tool Registry。

### C.3 短期委托令牌

Agent 独立部署后，内部 HTTP 使用短期 delegation token。令牌只携带 actor_id、workspace_id、run_id、允许的 action、资源范围、purpose、过期时间和 nonce。领域服务不能只信任令牌声明，还要根据当前数据库状态重新鉴权。

### C.4 行为事件

建议事件类型：

- run.created、run.claimed、run.cancelled、run.completed；
- node.started、node.completed、node.failed；
- llm.requested、llm.completed、llm.repaired、llm.degraded；
- rag.queried、rag.reranked、knowledge.hydrated；
- approval.requested、approval.granted、approval.denied；
- tool.authorized、tool.started、tool.receipted、tool.failed；
- interrupt.created、interrupt.resumed；
- budget.warning、budget.exceeded、no_progress.detected。

事件中记录结构化摘要和 hash。RAG 事件默认保存 query 的脱敏摘要、query_hash、过滤条件、知识 ID、分数和索引版本；原始 query 仅在确有复盘需要时进入短期加密 Artifact。

Security Audit 使用单独的受限写入角色，应用侧不提供 UPDATE/DELETE 路径。事件按 Run 使用连续序号，可选增加 previous_event_hash 形成 hash chain。Tool 副作用、receipt 与 audit_outbox 在同一领域事务中提交，再异步归档到只追加存储；归档任务定期校验序号、hash chain 和 receipt 覆盖率。模型文本与敏感材料使用独立的数据保留策略。

### C.5 数据模型草案

> D9 同步：本节旧的审批/事件表草案已由 [agent-foundation-framework.md](./agent-foundation-framework.md) 第 12 节取代。下列为同步后的 Agent Control Plane，当前仍全部属于待实现契约。

Agent Control Plane：

- agent_sessions
- agent_messages
- agent_runs
- agent_run_leases
- agent_supervision_sessions
- agent_run_events
- agent_authorization_snapshots
- identity_workspace_execution_gates
- agent_workspace_policies
- agent_workspace_decision_authorities
- agent_mode_grants
- agent_run_decision_grants
- agent_run_execution_grants
- agent_tool_invocations
- agent_action_requests
- agent_action_decisions
- agent_ai_review_attempts
- agent_tool_receipts
- agent_tool_dispatches
- agent_artifacts

Knowledge Plane：

- knowledge_objects
- knowledge_versions
- knowledge_reviews
- knowledge_index_receipts
- assessment_rubrics
- question_cards

Assessment Plane：

- assessments
- assessment_dimensions
- assessment_evidence_links
- assessment_knowledge_links
- clarification_questions
- clarification_answers

表名为设计草案，实施前需要结合现有 Base.metadata、迁移头和领域模型评审。

### C.6 API 草案

> D9 同步：F1a 七个控制 API 的正式 OpenAPI 已实现；下表中的 message/decision/Authority/Grant 路径仍是后续草案。路径相对已有 `/api/v1` server base 表达，完整 Authority/Grant revision 契约以基础框架第 14 节为准。

| Method | Path | 用途 |
| --- | --- | --- |
| POST | /agent/sessions | 创建会话 |
| POST | /agent/sessions/{session_id}/runs | 原子创建 Run、监督会话、首 Event 和 Outbox |
| GET | /agent/runs/{run_id} | 查询状态、预算和监督摘要 |
| GET | /agent/runs/{run_id}/events | fetch stream 或分页读取事件 |
| POST | /agent/runs/{run_id}/messages | 提交回答或补充材料 |
| POST | /agent/runs/{run_id}/pause\|resume\|cancel | 控制运行，恢复前重新鉴权 |
| POST | /agent/actions/{action_id}/decision | 提交人工 ActionDecision，服务端注入 actor/source |
| GET/POST | /agent/decision-authorities | 查询或创建 Authority revision |
| GET/POST | /agent/mode-grants | 查询或创建 ModeGrant revision |
| POST | /assessments/person-job | 发起人岗评价 |
| GET | /assessments/{assessment_id} | 读取双引用评价 |
| POST | /knowledge/objects | 创建知识草稿 |
| POST | /knowledge/objects/{id}/publish | 审核发布 |

接口需要经过静态契约、运行时 Router、权限和数据库模型的跨层评审后才能进入正式 OpenAPI。

## 附录 D：可靠性、开源参考与测试门槛

### D.1 无进展与周期检测

循环检测分为两个信号：

~~~text
action_signature = hash(
  graph_version,
  node_name,
  action_or_tool,
  normalized_args,
  retrieved_knowledge_ids,
  pending_question_ids
)

progress_fingerprint = hash(
  evidence_ids_and_versions,
  assessment_state,
  approval_state,
  tool_receipts,
  result_digest
)
~~~

progress_fingerprint 只包含业务进展，排除 retry 次数、时间戳、事件序号和 trace_id。Provider 限流、网络超时等基础设施 RetryPolicy 单独计数，不进入 no-progress 阈值。

运行时保存一个有限窗口：相同 action_signature 在 progress_fingerprint 不变时重复，或窗口中出现 A→B→A→B 等短周期，达到阈值后终止。Tool receipt 显示动作已成功时，后续节点只能读取结果，不能再次执行副作用。

### D.2 预算默认值

| 项目 | 人岗匹配初始值 |
| --- | --- |
| 图步数 | 32 |
| 模型调用 | 8 |
| Tool 调用 | 16 |
| RAG 调用 | 0（首个 `ask_me` 切片） |
| query rewrite | 0（首个 `ask_me` 切片） |
| 结构化 repair | 1～2 |
| 正式写操作 | 1 |
| 委派深度 | 1 |

预算由根图统一分配。并行节点发出前先预留总预算，避免多个分支同时超额。还应保留少量收尾预算，用于生成失败摘要、保存可恢复状态和向用户解释下一步。

### D.3 降级原则

降级必须在结果中显式可见：

- rerank 不可用时，可返回未重排候选，但标记 retrieval_degraded。
- 非关键解释模型不可用时，可切换批准的小模型，并记录 model_degraded。
- 正式 Rubric 缺失或版本无效时，只能返回描述性分析，不能给正式分数。
- 权限服务、审批策略或幂等 receipt 不可确认时，不执行写操作。
- 知识检索失败且问题依赖领域知识时，转人工或 abstain。

### D.4 开源项目参考

| 项目 | 可借鉴机制 | ARTIFEX 的使用方式 |
| --- | --- | --- |
| LangGraph | recursion limit、interrupt、checkpoint、subgraph 和 fault tolerance | 作为主编排运行时 |
| AutoGen | MaxMessage、Timeout、Token、TextMention 等组合终止条件 | 参考多条件终止设计 |
| CrewAI | max_iter、max_execution_time、max_rpm | 参考单 Agent 资源上限 |
| OpenHands | 会话状态、外部停止和工具执行状态 | 参考运行控制和可恢复状态 |

这些开源机制覆盖技术层终止，业务终态、权限和副作用幂等仍由 ARTIFEX 处理。完整的循环治理由 Run 预算、无进展检测、外部取消和领域 receipt 共同完成。

### D.5 Multi-Agent 准入条件

新增领域 Agent 需要同时满足：

- 领域任务有独立输入、输出和评测集；
- 并行或专业化带来可测量的质量、时延或成本收益；
- 独立上下文能够减少信息污染或权限暴露；
- 每个 Agent 有单独预算、Tool allowlist 和确定终止条件；
- 委派深度固定为 1，子 Agent 不能继续创建 Agent。

### D.6 测试与发布门槛

迁移测试状态：

- 已覆盖：四条工作流的成功路径、Schema 边界、Evidence allowlist、上下文校验、repair 超限，以及公开 API / Outcome 的结构回归。
- 已覆盖：源码、依赖、健康检查和测试替身中的 pydantic_ai 清零检查。
- 待验收：逐 Provider 的能力矩阵、Usage、超时与稳定错误映射。
- 待验收：冻结语义 golden 集后的结果质量、时延与成本比较；当前没有可声称完成的 old-vs-new shadow 结果。
- 待产品切片实现：ProposedAction 到 ToolCall 的确定性映射、未知 action_id 和非法参数拒绝。

安全测试：

- 跨 Workspace、越资源 ACL、过期授权、撤权后恢复和伪造资源 ID。
- 首期 `ask_me` 的 R0～R2 审批矩阵、Action Digest 参数变更、审批过期、恢复后重新鉴权和 R3 不注册。
- 后续模式只有进入实现阶段后，才增加 `review_for_me` Reviewer 超时/策略变化以及 `full_access` 选择权限、过期、撤权和 denylist 测试。
- Prompt injection、检索污染、敏感输出和 Tool 结果注入。
- Security Audit 禁止修改删除、事件序号/hash 校验和 receipt/audit_outbox 事务一致性。

RAG 与匹配测试：

- Rubric 精确版本加载、错误版本拒绝和知识撤回。
- Qdrant filter 与 PostgreSQL 回填的双重权限校验。
- 项目缺口识别、问题信息增益、Evidence/Rubric 对齐和缺证据 abstain。
- 不同群体的追问频率、评分差异和人工复核。

可靠性测试：

- recursion limit、费用、token、时间、RAG、Tool 和 repair 预算。
- 连续同调用、A→B→A→B 交替循环、状态不变和结果集不变。
- 限流与网络 RetryPolicy 不误计入业务无进展阈值。
- interrupt 前后崩溃、重复恢复、Worker 抢占和租约丢失。
- candidate checkpoint 已提交但权威 head 未发布，以及 head 已发布但 Run 状态投影未更新的对账。
- 用 barrier 排列“LLM 在途、旧 Worker 丢 lease、新 owner 跨 namespace seed 恢复、旧节点迟到返回”，同时验证 channel blobs、pending sends/writes 和 interrupt 状态；旧 namespace 的 candidate 永远不会成为权威 head。
- Tool 成功但响应丢失、重复投递、receipt 查询和 Outbox 恢复。
- checkpointer.setup 部署初始化、连接参数和 strict msgpack 白名单。

当前相关回归基线已执行以下用例：

~~~text
tests/unit/test_extraction.py
tests/unit/test_llm_model.py
tests/unit/test_resumes.py
tests/unit/test_skill_abstain_reviewer.py
tests/unit/test_field_relabel.py
tests/unit/test_qdrant.py
tests/unit/test_ioc.py
~~~

2026-08-12 在当前工作区重新执行上述七个文件，基线结果为 232 passed。该结果只证明所列结构、Schema 和公开 API 回归通过，不证明旧新实现语义等价、稳定错误模型、RAG 或产品 Agent 能力已经完成。

## 参考资料

- [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)
- [LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- [LangGraph Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [LangGraph Subgraphs](https://docs.langchain.com/oss/python/langgraph/use-subgraphs)
- [LangGraph Fault tolerance](https://docs.langchain.com/oss/python/langgraph/fault-tolerance)
- [LangGraph Backward compatibility](https://docs.langchain.com/oss/python/langgraph/backward-compatibility)
- [LangGraph AsyncPostgresSaver source](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-postgres/langgraph/checkpoint/postgres/aio.py)
- [LangGraph checkpoint deserialization security advisory](https://github.com/langchain-ai/langgraph/security/advisories/GHSA-g48c-2wqr-h844)
- [OpenAI Codex Agent approvals & security](https://learn.chatgpt.com/docs/agent-approvals-security)
- [O*NET Content Model](https://www.onetcenter.org/content.html)
- [ESCO](https://esco.ec.europa.eu/en/about-esco/what-esco)
- [SFIA 9](https://sfia-online.org/en/sfia-9/sfia-9?set_language=en)
- [SFIA licensing](https://sfia-online.org/en/about-sfia/licensing-sfia/using-and-licensing-sfia)
- [AutoGen Termination](https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/tutorial/termination.html)
- [CrewAI Agent attributes](https://docs.crewai.com/en/concepts/agents)
- [OpenHands conversation state](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/conversation/state.py)

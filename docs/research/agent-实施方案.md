# ARTIFEX Agent 实施方案（综合版 · 评审稿）

> 文档性质：实施方案与验收基线（供团队评审）
>
> 综合来源：
> 1. 《ARTIFEX 智能体（Agent）方案建议》 [docs/research/建议.md](file:///c:/Users/asd/Desktop/ARTIFEX/docs/research/建议.md)（框架/论文/合规调研）
> 2. 团队《ARTIFEX Agent 实施方案》 [agent-implementation-plan(1).md](file:///c:/Users/asd/Desktop/agent-implementation-plan(1).md)（技术实现细节）
>
> 代码基线：**本地 `main` = `origin/main` @ `744ad53`（feat: 迁移langgraph，已推送至 main）**。已核实：**LangGraph 迁移已完成**——[llm/runtime.py](file:///c:/Users/asd/Desktop/ARTIFEX/backend/src/artifex/llm/runtime.py) 使用 `langgraph.graph.StateGraph`（structured-llm-langgraph/1.0.0），依赖 `langgraph==1.2.11`，src 内已无 `pydantic_ai` 导入；人岗匹配算法已在 main 上；A10 模型训练与匹配基准在 PR #96（`feature/resume-matching-algorithm-benchmark`）待合入，按团队决定**视同已完成**。
>
> **抗幻觉声明**：本方案中的代码事实均已对当前 checkout 逐一核验（见第 2 章核验记录）；外部项目、论文、许可证、法规描述均附真实来源（第 12 章）。调研中无法核实的条目（如流传的 "MIA: Model Interference Analysis" 论文）已排除。

---

## 0. 综合结论（两份方案合并后的最终决策）

| # | 决策 | 来源方案 | 裁定与理由 |
|---|---|---|---|
| D1 | **LangGraph 作为唯一的 Agent 与 AI 工作流编排层**；现有 Pydantic 业务模型与校验保留；Pydantic AI 在四条现有工作流中**已全部退出** | 实施方案（主）+ 建议.md（调研支撑） | 采纳并**已完成**：四条工作流已迁移到 LangGraph（基线 `744ad53`），src 内无 `pydantic_ai` 导入（见 2.1），统一编排层避免两套运行时并存 |
| D2 | 每个 Agent Run 原子绑定唯一监督会话；`ask_me` / `review_for_me` / `full_access` 三种模式都受监督，仅人工介入频率不同 | 实施方案 | 采纳。权限交集模型（RBAC ∩ Grant ∩ allowlist ∩ 监督 ∩ 预算）杜绝"完全访问 = 扩权" |
| D3 | 人岗匹配保留当前确定性算法为 E0 对照组；专业知识获取拆成 **Grep 与语义 RAG 两条同构链路**，先离线 + shadow 实验（E0–E5），再决定生产路由 | 实施方案 | 采纳。不预设"RAG 一定胜出"；E5 离线上界、逐层对照，避免以"接了向量库"代替质量证明 |
| D4 | 长期记忆三层：`user_global` / `workspace_shared` / `workspace_user_private`；**Checkpoint 不是记忆** | 实施方案 | 采纳。记忆、RAG、Checkpoint、审计、业务事实五类状态分表、分保留期、分权限 |
| D5 | 首期不做自由 Multi-Agent；一个根图 + 边界明确的 Skill 子图 + 仅在审批灰区运行的 **AI Reviewer**（授权内可实际批准，D9） | 实施方案 | 采纳，与建议.md"单 Agent 起步"一致；后续扩 Agent 需同时满足 4 个条件 |
| D6 | **工具接入首期为"同进程 Typed Tool Facade"（非 HTTP、非 MCP）**；MCP 作为后续受控 Gateway 接入第三方工具 | 实施方案（主）+ 建议.md（未来标准） | 裁定：首期采纳 Facade（同一 FastAPI 进程内复用类型/事务/鉴权，少一层网络认证）；MCP 定位为"未来可插拔工具生态的标准通道"，不影响当前设计 |
| D7 | 合规为硬门禁：PIPL/GDPR、模型许可证（DeepSeek 禁完全自动化决策 → 必须有 HITL）、RAG 版权、爬取风险 | 建议.md（实施方案缺失，本版补充） | 补入。作为 6.1 公共前置基线与 6.4 放量门禁，不单独后置 |
| D8 | 评测：E0–E5 检索对照实验（实施方案）+ LLM-as-a-judge 回归（建议.md） | 两方案合并 | 检索层与任务层指标分开记录；裁判注意位置/冗长偏差（MT-Bench 结论） |
| D9 | **AI 可以实际执行"审核/批准"**，前提是用户显式授权（模式 Grant + 每 Run 授权 + 工具风险等级门限），授权可随时收回 | 用户评审意见（新增决策） | 采纳。`review_for_me` 灰区动作由 AI Reviewer 在授权内直接批准并交由确定性策略执行（`decision_source=ai`）；授权外或 R3 高影响仍转人工；批准同样绑定 action_digest / policy_version / resource_version 并落审计 |

> 一句概括：**LangGraph 编排 + 监督会话兜底 + 确定性匹配保留 + Grep/RAG 对照选型 + 三层记忆 + 写入必审核（AI 或人工，按授权）**，首期交付一条"JD+简历 → 项目解释 → 证据缺口 → 追问 → 确定性聚合"的可信闭环。

---

## 1. 决策依据与调研结论

### 1.1 开源框架调研结论（详见 [建议.md](file:///c:/Users/asd/Desktop/ARTIFEX/docs/research/建议.md) 2.1）

逐仓库核实的 14 个项目 + MCP 协议：**推荐** LangGraph（图编排、PostgreSQL checkpointer、interrupt 原生人工复核）、OpenAI Agents SDK（Tracing/Guardrails/HITL）、Pydantic AI（类型安全 + DI + 工具审批）；**规避** AutoGen（维护模式）、Semantic Kernel（已被 Microsoft Agent Framework 取代）、TaskWeaver（已归档）、OpenAI Swarm（教育示例）、Dify（自定义许可证特殊）。D1 选择 LangGraph 而非 Agents SDK / Pydantic AI 的理由：对执行流完全控制（interrupt 即人工复核点）、checkpointer 可落现有 PostgreSQL、低层 API 与现有审核流/RBAC 契合最深。

- 来源：[LangGraph](https://github.com/langchain-ai/langgraph)、[OpenAI Agents SDK](https://github.com/openai/openai-agents-python)、[Pydantic AI](https://github.com/pydantic/pydantic-ai)、[AutoGen](https://github.com/microsoft/autogen)（维护模式声明）、[Dify LICENSE](https://raw.githubusercontent.com/langgenius/dify/main/LICENSE) 等，完整清单见第 12 章。

### 1.2 论文路线（详见 建议.md 2.2，15 篇全部核实 arXiv 链接）

单 Agent 推理行动（ReAct [arXiv:2210.03629](https://arxiv.org/abs/2210.03629) / ToT / Plan-and-Solve）→ 自我修正（Reflexion / Self-Refine）→ 工具化（Toolformer / Tool Learning 综述）→ 多 Agent（AutoGen / MetaGPT / CAMEL / TaskWeaver，本方案明确**首期不做**）→ 评测约束（AgentBench / MT-Bench）→ 图 RAG（GraphRAG [arXiv:2404.16130](https://arxiv.org/abs/2404.16130)，支撑本方案对 Neo4j 的受限关系扩展）。核心采纳点：

- **ReAct 循环**作为 Agent 规划范式（第 4 章监督循环）；
- **Lost in the Middle**（[arXiv:2307.03172](https://arxiv.org/abs/2307.03172)）约束上下文排序——关键证据前置/后置；
- **MT-Bench**（[arXiv:2306.05685](https://arxiv.org/abs/2306.05685)）支撑 LLM-as-a-judge 评测，且必须缓解位置/冗长偏差；
- **GraphRAG** 支撑第 3 章架构中 Neo4j 的受限 1–2 跳关系扩展（不做全图任意检索）。

### 1.3 法律与版权要点（详见 建议.md 2.3，本版第 10 章落实为门禁）

- 简历 = 个人信息（中国 PIPL、欧盟 GDPR）：告知同意、最小必要、敏感信息单独同意、**自动决策必须有 HITL 与申诉**（PIPL 第 24 条 / GDPR Art.22，也是 DeepSeek 模型许可证的硬性要求）；
- 模型许可证：Qwen3 = Apache-2.0 最宽松；DeepSeek = 自定义许可（禁完全自动化决策）；GLM-4 商业需登记；Llama/Qwen2.5 有 MAU 门槛；
- 爬取招聘网站岗位数据存在反不正当竞争法 / robots.txt（RFC 9309）/ 欧盟数据库指令 96/9/EC 风险；
- RAG 会近似复制知识库原文（CPR [arXiv:2403.18920](https://arxiv.org/abs/2403.18920) 等），知识库不得整段存受版权文本。

---

## 2. 实施基线（代码事实核验）

### 2.1 已核验的"已实现"（基线：main @ `744ad53`）

| 能力 | 核验结果 | 代码位置 |
|---|---|---|
| 人岗匹配 API | 已实现（matching + recommendation + learning-paths），非"仅规划" | [matching/service.py](file:///c:/Users/asd/Desktop/ARTIFEX/backend/src/artifex/matching/service.py) |
| LLM 编排内核 | **已完成 LangGraph 迁移**：依赖 `langgraph==1.2.11`；[llm/runtime.py](file:///c:/Users/asd/Desktop/ARTIFEX/backend/src/artifex/llm/runtime.py) 使用 `langgraph.graph.StateGraph`（structured-llm-langgraph/1.0.0）；岗位/简历抽取、技能 ABSTAIN 复核、字段重分类四类工作流不再直接使用 `pydantic_ai.Agent`，src 内无 `pydantic_ai` 导入 | [llm/runtime.py](file:///c:/Users/asd/Desktop/ARTIFEX/backend/src/artifex/llm/runtime.py) |
| Embedding 客户端 | 已存在（归一化、维度校验） | [llm/embeddings.py](file:///c:/Users/asd/Desktop/ARTIFEX/backend/src/artifex/llm/embeddings.py) |
| Qdrant 客户端 | 已有生命周期与健康检查；collection/索引/upsert/检索/租户过滤未实现 | [storage/qdrant/database.py](file:///c:/Users/asd/Desktop/ARTIFEX/backend/src/artifex/storage/qdrant/database.py) |
| Neo4j 投影 | 已有 Workspace 隔离的岗位/领域/技能/Evidence 投影与迁移 | [storage/neo4j/](file:///c:/Users/asd/Desktop/ARTIFEX/backend/src/artifex/storage/neo4j/) |
| RBAC | 已有 `agent.run`、`agent.configure`，**无 `agent.supervise`** | [identity/permissions.py#L43-L44](file:///c:/Users/asd/Desktop/ARTIFEX/backend/src/artifex/identity/permissions.py#L43-L44) |
| Worker 可靠性 | 短事务、lease、attempt_count、Outbox、取消清理模式齐备 | [ioc/](file:///c:/Users/asd/Desktop/ARTIFEX/backend/src/artifex/ioc/)、`outbox` 模型 |
| 工作台基线 | `DESIGN_SYSTEM.md` 已冻结"AI 原生工作台"设计基线（Session/Run/Event/Approval） | [frontend/DESIGN_SYSTEM.md](file:///c:/Users/asd/Desktop/ARTIFEX/frontend/DESIGN_SYSTEM.md) |

### 2.2 已核验的"尚未实现"

- 无 Agent Session / Run / Checkpoint / Runtime Approval / Tool Registry / 监督会话；
- `agent.supervise` 不存在（需新增）；Agent API 未启用 `agent.run` / `agent.configure`；
- 现有 AuditLog 是业务变更摘要，不是可重放 Agent 事件流；
- 知识库未落表；Qdrant 无知识索引；
- 前端输入保持禁用（符合"没有真实 Run 不伪造执行"约束）。

### 2.3 基线与原方案的校准记录

1. **`UI_MIGRATION_TRACKER.md` 已存在于 main**（[docs/UI_MIGRATION_TRACKER.md](file:///c:/Users/asd/Desktop/ARTIFEX/docs/UI_MIGRATION_TRACKER.md)），原方案引用有效；6.1 公共前置需同步更新该文档 + [DESIGN_SYSTEM.md](file:///c:/Users/asd/Desktop/ARTIFEX/frontend/DESIGN_SYSTEM.md) + [ARCHITECTURE.md](file:///c:/Users/asd/Desktop/ARTIFEX/frontend/ARCHITECTURE.md) + [README.md](file:///c:/Users/asd/Desktop/ARTIFEX/frontend/README.md)；
2. **git 基线已校准**：本地 main 已与 `origin/main` 对齐（`1d39444 → 744ad53`）；LangGraph 迁移（`744ad53 feat: 迁移langgraph`）已推送至 main 并核验完成；A10 训练 PR 按团队决定视同完成。

---

## 3. 目标架构

```mermaid
flowchart TB
    UI["任务工作台<br/>会话、运行、监督、证据、成果"] --> API["FastAPI Agent API"]
    API --> CTRL["Run Control Plane<br/>身份、模式、预算、租约、取消"]
    CTRL --> SUP["Supervision Session<br/>规则监督、人工命令、可选 AI Reviewer"]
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
```

架构边界（硬约束）：

- **LangGraph 只编排节点、分支、中断、恢复和预算，不接管业务事务**（业务事务归现有 Service/Repository/Outbox）；
- PostgreSQL 保存业务事实、知识版本、记忆正文、运行控制和审计；
- Qdrant 只保存**可重建**的向量检索副本，命中后必须回 PostgreSQL 校验并读正文；
- Neo4j 只做**受限关系扩展**（白名单 1–2 跳），不允许模型生成任意 Cypher；
- 模型只能调用服务端注册的 **Typed Tool**，不能获得数据库、Shell 或任意 URL 能力。

---

## 4. 核心设计

### 4.1 七类状态严格分离

| 对象 | 解决的问题 | 不能替代什么 |
|---|---|---|
| Agent Session | 用户正在完成哪类长期任务 | 一次具体执行 |
| Agent Run | 这次执行的状态、预算和结果 | 业务事实 |
| Supervision Session | 谁、按什么规则监督这次运行 | 扩大用户权限 |
| Checkpoint | 图执行到哪个节点、如何恢复 | 长期记忆或审计 |
| Long-term Memory | 跨会话复用的偏好和经验 | 权限、正式 Rubric、候选人敏感推断 |
| Knowledge RAG | 当前任务缺少的职业/技术知识 | 把知识命中当候选人证据 |
| Run Event / Audit | AI 实际做过什么、为何停止、谁批准 | 隐藏思维链 |

七类对象分表、分保留期、分权限；后续所有实现与评审以此边界为准。

### 4.2 监督会话与三种模式

**强制关系**：`AgentSession 1─N AgentRun`，`AgentRun 1─1 SupervisionSession`，`AgentRun 1─N {ActionRequest, RunEvent, ToolReceipt}`。

创建 Run 时**同一 PostgreSQL 事务内**完成：创建 Run → 计算 `requested_mode`/`effective_mode` → 创建唯一监督会话 → 写首条 append-only 事件 → 写 Outbox 唤醒事件。DB 约束保证每个 Run 只有一个监督会话；Worker 领取到无监督会话的 Run 直接拒绝。

**三种模式**（R0–R3 是 Tool 风险等级，不是角色）：

| 模式 | 体验 | R0 读取 | R1 分析/草稿 | R2 可逆写入 | R3 高影响 |
|---|---|---|---|---|---|
| ask_me（审批） | 关键动作逐项确认 | 鉴权后执行并记录 | 可自动 | 等待批准 | 首期不注册为 Tool |
| review_for_me（替我审批） | 只处理异常和灰区 | 自动 | 自动 | 确定性规则可判自动；灰区在**用户授权内**由 AI Reviewer 直接批准（`decision_source=ai`）；授权外或高影响转人工 | 首期不注册 |
| full_access（完全访问） | 后台连续执行，可随时暂停 | 自动 | 自动 | 在有效 Grant/资源范围/预算内自动 | 首期不注册 |

**有效动作 = 用户 RBAC ∩ 资源级授权与数据用途 ∩ Tool allowlist ∩ 模式 Grant ∩ 监督约束 ∩ 风险与预算策略**（交集）。模式只能缩小确认范围，不能放大权限；监督者只能暂停/收窄/批准原本合法的动作。

**AI 可审核的边界（D9）**：在 `review_for_me` 模式下，用户通过"每 Run 授权 + 工具风险等级门限 + 模式 Grant"允许 AI Reviewer 直接批准灰区动作；AI 批准与人工批准等效受 `action_digest / policy_version / resource_version` 绑定与每次重新鉴权约束，`decision_source` 区分 `ai` 与 `human`；授权可随时收回，收回后未执行的 AI 批准立即失效。R3 类高影响动作首期仍需人工。

**监督状态机**：`Monitoring ⇄ WaitingHuman / Reviewing ⇄ Paused ⇄ Cancelling → Completed/Failed`。监督命令首期固定 8 个：`pause / resume / cancel / narrow_scope / require_approval / allow_once / deny / request_summary`，均记录 actor、原因、策略版本与 sequence；`allow_once` 只对一个 `action_digest` 生效。

**权限调整**：保留现有权限，新增 `agent.supervise`（默认 Owner/Admin，查看/暂停/恢复/取消他人 Run）；代替他人批准动作需同时具备 `agent.supervise` + 该 Tool 所需业务权限；Agent 交互接口首期 `allow_api_key=false`。

### 4.3 Grep 与语义 RAG 对照（E0–E5）

当前匹配能回答"技能映射后得多少分"，但回答不了：项目具体代表什么工程能力、按哪些维度评分、哪些是名词堆砌、缺什么证据应追问什么、不同技术栈的可迁移能力。因此拆成两条**返回结构一致**的检索链路（统一 `KnowledgeHit`：knowledge_id/version/chunk_id/title/content/source_type/retrieval_mode/score/matched_terms/citation/content_hash/workspace_id/audience/required_permissions）。

- **知识范围**：Skill Card、Project Archetype、Capability Card、Rubric、Question Card、Occupation/Enterprise Knowledge（全部经审核、可版本化）。简历/JD/候选人回答是 Run 的事实与查询，**不进入共享向量库**；正式评分同时引用候选人 Evidence 和知识版本，两个来源不混用。
- **Grep 路径**：精确 ID/技能名/别名/缩写/Rubric 版本/原句片段。生产接口为 KnowledgeGrepService（白名单根目录、固定字符串 + 结构化过滤、限制命中数/长度/时间，模型不能传 Shell 参数/路径/正则/命令）；冻结知识包可用 ripgrep 兼容语义复现试验，**正式上线迁移到 PostgreSQL 精确查询 + 别名索引 + 受控词法搜索**。"Grep"是产品检索方式，不是给模型开放终端。
- **语义 RAG 路径**：结构化过滤 → Dense Embedding 召回 → 小候选集 rerank（实验项）→ **PostgreSQL 回源** → 再次校验 Workspace/audience/status/permission/version → 返回可引用 KnowledgeHit。Qdrant payload 至少含 workspace_id/knowledge_id/version/document_type/status/audience/required_permissions/content_hash/embedding_model/indexed_at；正文以 PostgreSQL 为准。E2 不混入稀疏向量或 BM25，以测出语义召回的独立价值；生产可升级 Dense+Sparse/Grep 的 RRF 融合（[Qdrant Hybrid Queries](https://qdrant.tech/documentation/search/hybrid-queries/)）。Neo4j 只在命中 Skill / Project Archetype 后做 1–2 跳白名单关系扩展。
- **实验分组**：E0 不检索（当前确定性基线）/ E1 Grep only / E2 Dense RAG only / E3 Grep 优先 RAG 兜底 / E4 并行 RRF 融合 / E5 人工指定（离线上界，不进生产）。先以 **shadow mode** 运行：只生成解释、证据缺口、Rubric 映射和候选追问，不改正式总分、不写业务状态。
- **评测与上线门槛**：检索层（Hit@1、Recall@3/5、MRR、nDCG@5、Rubric 版本命中率、引用一致率、分组结果、**跨 Workspace/越权泄漏数必须为 0**）；任务层（证据缺口召回率、错误假设率、评分 MAE/Spearman、问题专家采纳率/重复率/可验证性/信息增益、无证据结论率、应拒答正确率、难例退化幅度）；运行层（p50/p95 延迟、Token、Embedding 请求、Qdrant 查询、rerank 次数、缓存命中率、空结果率、每专家接受结果的平均成本）。**只有 E3/E4 在专家盲评、引用正确性、安全门槛上稳定超过 E0/E1 才进正式链路。**

### 4.4 三层长期记忆

借鉴 Claude Code 的作用域分层与"短索引常驻、详情按需读取"组织方式（[Claude Code Memory](https://code.claude.com/docs/en/memory)、[Subagents 持久记忆](https://code.claude.com/docs/en/sub-agents)；不声称 Claude Code 本身只有统一三层）：

| 层 | 保存 | 禁止 |
|---|---|---|
| user_global | 跨 Workspace 的语言/格式/通知/通用偏好 | 候选人信息、企业事实、评分规则 |
| workspace_shared | 团队术语、稳定流程、已审核惯例、知识引用 | 未审核结论、完整简历、密钥、权限决定 |
| workspace_user_private | 本 Workspace 展示偏好、重复纠正、私有习惯 | 敏感属性推断、影响公平性的偏见 |

- 每条记忆以 `agent_key / skill_key / entry_key / revision` 定位；平台安全策略、RBAC、审批规则、正式 Rubric、知识版本**位于记忆之外**，任何记忆不能覆盖这些硬约束。
- 读取：校验 actor/workspace/skill/purpose → 加载三层短 manifest → 精确/Grep 查询 → 需要时语义检索 → PostgreSQL 回源校验 → 记录 `memory_id@revision` 到 Run。覆盖优先级 `workspace_user_private > workspace_shared > user_global`；**事实冲突不采用"后加载文本覆盖"，标记 conflicted 进监督会话**。
- 写入：运行结束由 Memory Distiller 生成 **MemoryWriteProposal**（抽取候选项 → 敏感/用途/跨租户过滤 → 标注 scope/kind/来源/置信度/有效期/sensitivity → 交监督会话决定 → 激活新 revision + 可撤销事件）。模式规则：ask_me 需用户确认；review_for_me 低风险私有偏好可监督器批准、共享记忆仍由管理员审核；full_access 低风险私有偏好可自动但必须可见可撤销，共享/敏感/评分相关内容**不得静默写入**。**直接拒绝**：Token、密码、候选人敏感属性及推断、跨 Workspace 数据、一次输出包装成的事实、权限授权、审批绕过指令、未审核 Rubric。
- 冲突/版本/删除：已审核 revision 只能被新提案取代；并发用 `expected_revision` 乐观锁；过期不读但保留版本关系；删除先 tombstone 再清正文/向量/词法/缓存；审计只留 ID/hash/操作者/时间/原因。
- **Checkpoint 不是第四层记忆**：只保存资源 ID、节点、待审批 action_digest、循环计数、预算、Tool receipt 引用、已读 memory revision；恢复后每个 Tool 节点**重新鉴权**，不复用旧权限结论。

### 4.5 LangGraph 迁移与运行时

- LangGraph 成为编排运行时；Pydantic BaseModel、业务 Schema、context-aware 校验继续使用。四条工作流已**逐条更换内核完成**（公开接口与 Outcome 保持不变，基线 `744ad53`）。
- LLM 先返回 raw JSON，再由显式 **validate 节点**做带 context 的 `model_validate`；失败进入有限 **repair edge**。Provider 的 JSON Schema / JSON Object / prompted JSON / tool-call 差异由项目自有 `StructuredLLMRuntime`（**已交付**，[llm/runtime.py](file:///c:/Users/asd/Desktop/ARTIFEX/backend/src/artifex/llm/runtime.py)，structured-llm-langgraph/1.0.0）处理，不能假设所有模型支持同一种结构化输出。
- **Checkpointer 范围**：会话型/需审批/跨请求恢复的根图用 PostgreSQL durable checkpointer；纯结构化抽取的封闭叶子图首期不双重耐久化（继续由 Worker/lease/Outbox 恢复）。Compiled Graph 可放 Application scope；**RequestAuthorizer、Principal、SQLAlchemy Session 不能被捕获进长生命周期 Graph**；节点执行时创建短事务，外部等待不持有 DB Session。
- **防循环**（不能只设 recursion_limit）：super-step 上限、LLM turn 上限、总/单 Tool call 上限、相同 `tool_name + canonical_args + resource_version` 重复上限、每循环边 branch counter、Token/金额/墙钟/外部调用预算、progress predicate（新 Evidence/知识命中/新 receipt/待办确实减少）、`cancel_requested`/权限变化/监督命令检查。连续两轮无进展或调用签名重复 → 不"再试一次"，生成局部结果 + 阻塞原因进入 `waiting_supervision`；接近上限先 graceful finalize，仍超限由外层捕获 GraphRecursionError。参考：LangGraph [graph-api](https://docs.langchain.com/oss/python/langgraph/graph-api)、AutoGen [termination](https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/tutorial/termination.html)、OpenAI Agents SDK [max_turns](https://openai.github.io/openai-agents-python/running_agents/)。**模型输出"完成"不是唯一停止条件。**

### 4.6 失败、重试与副作用

| 失败类型 | 处理 |
|---|---|
| 短暂网络/限流/不可用 | 有上限指数退避；不消耗新业务尝试身份 |
| 结构化输出不合法 | 同节点有限 repair；保留原输出 hash 和验证错误 |
| 知识空结果 | Grep/RAG 降级或转追问，不捏造知识 |
| 权限撤销/Grant 过期 | 立即暂停并重算 effective_mode |
| 资源版本冲突 | 使旧 approval 失效，重读并生成新 action_digest |
| 幂等 Tool 失败 | receipt 确认未成功后重试 |
| 非幂等 Tool 结果未知 | 不自动重试；Action 记为 unknown，Run 进 manual_repair |
| Checkpoint/Graph 版本不兼容 | 保留旧状态，人工修复或显式迁移 |
| 循环/预算上限 | 输出局部结果与阻塞项，等待监督 |

`ActionRequest` 将 `decision_status` 与 `execution_status` 分开；批准绑定 `action_digest + policy_version + resource_version + expected_version`，参数/版本变化后批准自动失效。Worker 用 `locked_by / locked_until / attempt_count` 组成 fencing identity；等待审批时保存 Checkpoint、释放租约，不占连接或进程。

### 4.7 AI 调用主项目能力（首期 Typed Tool Facade）

`LangGraph Node → Tool Registry → Tool Policy/鉴权/ActionRequest → 短事务 Application Service → Domain Repository/Worker/Outbox`。同进程调用复用类型、事务、Workspace scope 和错误模型，少一层网络认证与重复契约。

| 场景 | 方式 |
|---|---|
| 同一后端内的岗位/简历/匹配/审核等能力 | **Typed Tool 调用 Application Service**（首期） |
| 已拆独立服务的内部系统 | 固定 HTTP client（服务身份、超时、幂等键、响应 Schema） |
| 可插拔第三方工具生态 | **以后通过受控 MCP Gateway 接入**（D6） |
| 数据库、Cypher、Shell、任意 URL | 不向模型开放 |

每个 Tool 声明 `name / input·output schema / required_permissions / risk_level / timeout / idempotency / redaction / max_calls / allowed_modes`；只传资源 ID 与结构化参数。

### 4.8 Multi-Agent 决策

首期不需要通用 Multi-Agent。人岗匹配用固定 Skill 子图：`读取事实 → 识别知识缺口 → Grep/RAG → 证据检查 → 生成追问或分维度评价 → 确定性聚合 → 监督与 Tool`。仅保留可选 **AI Reviewer**（D9）：只在 `review_for_me` 灰区运行；在用户授权内可直接批准动作并交由确定性策略执行（`decision_source=ai`），授权外只给 approve/deny/escalate 建议；不能调用业务 Tool，不能递归调用自身。后续扩 Agent 需**同时满足**：任务确需不同权限/独立上下文、单图难维护、离线评测证明质量提升、每个子 Agent 有独立预算/停止条件/单向父子调用。

### 4.9 行为记录与审计

Run Event 只记可观察事实，不保存隐藏思维链，至少含：event_id/sequence/run_id/session_id/supervision_session_id、actor/node/event_type/occurred_at/request_id、模型/Prompt/Graph/Tool/Policy 版本、脱敏输入摘要/输出 hash/Usage/延迟/费用、Grep/RAG 的 query hash/filters/知识 ID 版本/分数/引用、读取的 memory_id@revision、ActionRequest/决定来源/action_digest/ToolReceipt、重试/降级/取消/失败分类/局部结果、`previous_event_hash`（防篡改与缺漏检测）。完整业务正文留在受控领域表或 Artifact，事件只存引用与摘要。`audit_logs`（关键动作摘要）与 `agent_run_events`（可重放时间线）不能互相替代。

---

## 5. 数据模型与 API

### 5.1 命名与核心表

后端表统一 `agent_` 前缀，API 统一 `/agent`；6.1 公共前置在 OpenAPI 与契约示例中统一命名，并在设计文档（[DESIGN_SYSTEM.md](file:///c:/Users/asd/Desktop/ARTIFEX/frontend/DESIGN_SYSTEM.md) 等）登记命名决策，避免 `ai_`/`agent_` 两套命名并存。

```text
agent_sessions / agent_runs / agent_supervision_sessions / agent_action_requests
agent_run_events / agent_tool_receipts / agent_artifacts
agent_workspace_policies / agent_mode_grants
agent_memory_entries / agent_memory_revisions / agent_memory_events
agent_memory_manifests / agent_run_memory_refs
knowledge_documents / knowledge_versions / knowledge_chunks / knowledge_index_outbox
retrieval_experiments / retrieval_observations
```

所有 Workspace 业务表继续使用 `WorkspaceScoped`；Qdrant 与 Neo4j 不保存这些对象的权威状态。

### 5.2 首期 API

`POST /agent/sessions`、`GET /agent/sessions/{id}`、`POST /agent/sessions/{id}/runs`（原子创建 Run+监督会话）、`GET /agent/runs/{id}`、`GET /agent/runs/{id}/events?after_sequence=`、`GET /agent/runs/{id}/events/stream`（SSE/fetch stream）、`POST /agent/runs/{id}/messages`（回答追问/补充材料）、`POST /agent/runs/{id}/pause|resume|cancel`、`GET /agent/runs/{id}/supervision`、`POST /agent/actions/{action_id}/decision`、`GET /agent/memories`、`POST /agent/memory-proposals/{id}/decision`、`DELETE /agent/memories/{id}`。

创建 Run 返回 `requested_mode` 与 `effective_mode`（显式表示降级）。浏览器事件流必须携带现有 Cookie + `X-Workspace-ID`；若原生 EventSource 不满足 Header 要求，用 fetch stream 或先上分页轮询，**不能绕开 Workspace 鉴权**。

---

## 6. 三人分工与实施路径

> 组织方式：**公共前置对齐契约 → 三部分并行认领 → 合流验收**。每部分有独立交付物与退出条件，不设固定时长（团队以 AI 辅助高速交付）。三部分并行推进时，以 6.5 的依赖与合流点对齐。**前端不在此范围**：本方案由三位后端工程师覆盖全部后端交付，并为前端团队提供真实 API 与事件流契约。

### 6.1 公共前置：契约、合规与评测基线（三人共同对齐，再分头并行）

- 冻结 E0 当前匹配结果与现有回归集；补充项目解释、Rubric、问题卡的**专家标注集**；
- 统一 `agent_` 表名、Run/Supervision/Action 状态与三种模式；先改 OpenAPI + [UI_MIGRATION_TRACKER.md](file:///c:/Users/asd/Desktop/ARTIFEX/docs/UI_MIGRATION_TRACKER.md) + [DESIGN_SYSTEM.md](file:///c:/Users/asd/Desktop/ARTIFEX/frontend/DESIGN_SYSTEM.md) + [ARCHITECTURE.md](file:///c:/Users/asd/Desktop/ARTIFEX/frontend/ARCHITECTURE.md)；
- 建立 Token/Embedding/延迟/专家接受率的成本口径；
- **合规门禁**：模型选型（默认 Qwen3 系；DeepSeek 必须配 HITL）、知识库版权边界、简历数据用途声明；
- **AI 审核授权成文（D9）**：每 Run 授权方式、工具风险等级门限、授权收回机制写入契约。
- 退出条件：已实现/规划中/试验项在契约中明确分开；安全评审确认 R3 首期不注册。

### 6.2 部分一 后端 · Agent 运行时与监督

交付：

- 引入固定版本 LangGraph 与 PostgreSQL checkpointer；实现 `StructuredLLMRuntime`、Usage、错误分类、显式 validate/repair；建立 loop budget、progress predicate、graceful finalize；
- **四条 Pydantic AI 工作流迁移已完成（基线 `744ad53`）**：岗位抽取/简历抽取/技能 ABSTAIN 复核/字段重分类已迁移到 LangGraph，src 内无 `pydantic_ai` 导入；首条 shadow migration 已验证，不再列入待办；
- Agent Session/Run/SupervisionSession/Event/Action/Receipt 数据模型与迁移；AgentWorker（lease、Outbox、Checkpoint 对账、暂停/恢复/取消）；
- 新增 `agent.supervise`、mode grant、Action Digest；注册 R0/R1 只读与分析 Tool，合流放量阶段（6.4）开放审核通过的 R2 Tool（R3 保持禁用）；
- **AI 审核实现（D9）**：AI Reviewer 在 `review_for_me` 灰区按授权直接批准（`decision_source=ai`），授权收回即时失效。

退出条件：Run 与监督会话原子创建；无监督会话的 Run 无法执行；三模式均可暂停/取消/审计/降级；full_access 不扩权；src 内 `pydantic_ai` import 为 0（**已达成**）。

### 6.3 部分二 后端 · 知识与记忆

交付：

- 知识文档/版本/Chunk/发布/索引 Outbox；KnowledgeGrepService 与 SemanticRAGService 统一接口（KnowledgeHit）；
- Qdrant collection/upsert/filter/query/删除/重建（Payload 含租户与权限字段）；E0–E5 离线评测与 shadow 观测；记录检索/任务/安全/成本指标；
- 将当前匹配拆为 `load_authorized_facts → retrieve_capability_knowledge → score_and_explain`（与部分一的匹配子图合流）；项目解释、证据缺口、追问、中断与回答回填；
- 三层记忆：Memory Resolver/Manifest/Distiller/Proposal 与治理；记忆 Grep 与语义检索用独立索引；
- **合规门禁**：知识只收录经审核、可版本化内容；不整段收录受版权文本（结构化/摘要化）。

退出条件：**越权知识命中为 0**；索引可从 PostgreSQL 全量重建；实验报告能回答 Grep/RAG/路由/融合各自真实增益；每个结论同时引用候选人 Evidence 与知识版本；记忆不可覆盖 RBAC/Rubric/安全策略。

### 6.4 部分三 后端 · 评测、观测与发布收口

> 三后端只交付后端能力，并为前端提供真实 API 与事件流契约（SSE/fetch stream、断线按 sequence 重放）；

交付：

- 评测闭环：Agent 任务评测集 + LLM-as-a-judge 回归脚本（MT-Bench 偏差缓解：随机化顺序、控制冗长）；失败样本回流；与部分二协作执行 E0–E5 离线评测并汇总报告；
- 观测与成本：Token/Embedding/延迟/专家接受率口径落地；运行层指标（p50/p95、缓存命中率、空结果率、每专家接受结果的平均成本）；
- 契约与事件流：/agent API 与事件流契约交付（断线重放、分页轮询兜底）；负载/故障注入/断线恢复/权限撤销/删除证明；
- 发布收口：按 Workspace 灰度放量（ask_me → review_for_me → 有期限 full_access）；**合规放量门禁**——自动决策有 HITL 与申诉渠道、审计满足 PIPL 留存、模型署名/登记义务落实（如 GLM "Built with glm-4"）、SBOM 与 LICENSE/NOTICE 齐备。

退出条件：完整后端回归通过；每次 Tool 可关联 Action/Receipt/Event；事件流断线重放与灰度放量证明通过；成本与质量达到 6.1 约定门槛。

### 6.5 依赖与合流点

| 部分 | 主要依赖 | 合流点 | 验收门禁（含合规） |
|---|---|---|---|
| 一（运行时） | 公共前置契约 | 与部分二在"工具层接入知识检索"、与部分三在"真实 Run/事件/监督 API"合流 | 监督与 AI 审核授权边界测试通过；R3 保持禁用 |
| 二（知识与记忆） | 公共前置评测集 | 人岗匹配 Skill 子图（部分一）调用 KnowledgeHit 接口 | 越权命中=0；引用 hash 一致；版权边界 |
| 三（评测与收口） | 公共前置 + 部分一/二 API | 向前端交付 API/事件流契约；按 Workspace 灰度放量 | PIPL/GDPR 的 HITL 与申诉、模型许可义务、SBOM |

---

## 7. 必测边界（验收清单）

**权限与监督**：Run 与监督会话原子创建；API Key 被用户监督型 Agent API 拒绝；跨 Workspace 读取/记忆/知识检索拒绝；运行中撤权、Grant 过期、模式降级；full_access 不能执行用户本无权执行的 Tool；监督者不能扩大资源范围；Action Digest 因参数/策略/资源版本变化失效；**AI 批准不越过用户授权，授权收回后未执行的 AI 批准立即失效，`decision_source`（ai/human）全程可审计（D9）**。

**恢复与副作用**：等待审批释放租约；重复决定/恢复幂等；Worker 丢租约后不能写回；Tool 成功但 receipt 写入失败进 manual_repair；非幂等未知结果不自动重试；SSE/fetch 断线按 sequence 重放。

**Grep/RAG/记忆**：Grep 不能逃逸白名单或执行 Shell；Qdrant filter 错误不能绕过 PostgreSQL 回源授权；知识归档/更新/删除后索引一致；引用 hash 与权威版本一致；记忆冲突/过期/撤销/tombstone/索引清理；候选人敏感属性、密钥、未审核 Rubric 被 MemoryWriteProposal 拒绝。

**循环与预算**：相同 Tool 调用签名重复；两轮无 progress；super-step/turn/Token/时间/成本分别触顶；接近上限返回局部结果并进监督；AI Reviewer 不得递归调用自身或业务 Tool。

**合规专项（新增）**：越权知识命中 = 0；知识库无整段受版权文本；PIPL 告知同意与影响评估记录留存；自动筛选结果可溯源到人工批准记录。

---

## 8. 成本控制

不承诺固定比例，以实验为准。手段：Grep 先行（精确命中不调 Embedding/rerank）；RAG 只检索小候选集；知识发布时离线批量向量化；Manifest/精确记忆优先，不全量塞 Prompt；确定性匹配继续算权重总分，LLM 只处理解释/缺口/追问；full_access 不额外调监督模型；AI Reviewer 只处理灰区（授权内批准，不额外跑监督模型）；首期不用自由 Multi-Agent；Prompt/知识命中/Embedding/稳定 Tool 结果按版本与权限摘要缓存；每个 Run 硬 Token/调用/时间/金额预算。**成本指标 = 每个专家接受结果的平均总成本**；若 E3 与 E4 质量接近，优先调用更少、延迟更低的 E3。

---

## 9. 首个可交付纵向切片

1. 用户选择已有 JD 与简历，创建 ask_me Run；
2. Run 与监督会话原子创建；
3. Agent 读取已授权事实，现有匹配服务给出 E0；
4. 系统识别一个需解释的项目片段；
5. E1/E2 在 shadow mode 分别检索项目原型、Rubric、问题卡；
6. Agent 展示已知事实、知识依据、未知项和 2–3 个追问；
7. 用户回答后形成新 Evidence；
8. 确定性聚合器生成可复核结果；
9. 时间线展示知识引用、监督决定、预算与最终 Artifact；
10. Run 结束只产生 MemoryWriteProposal，不静默写长期记忆。

此切片同时验证 LangGraph、监督、Grep/RAG、Evidence、记忆与现有匹配的接入方式，是扩大 Tool 权限前最小而完整的产品证明。

---

## 10. 法律与合规清单（落地执行项，建议.md 补充）

1. **数据**：简历处理以 PIPL 为基线——告知同意、最小必要；敏感信息单独同意；**自动筛选/录用必须保留人工复核与申诉机制**（PIPL 第 24 条 / GDPR Art.22，也是 DeepSeek 许可证硬要求）；委托处理（LLM API 等）签协议并监督；敏感/自动化/委托/跨境场景事前做影响评估并留存 ≥3 年；面向欧盟候选人补 GDPR Art.6/9 与数据主体权利。来源：[PIPL 全文](https://www.gov.cn/xinwen/2021-08/20/content_5632486.htm)、[GDPR Art.22](https://gdpr-info.eu/art-22-gdpr/)、[DeepSeek LICENSE-MODEL](https://raw.githubusercontent.com/deepseek-ai/DeepSeek-V3/main/LICENSE-MODEL)。
2. **数据获取**：岗位数据优先官方 API/客户自有数据；不批量爬取（[反不正当竞争法](http://www.csrc.gov.cn/beijing/c105536/c7431842/content.shtml)、[RFC 9309](https://www.rfc-editor.org/rfc/rfc9309)、[欧盟数据库指令 96/9/EC](https://eur-lex.europa.eu/eli/dir/1996/9/oj)）；确需爬取先获书面授权并留存证据。
3. **模型**：默认 Qwen3（[Apache-2.0](https://github.com/QwenLM/Qwen3)）；DeepSeek 必须配 HITL；GLM-4 商业需登记并署 "Built with glm-4"（[LICENSE](https://huggingface.co/zai-org/glm-4-9b-chat/blob/main/LICENSE)）；MAU 敏感场景不用 Llama（[>7 亿](https://raw.githubusercontent.com/meta-llama/llama-models/main/models/llama3_1/LICENSE)）与 Qwen2.5（[>1 亿](https://huggingface.co/Qwen/Qwen2.5-72B-Instruct/blob/main/LICENSE)）。
4. **开源代码**：框架/组件只用 MIT/Apache-2.0/BSD（[choosealicense](https://choosealicense.com/)）；建立 SBOM，分发附 LICENSE/NOTICE；规避 AGPL（[FSF](https://www.gnu.org/licenses/why-affero-gpl.html)）；不采用 Dify 类自定义协议。
5. **内容与知识产权**：知识库不存整段受版权文本，做结构化/摘要化/事实化；输出端过滤近似复制（[CPR](https://arxiv.org/abs/2403.18920)、[Extraction Attacks](https://arxiv.org/abs/2510.02964)）；为候选人提供申诉与人工介入渠道。

---

## 11. 最终完成定义

同时满足以下条件才可称为"Agent 已接入"：

- LangGraph 承担产品 Agent 与 AI 工作流编排，Pydantic AI 已退出（src 内无 `pydantic_ai` import，基线 `744ad53` 已验证）；
- 每个 Run 都有真实监督会话，三模式都可暂停/取消/审计/降级；
- **AI 审核仅在用户授权内生效：`decision_source` 区分 ai/human，授权收回即时失效，审计完整（D9）**；
- Tool 每次执行重新鉴权，有 Action/Receipt/Event 与幂等边界；
- Grep/RAG 已通过对照实验选型，不以"接了向量库"代替质量证明；
- 人岗匹配能解释项目、识别证据缺口并提出可验证追问；
- 三层记忆可查看/审核/冲突处理/撤销/删除；
- Checkpoint、记忆、RAG、审计、业务事实互不混用；
- 循环、预算、故障与未知副作用有确定性终止与人工接管路径；
- 工作台每个状态来自真实 API，不伪造会话、步骤或审批；
- **（本版新增）合规基线全部落地**：越权知识命中 = 0、自动决策有 HITL/申诉、模型与开源代码许可义务履行完毕。

---

## 12. 参考来源

**框架 / 协议（综合两份方案的调研）**
- LangGraph: https://github.com/langchain-ai/langgraph ；文档 https://docs.langchain.com/oss/python/langgraph/overview ；graph-api https://docs.langchain.com/oss/python/langgraph/graph-api ；interrupts https://docs.langchain.com/oss/python/langgraph/interrupts ；persistence https://docs.langchain.com/oss/python/langgraph/persistence
- OpenAI Agents SDK: https://github.com/openai/openai-agents-python ；running_agents https://openai.github.io/openai-agents-python/running_agents/
- Pydantic AI: https://github.com/pydantic/pydantic-ai
- AutoGen: https://github.com/microsoft/autogen ；termination https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/tutorial/termination.html
- CrewAI / AG2 / Semantic Kernel / MetaGPT / CAMEL / Dify / TaskWeaver / LlamaIndex / Qwen-Agent / Swarm: 见 [建议.md](file:///c:/Users/asd/Desktop/ARTIFEX/docs/research/建议.md) 第 4 章完整清单
- MCP: https://modelcontextprotocol.io/ ；规范仓库 https://github.com/modelcontextprotocol/modelcontextprotocol
- Qdrant Hybrid: https://qdrant.tech/documentation/search/hybrid-queries/
- Claude Code Memory / Subagents / Permissions: https://code.claude.com/docs/en/memory 、https://code.claude.com/docs/en/sub-agents 、https://code.claude.com/docs/en/permissions

**学术论文（arXiv，均核实）**
- ReAct: https://arxiv.org/abs/2210.03629 ；Reflexion: https://arxiv.org/abs/2303.11366 ；ToT: https://arxiv.org/abs/2305.10601 ；Toolformer: https://arxiv.org/abs/2302.04761 ；Self-Refine: https://arxiv.org/abs/2303.17651 ；Plan-and-Solve: https://arxiv.org/abs/2305.04091 ；AutoGen: https://arxiv.org/abs/2308.08155 ；MetaGPT: https://arxiv.org/abs/2308.00352 ；CAMEL: https://arxiv.org/abs/2303.17760 ；TaskWeaver: https://arxiv.org/abs/2311.17541 ；GraphRAG: https://arxiv.org/abs/2404.16130 ；Lost in the Middle: https://arxiv.org/abs/2307.03172 ；AgentBench: https://arxiv.org/abs/2308.03688 ；MT-Bench: https://arxiv.org/abs/2306.05685 ；Tool Learning 综述: https://arxiv.org/abs/2304.08354

**RAG 与版权**
- CPR: https://arxiv.org/abs/2403.18920 ；External Data Extraction Attacks against RAG: https://arxiv.org/abs/2510.02964 ；Mask-based MIA for RAG: https://arxiv.org/abs/2410.20142

**许可证与法规**
- choosealicense: https://choosealicense.com/ ；FSF Why the Affero GPL: https://www.gnu.org/licenses/why-affero-gpl.html
- DeepSeek-V3 LICENSE-MODEL: https://raw.githubusercontent.com/deepseek-ai/DeepSeek-V3/main/LICENSE-MODEL ；Qwen3: https://github.com/QwenLM/Qwen3 ；Qwen2.5-72B LICENSE: https://huggingface.co/Qwen/Qwen2.5-72B-Instruct/blob/main/LICENSE ；Llama 3.1 LICENSE: https://raw.githubusercontent.com/meta-llama/llama-models/main/models/llama3_1/LICENSE ；GLM-4 LICENSE: https://huggingface.co/zai-org/glm-4-9b-chat/blob/main/LICENSE
- PIPL（gov.cn）: https://www.gov.cn/xinwen/2021-08/20/content_5632486.htm
- GDPR: Art.5 https://gdpr-info.eu/art-5-gdpr/ ；Art.6 https://gdpr-info.eu/art-6-gdpr/ ；Art.9 https://gdpr-info.eu/art-9-gdpr/ ；Art.22 https://gdpr-info.eu/art-22-gdpr/
- RFC 9309: https://www.rfc-editor.org/rfc/rfc9309 ；反不正当竞争法: http://www.csrc.gov.cn/beijing/c105536/c7431842/content.shtml ；欧盟数据库指令 96/9/EC: https://eur-lex.europa.eu/eli/dir/1996/9/oj

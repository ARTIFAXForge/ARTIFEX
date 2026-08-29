# ARTIFEX 智能体（Agent）方案建议

> 文档状态：调研建议稿（v0.1）
> 编写日期：2026-08-10
> 适用范围：在现有 ARTIFEX（FastAPI + PostgreSQL + Neo4j + Qdrant + RBAC + 审核流）之上构建 AI 智能体能力的选型、架构与合规建议
>
> **历史使用边界（2026-08-28 核对）**：本文是 Agent 落地前的调研稿。当前主线已选定
> LangGraph，实现会话/Run/事件、Action/Decision/Receipt 和 25 个精确 Tool；未建设通用
> 自建 MCP Server，`review_for_me` / `full_access` 也未启用。正文“所有写操作一律走业务审核流”
> 是当时建议，不是当前产品事实：新岗位生成和既有岗位优化现为证据门控后直接发布，
> Agent R2 动作审批是另一条安全边界。现行事实只见 `docs/architecture/agent-runtime-spec.md`
> 和 `docs/evaluation/current-implementation-status.md`。
>
> **抗幻觉声明**：本文所有对第三方项目、论文、许可证、法规的描述均逐一核实并附真实来源（GitHub 仓库页 / arXiv abs 页 / 官方文档 / gov.cn / gdpr-info.eu / IETF RFC 等）。调研过程中确认无法核实的条目（如流传中的 "MIA: Model Interference Analysis" 论文）已明确排除，不在正文引用。每章末尾附来源，正文不再重复贴 URL。

---

## 0. 摘要（结论先行）

ARTIFEX 已经具备：多源 JD 导入 → 清洗 → LLM 抽取 → 技能解析（OpenFuse）→ 审核发布 → Outbox → Neo4j 图谱 → 人岗匹配 / 推荐 / 学习路径 → Label Studio 评测的完整链路，并且 **RBAC 中已预留 `agent.run`、`agent.configure` 权限和 Workspace 级 `reviewer_can_run_agent` 开关**（见 [permissions.py](../../backend/src/artifex/identity/permissions.py#L43-L44)、[access.py](../../backend/src/artifex/identity/access.py#L131)），说明智能体能力是既定方向。

建议结论（详见第 3 章）：

1. **定位**：做"业务领域智能体"——把现有 API/服务封装为工具，由 Agent 按 ReAct 循环编排，服务 HR、分析师、审核员三类角色；不追求通用大而全的聊天机器人。
2. **选型**：以 **LangGraph**（图编排、PostgreSQL checkpointer、interrupt 原生人工复核）为内核，**OpenAI Agents SDK / Pydantic AI** 为备选；业务 API 统一以**自建 MCP server** 暴露，保证工具层可迁移。
3. **关键工程约束**（对齐既有架构）：读操作走工具直连；写操作一律走现有统一审核流（`draft → needs_review → approved → published`）并落审计日志；权限复用 `agent.run` / `agent.configure`；执行状态持久化到 PostgreSQL（复用 Outbox/租约模式，不做第二套数据库）。
4. **合规底线**：简历属个人信息（PIPL/GDPR），自动筛选必须保留人工复核与申诉机制（这也是 DeepSeek 等模型许可证的硬性要求）；不批量爬取招聘网站（反不正当竞争法、robots.txt、欧盟数据库指令）；知识库不放整段受版权文本；框架与模型优先 MIT/Apache-2.0，规避 AGPL/Dify 类特殊协议与 Llama/Qwen2.5 的 MAU 条款。
5. **工作量**：按 P0–P5 六阶段推进，核心交付物为「MCP 工具层 + Agent 运行时 + 审核回写 + 评测闭环 + 前端对话面板」，详见 3.6。

---

## 1. 现状基础盘点（Agent 的"原料"已经齐备）

Agent 的价值 = 工具 × 记忆 × 编排。ARTIFEX 现有能力逐项对照：

| Agent 所需能力 | ARTIFEX 现状 | 说明 |
|---|---|---|
| 工具（Tool） | 已注册 18 条唯一 API 路径 / 24 个 HTTP 操作（健康、数据源、领域、导入、岗位、技能、统一审核、审计、简历、匹配、推荐） | 前端文档 `frontend/ARCHITECTURE.md` 的协同基线有记录；契约见 `contracts/api/openapi.yaml` |
| 结构化记忆 | Neo4j 知识图谱（岗位、技能、领域、`REQUIRES`/`PREFERS`/`SUPPORTED_BY` 关系）+ Qdrant 向量 + PostgreSQL 事实表 | GraphRAG 论文（[arXiv:2404.16130](https://arxiv.org/abs/2404.16130)）证明图结构检索能补齐"全局性问题"短板，正好可用上现有图库 |
| 语义抽取 | 多源 JD 抽取、简历解析、OpenFuse 技能归一（[skill-resolution-algorithm.md](./skill-resolution-algorithm.md)） | 这些算法本身即可作为 Agent 的"高价值工具"而非让 Agent 重写 |
| 人工复核（HITL） | 统一审核流 `draft → needs_review → approved → published → archived`，`expected_status` 乐观锁，审计日志 | 与 LangGraph 的 interrupt（执行暂停、人工审查、续跑）直接对应 |
| 权限（RBAC） | Workspace 六角色 + `agent.run` / `agent.configure` 权限 + `reviewer_can_run_agent` | 见 [permissions.py](../../backend/src/artifex/identity/permissions.py#L43-L44) |
| 评估（Eval） | `benchmarks/resume_matching` 基准、Label Studio 评测集、`docs/data/jd-extraction-finetuning-dataset.md` | 可扩展为 Agent 任务评测集 |
| 后台任务 | 导入 Worker / 技能解析 Worker / 图同步 Worker（租约 + Outbox 幂等） | Agent 长任务可复用同一套调度与故障恢复模式 |

**结论**：ARTIFEX 缺的不是单点能力，而是"自然语言 → 任务规划 → 组合调用 → 人工复核 → 结果回写"的编排层。这正是本方案要补的部分。

---

## 2. 调研综述

### 2.1 开源 Agent 框架调研（14 个项目 + 1 个协议）

逐仓库核实（GitHub 官方页 + 官方文档），许可证明细见 [LICENSE 原文链接见第 4 章来源清单]。

| 项目 | 许可证 | 核心定位 | 与 ARTIFEX 的相关性 |
|---|---|---|---|
| [LangGraph](https://github.com/langchain-ai/langgraph) | MIT | 有状态、长期运行 Agent 的低层图编排：StateGraph、节点/边、checkpointer、持久化、**interrupt（人工介入）** | **极高**：可把现有 API 封装为节点工具；`langgraph-checkpoint-postgres` 可复用现有 PostgreSQL；interrupt 即现成的人工复核点；执行状态/时间线天然可审计 |
| [OpenAI Agents SDK](https://github.com/openai/openai-agents-python) | MIT | 轻量多 Agent 工作流：Agent、Handoff、**Guardrails**、内置 HITL、**Tracing**、Sessions | **高**：函数工具直连业务 API；Tracing 即审计日志；Guardrails 即权限/合规校验点；嵌入成本最低 |
| [Pydantic AI](https://github.com/pydantic/pydantic-ai) | MIT | 类型安全 Agent 框架：结构化输出、**依赖注入**（DB/服务对象）、**deferred tool 审批**、Durable Execution（Temporal） | **高**：DI 可注入现有 Dishka 服务；工具审批即"写操作人工复核"；类型安全利于审计字段建模 |
| [CrewAI](https://github.com/crewAIInc/crewAI) | MIT | 角色化多 Agent 协作：Crew / Agent / Task / Process，Task 支持结构化输出与 human review | 中高：高层抽象、上手快，但审计/权限需自建，深度定制弱于 LangGraph |
| [AG2（AutoGen 社区继任）](https://github.com/ag2ai/ag2) | Apache-2.0 | 多 Agent 会话编排：ConversableAgent、群聊、UserProxyAgent（HITL）、工具注册 | 中高：能力齐，但社区迁移规模需评估 |
| [Microsoft AutoGen](https://github.com/microsoft/autogen) | 代码 MIT / 文档 CC-BY-4.0 | 多 Agent 对话框架 | **不建议新项目**：官方已声明 Maintenance Mode，建议迁移至 [Microsoft Agent Framework](https://github.com/microsoft/agent-framework) |
| [Semantic Kernel](https://github.com/microsoft/semantic-kernel) | MIT | 企业级多语言编排 SDK（Python/.NET/Java），插件、OpenAPI、MCP、Process Framework | 中：README 已声明继任者为 Microsoft Agent Framework，新项目应评估后者 |
| [MetaGPT](https://github.com/FoundationAgents/MetaGPT) | MIT | 多 Agent 软件开发框架（SOP 角色分工，产出 PRD/代码） | 低：面向"生成软件"，非业务系统编排；无内建 HITL/审计 |
| [CAMEL](https://github.com/camel-ai/camel) | Apache-2.0 | 多 Agent 角色扮演与研究框架，含 HITL 与工具审批 | 中：研究/实验导向，生产工程化需自建 |
| [Dify](https://github.com/langgenius/dify) | **Dify Open Source License** | LLM 应用低代码平台：Workflow 画布、RAG、Agent、50+ 工具 | 中高（作为平台）：HTTP 工具可指向业务 API，自带成员/日志；但**许可证为自定义协议**（多租户与 LOGO/版权保留限制，见 2.3.3），深度集成与合规需评估 |
| [TaskWeaver](https://github.com/microsoft/TaskWeaver) | MIT | Code-first 数据分析 Agent | 低：**仓库已归档**，不建议新项目 |
| [LlamaIndex](https://github.com/run-llama/llama_index) | MIT | 数据/RAG 基础设施 + Workflows + LlamaAgents | 中高：最适合把现有文档/知识库做 RAG 后喂给 Agent，与编排框架配合使用 |
| [Qwen-Agent](https://github.com/QwenLM/Qwen-Agent) | Apache-2.0 | 通义开源 Agent 框架，Qwen Chat 后端，支持 MCP | 中：若使用通义/DashScope 模型契合度高；HITL/审计需自建 |
| [OpenAI Swarm](https://github.com/openai/swarm) | MIT | 教育性示例（Agent + handoff 两个原语） | 无：README 明确"已被 OpenAI Agents SDK 取代" |
| [MCP（Model Context Protocol）](https://github.com/modelcontextprotocol/modelcontextprotocol) | MIT（新贡献 Apache-2.0） | Anthropic 主导的**开放标准**：Host ↔ Server 统一工具接入协议 | 高（工具标准，非框架）：业务 API 封装为 MCP server 后可被 LangGraph / Agents SDK / Pydantic AI / Qwen-Agent 统一调用；官方参考 server 仅教学用，生产需自建并加鉴权 |

> 汇总结论：在"已有 FastAPI + PostgreSQL + Neo4j + RBAC + 审核流"上构建 Agent，首选 **LangGraph**（对执行流完全控制、checkpointer 落现有 PostgreSQL、interrupt 即人工复核），**OpenAI Agents SDK**（Tracing/Guardrails/HITL 三点恰好命中审计、权限、复核三项硬要求）与 **Pydantic AI**（类型安全 + DI + 工具审批）为并列备选。规避：AutoGen（维护模式）、Semantic Kernel（被 MAF 取代）、TaskWeaver（归档）、Swarm（教育示例）、Dify（许可证特殊）。

### 2.2 学术论文调研（15 篇，全部核实 arXiv 链接）

| 论文 | 中文要点 | 链接 | 与 ARTIFEX Agent 的关联 |
|---|---|---|---|
| ReAct（ICLR 2023） | Thought→Action→Observation 交替循环，推理与行动合一 | [arXiv:2210.03629](https://arxiv.org/abs/2210.03629) | Agent 调用业务 API 的基础范式；推理轨迹可审计 |
| Reflexion（NeurIPS 2023） | 用语言反思 + 情景记忆迭代改进，不更新权重 | [arXiv:2303.11366](https://arxiv.org/abs/2303.11366) | 简历评估 Agent 把失败案例反思存入记忆，形成迭代闭环 |
| Tree of Thoughts（NeurIPS 2023） | 多条思维路径的搜索、自评、回溯 | [arXiv:2305.10601](https://arxiv.org/abs/2305.10601) | 多候选人方案推演后择优 |
| Toolformer（NeurIPS 2023） | 模型自监督学习"何时调用哪个 API" | [arXiv:2302.04761](https://arxiv.org/abs/2302.04761) | 让 Agent 学会自主调用 JD 库、技能库、匹配服务 |
| Self-Refine（NeurIPS 2023） | 同一模型生成→自评→精炼 | [arXiv:2303.17651](https://arxiv.org/abs/2303.17651) | 推荐理由、学习路径文本自动"初稿→自评→重写" |
| Plan-and-Solve（ACL 2023） | 先计划再分步执行，修复零样本漏步 | [arXiv:2305.04091](https://arxiv.org/abs/2305.04091) | 复杂需求先分解子任务（解析 JD→检索→比对→产出） |
| AutoGen（COLM 2024） | 多 Agent 对话编程，支持 LLM/工具/人类协作 | [arXiv:2308.08155](https://arxiv.org/abs/2308.08155) | 多角色分工底座（HR Agent / 技术面评 Agent / 合规 Agent） |
| MetaGPT（ICLR 2024 Oral） | SOP 固化为多 Agent 流水线 + 结构化产出物 | [arXiv:2308.00352](https://arxiv.org/abs/2308.00352) | 招聘 SOP（需求澄清→初筛→面评→定薪）流水线模板 |
| CAMEL（NeurIPS 2023） | 角色扮演 + inception prompting 实现 Agent 自主协作 | [arXiv:2303.17760](https://arxiv.org/abs/2303.17760) | 模拟"候选人×面试官"对话合成面试评测数据 |
| TaskWeaver（2023，微软技术报告） | Code-first Agent，请求转可执行代码 + 沙箱 | [arXiv:2311.17541](https://arxiv.org/abs/2311.17541) | 招聘数据看板"对话即分析"的参考实现 |
| GraphRAG（2024，微软） | LLM 建实体图谱 + 社区摘要，解决全局性问题 | [arXiv:2404.16130](https://arxiv.org/abs/2404.16130) | 把现有 Neo4j 图谱升级为"跨岗位/跨简历全局问答"的知识底座 |
| Lost in the Middle（TACL 2024） | 长上下文中间位置信息被忽略的位置偏差 | [arXiv:2307.03172](https://arxiv.org/abs/2307.03172) | 多份简历/多条政策拼接进 Prompt 时，关键证据要前置/后置 |
| AgentBench（ICLR 2024） | 8 个交互环境的统一 Agent 评测基准 | [arXiv:2308.03688](https://arxiv.org/abs/2308.03688) | 把招聘 Agent 放入仿真环境做量化评测的方法论 |
| MT-Bench / Chatbot Arena（NeurIPS 2023） | LLM-as-a-judge 与人类偏好一致性 >80%，含偏差缓解 | [arXiv:2306.05685](https://arxiv.org/abs/2306.05685) | 用 LLM 自动评估 Agent 输出时的裁判偏差须知（随机化顺序、控制冗长） |
| Tool Learning with Foundation Models（综述） | 工具增强范式：理解指令→拆解→规划→选工具 | [arXiv:2304.08354](https://arxiv.org/abs/2304.08354) | 规划 Agent 工具层的教科书式框架 |

> **技术路线脉络**：单 Agent 会推理会行动（ReAct/ToT/Plan-and-Solve）→ 自我修正（Reflexion/Self-Refine）→ 会用工具有边界（Toolformer/Tool Learning）→ 多 Agent 分工（AutoGen/MetaGPT/CAMEL/TaskWeaver）→ 评测约束质量（AgentBench/MT-Bench）→ 图 RAG 补知识底座（GraphRAG/Lost in the Middle）。ARTIFEX Agent 建议按这条路线，从"单 Agent + 工具调用 + 人工复核"起步，不一步到位做多 Agent。

### 2.3 法律与版权调研

#### 2.3.1 开源许可证：能用什么、要做什么

- **宽松许可证（MIT / Apache-2.0 / BSD-3）**：作为依赖使用几乎无义务；分发时必须保留版权与许可声明（Apache-2.0 还需传播 NOTICE、修改文件标注、明示专利授权）。来源：[choosealicense MIT](https://choosealicense.com/licenses/mit/)、[Apache-2.0](https://choosealicense.com/licenses/apache-2.0/)、[BSD-3](https://choosealicense.com/licenses/bsd-3-clause/)。
- **GPL / AGPL 的传染性**：分发修改版必须以 GPL 提供源码；**AGPL 更严——以网络服务形式向用户提供修改版即视为分发，须向用户开放源码**，这正是云端 SaaS 规避 AGPL 的根本原因。来源：[FSF Why the Affero GPL](https://www.gnu.org/licenses/why-affero-gpl.html)、[choosealicense AGPL](https://choosealicense.com/licenses/agpl-3.0/)。
- **Dify 的特殊协议**：基于 Apache-2.0 附加条件——未经授权不得用其源码运营**多租户环境**（一个 tenant = 一个 workspace）；使用前端 `web/` 目录不得移除/修改 LOGO 与版权信息。来源：[Dify LICENSE 原文](https://raw.githubusercontent.com/langgenius/dify/main/LICENSE)。
- **模型许可证差异巨大**（选型硬约束）：

| 模型 | 代码许可 | 权重许可 | 关键限制 |
|---|---|---|---|
| DeepSeek-V3 | MIT | **DeepSeek License Agreement v1.0**（自定义） | 禁止军事用途；**禁止对个人合法权益产生不利影响的完全自动化决策**；禁止未经授权生成/散播个人信息；衍生模型须含同等限制；中国法/杭州法院管辖 |
| Qwen3（2504/2507 等新系列） | Apache-2.0 | **Apache-2.0**（README 明示） | 无 MAU 门槛，最省心 |
| Qwen2.5 / QwQ 等旧系列 | Apache-2.0 | Qwen LICENSE AGREEMENT（自定义） | **商业使用且月活 >1 亿须向阿里云申请**；"Built with Qwen" 署名 |
| Llama 2/3.x | Meta 自定义 | Meta 自定义（非 OSI） | **月活 >7 亿须向 Meta 单独申请许可**；"Built with Llama" 署名 |
| GLM-4 系列 | Apache-2.0 | glm-4 自定义 | 学术免费；**商业用途须在 open.bigmodel.cn 登记**；"Built with glm-4" 署名 |

  来源：[DeepSeek-V3 LICENSE-MODEL](https://raw.githubusercontent.com/deepseek-ai/DeepSeek-V3/main/LICENSE-MODEL)、[Qwen3 仓库](https://github.com/QwenLM/Qwen3)、[Qwen2.5-72B LICENSE](https://huggingface.co/Qwen/Qwen2.5-72B-Instruct/blob/main/LICENSE)、[Llama 3.1 LICENSE](https://raw.githubusercontent.com/meta-llama/llama-models/main/models/llama3_1/LICENSE)、[Llama 许可证页](https://ai.meta.com/llama/license/)、[GLM-4 LICENSE](https://huggingface.co/zai-org/glm-4-9b-chat/blob/main/LICENSE)。

#### 2.3.2 数据合规（招聘领域特有）

- **中国 PIPL**（简历属个人信息，部分属敏感个人信息）：需告知同意或法定依据 + 最小必要；敏感信息须单独同意；委托处理（调 LLM API/云厂商）须签协议并监督；**自动化决策须透明公平，个人有权拒绝纯自动化的重要决定**；敏感/自动化/委托/跨境场景须事前做影响评估并留存至少 3 年。来源：[PIPL 全文（gov.cn）](https://www.gov.cn/xinwen/2021-08/20/content_5632486.htm)。
- **欧盟 GDPR**：须有 Art.6 合法依据；**仅基于自动化处理（含画像）作出对候选人产生法律效力或类似重大影响的决定（如自动筛简历、自动淘汰）原则上被禁止（Art.22）**，例外时也须提供人工介入、表达观点与质疑权；简历中的健康、工会成员等信息可能构成 Art.9 特殊类别数据。来源：[GDPR Art.5](https://gdpr-info.eu/art-5-gdpr/)、[Art.6](https://gdpr-info.eu/art-6-gdpr/)、[Art.22](https://gdpr-info.eu/art-22-gdpr/)、[Art.9](https://gdpr-info.eu/art-9-gdpr/)。
- **批量爬取招聘网站岗位数据的风险**：robots.txt（RFC 9309）明确"不是访问授权"；网站 ToS 违约；中国《反不正当竞争法》第 2/9/12 条（互联网专条）是数据抓取典型案例的裁判依据；欧盟数据库指令 96/9/EC 对数据库内容提取/再利用设特殊权利。来源：[RFC 9309](https://www.rfc-editor.org/rfc/rfc9309)、[反不正当竞争法（2019）](http://www.csrc.gov.cn/beijing/c105536/c7431842/content.shtml)、[欧盟数据库指令](https://eur-lex.europa.eu/eli/dir/1996/9/oj)。

#### 2.3.3 检索生成与版权（RAG 不是"免责金牌"）

- **CPR（CVPR 2024）** 明确指出 RAG 可能把检索样本片段复制进模型输出；**External Data Extraction Attacks against RAG（IEEE TIFS 2025）** 证明攻击者可逐字提取 RAG 知识库中的受版权/敏感数据；**Mask-based MIA for RAG（WWW 2025）** 佐证业界确有"把受版权数据放入知识库"的实践及权利保护问题。来源：[arXiv:2403.18920](https://arxiv.org/abs/2403.18920)、[arXiv:2510.02964](https://arxiv.org/abs/2510.02964)、[arXiv:2410.20142](https://arxiv.org/abs/2410.20142)。
- **对策**：知识库不做整段受版权文本的复刻式存储，岗位描述等做结构化、摘要化、事实化处理；输出端过滤近似复制；保留人工复核与申诉渠道。

#### 2.3.4 协议/标准

- **MCP** 是 Anthropic 推出的开放标准，规范仓库 MIT 许可证，集成商业产品无特殊限制。来源：[modelcontextprotocol.io](https://modelcontextprotocol.io/)、[LICENSE](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/LICENSE)。

---

## 3. 方案建议

### 3.1 总体定位

> 一句话：**ARTIFEX Agent = 语言界面 + 现有能力工具化 + 审核流兜底**。

- 不做通用聊天机器人；做**招聘人才市场领域智能体**，服务三类角色：HR（人岗匹配、差距分析）、分析师（图谱/演化洞察）、审核员（质量复核）。
- 原则：
  1. **只读直接跑，写入必审核**：Agent 的查询类工具直接执行；任何产生业务写入的动作（发布岗位、合并技能、修改审核状态）一律走现有统一审核流与审计日志，Agent 只提交"建议"或"待审变更"。
  2. **权限即工具可见性**：按 `agent.run` 权限裁剪工具集（read-only vs write），`agent.configure` 控制 Agent 配置，`reviewer_can_run_agent` 控制审核角色可否发起运行。
  3. **状态可恢复、行为可审计**：运行状态持久化到 PostgreSQL（复用租约/Outbox 模式），每步推理与工具调用写入审计日志。
  4. **评估闭环**：用 `benchmarks/resume_matching` 等现有基准扩展为 Agent 任务评测集，LLM-as-a-judge 做回归。

### 3.2 技术选型（推荐组合）

| 层 | 选择 | 理由 |
|---|---|---|
| 编排内核 | **LangGraph**（备选：OpenAI Agents SDK / Pydantic AI） | interrupt 原生人工复核、`langgraph-checkpoint-postgres` 落现有库、对执行流完全控制；备选理由见 2.1 汇总结论 |
| 工具接入标准 | **自建 MCP server**（鉴权 + 白名单） | 工具层与编排框架解耦，未来框架迁移零成本；官方参考 server 仅教学用，生产自建 |
| 知识/记忆 | Neo4j 图谱（结构化）+ Qdrant（向量）+ PostgreSQL（事实与审核状态） | GraphRAG 方法利用现有图库做全局问答（[arXiv:2404.16130](https://arxiv.org/abs/2404.16130)） |
| LLM 后端 | 现有 `artifex.llm` 的 OpenAI 兼容层（DeepSeek/Qwen/GLM 等） | 不新造模型接入；**注意 DeepSeek 许可证禁止"完全自动化决策"→ 必须有 HITL**，Qwen3 许可证最宽松 |
| 观测/评估 | 现有 Loguru 日志 + `docs/deployment/logging.md` 持久化 + LLM-as-a-judge | 不引入额外观测平台 |

> 明确不做：不引入 Dify（许可证特殊、与现有系统融合弱）、不采用已维护/归档的 AutoGen、Semantic Kernel、TaskWeaver、Swarm；Multi-Agent 编排（AutoGen/MetaGPT 范式）列为后续可选阶段，不在首期。

### 3.3 Agent 架构设计（与现有分层对齐）

```
frontend 对话/任务面板
        │
        ▼
FastAPI /api/v1/agent/*（新 Router，复用响应信封、RBAC、X-Workspace-ID、审计）
        │
        ▼
┌─ Agent 运行时（artifex/agent/，新包）────────────────────────┐
│  会话/状态（PostgreSQL 持久化，LangGraph checkpointer）        │
│  规划循环（ReAct：Thought→Action→Observation，见 2.2）        │
│  interrupt 人工复核点（写操作提交前暂停，等 review 通过）        │
│  工具注册表（权限裁剪：agent.run 决定可见工具）                 │
└──────────────┬───────────────────────────────────────────┘
               │ MCP（自建 server，服务内部鉴权）
               ▼
┌─ 工具层：封装现有能力 ─────────────────────────────────────────┐
│  查询类：jobs / skills / fields / graph / matching / resumes   │
│  分析类：recommendations / learning-paths / evolution          │
│  写入类：review transitions / skill merge / 岗位发布（仅建议）    │
└───────────────────────────────────────────────────────────────┘
```

- 新代码只增加 `backend/src/artifex/agent/` 一个包 + `api/routers/agent.py` + MCP server 模块；复用现有 Dishka 容器、SQLAlchemy Session、Neo4j 驱动、审核服务与审计写入（按当时建议的分层：AI Agent 编排属于业务编排层，LLM 交互细节放 `artifex/llm/`）。
- 执行状态表/会话表走 Alembic 迁移（append-only 历史），Outbox 事件 `agent.run.started / agent.run.finished` 用于审计与恢复。

### 3.4 场景设计（首期 3 个，可选 2 个）

1. **人岗匹配顾问**（首期）
   输入：一份简历或一段需求 → 调用 `matching`（差距分析）+ `recommendations`（提升建议）+ `learning-paths`（学习路径）→ 输出结构化评估报告 → 可选生成"岗位发布建议"提交审核流。
2. **图谱问答分析师**（首期）
   自然语言查询 Neo4j（"哪些岗位要求 Python 且近 3 个月出现频率上升"）→ 工具生成 Cypher 并执行（只读）→ 结果用图表/表格回显；利用 Lost in the Middle 的结论控制上下文排序。
3. **质量复核助手**（首期）
   读取导入失败条目、技能解析待审队列、审核队列 → 按 AgentBench/MT-Bench 方法论做初步判定与风险提示 → 生成 `needs_review` 候选，由 reviewer 最终决定（写操作走审核流）。
4. **简历评估 Agent**（可选）：按 Reflexion 范式把失败案例反思写入记忆，迭代校准筛选标准。
5. **行业演化 Agent**（可选）：岗位演化分析 + 新兴岗位发现（复用 `evolution` 能力）。

### 3.5 工具清单（与现有模块一一对应）

| 工具 | 后端来源 | 读写 | 权限 |
|---|---|---|---|
| 查询岗位/技能/领域/任务 | `api/routers/{jobs,skills,fields,imports}.py` | 只读 | viewer 起 |
| 图谱查询（含 Cypher） | `storage/neo4j/queries.py` | 只读（白名单查询） | analyst 起 |
| 人岗匹配与差距 | `matching/service.py` | 只读 | analyst 起 |
| 推荐与学习路径 | `recommendation/service.py` | 只读 | analyst 起 |
| 技能解析建议 | `ontology/skill_resolution_service.py` | 只读（建议） | reviewer 起 |
| 审核迁移（发布/归档等） | `api/routers/reviews.py` | 写入（须审核流 + HITL） | `agent.run` + 角色 |

### 3.6 工作分解（体现工作量）

> 阶段划分按依赖顺序，每阶段含设计、契约、实现、测试、文档五件套（与仓库 contract-first 工作流一致）。

| 阶段 | 交付物 | 关键工作项 |
|---|---|---|
| P0 契约与骨架 | Agent OpenAPI + JSON Schema | 设计 `agent/runs`、`agent/sessions`、`agent/tools` 契约；`artifex/agent/` 包骨架；Alembic 迁移（会话表、运行记录表）；RBAC 接 `agent.run`/`agent.configure` |
| P1 MCP 工具层 | 自建 MCP server | 服务内鉴权 + 工具白名单；将现有 Router 查询能力封装为 10+ 工具；契约测试（工具 schema ↔ openapi 一致性） |
| P2 只读 Agent | LangGraph 单 Agent（ReAct） | 状态图、checkpointer 落 PostgreSQL、工具调用闭环、推理轨迹审计、意图明确时的兜底与澄清 |
| P3 写入与复核 | 审核流回写 + HITL | interrupt 人工复核点；"Agent 建议 → 审核队列 → 通过后执行"的幂等回写；审计日志完整性 |
| P4 评测闭环 | Agent 评测集 + 裁判 | 复用 `benchmarks/resume_matching` 与 Label Studio 评测集扩展 Agent 任务；LLM-as-a-judge 回归脚本；失败样本回流 |
| P5 前端面板 | 对话/任务面板 | `frontend/src/features/agent/`：对话界面、运行状态流式展示、审核待办联动、权限提示（对齐 DESIGN_SYSTEM） |

**工作量信号**（供评审）：6 阶段 ×（契约+实现+测试+文档），跨后端新增 1 个包、1 条 Router 族、1 个 MCP server、2 张新表；前端新增 1 个 feature；无新数据库、无新部署拓扑（复用现有 Worker/租约模式跑长任务）。

### 3.7 法律合规清单（落地执行项）

1. **数据**：简历处理以 PIPL 为基线——告知同意、最小必要；敏感信息单独同意；**自动筛选/录用必须保留人工复核与申诉机制**（PIPL 第 24 条 / GDPR Art.22，也是 DeepSeek 许可证硬要求）；委托处理（LLM API 等）签协议并监督；敏感/自动化/委托/跨境场景事前做影响评估并留存 ≥3 年；面向欧盟候选人时补 GDPR Art.6/9 与数据主体权利。
2. **数据获取**：岗位数据优先走官方 API / 客户自有数据；不批量爬取（反不正当竞争法、robots.txt 非授权、欧盟数据库指令）；如确有爬取需求，先取得书面授权并留存合规证据。
3. **模型**：默认 Qwen3（Apache-2.0，无 MAU 门槛）；用 DeepSeek 必须配 HITL（其许可禁止完全自动化决策）；使用 GLM-4 商业需登记并署 "Built with glm-4"；不使用/不微调分发 Llama 系与 Qwen2.5 系于 MAU 敏感场景；微调衍生模型遵守署名/前缀/同等限制条款。
4. **开源代码**：框架/组件只用 MIT/Apache-2.0/BSD；建立第三方许可清单（SBOM）；分发时附 LICENSE/NOTICE；规避 AGPL；不采用 Dify 类自定义协议。
5. **内容与知识产权**：知识库不存整段受版权文本，做结构化/摘要化/事实化；输出端过滤近似复制（RAG 版权风险见 2.3.3）；为候选人提供申诉与人工介入渠道。

### 3.8 风险与对策

| 风险 | 对策 |
|---|---|
| Agent 误调用写接口 | P0 起写工具全部经审核流 + HITL interrupt；权限裁剪工具集 |
| LLM 幻觉污染图谱/数据 | 只读为主；写入前结构化校验（复用 `JobExtractionResult` 类契约校验）；关键输出 LLM-as-a-judge 自检（注意 MT-Bench 的位置/冗长偏差） |
| 长上下文位置偏差 | 关键证据前置/后置排序（Lost in the Middle）；工具返回结果做摘要截断 |
| 框架升级/停更 | 工具层用 MCP 解耦，编排框架可替换；选型已规避维护中/归档框架 |
| 合规（数据/模型/版权） | 按 3.7 清单逐项落地，Agent 输出页展示"依据来源 + 人工复核入口" |
| 性能（长任务） | 复用租约/Outbox/Worker 模式，长任务异步化，不阻塞 API |

---

## 4. 参考来源（全部来源清单）

**开源框架 / 协议**
- LangGraph 仓库: https://github.com/langchain-ai/langgraph ；文档: https://docs.langchain.com/oss/python/langgraph/overview
- OpenAI Agents SDK: https://github.com/openai/openai-agents-python ；文档: https://openai.github.io/openai-agents-python/
- Pydantic AI: https://github.com/pydantic/pydantic-ai ；文档: https://ai.pydantic.dev/
- CrewAI: https://github.com/crewAIInc/crewAI ；文档: https://docs.crewai.com/
- AG2: https://github.com/ag2ai/ag2
- AutoGen: https://github.com/microsoft/autogen ；Microsoft Agent Framework: https://github.com/microsoft/agent-framework
- Semantic Kernel: https://github.com/microsoft/semantic-kernel
- MetaGPT: https://github.com/FoundationAgents/MetaGPT
- CAMEL: https://github.com/camel-ai/camel
- Dify: https://github.com/langgenius/dify ；LICENSE: https://raw.githubusercontent.com/langgenius/dify/main/LICENSE ；文档: https://docs.dify.ai/
- TaskWeaver: https://github.com/microsoft/TaskWeaver
- LlamaIndex: https://github.com/run-llama/llama_index
- Qwen-Agent: https://github.com/QwenLM/Qwen-Agent
- OpenAI Swarm: https://github.com/openai/swarm
- MCP: https://github.com/modelcontextprotocol/modelcontextprotocol ；参考 server: https://github.com/modelcontextprotocol/servers ；规范站: https://modelcontextprotocol.io/

**学术论文（arXiv）**
- ReAct: https://arxiv.org/abs/2210.03629 ；Reflexion: https://arxiv.org/abs/2303.11366 ；Tree of Thoughts: https://arxiv.org/abs/2305.10601 ；Toolformer: https://arxiv.org/abs/2302.04761 ；Self-Refine: https://arxiv.org/abs/2303.17651 ；Plan-and-Solve: https://arxiv.org/abs/2305.04091 ；AutoGen: https://arxiv.org/abs/2308.08155 （COLM 收录: https://openreview.net/forum?id=BAakY1hNKS ）；MetaGPT: https://arxiv.org/abs/2308.00352 ；CAMEL: https://arxiv.org/abs/2303.17760 ；TaskWeaver: https://arxiv.org/abs/2311.17541 ；GraphRAG: https://arxiv.org/abs/2404.16130 ；Lost in the Middle: https://arxiv.org/abs/2307.03172 ；AgentBench: https://arxiv.org/abs/2308.03688 ；MT-Bench: https://arxiv.org/abs/2306.05685 ；Tool Learning 综述: https://arxiv.org/abs/2304.08354

**RAG 与版权**
- CPR: Retrieval Augmented Generation for Copyright Protection: https://arxiv.org/abs/2403.18920
- External Data Extraction Attacks against RAG: https://arxiv.org/abs/2510.02964
- Mask-based Membership Inference Attacks for RAG: https://arxiv.org/abs/2410.20142

**许可证与法规**
- choosealicense: MIT https://choosealicense.com/licenses/mit/ ；Apache-2.0 https://choosealicense.com/licenses/apache-2.0/ ；BSD-3 https://choosealicense.com/licenses/bsd-3-clause/ ；AGPL https://choosealicense.com/licenses/agpl-3.0/
- FSF Why the Affero GPL: https://www.gnu.org/licenses/why-affero-gpl.html
- DeepSeek-V3: 仓库 https://github.com/deepseek-ai/DeepSeek-V3 ；LICENSE-MODEL https://raw.githubusercontent.com/deepseek-ai/DeepSeek-V3/main/LICENSE-MODEL
- Qwen3: https://github.com/QwenLM/Qwen3 ；Qwen2.5-72B LICENSE: https://huggingface.co/Qwen/Qwen2.5-72B-Instruct/blob/main/LICENSE
- Llama 3.1 LICENSE: https://raw.githubusercontent.com/meta-llama/llama-models/main/models/llama3_1/LICENSE ；Llama 许可证页: https://ai.meta.com/llama/license/
- GLM-4: 仓库 https://github.com/THUDM/GLM-4 ；权重 LICENSE: https://huggingface.co/zai-org/glm-4-9b-chat/blob/main/LICENSE
- PIPL（gov.cn 官方全文）: https://www.gov.cn/xinwen/2021-08/20/content_5632486.htm
- GDPR: Art.5 https://gdpr-info.eu/art-5-gdpr/ ；Art.6 https://gdpr-info.eu/art-6-gdpr/ ；Art.9 https://gdpr-info.eu/art-9-gdpr/ ；Art.22 https://gdpr-info.eu/art-22-gdpr/
- RFC 9309 Robots Exclusion Protocol: https://www.rfc-editor.org/rfc/rfc9309
- 反不正当竞争法（2019 修正，北京证监局转载）: http://www.csrc.gov.cn/beijing/c105536/c7431842/content.shtml
- 欧盟数据库指令 96/9/EC: https://eur-lex.europa.eu/eli/dir/1996/9/oj
- MCP LICENSE: https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/LICENSE

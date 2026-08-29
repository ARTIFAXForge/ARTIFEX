# 既有岗位能力演化 v3：开发者生态优先的效果迭代与验收报告

> 历史执行日期：2026-08-25
> 分支：`feature/job-capability-evolution`  
> 当时算法：`capability-evolution/3.1`
> 主题与来源策略：`ecosystem-topics/1.1` / `ecosystem-sources/1.2`  
> 数据库迁移：`20260825_0067`  
> 结论边界：真实公开源扫描、隔离 PostgreSQL、共享开发 PostgreSQL、确定性回放、Fake LLM
> 契约测试和真实 `qwen3.8-27b` 审核均已执行；共享开发库的 `JOB-000225 / Java开发工程师`
> 已通过新增的 LLM 直接优化接口从 v1 发布到 v3。既有 RoleCapabilityProfile 人工审批接口没有被
> 调用，未部署生产环境，也没有把回放夹具冒充真实市场标注。

> **当前实现核对（2026-08-28，`origin/main@6ae554d`）**：主线算法已经升级为
> `capability-evolution/3.2`，成熟热点可通过已审核岗位族关系迁移，不要求旧岗位文本先命中热点关键词；
> 当前岗位更新主入口仍为 `optimizeAndPublishJob`，Prompt 已到 `job-optimization/1.3.0`，成功后直接发布
> 不可变 `JobVersion`，响应固定 `human_review_required=false`。旧
> `analyze/latest/profile/approve` 只保留为独立 RoleCapability 分析兼容链，不是用户发布岗位的必经流程。
> 本报告的扫描 ID、岗位版本、Token、耗时和数据库计数仍是 2026-08-25 历史实测，不因代码升级而改写。
> 当前总览见 `docs/evaluation/current-implementation-status.md`。

## 1. 2026-08-25 执行结论

旧链路既把 JD 当成趋势的主要触发器，也把 `30 / 5 / 2` 写成一票否决。当时的 v3.1 已从 JD 主链删除
JD 数量、企业数和来源数硬门禁，并将主链改为：

```text
一次全局多源扫描
  -> 原始 Evidence 与响应缓存
  -> 产品/项目归一、转载与同实体去重
  -> 周/月/季度 Trend Topic 与生命周期
  -> 基于岗位场景的候选岗位召回
  -> Role Relation + Usage Scenario + Responsibility
  -> 稳定 Capability + 变更类型
  -> JD 作为滞后确认信号
  -> 可选的有界 LLM 否决复核
  -> 候选审查
  -> 不可变 RoleCapabilityProfileVersion
```

效果层面的关键变化：

- JD 的有效样本、企业数和来源数只进入诊断与连续置信度，不再决定 readiness 或 publishable；
- 单企业集中度仍连续降低岗位支持强度，但不存在 `企业数 < N` 的二元拒绝；
- 热门项目先归一到稳定能力，再经过岗位场景映射；不会执行“repo 热 -> 所有岗位加技能”；
- 同一项目跨 GitHub/HN/社区转载只形成一个独立事件；同一框架的多个 npm 插件也按框架别名
  聚成一个事件；
- 正式能力与趋势检测分层。`emerging/rising/established/declining/obsolete` 不会直接等同于
  `ADD/REMOVE`；
- 默认抓取掘金、CSDN、博客园、V2EX 和 Homebrew 国内镜像，不依赖 GitHub、Hacker News 等
  海外站点；清华 Homebrew 镜像异常时，只在南京大学、阿里云和腾讯云国内镜像之间切换；
- 历史隔离库 Top-30 快照只有 13 条匹配证据和 6 个主题，对 10 类岗位全部弃权；随后共享开发库
  9 源手动 Top-50 和 6 源实际定时 Top-50 均得到 22 条匹配证据和 7 个主题，结合真实 JD 原文后，
  后端开发与大模型 Infra 两个岗位均获得真实 LLM `SUPPORT`，在当时的兼容分析链中形成同一个
  `needs_review` 能力候选；它不是当前岗位库的发布待办；
- 该次国内五源真实定时扫描得到 211 条原始证据、21 条匹配证据和 7 个主题，AI Coding 主题获得
  五个来源共同佐证，状态为 `established`、confidence 为 `0.897565`。

## 2. 旧实现的实际瓶颈

v2 历史实现的入口位于 `backend/src/artifex/evolution/capability_engine.py`，当时默认配置包含每窗口
有效样本 30、企业 5、来源 2。v3.1 当时已删除这些配置项和对应 reason code。历史服务曾把
这套门禁当成整个分析的 readiness：

1. 新技术尚未进入足够 JD 时，候选阶段就被截断；
2. Web 补齐仍然搜索 JD，只能扩充同一种滞后证据；
3. 每个岗位单独补齐，无法复用全球技术趋势；
4. 产品名和泛化热词很容易污染能力粒度；
5. 原链路没有跨开发者生态的周/月/季度历史快照，也不能可靠表达从新兴到淘汰的状态变化。

旧版确定性回放本身并非一无是处。原工具
`backend/tools/evaluate_role_capability_engine.py` 的 8 个 JD 充分样例全部通过，泛化词误晋升率和
父岗位污染率均为 0；1,000 条和 10,000 条样本分别约 29.957 ms、249.336 ms。问题是这些样例
都假设已经有足够 JD，无法检验 `JD_LAG`。

## 3. 实际实现

### 3.1 数据契约与来源层

`backend/src/artifex/evolution/ecosystem_schema.py` 定义了全局证据、去重事件、趋势主题、岗位影响和
来源结果。每条 Evidence 保留：

```text
source_type / source_role / source_item_id / url / canonical_url
title / raw_text / published_at / collected_at / time_window / rank
metrics / canonical_entity / entity_type / tags / language / source_weight
content_digest / evidence_id
```

`evidence_id` 是内容寻址标识；URL 去除跟踪参数。搜索摘要只作为来源返回的原始文本保存，不被
伪装成页面全文或生产采用证明。

`backend/src/artifex/evolution/ecosystem_sources.py` 提供统一适配器和并发上限。默认配置抓取掘金、
CSDN、博客园、V2EX 和 Homebrew 国内镜像 5 个生态；原有 GitHub、Hugging Face、Hacker News、
Stack Overflow、DEV Community、GitLab、Lobsters、npm、crates.io 9 个海外来源仍可显式启用，
Gitee、Reddit、PyPI 仍标记为实验源，合计 17 个适配器。来源组合由环境变量配置，所有 Workspace 和
岗位复用同一个主题池，不会执行 `岗位 x 技能 x 来源` 搜索。

### 3.2 主题归一与防污染

`backend/src/artifex/evolution/ecosystem_topics.py` 是版本化的主题与岗位场景注册表。示例：

```text
vLLM / SGLang / TensorRT-LLM / TGI
  -> LLM Inference Infrastructure
  -> AI Engineer: LLM 推理优化 (DIRECT)
  -> MLOps: 模型服务与推理运维 (DIRECT)
  -> DevOps: AI 工作负载部署与运维 (INFRASTRUCTURE)
  -> Backend: LLM 服务集成 (ADJACENT，需更强状态与 JD 确认)
  -> Frontend: 无召回
```

当前注册表覆盖推理基础设施、Agent 互操作、RAG、平台工程、可观测性、现代数据处理、软件供应链
安全、Rust 系统工程、Edge AI、前端架构和 AI 编码工具。映射输出的是稳定 Capability，不是
“必须掌握某个当周热门产品”。

实际坏案例促成了三项系统性约束：

- ASCII 别名按词边界/短语匹配；`edge ai` 不再跨 `knowledge AI` 的词边界命中，`otel` 也不再
  跨 `no telemetry` 命中；
- Hugging Face 模型兼容标签、npm/PyPI 框架兼容标签、crates.io 的通用 Rust/Cargo 描述必须在
  artifact 身份中出现目标别名，才算对应主题；
- Homebrew 仅当 Formula 自身名称命中 AI 编码工具别名时进入该主题；真实热榜中的
  `anomalyco/tap/opencode` 会命中，但普通依赖描述中提及 OpenCode 不算独立趋势；
- 同一框架的多个包按匹配别名聚成一个事件，防止五个 Vite 插件被计成五项独立的前端架构采用。

### 3.3 去重、时间与生命周期

`backend/src/artifex/evolution/ecosystem_engine.py` 先按 canonical entity、URL、标题相似度、时间和
框架别名形成独立事件，再计算 7/30/90 天衰减信号。多个来源转载同一个 repo 只增加有限的
corroboration，不增加独立事件数。

状态定义：

| 状态 | 含义 | 正式候选策略 |
| --- | --- | --- |
| `emerging` | 有信号但持久性/交叉验证不足 | 只观察 |
| `rising` | 月/季度、多实体、多来源角色持续增长 | 允许满足岗位规则的候选进入审查 |
| `established` | 跨季度、跨实体、含实践来源 | 稳定能力可发布；工具仍需额外 JD 证明 |
| `declining` | 已建立主题连续衰减 | 只对历史已存在能力提出 `DOWNGRADE` |
| `obsolete` | 第二个连续安静周期 | 只对历史已存在能力提出 `REMOVE` |

一个已建立主题在一次完整安静扫描后变为 `declining`，第二次才变为 `obsolete`。如果它依赖的
来源本轮失败，状态冻结并加入 `source_coverage_incomplete`，不会把抓取故障当成市场衰退。

支持的变更类型为 `ADD / UPGRADE / DOWNGRADE / REPLACE / REMOVE / MERGE / SPLIT`。例如现代数据
处理主题可以把历史 `cap_hadoop_mapreduce_operation` 表达为 `REPLACE`，而不是只追加一个新工具。

### 3.4 Hybrid Decision 与 JD 的新角色

`backend/src/artifex/evolution/hybrid_engine.py` 合并旧 JD 分析和全局主题信号：

- JD-derived item 仍遵守 cohort、去重、时间持续性、最小效应、FDR 和来源结构质量约束；没有
  共同历史 cohort 时，当前窗口内真实 JD Evidence 仍可作为生态候选的岗位确认，但不会伪造
  `jd_ready=true` 或可比较的 JD 市场趋势；
- JD 数量、独立企业数和来源数不再产生 reason code 或发布门禁，只作为原始诊断与平滑置信度信号；
- 6 条 JD、3 家企业、1 个来源可以提高置信度，但不会成为唯一事实源；
- `TOOL` 关系必须达到 `established` 且得到较强 JD 确认，才能成为正式能力；
- Backend 的 Rust、Frontend 的 Agent 交互等 `DOMAIN_DEPENDENCY/ADJACENT` 候选要求更高状态或
  JD 确认；
- 在兼容 RoleCapability 分析链中，画像发布仍经过原有人工审批，并复用
  `RoleCapabilityProfileVersion.previous_profile_version_id` 创建不可变新版本，不覆盖历史；
  当前正式岗位更新则走 3.7 节直接发布 `JobVersion` 的独立主流程。

### 3.5 有界 LLM，而非自由预测

`backend/src/artifex/evolution/ecosystem_reviewer.py` 实现可选的一岗一批复核：最多 12 个已经由规则
召回且已达到发布门槛的候选、30 条证据。LLM 只能对每个现有 `candidate_id` 返回
`SUPPORT/REFUTE/AMBIGUOUS`：

- 必须完整覆盖输入 candidate；
- SUPPORT 必须引用该 candidate 白名单中的真实 Evidence ID；
- 同时提供 Workspace 内真实 JD 提取证据原文，避免只给热榜文本导致岗位匹配被误判；
- 不能创造/替换 Capability、关系、生命周期、变更类型或统计值；
- 只能保留或否决，不能把 observation-only 候选晋升；
- 结果按输入摘要、Prompt 版本和模型写入 `ecosystem_semantic_cache`；
- Provider 不可用或审核器缺失时严格失败：接口返回 503，不保存未经 LLM 审核的演化结果，也不
  自动降级。

API 分析和 JD 补充任务完成后的重新分析共用同一个 APP-scope Reviewer，避免相同证据因入口不同而
采用不同发布策略。

默认 `ARTIFEX_ECOSYSTEM_TREND_SEMANTIC_REVIEW_ENABLED=true`，仍可由环境变量关闭。扫描阶段保持
确定性，不调用 LLM；只有已经达到规则发布条件的岗位候选才进入一岗一批复核，并复用语义缓存。
真实扫描阶段的 LLM 请求和 token 仍为 0；Fake Runtime 验证了 Evidence ID 白名单、一次批处理、缓存
命中、否决权和不可创造边界。共享开发库实际使用 Alibaba `qwen3.8-27b` 执行两次真实候选审核：
后端批次 2,377 输入 / 3,134 输出 token、48.060 秒；大模型 Infra 批次 1,796 输入 / 2,248 输出
token、32.556 秒。两次调用和结构化 `SUPPORT/AMBIGUOUS` 结果均写入语义审计缓存。

### 3.6 持久化、缓存、调度与 API

迁移 `database/postgres/migrations/versions/20260825_0067_add_ecosystem_trend_evidence.py` 新增：

| 表 | 作用 |
| --- | --- |
| `ecosystem_trend_scan_runs` | 每次扫描、来源结果、请求/缓存/LLM/阶段耗时、前序快照 |
| `ecosystem_trend_evidence` | 内容寻址的原始证据与原文 |
| `ecosystem_trend_scan_evidence` | 扫描到 Evidence 的审计边 |
| `ecosystem_trend_topic_snapshots` | 每轮 Topic 生命周期与完整 signal payload |
| `ecosystem_trend_topic_evidence` | Topic 到 Evidence 的可追溯边 |
| `ecosystem_source_response_cache` | 带 TTL 的 zlib HTTP 响应缓存 |
| `ecosystem_semantic_cache` | 版本化的有界 LLM 结果缓存与 token/延迟 |

`EcosystemTrendScanWorker` 代码默认关闭，当前开发环境已在 git 忽略的 `backend/.env` 中显式启用。
它不在岗位分析请求中抓榜，分析请求只读取 PostgreSQL 最近快照。当前实际配置为：

```text
ARTIFEX_LLM_EVOLUTION_CONTEXT_PROFILE=alibaba/qwen3.8-27b
ARTIFEX_ECOSYSTEM_TREND_SCANNER_ENABLED=true
ARTIFEX_ECOSYSTEM_TREND_SCAN_INTERVAL_HOURS=24
ARTIFEX_ECOSYSTEM_TREND_SCAN_SOURCES=juejin,csdn,cnblogs,v2ex,homebrew
ARTIFEX_ECOSYSTEM_TREND_HOMEBREW_API_BASE_URL=https://mirrors.tuna.tsinghua.edu.cn/homebrew-bottles/api
ARTIFEX_ECOSYSTEM_TREND_HOMEBREW_FALLBACK_API_BASE_URLS=https://mirrors.nju.edu.cn/homebrew-bottles/api,https://mirrors.aliyun.com/homebrew/homebrew-bottles/api,https://mirrors.cloud.tencent.com/homebrew-bottles/api
ARTIFEX_ECOSYSTEM_TREND_SCAN_MAX_ITEMS_PER_REQUEST=50
ARTIFEX_ECOSYSTEM_TREND_SEMANTIC_REVIEW_ENABLED=true
```

小时周期允许 `0.25..168`；来源为逗号分隔，可选择 17 个已实现适配器中的任意非空子集。Homebrew
主镜像和备用镜像均可配置，只接受不含凭据、query、fragment 的 HTTPS 基础 URL；未显式加入海外源时，
Homebrew 故障也不会自动连接 `formulae.brew.sh`。固定小时 bucket、来源集合、单源抓取深度、主题
版本、来源策略版本和 Homebrew 镜像配置共同生成确定性 `scan_run_id`，PostgreSQL
`ON CONFLICT DO NOTHING` 保证多进程及应用重启在同一周期只扫描一次；改变来源集合或抓取深度
以及 Homebrew 镜像或主题策略时会生成新的调度身份。实际隔离库验证第一次 claim 为 `true`、第二次为
`false`。

新增只读审计 API：

| API | 权限 | 返回 |
| --- | --- | --- |
| `GET /api/v1/ecosystem-trends/latest` | `CATALOG_READ` | 最近扫描、来源、性能、Topic、Evidence IDs |
| `GET /api/v1/ecosystem-trends/evidence/{evidence_id}` | `CATALOG_READ` | 原文、URL、时间、排名、指标、摘要哈希 |

静态 `contracts/api/openapi.yaml` 和 FastAPI runtime OpenAPI 已分别对齐验证。

### 3.7 自然语言岗位优化与直接发布

`POST /api/v1/jobs/{job_id}/evolution/optimize` 是当前岗位库的直接更新入口。调用方提交严格空对象和
`Idempotency-Key`；服务端根据当前岗位定义、职责、技能、相关生态主题与真实岗位证据自动构造有界优化方向，
配置的真实 LLM 返回新版本的完整岗位定义、职责、应用场景和技能集合。它不是原有
`approveJobEvolution` 的别名：旧审批只发布
`RoleCapabilityProfileVersion`，新接口复用 `ExtractionRevisionService` 的事实写入链，单事务完成：

```text
读取当前 JobVersion / ExtractionRevision / 最近生态 Topic
  -> 关闭只读事务
  -> 真实 LLM 生成完整候选
  -> 校验每个旧技能必须明确 retain 或 remove
  -> 解析现有 Skill/别名或生成稳定 Skill ID
  -> 锁定 Job 与抽取修订前置条件
  -> 创建不可变 ExtractionRevision + JobVersion
  -> 归档旧 published JobVersion
  -> 更新 Job.current_version / published_version
  -> 写入职责、场景、技能关系和 Outbox
  -> 直接 published，不进入人工审核
```

Prompt 位于 `backend/src/artifex/llm/prompts/job_optimization.py`，当前版本
`job-optimization/1.3.0`。输出是新版本的**完整技能集合**，不是增量建议；模型必须对每个当前技能
原名选择 `retain` 或放入 `removed_skills`，静默遗漏会触发一次结构化 LLM 修复，仍不合格则接口
返回 503。Provider 连接、超时或结构化输出失败时不生成 JobVersion，也没有规则模板、旧画像或
“AI 辅助软件开发”自动降级。

下节 Java v2/v3 的 Prompt `1.0.0` / `1.1.0`、输入输出 Token 和延迟是 2026-08-25 的历史实测，
用于证明直接发布链当时已经真实写入；不能把这些历史调用数据改标成当前 `1.3.0` 的重新验证结果。

真实环境发现 macOS 系统代理 `127.0.0.1:7897` 对阿里云模型主机发生 TLS 连接失败，而同一主机
直连正常。运行时新增 `ARTIFEX_LLM_TRUST_ENV_PROXY`；当前 git 忽略的 `.env` 设置为 `false`，
继续使用同一 `qwen3.8-27b`。该模型默认隐藏思考模式在 180 秒内没有返回，因此本同步结构化接口
显式关闭隐藏思考并限制 4,096 输出 token；模型、输入、完整技能决策和 fail-closed 约束均未降低。

### 3.8 Java 岗位真实 LLM 迭代与最终发布

目标岗位：`job_8eeb860dc92bfbdd2106f0bb3d69c459 / JOB-000225 / Java开发工程师`。

| 阶段 | JobVersion | Prompt | LLM | 输入/输出 token | 延迟 | 结果 |
| --- | --- | --- | --- | ---: | ---: | --- |
| v1 基线 | `jobv_7ac5235819754a2b81d9a7358dc7cf2c` | - | - | - | - | 19 技能、4 职责、0 场景 |
| 只读预演 | 未写入 | `1.0.0` | `qwen3.8-27b` | 2,842 / 2,928 | 48.255 s | 验证完整 AI/Agent 方案质量 |
| v2 直接发布 | `jobv_ed328cd42bd94158afc768fd1d7a5abe` | `1.0.0` | `qwen3.8-27b` | 2,842 / 3,027 | 47.778 s | 17 技能、6 职责、4 场景；Agent 仍只落到 MCP 技能层 |
| v3 直接发布 | `jobv_530f6fd53c4846b4babefc5789960c48` | `1.1.0` | `qwen3.8-27b` | 3,420 / 3,007 | 44.932 s | 19 技能、8 职责、4 场景；补齐 4 项独立 Agent 工程能力 |

v2 的定义和职责已经出现 Agent，但正式技能只有 “MCP 与工具调用协议”。这不足以表达状态、记忆、
规划、执行、恢复与评测，因而没有停止。Prompt 1.1 增加通用的“显式方向覆盖”约束后，v3 由 LLM
自主新增 `Agent 系统设计 / Agent 编排与执行 / Agent 状态与记忆管理 / Agent 容错与边界控制`，
同时保留 MCP 作为较低一层的互操作协议，并删除 IntelliJ IDEA 与 UML 两个低区分度技能。

最终 v3 完整技能表：

| 技能 | 必需性 | 权重 | 岗位职责/使用位置 |
| --- | --- | ---: | --- |
| Java | required | 0.95 | 实现后端服务与 Agent 核心逻辑 |
| Spring Boot | required | 0.90 | 企业级服务骨架、依赖注入与接口承载 |
| Spring AI | required | 0.90 | ChatClient、VectorStore 与 Java LLM 集成 |
| Agent 系统设计 | required | 0.90 | 状态机、记忆结构、规划策略与模块边界 |
| LangChain4j | required | 0.85 | Chain、Agent、Tool 和复杂工作流编排 |
| RAG 检索增强生成 | required | 0.85 | 文档处理、向量化、检索与上下文注入 |
| Agent 编排与执行 | required | 0.85 | ReAct/Plan-and-Execute、多步执行与工具序列 |
| 向量数据库与检索 | required | 0.80 | 向量索引、混合检索和查询优化 |
| Agent 状态与记忆管理 | required | 0.80 | 短期上下文与长期持久化记忆 |
| Agent 容错与边界控制 | required | 0.75 | 重试、降级、资源限制、权限沙箱与停止边界 |
| LLM 应用可观测性与评测 | required | 0.75 | Trace、Token/延迟/幻觉/成功率监控和 Eval |
| AI 安全与治理 | required | 0.70 | Prompt 注入防御、PII 保护、输出审核与合规 |
| MCP 与工具调用协议 | preferred | 0.70 | Agent 对接 API、数据库和内部服务的互操作层 |
| MySQL 数据库调优 | required | 0.70 | 事务数据、索引、慢查询和高并发优化 |
| Redis 缓存技术 | required | 0.65 | 会话状态、热点缓存、锁与响应缓存 |
| Kafka 消息中间件 | required | 0.60 | 异步任务、事件驱动与日志数据流 |
| 面向对象编程 | required | 0.60 | 可维护、可测试的 Agent 组件设计 |
| 沟通能力 | required | 0.60 | 与产品、业务和运维明确 AI 能力边界 |
| 团队协作能力 | required | 0.60 | 代码评审、知识共享和跨职能交付 |

v3 岗位职责：

1. 设计 Agent 核心引擎、状态管理、长短期记忆与上下文组装；
2. 实现 ReAct、Plan-and-Execute 等规划执行模式、步骤校验和异常分支；
3. 通过 Function Calling/MCP 编排 API、数据库和微服务工具；
4. 建立重试、降级、超时熔断、权限沙箱和停止边界；
5. 建设 Trace、日志、指标、Token/延迟/幻觉/任务成功率评测；
6. 构建 RAG 的分块、向量索引、混合检索与事实依据链；
7. 实施输入输出过滤、脱敏、Prompt 注入防御与合规校验；
8. 继续保障 MySQL、Redis、Kafka 等 Java 后端基础设施。

v3 应用场景：

1. 可检索文档并自主执行订单查询、退款等多步操作的企业客服 Agent；
2. 能生成/执行 SQL、处理异常、绘图并主动澄清的数据分析 Agent；
3. 能分析 CI/CD 与监控日志、建议补丁、失败时停止并转人工的运维诊断 Agent；
4. 在金融/医疗中执行 PII 脱敏、事实核查、权限验证和全链审计的高合规 Agent。

PostgreSQL 最终事实为 `current_version=published_version=3`，v1/v2 均为 `archived`，v3 为
`published`；当前抽取为 `exrev_b296756eac334efe9ed1ef0cb8f48cf1 / revision_no=3`。
`extraction.revision.changed` 与 `job.published` Outbox 均一次处理成功，图投影
`desired_revision_no=synced_revision_no=3` 且无错误。`job.quality.scoring.requested` 已入队，但独立的
Job Quality 模型 `stealth/ox-alpha` 遇到 OpenRouter 上游 429，当前仍在重试；这不影响 v3 版本和图
投影已经发布的事实，也不能把待完成质量分包装成已完成。

## 4. Web Sources：实际考察与保留决策

2026-08-25 首先用真实公开网络对原有 12 个适配器执行 Top-5 扩展扫描：33 个 HTTP 请求、109 条原始
证据、3 条匹配证据、2 个 Topic，耗时 9.209 秒。随后新增并真实验证 5 个面向中国网络的来源，适配器
总数增至 17 个。`topic_match_yield` 只是“当前小样本被主题注册表命中的比例”，不是人工标注 precision。

| 来源 | 实测状态 | 角色 | 默认保留 | 本轮观察 |
| --- | --- | --- | --- | --- |
| 掘金 | 成功 | practitioner adoption | 是 | AI、后端、前端公开热榜；3 请求、60 条真实证据 |
| CSDN | 成功 | practitioner adoption | 是 | AI、云原生 SSR 页面；2 请求、41 条；不依赖受 WAF 拦截的 JSON 接口 |
| 博客园 | 成功 | practitioner adoption | 是 | 官方公开 Atom/RSS 订阅；1 请求、20 条 |
| V2EX | 成功 | community discussion | 是 | programmer/openai/python/cloud 技术节点；4 请求、40 条 |
| Homebrew 国内镜像 | 成功 | package adoption | 是 | 清华为主，南大/阿里云/腾讯云备用；30 天真实安装次数、排名和占比 |
| GitHub Trending | 成功 | project discovery | 否，海外可选 | daily/weekly/monthly；Top-5 扩展扫描 15 条，2 条命中、1 个主题 |
| Hugging Face | 成功 | AI ecosystem | 否，海外可选 | models/spaces；兼容标签已禁止冒充推理平台采用 |
| Hacker News | 成功 | early discussion | 否，海外可选 | Show/Top；Top-30 全源上限 30，避免约 60 次 item 请求 |
| Stack Overflow | 成功 | usage confirmation | 否，海外可选 | 单次 90 天窗口；此前三并发触发真实 502/backoff |
| DEV Community | 成功 | practitioner adoption | 否，海外可选 | 7/30/90 天文章；适合实践和迁移讨论 |
| GitLab | 成功 | project discovery | 否，海外可选 | 7/30/90 天活跃项目，作为 GitHub 之外的项目发现 |
| Lobsters | 成功 | early discussion | 否，海外可选 | 技术讨论噪声较低，但当前规模小 |
| npm | 成功 | package adoption | 否，海外可选 | 下载/质量/更新时间；package alias 聚类抑制插件数量膨胀 |
| crates.io | 成功 | package adoption | 否，海外可选 | 下载/更新时间；仅身份命中 Rust topic，通用 Cargo 描述不计 |
| PyPI RSS | 成功 | release novelty | 否，实验源 | 本轮 5 条均未进入 Topic；发布新颖度不能证明采用，保持降权 |
| Gitee Explore | 失败 | regional discovery | 否，实验源 | 当前请求返回 HTTP 405；此前还观察到 WAF challenge |
| Reddit 技术社区 | 失败 | community discussion | 否，实验源 | 4 个 subreddit 匿名 JSON 均返回 HTTP 403 |

Product Hunt 需要认证 GraphQL token，本轮没有可用凭证，因此没有把“考虑过”写成“已接入/已测试”。
Docker Hub、CNCF、厂商博客也未在本轮实现。OSChina RSS 实测 403、SegmentFault Feed 为 410，
Gitee Explore 遇到 405/WAF，因此没有把这些无法稳定访问的来源作为默认生产源。默认生产源最终为
4 个中文开发者社区和 1 个国内 Homebrew 镜像，而不是保留海外依赖或不可用来源。

## 5. 真实公开源结果

### 5.1 历史隔离库 Top-30 快照

在隔离数据库 `artifex_ecosystem_test_0067`、最终别名与 HN 上限修复后：

| 指标 | 值 |
| --- | ---: |
| 默认来源 | 9，全部 succeeded |
| 原始 Evidence | 566（同小时热跑为 567，外部榜单会变化） |
| 匹配 Evidence | 13 |
| Topic | 6 |
| 逻辑 fetch | 52 |
| 实际网络请求 | 32（只冷却 HN，其余 20 命中缓存） |
| 总耗时 | 34.227 s |
| collection | 31.909 s |
| cache load/write | 1.236 s / 0.169 s |
| trend processing | 0.226 s |
| persistence | 0.686 s |
| LLM 请求/token | 0 / 0 |

最终主题：

| Topic | 状态 | confidence | 证据数 | 角色发布结果 |
| --- | --- | ---: | ---: | --- |
| Agent Interoperability | emerging | 0.443 | 2 | 全部只观察 |
| AI Coding Workflows | rising | 0.760 | 4 | `TOOL + JD confirmation low`，不发布 |
| Frontend Application Architecture | emerging | 0.458 | 4 | Vite packages 已按别名去重，不发布 |
| LLM Inference Infrastructure | emerging | 0.186 | 1 | 独立交叉来源不足，不发布 |
| Modern Observability | emerging | 0.247 | 1 | 实践/交叉来源不足，不发布 |
| Platform Engineering | emerging | 0.151 | 1 | 独立交叉来源不足，不发布 |

对 Backend、Frontend、DevOps、MLOps、AI、Data Engineer、Data Analyst、Cybersecurity、Embedded、
Cloud Architect 十类岗位运行影响评估，正式 `publishable_count=0`。系统没有为了展示正例而降低阈值。

### 5.2 历史隔离库缓存与性能

同一快照全缓存运行：52/52 命中、0 网络请求，总耗时 2.755 秒；阶段耗时约为 cache load
1.605 s、collection 0.199 s、trend 0.227 s、persistence 0.723 s。

隔离库实测 94 个有效响应缓存解压后 2,780,331 bytes，数据库 zlib 存储 323,129 bytes，压缩比
0.1162。Evidence 用 bulk upsert，Topic 和关联边也批量写入；网络阶段不持有数据库事务。

HN 修复前一次部分冷缓存 Top-30 是 79 个逻辑 fetch、61 个网络请求、61.449 秒，其中 HN 单源
59 请求耗时 58.906 秒。修复后是 52 个 fetch、32 个网络请求、34.227 秒；总耗时下降约 44.3%，
且每次来源输出真正遵守 Top-30 总量上限。

API 从真实隔离库回读最近 6 个 Topic 和原始 `raw_text`；调度 claim 首次成功、重复失败。此前快照
累计验证过 701 个去重 Evidence、2,221 条 scan-evidence 边和 96 条响应缓存，证明重复扫描复用
Evidence，而不是每轮复制原文。

### 5.3 共享开发库与真实 LLM 验证

共享开发 PostgreSQL 在该次实验时位于迁移 head `20260825_0067`。首先实际运行
`tools/run_ecosystem_trend_scan.py --max-items 50 --source-concurrency 4`，产生 9 源手动扫描
`ecoscan_1c2f9c608f19492080613664`；随后真实运行中的 `uvicorn` 服务按 `.env` 配置自动完成 6 源
定时扫描 `ecoscan_sched_f90716ad5d3d59fbeb2743d0`：

| 指标 | 9 源手动 Top-50 | 6 源定时 Top-50 |
| --- | ---: | ---: |
| 原始公开 Evidence | 888 | 652 |
| 命中主题 Evidence | 22 | 22 |
| Trend Topic | 7 | 7 |
| 实际网络请求 | 72 | 6 |
| HTTP 缓存命中 | — | 9 |
| 总耗时 | 55.987 秒 | 5.127 秒 |
| 扫描阶段 LLM 请求 | 0 | 0 |

真实后台初次启动时还暴露了一个回归：旧默认 Top-30 只保留 412 条原始证据、13 条匹配证据和
6 个主题，使 AI Coding 从 `established` 变为 `rising`，两个岗位重新 `blocked`。修复后将
Settings、`.env` 和 `.env.example` 的单源深度统一为 50，并把抓取深度纳入调度身份，使同一周期
配置改变时立即重新扫描。当前 6 源定时快照的 AI Coding Topic 为 `established`，confidence
`0.841423`，覆盖 GitHub、npm 和 DEV Community 三类真实来源及六个独立事件，其中包含
`openai/codex`、Claude Agent SDK 和编码代理实践内容。

直接访问真实运行中的 `http://127.0.0.1:8000` 服务，调用
`POST /api/v1/jobs/{job_id}/evolution/analyze` 并读取持久化
`GET /api/v1/jobs/{job_id}/evolution/latest`：

| 岗位 | 真实 JD 确认证据 | LLM 判断 | LLM confidence | 规则 confidence | 状态 |
| --- | --- | --- | ---: | ---: | --- |
| 后端开发工程师 | “有大型后端项目AI-Coding提效经验的优先” | `SUPPORT` | 0.66 | 0.772207 | 历史兼容分析候选 `needs_review`，未写岗位版本 |
| 大模型 Infra 工程师 | “能主动用 coding agents 提升开发效率。” | `SUPPORT` | 0.78 | 0.772207 | 历史兼容分析候选 `needs_review`，未写岗位版本 |
| 后端服务可观测性 | 无对应 JD；生态证据偏 AI 产品调试 | `AMBIGUOUS` | 0.55 | 0.665100 | 不可发布 |

两条通过项都是 `derived_capability=cap_ai_assisted_development`，展示名称“AI 辅助软件开发”，
责任为“安全使用并验证 AI 生成的代码和操作建议”，场景为“使用 AI 编码工具辅助实现、测试和诊断，
同时保留人工验证”。每个岗位都只有 1 条相关 JD / 1 个来源 / 0 个已知企业；这些数字现在只影响
连续置信度，不会触发硬性拒绝。两个岗位均保持 `jd_ready=false`、`ecosystem_ready=true`，不存在
伪造的历史 JD 显著性。

真实 LLM 使用 `ecosystem-impact/1.1.0`，并同时接收岗位内 JD Evidence 原文及生态证据白名单。
后端首次审核 48.060 秒，大模型 Infra 首次审核 32.556 秒；复跑四次真实 API 的耗时分别为
`0.947 / 0.783 / 0.841 / 0.888` 秒。每个岗位两次复跑返回相同 `evolution_id`，语义结果命中缓存，
全程复用手动扫描快照。切换到实际后台定时快照后，真实 HTTP 请求又分别以 `0.921 / 0.930` 秒返回
真实 LLM `SUPPORT`，两次岗位分析均复用 `ecoscan_sched_f90716ad5d3d59fbeb2743d0`，没有为岗位
重新抓榜或重新调用已缓存的 LLM。

共享开发库在仅执行生态候选分析时为 `jobs=136`、`job_versions=139`、
`job_version_skills=1,996`、`role_capability_profile_versions=0`；该阶段的写入仅限公开生态快照、
语义审核缓存及待审岗位分析，没有创建正式画像或覆盖 JobVersion。随后 3.8 节单独执行了用户明确
授权的 Java 岗位直接优化，新增 v2/v3 两个不可变版本。最终实时计数为 `jobs=136`、
`job_versions=141`、`job_version_skills=2,032`、`skills=1,309`、
`role_capability_profile_versions=0`；版本增长只来自该岗位的两次可追溯发布。

### 5.4 兼容分析候选的推荐画像（未发布）

以下“推荐画像”表示原始岗位 Skill 与真实 LLM `SUPPORT` 的兼容分析候选合并展示，不表示
已经执行旧画像审批或写入正式 `job_version_skills`，更不构成当前岗位库中的人工发布待办。

#### 后端开发工程师：16 项原始 Skill + 1 项待审派生能力

- 必备 Skill：Go开发、MySQL数据库设计与调优、Elasticsearch应用、Kafka应用、Redis应用、
  性能分析与优化、系统架构设计、Python开发、学习能力、沟通能力、逻辑思维、时间管理能力。
- 优先 Skill：AI算法、AI辅助编程、C/C++开发、Java开发。
- LLM 审核新增能力：AI 辅助软件开发；保留原有“AI辅助编程” Skill，不合并、覆盖或自动升级。
- 职责：负责业务系统相关功能迭代升级；负责相关模块性能分析及改进，保证系统性能和稳定性；
  持续改进软件系统架构、核心算法或核心技术，保证系统高性能、高可用性和高可扩展性；新技术预研，
  协助完成方案选型和设计；安全使用并验证 AI 生成的代码和操作建议。
- 应用场景：B站增值、营收、活动玩法方向的核心功能研发；使用 AI 编码工具辅助实现、测试和诊断，
  同时保留人工验证。

#### 大模型 Infra 工程师：30 项原始 Skill + 1 项待审派生能力

- 必备 Skill：Python、C++、Docker、GPU性能优化、Kubernetes、Linux、分布式训练、模型推理服务、
  Go、NCCL、Ray、Slurm、Grafana、Kafka、Prometheus、Spark、对象存储、并行文件系统(PFS)、
  coding agents工具使用。
- 优先 Skill：CUDA、DeepSpeed、FSDP、Megatron、TensorRT-LLM、Triton、vLLM、异构GPU资源管理、
  AI agent应用、GPUDirect、RDMA网络。
- LLM 审核新增能力：AI 辅助软件开发；保留原有“coding agents工具使用” Skill。
- 职责：建设支撑视频大模型的数据、训练、推理、评测和实验平台，包括 GPU 作业调度、分布式训练、
  模型 serving、多模态数据管线、实验管理、可观测性、成本分析、自动报告和 agent-native research
  tooling；独立负责数据加载、任务调度、实验系统或推理服务等平台模块；安全使用并验证 AI 生成的
  代码和操作建议。
- 应用场景：原岗位 `job_scenarios` 没有已保存场景；可根据现有真实职责归纳为视频大模型训练/推理
  平台建设、GPU 调度与分布式训练、模型 serving 和实验平台研发；真实 LLM 直接审核通过的新增场景是
  “使用 AI 编码工具辅助实现、测试和诊断，同时保留人工验证”。

真实 Java 和运维研发（DevOps）岗位的可观测性候选分别被 LLM `REFUTE` / `AMBIGUOUS`，因此不计为
审核通过能力；Frontend、Data Engineer 与 Security 岗位没有可发布且经 LLM `SUPPORT` 的新增能力，
不把未经审核的观察候选包装成优化结果。

### 5.5 中国大陆来源与 Homebrew 镜像容灾实测

运行中的 `uvicorn` 服务读取当前 `backend/.env`，自动完成国内五源定时扫描
`ecoscan_sched_a4bca54a4f69af707a2c3b11`。该快照使用 `ecosystem-topics/1.1` 与
`ecosystem-sources/1.2`，五个来源均为 `succeeded`：

| 来源 | 实际请求数 | Evidence | 观测内容 |
| --- | ---: | ---: | --- |
| 掘金 | 3 | 60 | AI、后端和前端三个分类的公开热榜 |
| CSDN | 2 | 41 | AI 与云原生公开文章及正文摘要 |
| 博客园 | 1 | 20 | 官方首页订阅中的技术文章 |
| V2EX | 4 | 40 | programmer/openai/python/cloud 四个技术节点 |
| Homebrew | 1 | 50 | 30 天安装榜、真实 Formula 排名、安装次数与占比 |

汇总为 211 条公开 Evidence、21 条匹配证据和 7 个 Topic；总耗时 3.284 秒，10 个 HTTP 缓存命中，
1 次实际网络请求，LLM 请求和 token 均为 0。手动再次执行生产扫描工具得到独立快照
`ecoscan_f03541006aa34b5bb8aba6ab`，同样为 211 / 21 / 7，11/11 请求命中缓存、0 次网络访问，
耗时 3.764 秒。两个快照均已从真实 API 和 PostgreSQL 回读，不是 Fake Fetcher 结果。

第一次接入还暴露了真实坏案例：CSDN 一次返回 HTTP 521，清华 Homebrew 镜像一次返回 HTTP 403，
导致最早的 `ecoscan_sched_5503c6d082a629f1f2f62803` 为 `partial`。接入国内镜像容灾后，
`ecoscan_sched_332e1f86cd6b16db08c94ab4` 在清华再次失败时，真实切换到
`https://mirrors.nju.edu.cn/homebrew-bottles/api`；Homebrew 来源最终为 `succeeded`，2 次请求采集
50 条证据，`source_results.notice` 明确保留主镜像不可用和备用镜像 URL。故障切换范围只有环境变量
配置的国内 HTTPS 镜像，不会偷偷切回境外 Homebrew 官方域名。

实际 Formula `anomalyco/tap/opencode` 位于 30 天榜单第 46 名，安装次数 **88,314**，占总安装
**0.41%**。旧 `ecosystem-topics/1.0` 没有 OpenCode 别名，五源只命中 18 条证据；补齐别名并要求
Homebrew Formula 身份本身命中后，`ecosystem-topics/1.1` 命中 21 条。`ai_coding_workflows`
现在同时包含 `cnblogs/csdn/homebrew/juejin/v2ex` 五类真实来源，状态为 `established`，定时扫描
confidence 为 `0.897565`、手动热缓存扫描为 `0.897559`；不会把仅在描述中提及 OpenCode 的普通
Formula 当成 AI 编码工具采用证据。

本次验证是在本地真实服务直接访问中国公开端点，并写入现有远程开发 PostgreSQL；没有取得目标服务器
SSH 登录权限，因此未从生产部署主机本身逐一验证出站连通性，也未部署服务。扫描前后业务事实保持
`jobs=136`、`job_versions=141`、`job_version_skills=2032`、
`role_capability_profile_versions=0`，没有因为新增来源而发布新岗位版本、变更技能或触发新的 LLM
审核。

## 6. Old vs New：可重复效果回放

工具：`backend/tools/evaluate_hybrid_capability_evolution.py --repeats 20`。

这是明确标注的 curated deterministic replay，用于验证控制逻辑，不是现实市场 ground truth。
它包含 10 类岗位、9 个强趋势主题、36 条主题证据和 1 条短期 UI 库噪声；20 次平均端到端
14.451 ms（min 14.107 ms，max 16.745 ms），Web/LLM 请求均为 0。

| 指标 | JD-only count-free | Hybrid ecosystem-first |
| --- | ---: | ---: |
| 发布能力数 | 0 | 19 |
| 预期集合命中 | 0/19 | 19/19 |
| 明确禁止的误关联 | 0 | 0/8 |
| MLOps 6 JD / 3 企业 / 1 来源 | `ready=true`，无 JD-only 发布项 | `cap_model_serving_operations` 可发布 |

这里的 19/19 是回放 acceptance contract，不能解释为真实市场 precision=100%。它证明代码能在
给定多源证据下召回岗位相关能力，同时证明 6/3/1 不再被计数门禁拦截，并仍阻止指定负例。
表中的 OLD 指该次实验时 `job-evolution/1.3` / `capability-evolution/3.1` 的 count-free JD-only 输出，
不是已删除的历史 30/5/2 门禁实现；两侧差异来自证据体系，而不是故意让旧侧被数量门槛卡住。

主要岗位输出：

| 岗位 | 生态趋势 | OLD | NEW | 判断 |
| --- | --- | --- | --- | --- |
| MLOps | vLLM/SGLang/TensorRT-LLM/TGI | JD-only 无显著发布项 | 模型服务与推理运维 | 合理，JD 是加分项而非否决项 |
| DevOps | inference infrastructure | 无变化 | AI 工作负载部署与运维 | 没有加入 Prompt/训练/Transformer |
| Backend | MCP/LangGraph/A2A | 无变化 | Agent 工具与服务集成 | 有场景、鉴权/幂等/审计职责 |
| Frontend | inference infrastructure | 无变化 | 无变化 | 未被 AI 热度污染 |
| Frontend | 多框架持续架构信号 | 无变化 | 现代前端应用架构 | 输出稳定能力而非某个 UI 库 |
| Data Engineer | RAG + modern data | 无变化 | Embedding 数据管线、现代数据处理 | 与数据生产职责直接相关 |
| Cybersecurity | Sigstore/SLSA/SBOM | 无变化 | 软件供应链安全 | 由安全职责映射，不是工具直加 |
| Embedded | Rust + Edge AI | 无变化 | 嵌入式 Rust、边缘 AI 部署 | 与设备约束场景一致 |
| Backend | Rust 热度 | 无变化 | 只观察，不发布 | 缺少岗位场景/JD 确认 |
| 多开发岗 | AI coding products | 无变化 | 只观察，不发布 | TOOL 不自动成为正式能力 |

## 7. Temporal Backtest

同一工具包含时间回放：

| 时间点 | 可见证据 | 状态/输出 |
| --- | --- | --- |
| 2024-08-25 | 单实体、单来源推理项目 | `emerging`，不发布 |
| 2025-08-25 | 四实体、四来源角色、跨月/季度 | `established`，MLOps 可发布；JD=0 |
| 2026-08-25 | 再出现 6 JD / 3 企业 / 1 来源 | 仍可发布，confidence 0.714929 -> 0.798002 |
| 第一次完整安静扫描 | 无新证据且来源正常 | `declining` |
| 第二次完整安静扫描 | 再次无证据 | `obsolete` |

夹具内生态发现比 JD 确认早 365 天。这是状态机的 lead-time 验证，不是基于真实 2024—2026
历史语料算出的市场提前量；真实历史回测仍是剩余工作。

## 8. Bad Cases 与迭代记录

| Error Taxonomy | 实际坏结果 | 根因 | 修改后 |
| --- | --- | --- | --- |
| SOURCE_FETCH_CONFIGURATION | 最初 9 源全部被 Fake-IP/SSRF 防护拦截 | 工具直接构造 WebSearchService，未走 Settings builder | 改用 `build_web_search_service(Settings())`，默认 9 源全部成功 |
| SOURCE_THROTTLE | Stack Overflow 三并发出现 400/502/backoff | 把三个窗口当成三个 API 请求 | 单次 90 天请求，事件时间再切 7/30/90 |
| TOOL_OVERFITTING | HF GGUF model 的 llama.cpp/Ollama 标签被当成推理平台采用 | 兼容标签与 artifact 身份未分离 | HF 必须在 model/space 身份命中产品别名 |
| TOOL_OVERFITTING | 普通 repo “built with Claude Code”进入 AI Coding | 描述提及产品即算独立采用 | GitHub/GitLab/Gitee 必须在 repo 身份命中 |
| REGIONAL_NETWORK | 国内服务器默认组合依赖 GitHub/HN 等海外站点 | 旧默认源按海外开发者生态设计 | 默认改为掘金/CSDN/博客园/V2EX/Homebrew 国内镜像，海外源显式启用 |
| SOURCE_MIRROR_FAILURE | 清华 Homebrew 镜像真实返回 HTTP 403，首轮扫描 partial | 单镜像被限流或区域策略拦截 | 真实自动切换南大镜像，阿里云/腾讯云继续备用，不连接境外域名 |
| TAXONOMY_GAP | Homebrew 第 46 名 OpenCode 共 88,314 次安装但未进入 AI Coding | 旧主题缺失 OpenCode 别名 | 增加 Formula 身份别名及负例，匹配证据从 18 增至 21 |
| TREND_NOISE | `AI and Chauffeur Knowledge` 被识别为 Edge AI | compact substring 跨 `knowledge AI` 词边界 | ASCII 别名改为带边界的词/短语匹配，伪 Topic 消失 |
| TREND_NOISE | “no telemetry”被 `otel` 命中 | compact substring 跨词匹配 | 同上，OpenLogi 伪 observability 证据移除 |
| SOURCE_DUPLICATION | 多个 Vite plugin 被计成多个前端架构事件 | package 名称直接作为独立实体 | npm/PyPI 身份门禁 + matched alias event key；状态从 rising 降到 emerging |
| WRONG_GRANULARITY | 通用 `cc` crate 因描述含 Rust/Cargo成为 Rust 趋势 | 每个 crates 元数据天然含 Rust/Cargo | crates 仅允许包身份命中；伪 Rust Topic 消失 |
| SHORT_TERM_HYPE | 单项目跨来源可能看起来像多个信号 | 来源计数等同独立事件 | canonical entity/URL/标题/时间事件聚类；一个项目仍是一个事件 |
| FALSE_DECLINE | 已建立 Topic 本轮消失后无法降级，或来源失败被误当下降 | 没有跨快照状态与可用性语义 | 两次安静扫描才 obsolete；失败来源冻结状态 |
| PERFORMANCE | HN Top-30 产生约 60 个 item 请求 | max_items 被错误应用到每个 feed | 全 HN 总量最多 30；冷耗时 61.449s -> 34.227s |
| CACHE_MISS | 同一窗口 URL 时间戳变化导致缓存键漂移 | 请求边界精确到当前秒 | Stack/GitLab 时间边界固定到小时 |
| PERSISTENCE_LATENCY | 全缓存仍慢、响应体占用大 | 逐行 upsert + 原文 bytes | zlib + 预加载 + bulk upsert；Top-30 全缓存 2.755s |
| TEST_HARNESS | 新 async source 测试依赖未安装 pytest-asyncio | 测试环境假设错误 | 使用 `asyncio.run`，不引入新测试依赖 |

## 9. Neo4j 决策

本轮没有强行把 Neo4j 放进核心读写链。原因不是忽略图谱，而是当前需要的
`Topic -> RoleFamily -> Scenario -> Responsibility -> Capability` 是小而版本化的政策注册表，
规则查询为 O(topics)，PostgreSQL 才是 Evidence、快照和正式画像的事实源。此时再建立 Neo4j 双写会
增加 Outbox、投影一致性和回放成本，却没有消费者证明效果提升。

未来当 Topic/Tool/Scenario 关系需要运营人员在线编辑、规模超过静态注册表，或候选召回需要多跳探索时，
可以把 PostgreSQL 快照幂等投影为图；在 projector、版本和一致性测试落地前不把“写了图节点”包装成
效果完成。

## 10. 验证命令与状态

核心可重复命令：

```bash
cd backend
uv run python tools/evaluate_hybrid_capability_evolution.py --repeats 20
uv run python tools/evaluate_ecosystem_trends.py --max-items 5
uv run python tools/run_ecosystem_trend_scan.py --max-items 50 --source-concurrency 4
ARTIFEX_POSTGRES_DB=artifex_ecosystem_test_0067 \
  uv run python tools/run_ecosystem_trend_scan.py --max-items 30 --source-concurrency 4
uv run pytest -q tests/unit/test_ecosystem_evolution.py \
  tests/unit/test_ecosystem_sources.py \
  tests/unit/test_ecosystem_reviewer.py \
  tests/unit/test_ecosystem_replay_evaluation.py \
  tests/unit/test_ecosystem_worker.py \
  tests/unit/test_ecosystem_trend_api.py
```

已验证：

- 主题/岗位/负例/生命周期单元测试；
- 有界 LLM 的证据白名单、缓存、否决和 fail-closed；
- Old vs New 与 10 岗位回放；
- 17 个来源适配器与来源组合，其中 5 个国内默认源、9 个海外显式可选源和 3 个实验源；
- 掘金/CSDN/博客园/V2EX/Homebrew 国内镜像真实联网、PostgreSQL 落库与 API 回读；
- 清华镜像真实 403 后切换南京大学，失败原因和实际备用地址可回溯；
- OpenCode 真实安装指标、主题别名、Formula 身份限制和普通依赖负例；
- 国内五源定时 211 / 21 / 7 与手动热缓存 211 / 21 / 7；扫描 LLM 请求均为 0；
- 9 源 Top-30 冷/热缓存扫描；
- 隔离 PostgreSQL 从空库升级、`0067 -> 0066 -> 0067` round trip；
- 验证完成后已删除隔离库 `artifex_ecosystem_test_0067`；随后按真实环境测试要求，将共享开发
  `artifex` 库升级至 `0067` 并写入生态扫描、真实 LLM 审核缓存和岗位待审分析；
- API 从真实隔离库回读 Topic 与 raw Evidence；
- API 从共享开发库回读 9 源手动 888 条和 6 源定时 652 条扫描证据、两个真实 LLM `SUPPORT`
  结果和未发布状态；
- 数据库调度重复 claim，以及来源 / 单源抓取深度 / Homebrew 镜像 / Topic 版本改变时的调度身份更新；
- 静态与 runtime OpenAPI；
- 迁移 head 与相关 E2E/单元测试。

最终全仓回归分两层执行：

1. 精确复现 9 个与本次 diff 不相交的失败：6 个位于 Agent Runtime，测试 fake session 把
   `execute()` 使用的 tuple 也返回给消息历史 `scalars()`，运行时代码读取 `message_type` 时失败；
   3 个位于 Job Quality，其中包括测试体 `_settings` 未定义，以及 fake object 缺少
   `llm_profile`。精确选择器结果为 `9 failed / 9 selected`。
2. 岗位优化阶段历史基线共收集 **2,094 tests**，曾得到 **2,055 passed、30 skipped、9 failed**。
   本次新增中国来源、Homebrew 主备镜像、URL 安全配置、Formula 身份负例与 Topic 版本调度后，
   当前仓库共收集 **2,112 tests**；精确排除上述 9 个与本次修改无关的已知失败后，最终全仓为
   **2,073 passed、30 skipped、9 deselected、0 failed**。另外，生态来源、Worker、主题、LLM 审核、
   岗位演化、优化接口和配置等 **118 项聚焦回归全部通过**。岗位演化、生态扫描、真实 LLM 审核、
   岗位优化、配置、契约、IOC、FastAPI 和迁移相关测试均包含在全仓通过结果内。

全量首跑还暴露过 2 个本次引入问题：lifespan 测试的 `MagicMock Settings` 没有新开关，以及固定
OpenAPI 路径清单缺少两个新端点。二者均已修复并通过精确回归。最终还验证了补充 worker 与 API
共用 Reviewer 的容器装配、全量变更 Python 的 Ruff，以及 `git diff --check`。

本次收口也尝试重跑 `evaluate_real_jd_replay.py`；当时开发库中固定 10 条样本实际为 0/10，工具按设计
失败而没有生成新结果。仓库内既有真实 JD 快照只更新到 `job-evolution/1.3` 的 count-free 判定口径，
不把它声明为本次实时数据库复跑。

## 11. 剩余风险与未完成项

1. **真实历史回测不足**：当前 temporal backtest 是可审计夹具；还没有连续保存的 2024—2026
   多源快照，不能声称真实 lead time 为 365 天。
2. **真实召回率尚未系统评测**：历史隔离库 Top-30 全部弃权，而共享开发库 Top-50 对两个岗位
   获得真实 LLM `SUPPORT`；这证明存在真实业务正例，但不能代表市场 precision、recall 或覆盖率。
3. **生产采用证据仍弱**：默认源偏发现/讨论/包采用；企业技术博客、CNCF/Apache、版本发布与
   企业案例尚未形成独立高等级来源。
4. **中国部署网络仍需目标主机复核**：四个中国社区和四个国内 Homebrew 镜像端点已从当前真实
   服务验证；Gitee 405/WAF、Reddit 403、OSChina 403、SegmentFault 410，均未计为有效默认源。
   没有目标主机 SSH 权限，尚未从实际生产服务器执行出站网络验证。
5. **真实 LLM 评测范围有限**：已完成 `qwen3.8-27b` 对两个岗位、三个候选的真实审核，以及 Java
   岗位一次只读预演和两次直接发布；Provider 连接失败、超时与结构化缺项均有 503 fail-closed
   覆盖，但尚未完成多模型对比、长周期质量评测或大规模成本评测。
6. **主题注册表需要版本化运营**：当前映射明确、可测，但新领域需要增加 Topic 和角色职责规则；
   不能把有限 taxonomy 当成开放世界完成。
7. **冷 HN 延迟仍高**：32 个网络请求约 31.9 秒；适合小时级全局任务，不适合请求内实时触发。
8. **尚未部署生产**：本地开发 `.env` 已启用 24 小时扫描，并限制为掘金、CSDN、博客园、V2EX、
   Homebrew 国内镜像 5 个来源；生产环境仍需独立执行数据库迁移、配置、连通性验证和服务部署。
9. **独立质量评分仍在重试**：v2/v3 发布均已落库和完成图投影，但 Job Quality 使用的 OpenRouter
   上游 `stealth/ox-alpha` 返回 429；岗位优化主链不能把该外部评分声明为完成。

## 12. 当时的停止判断

在当时代码与可获得数据范围内，本轮满足“明显更合理、更可靠、更高效”：

- 能在 JD 不足时形成生态候选；
- 岗位误关联有明确场景层和负例；
- 热门项目、兼容标签、转载和插件数量不会直接污染正式能力；
- Evidence 原文、Topic、候选、审批和画像版本可追溯；
- 默认来源及 Homebrew 多镜像面向中国部署，保留海外来源的显式可选能力；
- 全局一次抓取、候选召回和一岗一批可选 LLM，不存在 `岗位 x 技能 x 来源` 的 Web/LLM N×M；
- Top-30 热缓存约 2.8 秒，冷 HN 部分约 34 秒，成本和延迟可审计；
- 真实扫描证据不足时能够弃权，真实 JD 和多源生态证据充分时可以生成经过 LLM `SUPPORT` 的待审能力。

没有把剩余的真实历史语料、生产采用来源、系统化 LLM 评测或生产部署伪装为已完成。下一阶段的效果
提升应优先投资连续快照和人工 case 标注，而不是继续微调 0.62/0.65 一类阈值。

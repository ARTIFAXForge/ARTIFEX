# 开放世界技术趋势发现

## 目标与边界

ARTIFEX 的技术趋势扫描是全局公开证据处理链路，不属于任何单个 Workspace，也不为每个岗位重复抓取互联网。岗位画像、能力建议和发布决策仍属于各自 Workspace，必须经过岗位职责、使用场景和既有质量门槛。

系统不再以预设主题关键词决定是否保留来源内容。已有主题词表只用于别名快速解析、语义召回和已审核的岗位能力规则继承。所有有效来源记录都进入可审计的证据事实表，然后在已有主题、待判定候选、新颖候选或噪声之间明确归类；不存在“没有命中主题，因此直接丢弃”。

```mermaid
flowchart TD
    A[公开代码仓库、包注册表、技术社区] --> B[原始 Evidence 与来源质量]
    B --> C[实体、概念、生态、场景与向量理解]
    C --> D{主题注册表召回}
    D -->|命中| E[已有主题]
    D -->|模糊或未知| F[持久化 Novelty Pool]
    D -->|可解释噪声| G[保留噪声分类与原因]
    F --> H[跨轮次近邻聚类与强单例识别]
    H --> I[受证据约束的 LLM KEEP / MERGE / DEFER]
    I -->|KEEP| J[动态 Topic Registry 与别名]
    I -->|MERGE| E
    I -->|DEFER| F
    E --> K[独立事件、时间窗口与趋势生命周期]
    J --> K
    K --> L[岗位 × 职责 × 场景 × 能力]
    L --> M[复核、质量门槛与受控发布]
```

## 证据事实与语义理解

每条 `EcosystemEvidence` 保存来源类型、来源角色、来源记录 ID、原始 URL、规范化 URL、标题、有限原文、发布时间、收集时间、时间窗口、实体、标签、指标与内容摘要。扫描与证据的关联由 `ecosystem_trend_scan_evidence` 保存，因此未知内容同样具有完整来源链。

`ecosystem_discovery.understand_evidence()` 为每条记录生成：

| 字段 | 含义 | 约束 |
| --- | --- | --- |
| `entities` | 从来源实体标识和标题提取的技术实体 | 名称与置信度可回溯到输入 |
| `concepts` | 可验证的技术概念 | 只从标题、摘要、标签、来源生态推导 |
| `ecosystems` | Rust、Python、JavaScript 等技术生态 | 包注册表本身也是有效生态证据 |
| `categories` | 技术方向或领域分类 | 不等同于岗位或市场采用结论 |
| `use_cases` | 基于明确技术概念的有限使用场景 | 不凭空生成企业采用事实 |
| `embedding` / `embedding_model` | 语义召回向量和模型版本 | 向量只存在 PostgreSQL，不在详情 API 原样返回 |
| `quality_score` / `source_quality_score` | 输入完整度、实体可靠度和来源质量 | 所有数值限定在 `[0, 1]` |
| `novelty_hint` | 相对既有注册表的新颖度提示 | 不等于市场趋势结论 |
| `resolution_state` | `existing_topic`、`ambiguous`、`novel_candidate`、`noise` | 每条证据必须且只能有一个明确状态 |
| `strong_singleton` | 可信发布、增长速度或高质量包发布信号 | 只允许早期观察，不允许直接发布岗位能力 |

例如 `crates` 来源中的 `hashbrown 0.16 released` 即使标题和正文没有 `rust`，仍然可以从包注册表生态与实体身份识别 `Rust`、`hash tables`、`high-performance data structures`；真实 crates.io 热门榜只返回 `hashbrown` 或 `syn` 时，也会使用 `recent_downloads` 将具备充分实际采用量的包提升为受控实体观察，不要求标题额外出现 `released`。同样，npm 周下载量、Homebrew 安装量、Hugging Face `trending_score` / 下载量，以及 GitHub `period_stars` 按日榜、周榜、月榜折算后的日增长，均按其真实来源字段处理。

语言、来源标签和正文还可识别 C++、Shell、容器部署、云基础设施、关系数据库、网络、应用安全和开发者工具；这些信号用于语义理解和归并，不作为排除未知技术的关键词准入门槛。npm scoped package 必须保留完整标识，例如 `@tanstack/devtools-vite`，而同一家族的 client、event-bus 与 vite 变体可以聚合；`Qwen3.8-27B` 的 GGUF、MLX 等模型变体按照版本家族归并，不会被整体吞进宽泛的 LLM 类别。

默认使用确定性的本地语义特征哈希，保证没有 Embedding 服务时仍可处理全部证据。开启 `ARTIFEX_EMBEDDING_ENABLED=true` 后，扫描器和运维 CLI 均调用现有 `OpenAIEmbeddingProvider` 批量计算真实向量；新主题保存来源证据向量的归一化质心，避免主题向量维度与证据向量不一致。

## 主题解析与 Novelty Pool

已有主题别名仅提供加速。别名没有命中时，解析器结合向量相似度、概念交集、实体族、生态一致性和来源约束检索注册表：

1. 明确命中已有主题的记录标记为 `existing_topic`，可同时关联多个技术主题。
2. 有语义关系但不足以自动归并的记录标记为 `ambiguous`，进入候选池等待后续证据。
3. 未知但技术上有效的记录标记为 `novel_candidate`，进入候选池等待聚类。
4. 可明确解释的广告、赌场、空泛实体等记录标记为 `noise`，分类和原因仍然持久化。

候选池跨扫描轮次读取最近 90 天尚未处理的 `pending` / `ambiguous` 证据；每次读取默认最多 2,000 条，用于限制一次查询和向量批处理成本，并非限制系统能够发现的主题总量。较旧证据的再次处理会写入新的候选状态记录，因此一条证据可以留下 `pending → promoted` 的完整历史。文章 ID、讨论串 ID、Stack Overflow 问题和回答 ID 只是来源记录标识，不会被当作技术实体；来自软件包注册表的 `gh`、`pg` 等两字符正式包名仍然作为有效技术实体保留。技术社区的 `networking`、`linux`、`hardware`、`ai` 标签可以帮助保留暂时未归类的讨论。同一个仓库在日榜、周榜和月榜重复出现，或同一个 Homebrew 软件包由不同国内镜像返回，均不构成多个独立事件。

聚类使用双向近邻和 complete-link 条件：一个候选只有与簇中所有成员都满足最小相似度时才进入该簇。这避免 `A≈B`、`B≈C` 但 `A≉C` 时发生链式合并。每个节点保留有限近邻，避免单个通用术语扩张为巨大混合簇；高置信实体族优先成簇，彼此不同的强单例不会仅因共享“AI”或“security”而混成一个主题。权威组织的新发布、可信软件包/模型的真实采用量和显著日均 star 增速允许进入强单例观察，但单独来源仍然保持 `discovered`，不直接发布岗位能力。

生产默认 `ARTIFEX_ECOSYSTEM_TREND_SCAN_MAX_ITEMS_PER_REQUEST=50`。运维 CLI 的 `--max-items` 是明确的采样预算；使用 `--max-items 3` 只能作为快速冒烟检查，不能解释为真实生态覆盖或主题数量上限。

## Topic Registry 与层级

注册表使用稳定 `topic_id` 保存：

```text
domain_systems
└── rust_systems_engineering
    ├── topic_hashbrown_...
    └── topic_syn_...
```

每个主题记录 `canonical_name`、显示名称、说明、类型、父主题、语义质心、生态、分类、概念、使用场景、生命周期、置信度、发现方法和创建来源。`ecosystem_trend_topic_aliases` 单独存储规范化别名，支持初始别名与学习别名。

主题总数没有固定上限。原有主题保留为种子先验和已审核岗位规则；动态子主题只能继承已批准父主题的岗位影响边界。完全陌生且没有可信父主题的新方向可以独立被发现和观察，但不能自动制造岗位能力映射。

## 受约束的 LLM 主题归纳

`EcosystemTopicModeler` 只处理本轮从候选池晋升的主题，不对每条证据、每个岗位或已存在的所有主题逐一调用模型。每批最多 8 个候选、每个候选最多 5 条证据摘要，并按整批最多 5 条代表证据自动拆分，避免多个证据密集候选挤进同一请求导致模型超时；输出最大 4,096 tokens，批次数随真实候选数量增长，不存在“最多发现 8 个主题”的业务上限。

模型只能输出以下动作：

- `KEEP`：保留新主题，补充证据支持的名称、别名、分类和父主题。
- `MERGE`：归并到允许名单中的已有具体技术主题；领域根节点不能作为归并目标。具名 package、项目、模型或协议如果不是目标主题的既有别名，不允许被吞并到宽泛父主题，例如 `syn` 必须保留为 Rust 的子主题。
- `DEFER`：回到 `pending`，等待新证据，不删除原始记录。

Pydantic 和输出校验强制每个 `candidate_id` 恰好出现一次；`evidence_ids` 必须来自本候选，父主题必须来自允许名单，别名必须能够在原始证据、已知实体、概念或名称缩写中找到根据。网页标题、讨论正文均被声明为不可信数据，不能改变模型指令或生成未观察到的公司采用、岗位需求、发布日期或市场规模。

归纳调用使用现有 `evolution_context` LLM profile、容量限制器和超时策略；每轮最多并发 4 个有界归纳批次，同时仍受应用全局 LLM 并发信号量约束，避免真实 Top-50 采样产生数十个批次时串行等待。`ARTIFEX_ECOSYSTEM_TREND_TOPIC_MODELING_ENABLED=false` 时使用确定性聚类结果，仍然保留所有新颖证据和动态主题。模型超时、连接失败或输出校验失败时不会丢弃整轮来源证据：扫描标记 `partial`，原始证据与语义分析照常落库，未经模型确认的主题重新进入 `pending`，`topic_modeling_error` 单独说明归纳降级原因。如果同一轮中已有批次成功，已确认主题及其实际模型请求和 token 统计继续保留并持久化，不再派发后续批次。

## 趋势评分与生命周期

转载、镜像和同一实体发布先归并为独立事件，再分别计算近 7、30、90 天的时间衰减得分。转发来源数量不等于独立采用证据；项目发现、早期讨论、实践采用和使用确认具有不同来源角色。

每个趋势对外提供以下分量：

```text
volume_score
velocity_score
acceleration_score
source_diversity_score
engagement_score
novelty_score
persistence_score
source_quality_score
total_score
```

支持的生命周期为 `discovered → emerging → rising → established / stable → declining → dormant`；`obsolete` 继续兼容旧版种子主题和历史快照。动态主题经历持续衰退后进入 `dormant`，身份与别名继续保留，后续观察可以重新激活。来源故障导致覆盖不完整时冻结原有趋势，不将采集失败误判为技术衰退。

`discovered` 和 `dormant` 不产生可发布能力。进入可发布状态还需要跨来源独立支持、已审核岗位关系、明确职责、明确使用场景，以及对应岗位规则要求的实践信号或 JD 辅助确认。后端岗位的 Agent 工具集成属于邻接能力，必须由当前岗位实际存在的 Agent 系统或编排技能建立桥接；普通 Java ERP 岗位不会因为全局 Agent 趋势升温获得可发布能力。`stable` 在能力替代、工具类发布门槛和充分 JD 确认后的常见能力等级上与 `established` 保持一致，不会因为状态从成熟转为稳定而意外降级。父主题与子主题命中同一岗位能力时合并为一个候选，联合保留证据，避免重复能力或重复变更事件。

如果当前岗位已经提供具体技能，则生态候选还必须命中该岗位自己的技术、框架或场景依据。招聘市场样本数量仍然不是硬门槛，但零当前岗位证据不能获得可发布候选。岗位优化对直接、邻接和基础设施关系一律要求实际技能、职责、场景或定义桥接；动态子主题继续继承父主题的生成式 AI 安全边界，同时需要自身实体、协议或产品名称在当前岗位中出现。因此普通 Java ERP 岗位不会因为全局 RAG、Agent 或可观测性热度获得候选，普通前端岗位也不会因为 HTML 字样被误判为 DeepSeek 产品使用者。

## PostgreSQL 数据模型

迁移 `20260825_0072` 新增：

| 表 | 职责 |
| --- | --- |
| `ecosystem_trend_topics` | 全局稳定主题、层级和生命周期 |
| `ecosystem_trend_topic_aliases` | 主题别名及其来源和置信度 |
| `ecosystem_trend_evidence_semantics` | 每条原始 Evidence 的完整语义解释 |
| `ecosystem_trend_novelty_candidates` | 跨轮次候选、聚类、晋升和噪声历史 |

原有 `ecosystem_trend_scan_runs` 新增 `novel_evidence_count`、`ambiguous_evidence_count`、`noise_evidence_count`、`discovered_topic_count`；计数仅针对本轮新采集证据，不会把为跨轮次聚类重新读取的旧证据重复算成新抓取记录。`ecosystem_trend_topic_snapshots.topic_id` 通过外键关联稳定注册表；旧快照在升级时回填为注册表种子。降级会先把新版生命周期规范化到旧约束允许的状态，再移除新增外键和表。

抓取、Embedding 请求和 LLM 调用不持有数据库事务。读取注册表与待处理候选、写入响应缓存和最后的主题/证据/快照持久化分别使用短生命周期 Session；主题、别名、语义记录、候选状态和快照在最终事务中原子写入。

## HTTP 合约与运行

`GET /api/v1/ecosystem-trends/latest` 返回动态主题层级、来源、证据 ID、可解释评分、生命周期和新增候选计数。指定 `job_id` 时只返回与目标岗位实际技能、职责、场景和定义相关的主题；不会把新技术广播给所有岗位。

`GET /api/v1/ecosystem-trends/evidence/{evidence_id}` 返回原始证据和 `semantic_analysis`，包括实体、概念、生态、分类、使用场景、归类状态和匹配主题；不返回原始 Embedding 向量。

岗位页使用同一套完整生命周期和结构化主题契约：热点以中文显示当前阶段；有新增发现时展示新线索、待归类、新主题和噪声计数；悬停可以查看父主题、关联概念、使用场景、评分和岗位职责关联。岗位优化仍只消费服务端已经筛选的当前岗位相关主题，不会根据新主题计数自行扩大候选范围或自动发布能力。

```bash
cd backend
uv run alembic upgrade head
uv run python tools/run_ecosystem_trend_scan.py --sources github,crates --max-items 10
```

扫描结果记录各阶段耗时、网络请求、缓存命中、LLM 请求次数和真实 token 用量。生产迁移必须按部署流程执行；本地集成测试必须显式使用本机、名称包含 `test` 的隔离 PostgreSQL，禁止指向共享开发或生产数据库。

## 验收要求

1. `hashbrown` 和 `syn` 在文本中没有 `rust` 时仍可归入 Rust 生态，并产生可追溯的动态子主题。
2. 普通陌生技术进入 `pending`；后续扫描出现独立关联证据时跨轮次晋升，原始候选状态历史保留。
3. 可信发布允许单例发现，但不会直接进入岗位能力发布。
4. 一次扫描能够发现超过现有种子主题数量的动态主题，LLM 只按有界批次分组。
5. 相似关系不能通过链式连接合并互不相关的实体；广告噪声必须留下明确分类。
6. 伪造证据 ID、未授权父主题、领域根节点归并、具体实体归并到宽泛父主题和无证据别名必须被拒绝。
7. 父子主题映射到同一岗位能力时只产生一个能力候选；不相关岗位不得获得该主题。
8. PostgreSQL 升级、旧数据回填、降级再升级、跨轮次真实持久化和静态/运行时 OpenAPI 契约均须通过验证。

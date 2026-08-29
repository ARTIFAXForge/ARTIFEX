# JD 综合质量、时效与内容独立性评测 Rubric

> 文档状态：v3 Rubric + v4 综合策略/跨源内容检测的当前实现说明
> 当前运行时 Rubric：jd_comprehensive_rubric_v3.0
> 历史 Rubric：jd_offline_rubric_v2.0，仅保留历史数据，不再由现有接口适配
> 适用范围：单条招聘 JD 快照、指定时点的岗位状态证据，以及指定语料范围内的内容来源关系
> 更新时间：2026-08-28

## 1. 文档目的

本文定义 ARTIFEX 对招聘 JD 进行综合质量评测的统一 Rubric。当前 v3 回答五个不同的问题：

1. 系统保存的这条数据记录是否完整、可追溯、可复现？
2. JD 文本本身是否完整、具体、清晰、适合机器理解？
3. 从 JD 抽取出的岗位事实是否受到原文证据支持？
4. 这条数据从发布、采集到最近一次状态观察是否足够及时？
5. 这份 JD 在明确语料范围内有多少独立内容，是否属于转载、模板复用或内容派生？

前四个问题进入当前 JD 综合分；第五项是独立的**跨数据源内容复用风险信号**，不参与综合分、抽取门禁或人工审核流程。同一数据源内的重复、重发或版本更新不进入该判定，也不得标为“抄袭”。一个 JD 可能正文写得很好，却已经长期没有活跃证据；也可能来源记录完整，但正文大量复用了另一数据源的岗位内容；还可能整体质量很高，但某一条技能关系被模型错误抽取。因此，系统仍须保留五个子分数、计算基准时间、语料范围、证据、风险原因和使用限制，不能用一个总分覆盖不同业务含义。

本文直接修订原有三维方案，新增时效性和内容独立性两个一级维度。当前代码已在原 `ImportWorker` 中接入 `jd_comprehensive_rubric_v3.0`：岗位抽取完成后复用 Agent LLM 配置计算 A/B/C，再以确定性规则计算 D/E；`jd-overall-policy-v4` 只用 A/B/C/D 形成综合分，E 独立输出，并把同源重复排除在跨源内容复用判定之外。通过手工创建、编辑、恢复、AI 新岗位生成或 AI 既有岗位优化发布新的岗位版本时，由独立的 `JobQualityScoringWorker` 消费评分 Outbox 请求，使用同一套评分器把结果绑定到新版本。状态刷新通用基础设施、单一明确证据分类器和查询时动态重算已实现，详见第 14 节和 `jd-status-refresh-design.md`。

## 2. 核心原则

### 2.1 评价对象是快照，不是拼接后的“最佳 JD”

每次评分应针对一条特定版本的 JD 快照。来自不同平台、不同时间或不同版本的内容不能在评分前直接拼接，否则无法判断：

- 哪个字段来自哪个来源；
- 哪个事实在什么时间成立；
- 两个来源之间是否存在冲突；
- 抽取结果是否真的受到当前文本支持。

跨来源信息可以在岗位事件聚类和事实验证阶段使用，但必须保留来源、快照和时间关系。

### 2.2 未知不等于没有

如果输入中没有薪资、发布时间或当前状态，只能标记为 unknown 或 not_assessed，不能推断为“没有薪资”“没有发布时间”或“岗位已经关闭”。

在内容完整性评分中，输入中没有可用证据通常不能获得该字段的分值；但缺失原因应记录为 unknown，而不是伪造一个事实。

### 2.3 AI 只能评价它实际看到的输入

评分模型只接收：

- 原始 JD 文本；
- 清洗后的文本和清洗结果；
- 已保存的来源元数据；
- 已完成的抽取结果及其证据引用。

AI 不负责：

- 访问招聘网站；
- 绕过反爬；
- 验证投递入口当前是否可用；
- 判断企业当前是否真实运营；
- 声称岗位当前仍然在招聘；
- 根据常识补齐缺失字段；
- 仅凭文本相似度断言法律意义上的抄袭。

### 2.4 子分数必须独立，内容复用风险不得污染综合分

JD 文本质量、岗位当前状态、内容来源关系和图谱发布资格是不同概念。`jd-overall-policy-v4` 把时效性纳入综合分，但把内容独立性保留为仅供 JD 内容复用检测使用的独立信号：

- 已关闭的 JD 仍可能是高质量历史数据；
- 同一岗位的多平台副本不一定是低质量数据；
- 不同企业使用相同模板，不代表它们是同一个岗位；
- 总分高不代表每一条技能关系都正确。

因此系统同时保留：

- `jd_snapshot_quality_score`：只评价固定快照、文本和抽取证据，可重复计算且不随日期自然衰减；
- `temporal_score`：以 `score_as_of` 为基准评价采集延迟和状态证据新鲜度；
- `content_independence_score`：在指定 `corpus_snapshot_id` 范围内评价该记录的独立内容；
- `jd_overall_score`：只合并 A/B/C/D，供当前业务排序和筛选使用；
- `current_active_count_eligible` 与 `graph_eligibility`：硬门槛，不等于任何总分。

### 2.5 没有证据的事实不能进入正式图谱

大模型只能提出候选声明。只有经过 Schema 校验、证据引用校验、语义支持判断和业务约束检查的声明，才可以进入正式图谱发布流程。

### 2.6 “未发现复制”只在已声明的语料范围内成立

内容独立性不是全网原创性证明。每次评分必须绑定：

- `corpus_scope`：例如当前 Workspace、授权历史语料或指定数据集；
- `corpus_snapshot_id`：本次参与比较的不可变语料快照；
- `candidate_recall_mode`：`lexical_only` 或 `lexical_and_embedding`；
- `detector_version` 和阈值策略版本；
- 参与比较的记录数量、时间范围和过滤条件。

没有可比较语料时，`content_independence_score` 必须为 `null`，不能因为“没有找到候选”就默认给 100 分。即使得到 100 分，语义也只能是“在本次语料范围和检测策略内未发现内容派生证据”。

## 3. 评分对象与职责划分

| 评分对象 | 主要执行主体 | 是否需要访问招聘网站 | 结果 |
| --- | --- | ---: | --- |
| 数据记录完整性 | 后端规则 | 否 | data_record_score |
| JD 文本内容质量 | AI 或规则与 AI 组合 | 否 | content_quality_score |
| 抽取结果证据质量 | 独立验证器与程序规则 | 否 | extraction_evidence_score |
| 时效性 | 时间规则、状态观察与来源策略 | 状态确认可能需要重新采集 | temporal_score |
| 内容独立性 | 精确哈希、近重复、Embedding、受约束分类器 | 否，比较已授权语料 | content_independence_score |
| 精确/近重复关系 | 去重算法和受约束分类器 | 否 | duplicate_relation、lineage_root_id |
| 当前岗位状态 | 采集系统、已有状态元数据、状态模型 | 可能需要重新采集 | observed_status、activity_estimate |
| 企业身份真实性 | 外部企业数据源或已验证元数据 | 可能需要外部数据 | vacancy_confidence |
| 正式图谱发布资格 | 规则、验证器和发布流程 | 否 | graph_eligibility |

推荐的处理链路如下：

~~~text
原始采集或人工导入
        ↓
保存原始 JD 快照和来源元数据
        ↓
确定性清洗、分段和正文哈希
        ↓
LLM 候选抽取并绑定 evidence segment
        ↓
Schema、evidence segment 与业务约束校验
        ↓
后置静态评分：后端规则 + 独立结构化 LLM 调用
        ↓
计算 data_record、content_quality、extraction_evidence
        ↓
保存不可变快照评分 jd_snapshot_quality_score
        ↓
同一 ImportWorker 读取状态证据和 Workspace 语料快照
        ↓
关闭数据库会话后执行可选 Embedding Top-K
        ↓
规则计算时效与内容独立性；边界候选自动标为 INCONCLUSIVE
        ↓
计算 temporal_score、content_independence_score
        ↓
生成指定 score_as_of 的 A/B/C/D 综合分，并保存一条权威 v3 评分
        ↓
当前在招门禁和图谱发布门禁；E 仅作为内容复用诊断
~~~

导入路径仍由 `ImportWorker` 在抽取事务边界内完成“岗位解析 → A/B/C LLM 评测 → D/E 规则评测 → 保存岗位与评分”。人工修订或恢复并发布新 `JobVersion` 时，事务同时写入独立的评分 Outbox 请求；`JobQualityScoringWorker` 在租约下读取不可变岗位版本、来源和抽取快照，关闭会话后执行评分，再在新的短事务中以确定性 ID 追加 `ExtractionRun`、`Evidence` 和 `JobQualityEvaluation`。评分请求与图谱发布事件分离，避免多个消费者争抢同一事件。Embedding/Qdrant 不可用时降级为 `lexical_only` 并记录 limitation；A/B/C 评分失败不会保存伪造的零分或不完整评分结果。

所有 Worker 必须遵守短事务边界：短事务认领并读取不可变 DTO，关闭会话后访问招聘来源、Embedding、Qdrant 或 LLM，最后在新的短事务中校验认领权并追加结果。不得在任何外部等待期间持有 `AsyncSession` 或数据库事务。

## 4. 总体评分模型

### 4.1 五个独立一级分数

v3 的五个一级分数均使用 0 到 100 的范围：

| 一级分数 | 满分 | 综合分权重 | 含义 | 默认责任边界 |
| --- | ---: | ---: | --- | --- |
| data_record_score | 100 | 20% | 记录是否完整、可追溯、可复现 | 后端规则 |
| content_quality_score | 100 | 30% | JD 是否完整、具体、一致、干净、可抽取 | LLM 与规则 |
| extraction_evidence_score | 100 | 20% | 抽取声明是否受到原文支持并通过约束 | 验证器与规则 |
| temporal_score | 100 | 15% | 数据采集是否及时、岗位状态证据是否新鲜 | 时间规则与状态观察 |
| content_independence_score | 100 | 不参与 | 在指定语料范围内是否包含独立的非模板岗位信息 | 去重、Embedding 与自动规则 |

五项必须单独保存。任何消费者都不得只保存总分后删除分项、证据基准或版本信息。

### 4.2 静态快照分与 v2 数据边界

前三项构成不随自然时间变化的静态快照分：

~~~text
jd_snapshot_quality_score =
    0.30 × data_record_score
  + 0.45 × content_quality_score
  + 0.25 × extraction_evidence_score
~~~

这与历史 `jd_offline_rubric_v2.0` 的 `jd_quality_score` 公式完全一致。升级到 v3 时：

- 数据库迁移把标量列破坏性重命名为 `jd_snapshot_quality_score`，但不改写历史行的 `evaluation_result` JSON；
- 新评分只写 `rubric_version=jd_comprehensive_rubric_v3.0` 和 `score_scope=as_of_comprehensive`；
- 现有岗位详情和导入条目接口只查询 v3，不对历史 v2 行做字段回退或响应适配；
- v3 的 `jd_snapshot_quality_score` 由 A/B/C 固定权重确定性复算，不能由 LLM 直接提交。

### 4.3 v3 综合分与独立跨源内容复用信号

A/B/C/D 均已完成评测时，沿用原四项相对权重并归一化：

~~~text
jd_overall_score =
  ( 0.20 × data_record_score
  + 0.30 × content_quality_score
  + 0.20 × extraction_evidence_score
  + 0.15 × temporal_score ) / 0.85
~~~

示例：

~~~text
data_record_score           = 88
content_quality_score       = 81
extraction_evidence_score   = 92
temporal_score              = 64
content_independence_score  = 70

jd_snapshot_quality_score = 85.9
jd_overall_score = (0.20 × 88 + 0.30 × 81 + 0.20 × 92
                 + 0.15 × 64) / 0.85
                 = 82.2
~~~

`content_independence_score=70` 仍单独展示，但不会改变上述 82.2 分。该边界由 `jd-overall-policy-v4` 固定；旧 `jd-overall-policy-v2` / `jd-overall-policy-v3` 历史快照仍按各自语料范围和权重解释，不能静默覆盖。

### 4.4 缺失值和评测状态

评分状态：

~~~text
scored
partial
not_assessed
expired
~~~

规则：

1. A/B/C/D 都有有效结果且动态评测未过期时，`score_status=scored`；
2. 静态分已完成但时效缺失时，`score_status=partial`，`jd_overall_score=null`；内容独立性缺失仍在 `missing_dimensions` 中明示，但不阻断综合分；
3. 静态评分本身未完成时，`score_status=not_assessed`；
4. 查询使用的 `as_of` 晚于旧评测的 `valid_until` 后，该综合评测为 `expired`，不得继续作为“当前”分数使用；
5. 缺失分项不能补 0；A/B/C/D 权重只按 `jd-overall-policy-v4` 固定归一化一次；
6. `unknown` 状态、`not_assessed` 评测、缺失分数 `null` 和真实 0 分必须严格区分。

`expired` 是查询时根据请求时点和 `valid_until` 得出的有效状态，或由一次新的追加评测显式记录；不得为了标记过期而修改旧评测的原始 `score_as_of`、分数和证据。

示例：

~~~json
{
  "jd_snapshot_quality_score": 85.9,
  "temporal_score": null,
  "content_independence_score": 70.0,
  "jd_overall_score": null,
  "score_status": "partial",
  "missing_dimensions": ["temporal"]
}
~~~

### 4.5 动态分数的时间与语料版本

每次 v3 综合评测必须固定以下上下文：

~~~text
score_as_of
valid_until
temporal_policy_version
status_observation_id
corpus_scope
corpus_snapshot_id
candidate_recall_mode
provenance_detector_version
embedding_model_version
~~~

同一条不可变 JD 快照的静态分可以长期复用；`temporal_score` 会随着 `score_as_of` 变化，`content_independence_score` 会随着语料快照和检测器版本变化。历史综合评测只能追加，不能用今天的结果覆盖过去的 `score_as_of`。

### 4.6 通用子项评分尺度

除非某个维度另有明确区间，各子项可按以下尺度评分：

| 分值 | 含义 |
| ---: | --- |
| 100 | 证据完整、内容明确、无已知风险 |
| 75 | 基本满足，仅有轻微缺失或少量歧义 |
| 50 | 部分满足，存在明显缺失、模板化或关系不清 |
| 25 | 只有少量可用信息，主要依赖推测或人工复核 |
| 0 | 缺失、损坏、矛盾严重或无法验证 |

连续型指标可以先计算比例，再映射到 0 到 100。所有评分都应保存原始指标、映射规则和扣分原因。

## 5. A 类评分：数据记录质量（100 分）

这一项评价“系统保存的数据记录”，不评价 JD 文案是否写得漂亮，也不由 AI 凭文本判断企业真实性。

### A1. 原始内容保存完整性（25 分）

| 检查项 | 参考分值 | 满分条件 |
| --- | ---: | --- |
| 原始 JD 文本 | 8 | 保存未覆盖、非空、可读取的 raw_text |
| 原始网页或原始响应快照 | 6 | 可以还原采集时的原始内容 |
| 正文内容哈希 | 4 | 哈希存在且可由指定输入重算 |
| 清洗后文本 | 3 | 保存 normalized_text 或等价清洗结果 |
| 原文与清洗结果映射 | 4 | 可通过 segment 或其他引用追溯回原文 |

规则：

- 原始文本非空但快照缺失，可以获得部分分数；
- 原始文本或快照完全缺失时，必须设置 graph_eligibility 为 false；
- 清洗结果不能覆盖原始文本；
- 任何模型输出都不能成为原始快照的替代品。

### A2. 来源元数据完整性（20 分）

| 字段或信息 | 参考分值 |
| --- | ---: |
| source_platform | 4 |
| source_url 或原始数据集记录标识 | 4 |
| source_job_id 或 external_id | 4 |
| 原始岗位名称 | 5 |
| source_type | 3 |

推荐的 source_type：

~~~text
website_crawl
platform_api
partner_dataset
manual_import
historical_dataset
unknown
~~~

本项只检查字段是否存在、格式是否有效、关系是否一致。企业名称可作为上下文保存，但不参与数据记录评分；也不能仅凭 source_platform 的名字给企业真实性打分。

### A3. 时间与版本信息（20 分）

A3 只评价时间和版本字段是否被可靠保存，不评价岗位是否新鲜。实际延迟和当前时效由第 8 节的 `temporal_score` 计算，不能因为存在 `collected_at` 就获得时效满分。

| 时间或版本字段 | 参考分值 |
| --- | ---: |
| ingested_at | 4 |
| first_seen_at | 4 |
| last_seen_at | 4 |
| published_at | 3 |
| source_updated_at | 2 |
| 版本号或版本关系 | 3 |

必须区分：

- 有效时间：岗位需求在现实中何时可能有效；
- 观察时间：系统何时看到这条数据；
- 事务时间：系统何时将结果写入处理流程或图谱版本。

采集时间不能替代平台发布时间。没有重新观察时，不能声称岗位当前仍然有效。

### A4. 处理过程可复现性（15 分）

| 信息 | 参考分值 |
| --- | ---: |
| 采集任务 ID | 3 |
| 解析器版本 | 3 |
| 清洗规则版本 | 3 |
| 数据 Schema 版本 | 2 |
| 数据处理日志或批次信息 | 2 |
| 输入文件或批次 ID | 2 |

该项用于保证规则升级后可以重新处理旧数据，并解释同一 JD 在不同版本中的分数变化。

### A5. 重复检测与来源谱系（20 分）

A5 评价系统是否执行并保存了重复检测过程，不评价当前 JD 的独立内容比例。实际内容独立性由第 9 节的 `content_independence_score` 计算。

| 检查项 | 参考分值 |
| --- | ---: |
| 精确重复检测已执行 | 4 |
| 近重复候选检测已执行 | 4 |
| 重复关系类型已判断 | 5 |
| 重复簇代表记录已确定 | 3 |
| 来源谱系或复制链路已保存 | 4 |

重复关系至少区分：

~~~text
UNIQUE_WITHIN_CORPUS
EXACT_CONTENT_DUPLICATE
SAME_POSTING_REPOST
REVISION_OF
TEMPLATE_SIMILAR_TO
CONTENT_DERIVED_FROM_CANDIDATE
UNRELATED
INCONCLUSIVE
~~~

这里评分的是系统是否正确处理了重复，而不是“重复 JD 本身质量差”。

## 6. B 类评分：JD 内容质量（100 分）

这一项可以由 AI 辅助，但模型只能根据当前输入文本和 provided_metadata 判断。每个扣分项都应返回证据片段或明确说明“输入中没有证据”。

### B1. 核心内容完整性（20 分）

| 内容 | 参考分值 | 满分条件 |
| --- | ---: | --- |
| 岗位名称明确 | 2 | 标题能够识别具体岗位 |
| 岗位职责有效 | 6 | 至少有可识别、与岗位相关的职责 |
| 任职要求有效 | 6 | 至少有可识别、与岗位相关的要求 |
| 工作地点或工作方式 | 2 | 地点、远程、混合或未知状态明确 |
| 用工类型 | 1 | 全职、兼职、实习等明确或明确不限 |
| 经验或岗位级别 | 1 | 年限、级别或“不限”明确 |
| 学历要求 | 1 | 学历要求明确或明确不限 |
| 薪资信息 | 1 | 范围、单位或面议状态明确 |

薪资、学历和地点可能不是所有来源的必填字段。评分器应使用预先定义的场景字段配置，不得为了提高分数临时删除缺失字段。

### B2. 岗位职责具体性（15 分）

高质量职责通常同时包含：

- 动作；
- 工作对象；
- 业务或技术场景；
- 目标、结果或交付物。

| 分数区间 | 判定 |
| ---: | --- |
| 13–15 | 大多数职责可以拆成清晰、可验证的工作任务 |
| 9–12 | 职责基本明确，但部分表述泛化 |
| 5–8 | 具体职责较少，套话较多 |
| 1–4 | 主要是“负责相关工作”等空泛句式 |
| 0 | 没有可识别职责 |

正例：

~~~text
使用 FastAPI 和 PostgreSQL 开发岗位数据管理接口。
维护技能实体归一化服务，并负责批量同步和版本发布。
~~~

反例：

~~~text
负责相关业务工作。
完成领导安排的其他任务。
配合团队完成项目。
~~~

### B3. 任职要求具体性（15 分）

检查要求是否明确表达：

- 具体技能或知识；
- 熟练程度；
- 使用场景；
- 经验年限；
- 必须条件与优先条件；
- 学历、资格或证书要求。

| 分数区间 | 判定 |
| ---: | --- |
| 13–15 | 技能、经验、强度和场景关系清楚 |
| 9–12 | 有具体技能，但强度或场景部分缺失 |
| 5–8 | 技能与泛化能力混杂，要求关系不清 |
| 1–4 | 主要是责任心、沟通能力等通用描述 |
| 0 | 没有有效任职要求 |

“熟悉 Python 者优先”应支持 Python 为 preferred，而不能支持 Python 为 required。

### B4. 内部一致性（15 分）

初始 15 分，发现矛盾后扣分。每个扣分必须绑定原文片段：

| 矛盾级别 | 单项扣分 | 示例 |
| --- | ---: | --- |
| 严重矛盾 | 7 | 标题和正文属于完全不同职业；内容明显拼接多个岗位 |
| 重要矛盾 | 3 | 初级岗位要求八年以上经验；地点或用工类型互相冲突 |
| 轻微矛盾 | 1 | 地区粒度不同；单位换算存在小误差 |

重点检查：

- 岗位标题与职责；
- 岗位级别与经验年限；
- 地点与远程方式；
- 全职、兼职、实习；
- 薪资上下限和计价单位；
- “必须”“优先”“不限”“无需”等强度词；
- 结构化字段与原文的冲突。

分数最低为 0。

### B5. 有效信息密度与模板噪声（10 分）

应把文本区分为：

有效内容：

- 岗位职责；
- 任职要求；
- 技能要求；
- 工作安排；
- 薪资和岗位基本信息。

模板或噪声：

- 公司统一介绍；
- 企业文化宣传；
- 统一福利模板；
- 平台说明；
- 免责声明；
- 申请提示；
- 其他岗位推荐；
- 重复段落；
- HTML 残留、乱码和广告。

计算：

~~~text
NoiseRatio = 噪声文本 Token 数 / 全文 Token 数
~~~

| NoiseRatio | 分数 |
| ---: | ---: |
| ≤10% | 10 |
| >10% 且 ≤20% | 8 |
| >20% 且 ≤35% | 6 |
| >35% 且 ≤50% | 4 |
| >50% 且 ≤70% | 2 |
| >70% | 0 |

噪声比例只评价信息密度，不代表原文可以被删除。原始快照必须保留。

### B6. 结构与机器可抽取性（10 分）

| 检查项 | 参考分值 |
| --- | ---: |
| 职责、要求、优先条件边界清晰 | 3 |
| 列表项和句子结构完整 | 2 |
| 必须、优先、可选、否定等关系可区分 | 2 |
| 条件、范围和修饰关系未丢失 | 2 |
| 无严重乱码、截断或结构错乱 | 1 |

文本很长不等于可抽取性高。以下文本虽然包含技能词，但关系边界较差：

~~~text
熟悉 Python 优先 Java 至少 3 年本科负责开发测试以及其他安排
~~~

### B7. 原文表达的证据友好度（15 分）

检查原文是否清楚表达：

- 主体；
- 关系；
- 对象；
- 关系强度；
- 条件；
- 否定；
- 适用范围。

| 分数区间 | 判定 |
| ---: | --- |
| 13–15 | 大部分事实有明确主体、关系、对象和强度 |
| 9–12 | 主要信息清楚，少量要求依赖上下文 |
| 5–8 | 缩写、指代和并列关系较多 |
| 1–4 | 多数事实需要模型推测 |
| 0 | 几乎无法形成可靠声明 |

“技术基础良好，有相关经验优先”无法确定“相关经验”具体指什么，因此证据友好度较低。

## 7. C 类评分：抽取与证据质量（100 分）

这一项只有在抽取完成后计算。它评价模型输出和验证结果，不等同于 JD 文本质量。

### C1. 证据引用有效性（30 分）

当前 ARTIFEX 使用清洗结果中的 evidence segment ID：

~~~text
SpanValidity =
有效 evidence segment 引用数 / 抽取声明总数
~~~

| 有效率 | 分数 |
| ---: | ---: |
| ≥98% | 30 |
| 95%–97.99% | 27 |
| 90%–94.99% | 23 |
| 80%–89.99% | 17 |
| 60%–79.99% | 8 |
| <60% | 0 |

服务端必须验证：

1. 被引用的 segment ID 真实存在；
2. segment 属于当前清洗结果；
3. evidence segment 未被其他 JD 或其他版本错误引用；
4. 原始文本哈希与当前快照一致；
5. 引用片段不是模型凭空生成的文本。

字符级 start/end 位置可以作为未来增强能力，但当前契约的权威引用仍是 evidence_segment_ids。若要新增字符区间，必须升级数据 Schema 并补充兼容性测试。

### C2. 证据语义支持率（25 分）

独立验证器针对“原子声明 + 对应证据片段 + 必要上下文”输出：

~~~text
supported
contradicted
insufficient_evidence
~~~

计算：

~~~text
EntailmentRate =
supported 声明数 / 被验证声明总数
~~~

| 支持率 | 分数 |
| ---: | ---: |
| ≥98% | 25 |
| 95%–97.99% | 22 |
| 90%–94.99% | 18 |
| 80%–89.99% | 12 |
| 70%–79.99% | 6 |
| <70% | 0 |

例如：

~~~text
声明：该岗位必须掌握 Python
证据：了解 Python 者优先
结论：contradicted 或 insufficient_evidence
~~~

### C3. 关系强度、条件和否定识别（15 分）

目标关系类型：

~~~text
required
preferred
optional
mentioned
company_context
explicitly_not_required
unknown
~~~

当前生产 job-extraction Schema 1.3.0 只支持 required 和 preferred。其余类型属于本 Rubric 的目标分类，尚未形成当前生产抽取契约，不能在文档中当作已实现能力使用。

按错误率映射：

| 错误率 | 分数 |
| ---: | ---: |
| ≤2% | 15 |
| >2% 且 ≤5% | 12 |
| >5% 且 ≤10% | 8 |
| >10% 且 ≤20% | 4 |
| >20% | 0 |

重点防止：

- 把“优先”标成“必须”；
- 把公司背景中的技术栈标成岗位要求；
- 忽略“不要求某技能”的否定；
- 把条件句扩大成无条件要求；
- 把岗位名称中的技术词直接当成任职要求。

### C4. 实体归一化质量（15 分）

检查：

- 别名和缩写是否正确映射；
- 同名异义是否正确消歧；
- 上下位概念是否被错误合并；
- 新实体是否进入候选状态；
- raw value 是否完整保留；
- canonical value 是否有映射依据。

典型风险：

~~~text
React ≠ React Native
Java ≠ JavaScript
Python ≠ Python 数据分析
Spring 框架 ≠ 普通词“春季”
~~~

实体归一化分数应基于带人工标签的测试集计算准确率，而不是让模型自报置信度。

### C5. Schema、本体和逻辑约束（10 分）

检查：

- 实体类型是否合法；
- 关系类型是否合法；
- 薪资下限是否小于等于上限；
- 时间范围是否合理；
- 岗位关系是否连接正确类型的实体；
- required 与 explicitly_not_required 是否冲突；
- 同一字段是否违反基数约束；
- evidence segment 是否存在且属于当前快照。

| 约束通过率 | 分数 |
| ---: | ---: |
| 100% | 10 |
| ≥98% | 8 |
| ≥95% | 6 |
| ≥90% | 3 |
| <90% | 0 |

JSON Schema 只能保证结构正确，不能单独保证语义真实，因此必须保留独立语义校验。

### C6. 抽取过程可复现性（5 分）

| 信息 | 分值 |
| --- | ---: |
| 模型或 checkpoint 版本 | 1 |
| Prompt 版本 | 1 |
| 抽取 Schema 版本 | 1 |
| 验证器版本 | 1 |
| 实体库或本体版本 | 1 |

没有这些版本信息时，不能可靠比较两次评分的变化原因。

## 8. D 类评分：时效性（100 分）

`temporal_score` 是 v3 综合分的一级维度，但不改变 JD 静态内容质量。它回答“这条招聘数据在指定 `score_as_of` 时点是否及时、是否仍有足够新的状态证据”，由两个子项组成：

~~~text
temporal_score =
    0.40 × capture_latency_score
  + 0.60 × market_freshness_score
~~~

两个必要子项任一为 `null` 时，`temporal_score=null`。业务可以展示已知子项，但不得重算权重。

### 8.1 D1 采集时滞（40%）

采集时滞评价数据从来源发布到 ARTIFEX 首次采集的延迟：

~~~text
capture_lag_hours = collected_at - published_at
~~~

`temporal-policy-v2` 使用分段递减曲线，避免超过 14 天后直接降到最低档：

| capture_lag | capture_latency_score |
| --- | ---: |
| ≤24 小时 | 100 |
| >24 小时且 ≤72 小时 | 85 |
| >72 小时且 ≤7 天 | 80 |
| >7 天且 ≤14 天 | 70 |
| >14 天且 ≤30 天 | 60 |
| >30 天且 ≤60 天 | 45 |
| >60 天且 ≤90 天 | 30 |
| >90 天 | 15 |
| published_at 缺失 | null |

异常规则：

- `collected_at < published_at` 且超出允许的时区误差时，返回 `null` 并生成 `TEMPORAL_TIMESTAMP_CONFLICT`；
- 来源只提供日期、不提供时区时，必须保存解析时区和原始值；
- 批量历史数据导入不能伪装成实时采集，应使用 `source_type=historical_dataset` 并返回对应限制；
- `collected_at → extraction_completed_at` 是处理时延 SLO，应单独监控，不进入 JD 综合质量分。

### 8.2 D2 市场时效（60%）

市场时效优先使用最近一次可审计的岗位状态观察。对已观察为 active 的记录，建议使用来源策略中的半衰期计算：

~~~text
observation_age_days = score_as_of - status_observed_at

observed_recency_score =
    round(100 × 2 ^ (-observation_age_days / source_half_life_days), 1)
~~~

所有半衰期和回退上限都由 `temporal_policy_version` 管理。`temporal-policy-v2` 保持已核验 active 观察半衰期为 7 天，将发布时间估计半衰期调整为 60 天、最高 80 分，采集时间代理半衰期调整为 21 天、最高 60 分。发布时间和采集时间只能说明记录年龄，不能代替真实岗位状态。

状态和回退规则：

| 可用证据 | market_freshness_score | basis | current_active_count_eligible |
| --- | ---: | --- | ---: |
| 在有效期内明确观察为 active | observed_recency_score | observed_status | true |
| active 观察已超过来源 SLA | observed_recency_score | stale_observed_status | false |
| 明确观察为 closed 或 inactive | 0 | observed_status | false |
| unknown，但有 published_at | 发布时间衰减值，最高 80 | published_at_estimate | false |
| 仅有 collected_at，且来源策略允许近实时代理 | 采集时间衰减值，最高 60 | collected_at_proxy | false |
| 无可靠时间或来源策略禁止回退 | null | not_assessed | false |

回退估计只评价“数据年龄”，不等于岗位状态事实。无论估计分多高，只要没有满足 SLA 的 active 观察，`current_active_count_eligible` 都必须为 false。

#### 8.2.1 自动发现和人工导入的状态分流

状态证据必须按 `import_tasks.origin` 区分，而不是按数据来源类型、详情 URL 或是否存在来源绑定区分：

- `origin=manual`：继续使用详情页面刷新 Worker；页面返回明确、可审计的状态时追加观察，无法判断仍为 `unknown`。
- `origin=discovery`：首次自动导入时，把实际列表发现记录为 `active`；后续每次再次发现同一 `source_job_key` 时追加新的 `active` 观察，不重复抓取岗位详情页。
- 自动岗位所属 endpoint 成功完整扫描、自然翻页到底、无截断、无无效条目，且本轮任何 endpoint 都没有再次发现该岗位时，追加 `inactive`。
- 增量扫描提前终止、重复分页、抓取失败、返回条目少于来源声明总量或者仅覆盖部分 endpoint 时，不推断缺失岗位已经停止招聘。
- 已判 `inactive` 的自动岗位再次出现时追加 `active`；所有状态变化保留完整追加历史，并按岗位、发现运行和状态幂等去重。
- 人工导入岗位即使绑定了自动发现数据源，也不因列表出现或缺失改变原有页面刷新语义。

### 8.3 状态观察契约

建议状态：

~~~text
active
inactive
closed
unknown
~~~

每次状态观察是追加事件，不直接覆盖历史：

~~~text
job_status_observations
- observation_id
- workspace_id
- raw_posting_id
- observed_status
- observed_at
- evidence_type
- evidence_digest
- source_snapshot_ref
- classification_policy_version
- confidence
- observation_origin
- created_at
~~~

字段语义：

- `observed_status`：采集系统或输入数据明确观察到的状态；
- `observed_at`：证据实际产生的时间，不是数据库写入时间；
- `evidence_type`：`source_api`、`page_marker`、`http_state`、`partner_feed`、`manual_review` 或 `imported_metadata`；
- `evidence_digest`：观察证据的不可变摘要；
- `source_snapshot_ref`：可选的原始响应或对象存储引用；
- `observation_origin`：区分实时采集、合作方数据和历史回填；
- `confidence`：对状态解析结果的置信度，不得替代状态本身。

为便于查询，可以维护最新状态投影，但 PostgreSQL 中的追加观察记录是审计权威。投影可以重建，不能删除相互矛盾的历史观察。

### 8.4 状态判断硬规则

1. 没有页面状态、招聘列表发现证据或已保存状态元数据时，`observed_status=unknown`；
2. 没有重新访问来源详情页或招聘列表时，不能声明岗位当前仍在招；
3. 不能因为发布时间较久就直接判定 closed；
4. 已关闭但记录完整的 JD 可以进入历史图谱，静态快照分保持不变；
5. 只有 active 证据未过期且满足来源策略时，才允许计入当前在招存量；
6. `activity_estimate` 只能作为概率估计，不能替代 `observed_status`；
7. 相互矛盾的观察不能静默覆盖，应按事件时间、证据优先级和分类策略版本生成冲突 finding；
8. 评分必须显式接收 `score_as_of`，禁止在纯函数内部隐式读取当前时间后生成不可复现结果。

### 8.5 状态刷新 Worker

`StatusRefreshWorker` 仅处理人工导入岗位，按以下流程运行；自动发现导入岗位由来源发现 Worker 直接追加列表状态观察：

~~~text
短事务认领最需要刷新的记录
    ↓
复制 URL、来源类型、旧状态和 claim identity
    ↓
提交事务并关闭会话
    ↓
通过共享 WebSearchService 获取状态证据
    ↓
解析 active / inactive / closed / unknown
    ↓
新短事务校验认领权并追加 observation
    ↓
更新最新状态投影并触发综合分重算
~~~

必须满足：

- 人工导入岗位的安全公网 URL 使用同一版本化分类器，不把 import API 的 URL 字段误当成已经抓取；规则未决时才允许 Agent LLM 读取有界页面文本；
- 遵守来源条款、访问频率、超时、重试和停止条件；
- 网络等待期间不持有数据库连接；
- 使用 `locked_by`、`attempt_count`、`locked_until` 和所有权校验；
- 刷新失败时保留旧观察，但让旧综合评测按 `valid_until` 过期；
- Agent LLM 的状态引用必须能在输入页面文本中逐字回验；证据、身份或置信度不足时返回 `unknown`。

### 8.6 时效输出示例

~~~json
{
  "score": 93.5,
  "capture_latency_score": 85.0,
  "market_freshness_score": 99.2,
  "score_as_of": "2026-08-22T08:00:00Z",
  "valid_until": "2026-08-23T06:00:00Z",
  "basis": "observed_status",
  "observed_status": "active",
  "status_observation_id": "jobobs_123",
  "status_observed_at": "2026-08-22T06:00:00Z",
  "activity_estimate": null,
  "current_active_count_eligible": true,
  "confidence": 0.94,
  "policy_version": "temporal-policy-v2"
}
~~~

在统计上必须继续区分：

- 新增岗位流量：时间窗口内新出现的唯一 VacancyEvent 数量；
- 在招岗位存量：某个时间点仍有活跃证据的唯一 VacancyEvent 数量；
- 页面抓取次数：不能直接当作新增招聘需求。

## 9. E 类评分：内容独立性（100 分）

`content_independence_score` 是独立的 JD 内容复用检测维度，用于评价当前 JD 在指定语料快照内包含多少独立的非模板岗位信息。它不参与 `jd-overall-policy-v4` 综合分，也不是法律意义上的原创性或抄袭结论。

方向性定义：

~~~text
content_independence_score = 100 - directional_derivation_risk_score
~~~

风险必须有方向。例如 A 比 B 更早且 B 大量复用了 A 的非模板内容，只降低 B 的独立性，不降低有证据支持的来源谱系根节点 A。来源先后无法判断时，不能为了凑分随意选择根节点。

### 9.1 四种情况

| 情况 | 岗位事件处理 | 证据计权 |
| --- | --- | --- |
| 同一岗位在多个平台同步发布 | 合并为一个 VacancyEvent | 只计一个独立来源谱系 |
| 同一企业刷新同一岗位 | 作为同一岗位的新版本或刷新 | 保留版本变化 |
| 同一企业模板化发布不同岗位 | 保留不同岗位事件 | 模板句降低独立信息权重 |
| 不同企业复制相似 JD | 保留不同岗位事件 | 不将复制文本当作独立事实支持 |

目标关系类型：

~~~text
UNIQUE_WITHIN_CORPUS
EXACT_CONTENT_DUPLICATE
SAME_POSTING_REPOST
REVISION_OF
TEMPLATE_SIMILAR_TO
CONTENT_DERIVED_FROM_CANDIDATE
UNRELATED
INCONCLUSIVE
~~~

`EXACT_CONTENT_DUPLICATE` 只表达正文哈希相同；它不能单独证明两个页面属于同一岗位，也不能单独决定哪个公司是来源。`CONTENT_DERIVED_FROM_CANDIDATE` 只在自动规则证据充分时成立；证据不足时输出 `INCONCLUSIVE`，不得改名为 `PLAGIARIZED`。

### 9.2 文本投影与模板剥离

相似度计算不能直接对原始全文执行。应先构建可追溯的 `content_projection`：

1. NFKC 归一化、大小写折叠、空白和标点标准化；
2. 保留职责、任职要求、技能、经验、学历和工作方式；
3. 标记公司介绍、统一福利、平台声明、申请提示、联系方式和免责声明；
4. 根据同企业或同来源的大规模重复段落生成版本化模板簇；
5. 从相似度主信号中排除模板和联系方式，但保留它们作为岗位事件判断的上下文；
6. 保存 projection 到原始 `evidence_segment_ids` 的映射，使每个复制片段都能回到原文。

B5 和 E 类评分的边界不同：B5 评价单份 JD 内模板噪声是否压低信息密度；E 类比较多份 JD 的非模板核心内容是否存在来源派生。模板段落不能在 E 类中再次作为“复制证据”重复扣分。

E 类只比较不同 `source_id` 的 JD。同一数据源内出现的重复、重发和版本更新由确定性去重与谱系治理处理，不生成跨源内容复用关系，也不降低内容独立性分。该约束同时由 PostgreSQL 候选召回、Qdrant 过滤、规则验证器和数据库写入保护执行。

建议保存：

~~~text
projection_text
projection_hash
projection_version
template_segment_ids
core_segment_ids
core_token_count
template_token_count
~~~

### 9.3 候选召回链路

~~~text
标准化文本
    ↓
SHA-256 精确重复
    ↓
排除同一 source_id
    ↓
PostgreSQL `pg_trgm` GiST KNN Top-K 近重复候选
    ↓
可选 Embedding + Qdrant Top-K 语义候选
    ↓
复制片段覆盖率和段落级词法验证
    ↓
结合企业、标题、地点、时间和来源上下文的方向性判断
    ↓
高置信规则自动确认；证据不足自动输出 INCONCLUSIVE
    ↓
生成内容关系、来源谱系和独立性分数
~~~

不同企业之间，即使正文高度相似，也不能只凭文本相似度合并为一个岗位事件。

候选召回是为了减少成对比较数量，不是最终证据。`jd-provenance-detector-v4` 复用 PostgreSQL `pg_trgm`：每份 JD 只增量维护一条版本化文本投影；精确哈希走 B-tree，近重复召回走包含 `workspace_id + projection_version + projection_text` 的复合 GiST 索引，以 `<->` KNN 排序且最多返回配置的 Top-K（默认 100）。召回时先排除同一 `source_id`，结果仍须回到原始 5-gram 集合和复制片段做精确校验，不能把 trigram 相似度直接当作抄袭结论。迁移只在首次建索引时按 500 条 keyset 批次回填历史数据；正常新增岗位不重建、不遍历整个 Workspace 语料。

### 9.4 Embedding 模型与 Qdrant 方案

Embedding 是语义候选召回增强，不是内容独立性评分的硬依赖。当前行为：

- `lexical_only`：精确哈希、PostgreSQL `pg_trgm` GiST KNN、n-gram 和复制片段验证完整可用；
- `lexical_and_embedding`：在词法候选之外，补充措辞不同但职责结构相近的 Top-K 候选；
- Embedding 或 Qdrant 暂时不可用时，降级为 `lexical_only` 并记录 limitation，不使已成功的 JD 解析失败；
- Embedding 相似度绝不能直接生成重复关系或“抄袭”结论。

当前 ARTIFEX 已有 OpenAI-compatible `EmbeddingProvider`、Qdrant 客户端和独立 Embedding 设置，默认配置模型为 `Qwen/Qwen3-Embedding-0.6B`、向量维度为 1024，但 `embedding_enabled` 默认关闭。v4 已复用这套基础设施，没有新建第二套客户端，并在 point payload 中保存 `source_id`，召回时排除同源向量。

Embedding 配置和 Agent 聊天 LLM 的边界：

- 可以使用同一服务商或网络出口；
- Embedding 使用 `/embeddings`、独立模型名、维度、批量和超时配置；
- 不能把 Agent 聊天模型名称直接当成 Embedding 模型；
- 任一模型变更都需要新建或重建对应 Qdrant collection，禁止在同一 collection 混用不同维度或投影版本。

建议向量文本：

~~~text
岗位标准化标题
+ 非模板职责段落
+ 非模板任职要求段落
+ required / preferred 关系标记
~~~

电话、邮箱、URL、薪资数字和平台声明不进入主向量。它们可以作为确定性上下文信号，但不应污染语义相似度或扩大敏感信息暴露。

Qdrant point 至少携带：

~~~text
workspace_id
raw_posting_id
job_version_id
projection_hash
projection_version
embedding_model
embedding_dimension
~~~

point ID 由 `workspace_id + raw_posting_id + projection_hash + embedding_model` 确定性生成，相同正文和模型可跨评测复用。新增 JD 只生成并 upsert 当前目标的一条向量，然后借助持久化 payload index，按 `workspace_id + projection_version + embedding_model + embedding_dimension` 过滤执行 Qdrant Top-K，并在查询阶段排除当前 `raw_posting_id` 的全部历史 point；不会为每次评分重新读取或嵌入整套语料。返回的 ID 必须再按当前 Workspace 从 PostgreSQL 显式取回原文并执行词法证据校验。Qdrant 是可重建检索投影；关系、评分、证据片段和自动决策状态的权威记录仍在 PostgreSQL。

初始执行参数可从以下范围开始压测，而不是作为永久契约：

| 参数 | 初始范围 |
| --- | --- |
| Embedding batch size | 32–128 |
| Qdrant Top-K | 20–50 |
| 5-gram Jaccard 主阈值 | 0.82 起步，按标注集校准 |
| 轻微改写兜底 | Jaccard 不低于 `max(0.50, 主阈值 - 0.30)`，且复制片段覆盖率不低于 0.65 |
| 自动未决策略 | 方向或复制证据不足时输出 `INCONCLUSIVE`，不创建审核任务 |

### 9.5 成对证据与方向性风险

每个候选对先计算 0 到 1 的原始指标：

~~~text
copied_span_ratio
ngram_jaccard
semantic_similarity
template_overlap_ratio
metadata_consistency
chronology_confidence
~~~

`copied_span_ratio` 不再把“相似段落”整段按 100% 复制计数。v3 使用 `RapidFuzz` 的 LCS 对齐和 matching blocks，在归一化段落对之间寻找长度至少为 5 个字符的实际匹配块，只保留复制覆盖达到 50% 的段落，并按目标 JD 中实际匹配字符占核心字符数的比例累计。这样既能容忍局部改词，也不会因一个相似段落把整份 JD 的复制覆盖率抬到 100%。

成对词法验证采用双路径：`ngram_jaccard` 达到配置主阈值即可进入关系分类；未达到主阈值时，只有同时满足轻微改写 Jaccard 下限和 0.65 复制片段覆盖率才可继续。自动支持还要求复制片段覆盖率不低于 0.65 且来源方向可信；否则只保留候选或不生成关系。

其中 `semantic_similarity` 必须经过模型和语料校准映射到 0 到 1，不能把原始 cosine 值直接当概率。模板剥离后的初始文本复用信号：

~~~text
text_reuse_signal =
    0.55 × copied_span_ratio
  + 0.30 × ngram_jaccard
  + 0.15 × calibrated_semantic_similarity
~~~

时间方向必须单独作为决策闸门：

1. `chronology_confidence` 达到策略阈值后，才允许确定 `source → target`；
2. 可信顺序优先使用来源发布时间，其次是 `first_seen_at`，最后才是采集时间；
3. 时间缺失或冲突时，关系为 `INCONCLUSIVE`，不能仅按较小 ID 或数据库创建时间选择来源；
4. 精确正文相同但企业、标题、地点不一致时，仍需区分同岗位转载与跨企业复制。

当方向成立时：

~~~text
directional_derivation_risk_score = round(100 × text_reuse_signal, 1)
content_independence_score = round(100 - max_directional_risk, 1)
~~~

每个高风险结果必须保存实际复制片段在左右 JD 中的 segment 引用。没有可定位词法片段时，Embedding 只能支持“需要比较”，不能支持“内容已派生”。

### 9.6 关系决策和独立性分数

| 情况 | relation | content_independence_score |
| --- | --- | ---: |
| 在有效语料中无候选，检测覆盖满足策略 | UNIQUE_WITHIN_CORPUS | 100 |
| 有证据支持的来源谱系根节点 | UNIQUE_WITHIN_CORPUS 或根节点角色 | 100 |
| 同一岗位的非根转载记录 | SAME_POSTING_REPOST | 0–20，由新增独立内容比例决定 |
| 精确正文重复的非根记录 | EXACT_CONTENT_DUPLICATE | 0 |
| 同企业模板复用、核心岗位内容不同 | TEMPLATE_SIMILAR_TO | 按非模板独立内容比例计算 |
| 跨企业大量复用、来源方向可信且关系已支持 | CONTENT_DERIVED_FROM_CANDIDATE | 100 - directional_derivation_risk_score |
| 派生候选尚未达到自动支持 | INCONCLUSIVE | null |
| 相似度高但来源方向不可信 | INCONCLUSIVE | null |
| 没有足够语料覆盖 | 不生成结论 | null |

`UNIQUE_WITHIN_CORPUS=100` 不代表全网原创。结果必须和 `corpus_scope`、`corpus_snapshot_id`、候选召回模式一起展示。

为兼容既有 v2 JSON，字段名暂保留为 `review_status`，但当前运行时只允许两个自动状态：

~~~text
candidate
auto_supported
~~~

`auto_supported` 表示确定性规则证据足以支持关系；`candidate` 表示自动规则无法确认。两者都不会创建人工任务，只有 `auto_supported` 的方向性关系可以确定 lineage root 和独立支持权重。

对于自动规则：

- 精确哈希和可定位的近重复片段可以形成高置信自动关系；
- Embedding 只补充 Top-K 候选召回，不能直接提交关系或最终总分；
- 来源方向、复制片段或阈值不足时自动输出 `INCONCLUSIVE`；
- 内容复用检测不提供 LLM 裁决、人工复核命令、审核队列或审核人字段。

### 9.7 统计权重

一个 JD 被复制到十个平台时：

~~~text
页面数量              = 10
独立岗位事件数量      = 1
独立来源谱系数量      = 1
~~~

图谱事实的支持度应按独立来源谱系根节点计数，而不是按 URL 数量计数。否则复制次数越多，错误事实的置信度反而越高。

建议单独保存：

~~~text
duplicate_cluster_id
duplicate_relation
lineage_root_id
content_novelty_score
independent_signal_weight
~~~

`independent_signal_weight` 用于事实支持度，不能简单等同于 `content_independence_score / 100`。同一岗位的转载即使增加少量描述，也不应把同一事实计成多个独立来源。图谱事实支持度应按经过确认的 `lineage_root_id` 去重。

“抄袭”属于需要法律和业务证据支持的结论。系统使用 `TEMPLATE_SIMILAR_TO`、`SAME_POSTING_REPOST` 或 `CONTENT_DERIVED_FROM_CANDIDATE`，不应仅凭文本相似度标记 `PLAGIARIZED`。

### 9.8 PostgreSQL 权威关系模型

建议新增追加式 `job_content_relations`：

~~~text
relation_id
workspace_id
left_raw_posting_id
right_raw_posting_id
relation_type
relation_direction
candidate_source_raw_posting_id
lineage_root_id
exact_hash_match
copied_span_ratio
ngram_jaccard
semantic_similarity
template_overlap_ratio
metadata_consistency
chronology_confidence
directional_derivation_risk_score
left_evidence_segment_ids
right_evidence_segment_ids
corpus_snapshot_id
candidate_recall_mode
detector_version
embedding_model_version
decision_source
review_status
assessed_at
~~~

实现约束：

- 左右 ID 使用确定性顺序保存，并用方向字段表达来源和目标；
- 对 `(workspace_id, ordered_pair, detector_version, corpus_snapshot_id)` 建唯一约束；
- 分数、关系、证据和自动决策状态存 PostgreSQL；`decision_source` 固定为 `rule`，`review_status` 仅允许 `candidate/auto_supported`；
- Qdrant 只保存可重建向量和过滤 payload；
- 当前在关闭数据库会话后，以确定性 point ID 同步 upsert Qdrant，再在最终保存事务中记录 PostgreSQL 投影状态；保存失败后的 point 不具业务权威，重试会直接复用；
- 若运行规模或故障恢复要求提高，可把这一步迁移到 Outbox，但不能把 Qdrant 当成评分权威；
- Detector 或语料升级产生新关系版本，不原地改写旧审计结果。

### 9.9 ImportWorker 与已发布岗位版本的内容来源评测和降级策略

~~~text
ImportWorker 完成 JD 抽取和 A/B/C 评分
    ↓
短会话读取状态证据并构建当前 JD 的不可变 DTO
    ↓
关闭数据库会话
    ↓
执行精确哈希和词法候选召回
    ↓
若启用 Embedding：只生成/复用当前 JD 向量并查询 Qdrant Top-K
    ↓
定位复制片段并计算成对指标
    ↓
规则自动决策；边界候选保持 INCONCLUSIVE，不生成审核任务
    ↓
计算指定 score_as_of 的 D、独立 E 结果与 A/B/C/D 综合分
    ↓
原 ImportWorker 在保存事务中复核 claim，保存岗位、证据和一条 v3 评分

通过手工创建/编辑/恢复或 AI 生成/优化发布新岗位版本时，流程改为：

~~~text
ExtractionRevisionService 发布新的 JobVersion
    ↓
同一事务追加 job.quality.scoring.requested Outbox 事件
    ↓
JobQualityScoringWorker 租约认领并读取版本、来源、清洗结果和基线抽取
    ↓
关闭数据库会话，执行 A/B/C 与 D/E 评分
    ↓
以 revision_id + raw_posting_id 生成确定性 ExtractionRun/Evaluation ID
    ↓
在新短事务中保存评分、证据和语料投影；事件成功后标记 processed
~~~
~~~

降级规则：

- Embedding API 失败、维度不匹配或 Qdrant 不可用：回退 `lexical_only`，记录明确 limitation；
- 内容复用检测本身不调用 LLM；A/B/C 评测 LLM 失败时按评分任务重试，E 的确定性高置信关系和 `INCONCLUSIVE` 状态不受影响；
- 语料快照不完整：`content_independence_score=null`，不能给 100；
- PostgreSQL 关系、语料快照和评分使用确定性 ID、唯一约束或 claim 复核保持幂等；
- Qdrant point 使用与评测无关的确定性 ID，相同投影不会重复嵌入；
- Embedding/Qdrant 失败降级为 `lexical_only`；A/B/C LLM 失败仍按导入失败处理，不保存伪造结果。

## 10. AI 幻觉防控与图谱发布闸门

### 闸门一：模型只做候选抽取

模型输出先进入 candidate 状态，不得直接写入 Neo4j 或正式事实表。

推荐状态：

~~~text
candidate
supported
disputed
rejected
published
~~~

### 闸门二：每个声明必须绑定证据

目标结构示例：

~~~json
{
  "raw_value": "Python",
  "canonical_candidate_id": "skill:python",
  "relation": "REQUIRES",
  "strength": "required",
  "assertion_type": "explicit",
  "evidence": {
    "snapshot_id": "snapshot_123",
    "evidence_segment_ids": ["seg_abc123"]
  }
}
~~~

服务端重新验证引用，不信任模型自己生成的引用文本。

### 闸门三：结构约束与语义约束分离

JSON Schema 可以检查：

- 字段是否存在；
- 类型是否正确；
- 枚举是否合法；
- JSON 是否可解析；
- evidence segment ID 是否满足格式。

它不能单独检查：

- 证据是否真正支持声明；
- “优先”是否被错误理解为“必须”；
- 否定条件是否丢失；
- 公司介绍是否被误抽为岗位要求；
- 实体归一化是否正确。

这些必须由独立验证器、规则和本体约束完成。

### 闸门四：逐条语义验证

验证器只接收：

- 原子声明；
- 对应证据片段；
- 必要上下文。

验证器不应简单复用原抽取模型的自我确认结果。

### 闸门五：置信度校准

最终置信度应由校准数据得到，不应直接采用模型输出的 0.95。可使用以下特征：

- 证据引用是否有效；
- 语义支持结果；
- 抽取模型分数；
- 来源历史质量；
- 数据新鲜度；
- 独立来源数量；
- 是否来自复制模板；
- 是否违反本体约束；
- 实体归一化置信度。

新技能实体、冲突薪资、冲突学历和低证据事实应进入 candidate、disputed 或人工复核状态。

## 11. 分数解释与默认决策

### 11.1 分数区间

以下区间优先解释 `jd_overall_score`；`jd_snapshot_quality_score` 只说明静态数据与抽取质量，不能单独用于“当前岗位”排序。

| jd_overall_score | 解释 | 默认处理 |
| ---: | --- | --- |
| 90–100 | 高质量 | 可优先自动处理 |
| 75–89 | 基本可用 | 可自动处理，保留审计信息 |
| 60–74 | 风险较高 | 进入抽样或人工复核 |
| <60 | 低质量 | 暂缓进入正式图谱 |
| null | 五维评测不完整或已过期 | 展示静态分和缺失原因，不参与当前综合排序 |

这些是初始运营阈值，应在 Gold 标注集上校准，不能代替真实 Precision、Recall 和人工验收。

### 11.2 建议硬门槛

| 条件 | 决策 |
| --- | --- |
| raw_text 为空 | reject |
| 缺少原始文本或快照 | graph_eligibility=false |
| Schema 校验失败 | 不发布正式事实 |
| evidence segment 无法匹配 | candidate 或 human_review |
| content_quality_score < 70 | 人工复核或重新清洗 |
| extraction_evidence_score < 85 | 不自动发布正式图谱边 |
| 有严重逻辑冲突 | disputed 或 human_review |
| observed_status=unknown | 可以进入历史分析，但不计入当前 active |
| observed_status=closed 或 inactive | `current_active_count_eligible=false`，静态快照分不变 |
| temporal_score=null | `jd_overall_score=null`，显示缺失依据 |
| temporal 评测超过 valid_until | `score_status=expired`，触发刷新 |
| content_independence_score=null | 仅在内容复用区域显示“无法确认”，不改变 `jd_overall_score`，不创建审核任务 |
| SAME_POSTING_REPOST 或 EXACT_CONTENT_DUPLICATE | 事实支持度按 lineage root 去重 |
| INCONCLUSIVE | 不作为内容派生结论，不自动删除 JD |

实际阈值必须按任务和风险分级配置。例如，技能提及和新技能实体的自动发布阈值不应相同。

### 11.3 graph_eligibility、当前在招资格与总分

`graph_eligibility` 和 `current_active_count_eligible` 是两个不同硬门槛，都不是总分的同义词：

- 总分高但没有原始快照：仍然不能进入正式图谱；
- 总分中等但证据完整：可以作为候选或研究数据；
- 总分高但某条声明被 contradicted：该条声明必须拒绝或争议化；
- 岗位已关闭但证据链完整：可以进入历史版本。
- 静态分高但状态未知或过期：不能计入当前在招存量；
- 内容独立性低但证据完整：可以保留历史记录，但同一来源谱系不能重复增加事实支持度。

## 12. 推荐输出结构

下面展示当前 v3 核心输出。机器契约 `contracts/data/jd-quality-evaluation.schema.json` 已破坏性升级为 2.0.0，并与 Pydantic、fixture、持久化和 API 同步。正式结果还包含 A/B/C/D/E 的完整 `dimension_scores`；此处只省略重复细项，字段约束以机器契约为准。

~~~json
{
  "schema_version": "2.0.0",
  "jd_id": "jd_001",
  "snapshot_id": "snapshot_001",
  "rubric_version": "jd_comprehensive_rubric_v3.0",
  "score_scope": "as_of_comprehensive",
  "score_status": "scored",
  "score_as_of": "2026-08-22T08:00:00Z",
  "valid_until": "2026-08-23T06:00:00Z",
  "missing_dimensions": [],
  "scores": {
    "data_record_score": 88.0,
    "content_quality_score": 81.0,
    "extraction_evidence_score": 92.0,
    "temporal_score": 93.5,
    "content_independence_score": 70.0,
    "jd_snapshot_quality_score": 85.9,
    "jd_overall_score": 84.8
  },
  "temporal": {
    "capture_latency_score": 85.0,
    "market_freshness_score": 99.2,
    "capture_lag_hours": 36.0,
    "basis": "observed_status",
    "policy_version": "temporal-policy-v2"
  },
  "status": {
    "observed_status": "active",
    "status_observation_id": "jobobs_123",
    "status_observed_at": "2026-08-22T06:00:00Z",
    "confidence": 0.94,
    "activity_estimate": null,
    "current_active_count_eligible": true
  },
  "content_provenance": {
    "relation": "TEMPLATE_SIMILAR_TO",
    "lineage_root_id": "raw_job_789",
    "directional_derivation_risk_score": 30.0,
    "independent_signal_weight": 0.7,
    "corpus_scope": "workspace",
    "corpus_snapshot_id": "jdcorpus_20260822_001",
    "corpus_record_count": 5000,
    "candidate_recall_mode": "lexical_and_embedding",
    "detector_version": "jd-provenance-detector-v4",
    "embedding_model": "Qwen/Qwen3-Embedding-0.6B",
    "embedding_dimension": 1024,
    "review_status": "auto_supported"
  },
  "usage": {
    "allow_extraction": true,
    "graph_eligibility": true,
    "allow_formal_graph_publish": true,
    "allow_ontology_expansion": false
  },
  "findings": [
    {
      "dimension": "E_content_independence",
      "severity": "minor",
      "message": "检测到企业统一模板段落，已从核心内容相似度中排除",
      "evidence_segment_ids": ["seg_company_template"]
    }
  ],
  "limitations": [
    "内容独立性仅在 corpus_snapshot_id 指定的授权语料范围内成立",
    "未从外部企业数据源核实企业身份",
    "TEMPLATE_SIMILAR_TO 不构成法律意义上的抄袭结论"
  ],
  "versions": {
    "score_policy_version": "jd-overall-policy-v4",
    "cleaning_schema_version": "1.0.0",
    "extraction_schema_version": "1.3.0",
    "extractor_version": "extractor_v1",
    "verifier_version": "verifier_v1",
    "ontology_version": "ontology_v1",
    "temporal_policy_version": "temporal-policy-v2",
    "provenance_detector_version": "jd-provenance-detector-v4",
    "embedding_model_version": "Qwen/Qwen3-Embedding-0.6B"
  }
}
~~~

### 12.1 findings 要求

每个 finding 至少包含：

- dimension；
- severity；
- 人类可读的 message；
- 能定位问题的 evidence_segment_ids，或明确声明 evidence_not_available；
- 可选的 machine_reason_code；
- 可选的 remediation。

评分结果没有 finding 时，也应输出空数组，不能省略字段。

### 12.2 API 与消费者语义

当前 API 遵循以下边界：

- 沿用 `GET /api/v1/imports/{task_id}/items` 和 `GET /api/v1/jobs/{job_id}`，其 `quality_scores` 已破坏性升级为 v3 摘要，不提供 v2 响应回退；
- 摘要包含 Rubric/Schema、五个一级分数、两个总分、`score_status`、`score_as_of`、`valid_until`、缺失维度、语料快照和算法版本；
- 完整 `evaluation_result` 当前只保存在 PostgreSQL，尚未新增独立 HTTP 详情接口；
- 成对内容关系和复制片段通过分页审计资源查询，不能无限嵌入 JobDetail；
- `score_as_of`、模型版本、策略版本、系统分数和 relation 均为 response-only，客户端不能直接 PATCH；
- 内容复用关系没有人工复核命令，客户端不能覆盖系统生成的关系和证据；
- 前端必须同时展示“快照质量”和“截至某时点的综合分”，并在 `partial`、`expired`、`lexical_only` 或有限语料覆盖时展示原因；
- 排序时不得把 `null` 当 0，也不得把旧 v2 的 `jd_quality_score` 和新 v3 的 `jd_overall_score` 混在同一列比较。

## 13. 评分实现伪代码

~~~python
def evaluate_snapshot(record, extraction):
    data_score = score_data_record(record)
    content_score = score_content(
        raw_text=record.raw_text,
        cleaning_result=record.cleaning_result,
        metadata=record.metadata,
    )
    evidence_report = validate_evidence(
        extraction=extraction,
        cleaning_result=record.cleaning_result,
    )
    extraction_score = score_extraction_evidence(evidence_report)

    snapshot_score = round(
        0.30 * data_score
        + 0.45 * content_score
        + 0.25 * extraction_score,
        1,
    )
    hard_gate = (
        bool(record.raw_text.strip())
        and evidence_report.schema_valid
        and evidence_report.evidence_valid
    )

    return SnapshotScores(
        data_record_score=data_score,
        content_quality_score=content_score,
        extraction_evidence_score=extraction_score,
        jd_snapshot_quality_score=snapshot_score,
        graph_eligibility=hard_gate,
    )


def evaluate_temporal(record, latest_observation, *, score_as_of, policy):
    capture_score = score_capture_latency(
        published_at=record.published_at,
        collected_at=record.collected_at,
        policy=policy,
    )
    freshness_score = score_market_freshness(
        latest_observation=latest_observation,
        published_at=record.published_at,
        collected_at=record.collected_at,
        score_as_of=score_as_of,
        policy=policy,
    )

    if capture_score is None or freshness_score is None:
        return TemporalAssessment(
            score=None,
            status="not_assessed",
            valid_until=None,
        )

    return TemporalAssessment(
        score=round(0.40 * capture_score + 0.60 * freshness_score, 1),
        status="scored",
        valid_until=policy.valid_until(score_as_of),
    )


async def evaluate_content_independence(
    record,
    *,
    corpus_snapshot,
    detector,
    embedding_retriever=None,
):
    lexical_candidates = detector.retrieve_lexical_candidates(
        record,
        corpus_snapshot,
    )
    semantic_candidates = []
    recall_mode = "lexical_only"
    if embedding_retriever is not None:
        try:
            semantic_candidates = await embedding_retriever.top_k(
                record.content_projection,
                workspace_id=record.workspace_id,
                corpus_snapshot_id=corpus_snapshot.snapshot_id,
            )
            recall_mode = "lexical_and_embedding"
        except EmbeddingUnavailable:
            pass

    relations = detector.assess_pairs(
        record,
        deduplicate(lexical_candidates + semantic_candidates),
    )
    return derive_independence_score(
        relations,
        corpus_snapshot=corpus_snapshot,
        recall_mode=recall_mode,
    )


def compose_v3(snapshot, temporal, provenance, *, score_as_of):
    missing = []
    if temporal.score is None:
        missing.append("temporal")
    if provenance.content_independence_score is None:
        missing.append("content_independence")
    required = [
        snapshot.data_record_score,
        snapshot.content_quality_score,
        snapshot.extraction_evidence_score,
        temporal.score,
    ]
    if any(score is None for score in required):
        return ComprehensiveScores(
            jd_snapshot_quality_score=snapshot.jd_snapshot_quality_score,
            temporal_score=temporal.score,
            content_independence_score=provenance.content_independence_score,
            jd_overall_score=None,
            score_status="partial",
            missing_dimensions=missing,
            score_as_of=score_as_of,
            valid_until=temporal.valid_until,
        )

    overall = round(
        (
            0.20 * snapshot.data_record_score
            + 0.30 * snapshot.content_quality_score
            + 0.20 * snapshot.extraction_evidence_score
            + 0.15 * temporal.score
        ) / 0.85,
        1,
    )
    return ComprehensiveScores(
        jd_snapshot_quality_score=snapshot.jd_snapshot_quality_score,
        temporal_score=temporal.score,
        content_independence_score=provenance.content_independence_score,
        jd_overall_score=overall,
        score_status="scored",
        missing_dimensions=missing,
        score_as_of=score_as_of,
        valid_until=temporal.valid_until,
        graph_eligibility=snapshot.graph_eligibility,
    )
~~~

伪代码强调评分职责，不表示把所有步骤放进一个请求或事务。实际实现时，模型调用、状态访问、向量检索、规则校验和数据库写入必须保持职责分离。不要在 Router 中直接完成评分算法，不要在外部调用期间持有数据库会话，也不要让 LLM 直接写入分数、内容关系或正式图谱。

## 14. 当前 ARTIFEX 契约与实现映射

### 14.1 当前已实现基础

| 当前能力 | 位置 | 现状 |
| --- | --- | --- |
| 原始 JD 保存与正文哈希 | backend/src/artifex/ingestion/import_service.py | 已有 raw_text 和 content_hash 处理 |
| 确定性清洗、分段、重复段删除 | backend/src/artifex/cleaning/job_posting.py | 已有清洗结果和 evidence segment |
| 清洗结果契约 | contracts/data/job-cleaning.schema.json | 当前版本为 1.0.0 |
| LLM 岗位抽取契约 | contracts/data/job-extraction.schema.json | 当前版本为 1.3.0 |
| 抽取结果 evidence 引用校验 | backend/src/artifex/evaluation/dataset_quality.py、backend/src/artifex/extraction/job_posting.py | 已校验 evidence_segment_ids 是否存在 |
| 统一 JD 评分契约 | contracts/data/jd-quality-evaluation.schema.json | v2.0.0，严格五维 v3 Schema，`additionalProperties=false` |
| A/B/C 后置评分器 | backend/src/artifex/evaluation/job_quality.py | 抽取成功后隔离调用 B 文本评测与 C 声明验证；C2-C4、findings 和总分由服务端确定性计算 |
| D/E 与 v3 组合器 | backend/src/artifex/evaluation/job_comprehensive_quality.py | 版本化时效规则、内容投影、自动候选关系、A/B/C/D 综合分、partial/expired 与摘要投影 |
| 评分 Prompt | backend/src/artifex/llm/prompts/job_quality_evaluation.py | 版本 1.4.0，B/C 输入物理隔离并按不可信数据处理 |
| 评分持久化 | backend/src/artifex/models/job_quality.py | 原 `job_quality_evaluations` 直接承载 v3 结果、完整 JSON、LLM 原始响应和用量；完整版本身份允许追加重评 |
| 证据持久化 | backend/src/artifex/models/job_comprehensive_quality.py | 状态观察、语料快照/成员、成对内容关系和 Embedding 投影状态 |
| 数据库迁移 | database/postgres/migrations/versions/20260822_0053_upgrade_job_quality_to_v3.py、20260828_0078_add_incremental_jd_content_index.py 至 20260828_0082_reconcile_jd_quality_validity_window.py | v3 评分表、增量内容索引、自动关系、跨数据源约束、v4 快照身份和有效期约束均已迁移；当前单 head 为 `20260828_0082` |
| Worker 接入 | backend/src/artifex/ingestion/import_worker.py、backend/src/artifex/ingestion/job_quality_worker.py | 导入由 `ImportWorker` 完成 v3/v4 评分；任何新建、编辑、恢复、AI 生成或 AI 优化发布的新岗位版本由独立评分 Worker 消费 Outbox 请求并追加绑定到该版本的权威评分记录 |
| LLM 配置 | backend/src/artifex/ioc/provider.py | 评分器直接注入 `LLM_JOB_QUALITY_COMPONENT`，使用 `.env` 的 `job_quality` 场景路由到单一 `llm.json` profile |
| JD Embedding | backend/src/artifex/storage/qdrant/job_content.py | 版本化 collection、Workspace/语料过滤、确定性 point ID 和 Top-K 召回；关闭或失败时词法降级 |
| 查询摘要 | GET /api/v1/imports/{task_id}/items、GET /api/v1/jobs/{job_id} | 沿用现有 URL，`quality_scores` 破坏性升级为同一份 v3 摘要 |
| 状态刷新登记与调度 | backend/src/artifex/storage/postgres/job_status.py | 人工导入的安全公网 URL 登记详情刷新；自动导入的列表观察追加 active/inactive 并禁用详情刷新；claim 使用 SKIP LOCKED、lease 和完整 fencing identity |
| 自动岗位列表状态 | backend/src/artifex/storage/postgres/source_discovery.py、backend/src/artifex/ingestion/source_discovery/worker.py | 首次及重复发现写 active；只有所属 endpoint 成功完整扫描后缺失才写 inactive；人工导入绑定不参与 |
| 安全抓取与通用分类器 | backend/src/artifex/websearch/fetcher.py、backend/src/artifex/ingestion/job_status.py、backend/src/artifex/ingestion/job_status_llm.py | 状态刷新复用 WebSearch；v2 强规则识别明确结束文案和“未来结束日期 + 投递入口”，规则未决且岗位身份匹配时才把最多 3,200 字符的状态相关可见文本交给 Agent LLM，并逐字回验证据 |
| 独立状态 Worker | backend/src/artifex/ingestion/status_refresh_worker.py | 只追加 observation、不复制评分行；支持同步规则分类器和异步 LLM fallback，并在网络/LLM 等待期间释放数据库连接 |

### 14.2 当前运行时语义

当前生产者固定输出 `rubric_version=jd_comprehensive_rubric_v3.0`、`schema_version=2.0.0`、`score_scope=as_of_comprehensive` 和 `score_policy_version=jd-overall-policy-v4`。A/B/C 完整时计算 `jd_snapshot_quality_score`；A/B/C/D 完整时计算 `jd_overall_score`。E 缺失仍保持 `null` 并进入 `missing_dimensions`，但不改变 `score_status` 或综合分。查询时间超过 `valid_until` 时，API 投影为 `expired`，保留五个分项和静态快照分，但把当前综合分置为 `null`。

数据记录规则、证据引用、结构约束、D/E 和两个加权总分由服务端决定。B1–B7 由只看到正文与清洗片段的结构化 LLM 调用评测；C 调用只看到原子化声明及其引用证据，并只返回逐声明语义支持、关系强度和实体归一化判定，C2-C4 由服务端按固定公式计算。LLM 不能提交综合分、改写抽取结果或直接写数据库。全局 `ARTIFEX_LLM_CONCURRENCY` 同时约束解析、评分和状态语义 fallback；状态分类复用 Agent profile，但使用独立低 Token Prompt、最多 3,200 字符的相关页面文本、512 completion token 上限和零语义修复重试。模型名、Prompt 版本、用量和延迟进入 observation 证据。评分器同样复用 Agent 的 base URL、API key、model、timeout、retries、temperature、thinking 和 reasoning 配置，但保留独立 Prompt、输出模型和审计版本。进程内对完全相同的评分结构化请求执行有界缓存和并发 singleflight；缓存命中不重复计入 Token，数据库缓存则按岗位快照、抽取、Rubric、模型、Prompt、评测器和综合分策略的完整身份判断。

`ImportWorker` 先用短只读会话取得 Workspace 语料和最近状态观察，关闭会话后再访问 Embedding/Qdrant；保存前重新校验原导入 claim。所有非导入路径发布版本时使用的 `JobQualityScoringWorker` 采用同样的短会话、租约和确定性持久化边界。`embedding_enabled=false` 或调用失败时仍运行词法关系检测，并把 `candidate_recall_mode` 和 limitation 写入结果。A/B/C LLM 失败时，导入条目或版本评分任务按各自的失败/重试语义处理；D 缺失时生成合法 partial，E 缺失时只保留独立的无法确认状态，二者都不能伪装成零分。

### 14.3 仍未实现或仍是近似值的能力

以下内容不能因为通用状态刷新基础设施落地而标记为已实现：

- 真实来源 Gold 集和准确率试点；
- 独立外网出口、跨实例共享的来源限流/熔断和来源级监控告警；
- 没有观察时仍只使用发布时间/采集时间规则，绝不猜测 active；
- 状态变化不会新增或覆盖 `job_quality_evaluations`；当前摘要在查询时确定性重算，静态评测行保持不变；
- SAME_POSTING_REPOST、REVISION_OF、TEMPLATE_SIMILAR_TO 等关系已有确定性候选规则，但尚未经过离线 Gold 集校准；边界候选按产品要求自动保持 `INCONCLUSIVE`，不建设 LLM/人工复核闭环；
- 近重复跨平台岗位事件归并、模板段落库和经校准的 lineage 独立计权；
- 字符级复制片段坐标；当前关系证据仍以左右 evidence segment ID 表达；
- Embedding/Qdrant 采用同步、幂等投影和词法回验，尚未改造成独立可恢复 Outbox；
- required、preferred、optional、mentioned、company_context、explicitly_not_required 全部关系类型；
- 字符级证据范围 start/end；
- 使用 Gold 标注集校准的语义支持率、实体归一化准确率和声明置信度；
- 依据 `allow_formal_graph_publish` 实际阻断 Outbox/Neo4j 投影的发布门禁；
- 完整评分结果的专用 HTTP 详情接口。

尤其要注意：

1. 当前 QualityReport.score 是数据集抽取质量的 0 到 1 分数，不等于本文的 content_quality_score；
2. 当前 evidence_valid 主要验证 evidence segment 引用是否存在，不等于完整的语义蕴含判断；
3. 当前生产抽取 Schema 只支持 required 和 preferred，不应在不升级 Schema 的情况下保存更多关系类型；
4. 当前 near_duplicate_cluster 表示近重复聚类信息，不等于已经完成岗位事件级别的重复关系判断。
5. `embedding_enabled=false` 时结果明确为 `lexical_only`；健康检查本身仍不能证明某条 JD 已成功建立向量投影。

## 15. v3 Rubric 与 v4 策略已落地结构及后续顺序

### 15.1 基线：导入路径沿用原 ImportWorker 的 v3 评分，已完成

当前已完成：

1. 复用 raw_text、cleaning_result、content_hash 和 extraction result；
2. 解析结束后复用 Agent LLM profile，分别执行隔离的 B 文本评测和 C 原子声明验证；
3. 服务端规则计算数据记录、结构约束、证据引用、D/E、静态快照分和 A/B/C/D 综合分；
4. 保存完整 v3 JSON、原始模型响应、Token、延迟、语料快照和算法版本；
5. 沿用导入条目和岗位详情 URL，`quality_scores` 直接返回 v3 摘要；
6. 正式 Schema 为 `contracts/data/jd-quality-evaluation.schema.json` v2.0.0；
7. 导入路径不新增第二张评分表，不双写同一评测；已发布岗位版本使用独立评分 Outbox/Worker 复用同一结果表和评分契约。
8. 手工创建、修订、恢复以及 AI 生成/优化都会创建新的岗位版本，并把评分请求与图谱发布事件分开投递；评分结果按岗位版本绑定，失败可由 Outbox 重试。

历史 v2 JSON 保留在数据库中，但现有接口只读取 `score_scope=as_of_comprehensive`，不提供兼容回退。

### 15.2 已完成：v3 契约和版本边界

`contracts/data/jd-quality-evaluation.schema.json` 已升级为 2.0.0，定义：

- `rubric_version=jd_comprehensive_rubric_v3.0`；
- `score_scope=as_of_comprehensive`；
- `score_status=scored|partial|not_assessed|expired`；
- 五个一级分数、静态快照分和综合分；
- `score_as_of`、`valid_until`、`missing_dimensions`；
- temporal 子对象和状态观察引用；
- content_provenance、语料范围和召回模式；
- A/B/C/D/E 完整 `dimension_scores`；
- findings、limitations、usage、versions；
- 所有 nullability、分数范围、时间格式和枚举；
- `additionalProperties=false`。

已同步更新：

- 代表性成功、partial、expired、lexical-only 和 inconclusive fixture；
- JSON Schema 自校验及 fixture 验证测试；
- Pydantic 严格模型和生产者；
- 导入条目摘要和岗位详情摘要；
- 静态 OpenAPI、运行时 FastAPI OpenAPI、示例和前端类型；
- Rubric、Schema、策略和 Detector 版本常量。

版本规则：不改写历史 v2 `evaluation_result` JSON；新生产者只生成 v3。API 是破坏性升级，不再把 v2 行映射成新响应。

### 15.3 已完成：PostgreSQL 权威模型

`job_quality_evaluations` 直接升级为唯一评分结果表；其余表只保存可重现 D/E 的证据和投影状态：

#### job_status_observations

追加保存每次岗位状态证据，字段见第 8.3 节。建议索引：

- `(workspace_id, raw_posting_id, observed_at DESC)`；
- `(workspace_id, observed_status, observed_at DESC)`；
- `evidence_digest` 的来源范围唯一约束，用于幂等去重。

#### job_content_relations

保存成对来源关系、方向性指标、复制片段和自动决策状态，字段见第 9.8 节。左右记录都必须属于当前 Workspace 或明确授权的共享语料范围。

#### job_content_corpus_snapshots

固定每次内容独立性评分实际比较了哪些数据：

~~~text
corpus_snapshot_id
workspace_id
corpus_scope
filter_definition
filter_digest
record_count
minimum_source_time
maximum_source_time
detector_policy_version
created_at
~~~

成员关系使用 `job_content_corpus_members(corpus_snapshot_id, raw_posting_id)` 或带摘要的不可变 manifest 保存。仅保存“全库”字符串而没有成员或可验证过滤定义，不足以重现评分。

#### job_embedding_projection_states

记录 Qdrant 投影状态，而不把向量本身当 PostgreSQL 业务事实：

~~~text
workspace_id
raw_posting_id
projection_hash
projection_version
embedding_model
embedding_dimension
qdrant_collection
qdrant_point_id
projection_status
indexed_at
last_error_code
retry_count
~~~

#### job_quality_evaluations（原表破坏性升级）

每次解析保存一条指定时点的 v3 结果：

~~~text
evaluation_id
workspace_id
raw_posting_id
cleaned_posting_id
extraction_id
job_version_id
status_observation_id
corpus_snapshot_id
rubric_version
schema_version
score_scope
score_policy_version
score_status
score_as_of
valid_until
data_record_score
content_quality_score
extraction_evidence_score
temporal_score
content_independence_score
jd_snapshot_quality_score
jd_overall_score
llm_assessment
evaluation_result
raw_response
input_tokens / output_tokens / latency_ms
created_at
~~~

约束：

- 0–100 分数使用明确 CHECK；
- policy-v3 的 `scored` 要求 A/B/C/D 和两个总分非空；E 可为 `null`，且不改变综合状态；
- policy-v2 历史记录继续要求 A/B/C/D/E 完整；`partial`、`not_assessed`、`expired` 的 nullability 由版本化 CHECK 与 Pydantic 同步约束；
- 时间列使用 UTC 时区时间；
- 评分、状态观察和语料快照受同一 Workspace 边界约束；
- 以 `(workspace_id, raw_posting_id, extraction_id, rubric_version)` 保证同一次解析只写一条 v3 评分；
- JD v3 迁移 `20260822_0053` 与 main 的 `20260820_0042 → 20260822_0052` 均接在共同祖先 `20260822_0051` 后，由 `20260822_0056` 合并为单一 head；隔离 PostgreSQL 已覆盖旧 `0055` 分支到 head 的 upgrade/downgrade/upgrade；
- 增量内容索引迁移 `20260828_0078` 接在当前共同基线 `20260827_0077` 后，已覆盖 500 条 keyset 批次回填、复合 GiST KNN 索引以及 `0078 → 0077 → 0078` 往返；
- 自动判定迁移 `20260828_0079` 删除未使用的人工复核字段，把内容关系约束收窄为 `rule + candidate/auto_supported`，并按 policy-v2/v3 分别约束综合分；若发现人工决策数据则拒绝迁移，避免静默丢失；
- 跨源约束迁移 `20260828_0080` 清理并拒绝同一 `source_id` 的内容关系，从数据库层固定“同源不判跨源复用”；
- v4 快照迁移 `20260828_0081` 将跨源语料范围和评分策略版本纳入不可变评分身份，防止旧 v2/v3 结果被静默解释为 v4；
- 有效期迁移 `20260828_0082` 对评分 `valid_until` 与当前状态证据窗口做一致性收口；当前 Alembic 单 head 为 `20260828_0082`；
- Neo4j 和 Qdrant 均为可重建投影，PostgreSQL 是权威。

### 15.4 已完成基础设施：来源状态刷新与动态组合

1. 定义版本化 `TemporalPolicy`，并以 `ExplicitPageStatusClassifier` 强规则加 `AgentLLMPageStatusClassifier` 保守 fallback 组成单一分类入口；
2. 已实现的 capture latency、market freshness 纯函数继续由版本化策略管理；
3. 已实现追加式状态观察 Repository，由人工来源详情刷新或自动招聘列表发现结果写入；
4. 人工导入使用带 claim、lease、重试、暂停、取消和幂等语义的独立状态刷新 Worker；自动导入复用来源发现 Worker 与完整扫描判定；
5. 状态新增或过期时不复制静态评测，而是在查询时重算 D 和当前综合分；
6. 列表和详情区分 active、stale、unknown、closed 和 expired；
7. 人工导入的安全公网来源进入详情刷新队列；规则只在已确认岗位身份但状态未决时调用 Agent LLM。自动岗位按招聘列表实际出现或成功完整扫描后的缺失判断，人工绑定不误入该链路；
8. 真实来源 Gold 页面、准确率报告和独立网络出口仍是生产验收条件。

### 15.5 已完成基线：确定性内容来源检测

当前已在不依赖 Embedding 的情况下形成可运行闭环：

1. 建立版本化 content projection 和模板段落识别；
2. 复用 SHA-256 精确重复；
3. 以 PostgreSQL `pg_trgm` 复合 GiST KNN 索引形成 Workspace 隔离、Top-K 有界的运行时候选召回；
4. 计算复制片段覆盖率、n-gram Jaccard、企业/标题/地点和时间特征；
5. 保存实际左右 evidence segment；
6. 输出高置信关系、`lexical_only` 覆盖信息和独立性分数；
7. 高相似但方向不明的记录保持 `INCONCLUSIVE`。

Embedding 未启用或故障时，结果明确记录 `lexical_only`；语料只有当前 JD 或关系方向证据不足时保持 `null`/`INCONCLUSIVE`。

### 15.6 已完成基础、仍待校准：Embedding 和自动未决策略

1. 复用现有 `EmbeddingProvider` 和 Qdrant 客户端；
2. 为 JD 建立独立、版本化、Workspace 隔离的 collection；
3. 当前由 `ImportWorker` 只为目标 JD 生成或复用一条 point 并同步 upsert，再以 payload 过滤查询 Top-K；不加载或重新向量化全量语料；
4. 对未命中强词法规则的 JD 执行 Top-K 召回；
5. 词法重新验证每个语义候选，生成可定位复制片段；
6. 规则无法决定的候选保持 `INCONCLUSIVE`，自动标记为无法确认，不进入人工或 LLM 审核；
7. PostgreSQL 约束只允许 `decision_source=rule` 和 `review_status=candidate|auto_supported`，不保存审核人、审核时间或审核理由；
8. Embedding 使用独立 `ARTIFEX_EMBEDDING_*` 模型和维度配置；
9. 后续按运行规模决定是否改为 Outbox，并记录生成吞吐、Qdrant p95、候选扩张率和失败降级比例。

### 15.7 已完成：现有 JD 回填与批量重评工具

`backend/tools/rescore_jd_quality.py` 已支持默认只读 dry-run、`--apply`、Workspace、单条或多条 raw posting 过滤、数量限制、并发执行以及可恢复的当前版本跳过。它直接复用持久化的成功抽取，不为了评分版本升级重新调用抽取 LLM；保存前再次按完整版本身份检查，重跑不会重复写入当前版本。

对历史记录遵循：

1. 保留已有 v2 JSON，不把它伪装成 v3；回填时新增真正执行过的 v3 行；
2. 可将 `collected_at` 回填为 `first_seen_at` 的代理，但必须标记 `observation_origin=backfill`；
3. 不根据 `collected_at` 伪造 active、last_seen 或 status_observed_at；
4. 按增量词法索引 revision 构建固定 `corpus_snapshot_id`，先跑精确哈希和 lexical-only 有界候选评测；
5. Embedding 可用后只补充语义候选，不重写旧 Detector 版本；
6. 需要实时状态的来源按访问预算分批刷新；
7. 无状态证据的 JD 返回 partial；无语料覆盖只让 E 为 null，不阻断 A/B/C/D 综合分；两者都不补 0；
8. 输出计划、进度、成功、跳过、失败、Token 和 LLM 延迟统计；评分后另行审计五维 scored/partial、状态覆盖率、语料覆盖率和关系分布。

批量任务必须先跑小样本 dry-run，明确输入规模、并发、Embedding/LLM 配额、预计写入和停止条件，再扩大到全部 JD。典型命令为 `uv run python tools/rescore_jd_quality.py`；确认计划后才使用 `--apply`。

### 15.8 阶段七：离线校准、业务门禁和图谱计权

人工标注集至少覆盖：

- 同一岗位跨平台同步；
- 同企业刷新或版本变化；
- 同企业模板化不同岗位；
- 不同企业近字面复制；
- 语义相似但不存在文本派生；
- 来源时间缺失或冲突；
- active、inactive、closed、unknown 和过期状态；
- 中文、英文和中英混合 JD。

校准完成后再启用：

- v3 综合分默认排序；
- 当前在招存量统计；
- 根据 lineage root 的独立事实支持度；
- 正式图谱发布门禁。

只有满足以下条件的声明才允许投影正式图谱：

- 快照和 raw_text 完整；
- evidence segment 引用有效；
- Schema 和业务约束通过；
- 语义验证不是 contradicted；
- 置信度达到事实类型阈值；
- 来源谱系、独立支持权重和图谱版本已记录；
- 同一 lineage root 不被多平台副本重复计权。

## 16. 评测指标

### 16.1 数据记录质量

- 原始文本完整率；
- 原始快照可还原率；
- content_hash 可重算率；
- 来源元数据完整率；
- 时间字段完整率；
- 处理版本可复现率；
- 重复关系覆盖率；
- 来源谱系完整率。

### 16.2 内容质量

- 字段级完整性；
- 职责具体性人工一致性；
- 任职要求具体性人工一致性；
- 内部矛盾检出 Precision、Recall、F1；
- 噪声比例估计误差；
- 章节识别准确率；
- 机器可抽取性人工评分一致性。

### 16.3 抽取和证据

- 字段级 Precision、Recall、F1；
- 证据 segment 引用准确率；
- 证据引用覆盖率；
- unsupported claim rate；
- contradiction rate；
- 否定和条件识别 F1；
- required/preferred 分类 F1；
- 实体归一化准确率；
- Schema 和本体约束通过率；
- 置信度校准误差 ECE 或 Brier Score。

### 16.4 时效与状态

- published_at、collected_at 和 status_observed_at 覆盖率；
- capture lag 的 P50、P90、P95；
- active/closed 状态分类 Precision、Recall、F1；
- 状态证据过期率；
- current_active_count_eligible 的误纳入率和漏纳入率；
- 时间冲突和时区解析错误率；
- 不同来源 temporal score 的分布与校准偏差；
- activity estimate 的 Brier Score 或校准曲线；
- 状态刷新成功率、延迟、重试率和明确证据覆盖率。

误把 closed/unknown 岗位计入当前 active 的成本通常高于保守排除，应单独报告，不只看总体准确率。

### 16.5 内容独立性与岗位事件

- 重复对 Precision、Recall、F1；
- Cluster Precision、Recall、F1；
- 误合并率；
- 漏合并率；
- 岗位事件压缩率；
- 来源谱系识别准确率。
- 来源方向判断准确率；
- 模板段落识别 Precision、Recall、F1；
- 复制片段边界 IoU 或 Token 覆盖误差；
- `content_independence_score` 与人工评分的一致性；
- `INCONCLUSIVE` 比例和自动未决率；
- lexical-only 与 lexical-and-embedding 的候选 Recall 差异；
- Embedding Top-K Recall、Qdrant p95 和无效候选扩张率；
- 语料覆盖率和 corpus snapshot 可复现率。

误合并率应受到更严格控制，因为把两个真实岗位错误合并会永久损失招聘需求信息。

### 16.6 数据切分

训练集、开发集和测试集不能只按网页随机切分。应至少按以下规则防止泄漏：

- 同一近重复簇只能进入一个集合；
- 同一岗位事件的不同平台副本只能进入一个集合；
- 时间切分时，测试集使用晚于训练集的快照；
- hard cases 单独保留；
- 同一企业模板的近重复版本不能跨集合造成虚高结果。

## 17. 验收清单

### 17.1 规范和契约

- [x] v2 Rubric、三维公式和 v1.0.0 Schema 已实现；
- [x] v3 Rubric 明确评价对象为快照 + score_as_of + corpus_snapshot；
- [x] 五个一级分数、静态快照分和综合公式写入严格 Schema；
- [ ] `scored`、`partial`、`not_assessed`、`expired` 全部有流水线正反例；当前 `not_assessed` 是保留的严格契约状态，A/B/C 失败时导入条目直接失败；
- [x] 缺失分数返回 null，不补 0、不动态归一化；
- [x] `unknown` 状态、`not_assessed` 评测、缺失分数和真实 0 分语义分离；
- [x] v3 Schema 使用 `additionalProperties=false`；
- [x] 静态 OpenAPI、运行时 OpenAPI、Pydantic、fixture 和前端类型同步；
- [x] v2 历史 JSON 保持原语义，新 v3 行不覆盖旧行；
- [x] API 输出包含 score_as_of、valid_until、语料范围、模型和策略版本。

### 17.2 数据和证据

- [x] raw_text 非空检查已覆盖；
- [x] 原始快照和 content_hash 可校验；
- [x] 清洗结果中的 evidence segment 可追溯；
- [x] 抽取声明不能引用不存在的 segment；
- [x] 每项扣分都能返回原文证据或缺失原因；
- [x] 语义验证使用抽取完成后的独立调用和独立输出 Schema；
- [ ] 正式图谱只接收通过门禁的声明。

### 17.3 时效与状态

- [x] capture lag 的每个分段边界都有确定性测试；
- [x] 明确传入 `score_as_of`，相同输入和 as_of 得到相同分数；
- [x] active、inactive、closed、unknown 和过期 active 观察全部覆盖；
- [x] unknown 不被转换成 closed，日期估计不被转换成 active；
- [x] closed JD 的静态快照分保持不变；
- [x] current_active_count_eligible 只接受未过期的 active 证据；
- [x] 时间倒置和未来观察生成 finding；不含时区的时间输入直接拒绝；
- [x] 状态观察追加保存，最新投影可由历史重建；
- [x] 状态刷新 Worker 有认领竞争、续租、所有权丢失、取消、重试和 refresh attempt 幂等测试；
- [x] LLM、Embedding 和 Qdrant 等外部等待期间不持有数据库会话；
- [x] 无可靠状态或时间证据时返回 unknown/null，过期查询返回 expired，不猜测状态。

### 17.4 内容独立性、Embedding 和来源谱系

- [x] 精确正文重复能够确定性、幂等地生成关系；
- [x] PostgreSQL、Qdrant、规则层和数据库约束均排除同一 `source_id`，同源重复不会生成跨源关系；
- [ ] 同岗位跨平台、同企业模板、跨企业复制和普通语义相似有独立 fixture；
- [ ] 模板段落从主相似度排除，但仍保留原文映射；
- [x] 每个派生风险都有左右 evidence segment，证据不足时保持 INCONCLUSIVE；
- [x] 不同企业相似 JD 不自动合并；
- [x] 来源方向缺少可信时间时不强行选根节点；
- [ ] 统计支持度按 lineage root 去重；
- [x] `UNIQUE_WITHIN_CORPUS` 明确展示 corpus_scope 和 corpus_snapshot_id；
- [x] 没有足够语料覆盖时独立性分为 null；
- [x] lexical-only 在 Embedding/Qdrant 关闭或故障时仍可运行；
- [x] 启用 Embedding 后验证模型、维度、projection hash 和 collection 版本；
- [x] Qdrant 查询强制 Workspace 和当前语料快照 point 集过滤；
- [x] Embedding 只负责召回，关系和最终分数仍由确定性规则生成；
- [ ] LLM 只评审边界候选，输出引用和关系候选，不提交综合分；
- [x] 系统不输出仅凭文本相似度得出的 PLAGIARIZED。

### 17.5 持久化、Worker 和幂等性

- [x] PostgreSQL 模型、Alembic、Repository、Schema 和 API 枚举一致；
- [x] `job_status_observations` 和 `job_content_relations` 是追加式、版本化且幂等的审计记录；
- [x] 原 `job_quality_evaluations` 是唯一评分结果表；历史 v2 JSON 不被 v3 改写；
- [x] Qdrant 是可重建投影，PostgreSQL 保存业务权威和投影状态；
- [x] 外部调用前提交认领事务，保存前重新验证完整 claim identity；
- [x] PostgreSQL 由确定性语料快照、唯一约束和 claim 复核防止重复；Qdrant point ID 与评测无关并可在重试时复用；
- [x] Embedding/Qdrant 失败降级为 lexical-only；A/B/C LLM 失败按导入失败处理且不保存伪造结果；
- [ ] partial → scored、scored → expired 和重评产生新版本的状态转换有测试；
- [ ] 并发测试使用 Event/Barrier，不用短 sleep 证明竞争；
- [x] migration 在隔离 PostgreSQL 中完成 upgrade/downgrade/upgrade 验证。

### 17.6 校准、批量回填和业务验收

- [ ] 时效衰减、来源 SLA、A/B/C/D 综合分策略和 E 相似度阈值经过离线样本校准；
- [ ] 有重复对、方向、模板和复制片段的 Precision、Recall、F1；
- [ ] 有 active/closed 分类和 current-active 资格的误纳入/漏纳入指标；
- [ ] 有 lexical-only 与 Embedding 增强的 Recall 和成本对比；
- [ ] 近重复簇、岗位事件和同企业模板不会跨训练/测试集合泄漏；
- [ ] 历史 JD 回填不伪造 status_observed_at、active 或 last_seen；
- [x] 批量重评工具默认 dry-run，并输出输入数、并发、版本身份和候选写入量；
- [x] 批量重评输出成功、跳过、失败、Token 和延迟，数据库审计可补充 scored/partial/expired、语料覆盖和关系分布；
- [x] 前端清楚区分快照质量、综合分、时点、语料范围和限制；
- [ ] 图谱事实支持度不因同一 JD 的多平台复制而增加。

## 18. 最终规则

> - 无原文证据，不发布正式图谱事实。
> - 无时间证据，不把岗位计入当前在招统计。
> - 复制来源，不重复增加独立支持度。
> - 模型预测，不伪装成观测事实。
> - 时效进入 v3 综合分；内容独立性只服务 JD 内容复用检测，不改写综合分或静态快照质量。
> - Embedding 只召回候选，不直接证明复制或抄袭。
> - 100 分内容独立性只在声明的 corpus snapshot 内成立。
> - 缺失维度不补零；A/B/C/D 缺失时综合分返回 null，E 缺失只显示无法确认。
> - 总分不能替代字段级证据、状态判断、来源谱系和发布硬门槛。

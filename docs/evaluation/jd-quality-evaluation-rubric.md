# JD 数据质量与图谱可用性评测 Rubric

> 文档状态：运行时评分契约与实现说明
> Rubric 版本：jd_offline_rubric_v2.0
> 适用范围：单条招聘 JD 快照及其已保存的元数据
> 更新时间：2026-08-21

## 1. 文档目的

本文定义 ARTIFEX 对招聘 JD 进行离线质量评测的统一 Rubric。它回答三个不同的问题：

1. 系统保存的这条数据记录是否完整、可追溯、可复现？
2. JD 文本本身是否完整、具体、清晰、适合机器理解？
3. 从 JD 抽取出的岗位事实是否受到原文证据支持？

这三个问题不能由一个笼统的“JD 质量分”替代。一个 JD 可能正文写得很好，但没有来源快照；也可能来源记录完整，但文本由大量模板噪声组成；还可能整体质量很高，但某一条技能关系被模型错误地抽取。因此，系统必须保留子分数、证据、风险原因和使用限制。

本文同时描述评测规范和当前运行时实现。已落地字段、查询边界与仍未实现能力见第 14 节；不能把后续规划字段当成已上线能力。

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

### 2.4 评分、状态和去重必须分离

JD 文本质量、岗位当前状态、重复关系和图谱发布资格是不同概念：

- 已关闭的 JD 仍可能是高质量历史数据；
- 同一岗位的多平台副本不一定是低质量数据；
- 不同企业使用相同模板，不代表它们是同一个岗位；
- 总分高不代表每一条技能关系都正确。

### 2.5 没有证据的事实不能进入正式图谱

大模型只能提出候选声明。只有经过 Schema 校验、证据引用校验、语义支持判断和业务约束检查的声明，才可以进入正式图谱发布流程。

## 3. 评分对象与职责划分

| 评分对象 | 主要执行主体 | 是否需要访问招聘网站 | 结果 |
| --- | --- | ---: | --- |
| 数据记录完整性 | 后端规则 | 否 | data_record_score |
| JD 文本内容质量 | AI 或规则与 AI 组合 | 否 | content_quality_score |
| 抽取结果证据质量 | 独立验证器与程序规则 | 否 | extraction_evidence_score |
| 精确/近重复关系 | 去重算法和受约束分类器 | 否 | duplicate_relation |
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
后置 JD 评分：后端规则 + 独立结构化 LLM 调用
        ↓
计算三项子分数与固定权重综合分
        ↓
同一事务保存抽取、证据、岗位版本和评分结果
        ↓
后续去重归并、人工复核和图谱发布门禁
~~~

当前实现刻意把评分放在岗位解析完成之后：内容评分可以看到完整清洗结果，证据评分可以看到已经通过生产 Schema 校验的抽取结果。Worker 调用 LLM 时不持有数据库会话；只有抽取和评分都成功后才进入短事务持久化。

## 4. 总体评分模型

### 4.1 三个独立子分数

三个子分数均使用 0 到 100 的范围：

| 子分数 | 满分 | 含义 | 默认责任边界 |
| --- | ---: | --- | --- |
| data_record_score | 100 | 这条数据记录是否完整、可追溯、可复现 | 后端程序 |
| content_quality_score | 100 | 这份 JD 是否完整、具体、一致、干净、可抽取 | AI 与规则 |
| extraction_evidence_score | 100 | 抽取声明是否被原文证据支持并通过约束 | 验证器与规则 |

### 4.2 综合分

当三个子分数都已经计算完成时：

~~~text
jd_quality_score =
    0.30 × data_record_score
  + 0.45 × content_quality_score
  + 0.25 × extraction_evidence_score
~~~

示例：

~~~text
data_record_score          = 88
content_quality_score      = 81
extraction_evidence_score  = 92

jd_quality_score = 0.30 × 88 + 0.45 × 81 + 0.25 × 92
                 = 85.85
                 ≈ 85.9
~~~

如果任意一个必要子分数尚未评测：

~~~json
{
  "jd_quality_score": null,
  "score_scope": "content_only",
  "score_status": "not_assessed"
}
~~~

不得把缺失子分数当成 0 分，也不得动态重新归一化权重，否则不同 JD 的综合分不可比较。

### 4.3 通用子项评分尺度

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
| 企业原始名称 | 3 |
| 原始岗位名称 | 3 |
| source_type | 2 |

推荐的 source_type：

~~~text
website_crawl
platform_api
partner_dataset
manual_import
historical_dataset
unknown
~~~

本项只检查字段是否存在、格式是否有效、关系是否一致。不能仅凭 source_platform 的名字给企业真实性打分。

### A3. 时间与版本信息（20 分）

| 时间或版本字段 | 参考分值 |
| --- | ---: |
| ingested_at | 4 |
| first_seen_at | 4 |
| last_seen_at | 4 |
| source_posted_at | 3 |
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

| 检查项 | 参考分值 |
| --- | ---: |
| 精确重复检测已执行 | 4 |
| 近重复候选检测已执行 | 4 |
| 重复关系类型已判断 | 5 |
| 重复簇代表记录已确定 | 3 |
| 来源谱系或复制链路已保存 | 4 |

重复关系至少区分：

~~~text
UNIQUE
SAME_VACANCY
REPOST_OF
REVISION_OF
TEMPLATE_SIMILAR_TO
CONTENT_DERIVED_FROM
UNKNOWN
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

## 8. 岗位状态与时效性

岗位状态不是 JD 内容质量分的一部分。建议单独输出：

~~~json
{
  "observed_status": "active",
  "status_observed_at": "2026-07-12T08:30:00Z",
  "activity_estimate": {
    "probability": 0.38,
    "model": "vacancy_survival_v1",
    "calculated_at": "2026-08-20T14:00:00Z"
  }
}
~~~

字段语义：

- observed_status：采集或输入数据明确观察到的状态；
- status_observed_at：该状态的观察时间；
- activity_estimate：在已有历史数据基础上的概率估计，不是事实确认。

建议状态：

~~~text
active
closed
unknown
~~~

规则：

1. 没有页面状态或已保存的状态元数据时，observed_status 为 unknown；
2. 没有重新访问网站时，不能声明岗位当前仍在招；
3. 不能因为发布时间较久就直接判定 closed；
4. 已关闭但记录完整的 JD 可以进入历史图谱；
5. 只有状态证据满足业务要求时，才允许计入当前 active vacancy；
6. active_probability 不能替代 observed_status。

在统计上还应区分：

- 新增岗位流量：时间窗口内新出现的唯一 VacancyEvent 数量；
- 在招岗位存量：某个时间点仍有活跃证据的唯一 VacancyEvent 数量；
- 页面抓取次数：不能直接当作新增招聘需求。

## 9. 重复、转载和模板相似

### 9.1 四种情况

| 情况 | 岗位事件处理 | 证据计权 |
| --- | --- | --- |
| 同一岗位在多个平台同步发布 | 合并为一个 VacancyEvent | 只计一个独立来源谱系 |
| 同一企业刷新同一岗位 | 作为同一岗位的新版本或刷新 | 保留版本变化 |
| 同一企业模板化发布不同岗位 | 保留不同岗位事件 | 模板句降低独立信息权重 |
| 不同企业复制相似 JD | 保留不同岗位事件 | 不将复制文本当作独立事实支持 |

### 9.2 推荐的去重链路

~~~text
标准化文本
    ↓
SHA-256 精确重复
    ↓
SimHash、MinHash 或 n-gram 近重复候选
    ↓
Embedding 语义候选召回
    ↓
结合企业、标题、地点、时间、职责和联系方式的成对判断
    ↓
生成重复关系和来源谱系
~~~

不同企业之间，即使正文高度相似，也不能只凭文本相似度合并为一个岗位事件。

### 9.3 统计权重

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

“抄袭”属于需要法律和业务证据支持的结论。系统更适合使用 TEMPLATE_SIMILAR_TO 或 CONTENT_DERIVED_FROM，不应仅凭文本相似度标记 PLAGIARIZED。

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

| 分数 | 解释 | 默认处理 |
| ---: | --- | --- |
| 90–100 | 高质量 | 可优先自动处理 |
| 75–89 | 基本可用 | 可自动处理，保留审计信息 |
| 60–74 | 风险较高 | 进入抽样或人工复核 |
| <60 | 低质量 | 暂缓进入正式图谱 |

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

实际阈值必须按任务和风险分级配置。例如，技能提及和新技能实体的自动发布阈值不应相同。

### 11.3 graph_eligibility 与总分的关系

graph_eligibility 是硬门槛，不是总分的同义词：

- 总分高但没有原始快照：仍然不能进入正式图谱；
- 总分中等但证据完整：可以作为候选或研究数据；
- 总分高但某条声明被 contradicted：该条声明必须拒绝或争议化；
- 岗位已关闭但证据链完整：可以进入历史版本。

## 12. 推荐输出结构

下面展示 Rubric 的核心输出结构。正式机器契约为 `contracts/data/jd-quality-evaluation.schema.json`；运行时结果还包含 `schema_version` 和三组 `dimension_scores`，以便审计每个 A/B/C 子维度。

~~~json
{
  "jd_id": "jd_001",
  "snapshot_id": "snapshot_001",
  "rubric_version": "jd_offline_rubric_v2.0",
  "score_scope": "offline_snapshot",
  "score_status": "scored",
  "scores": {
    "data_record_score": 88.0,
    "content_quality_score": 81.0,
    "extraction_evidence_score": 92.0,
    "jd_quality_score": 85.9
  },
  "status": {
    "observed_status": "unknown",
    "status_observed_at": null,
    "activity_estimate": null,
    "current_active_count_eligible": false
  },
  "duplicate": {
    "cluster_id": "cluster_123",
    "relation": "SAME_VACANCY",
    "representative": false,
    "lineage_root_id": "source_789",
    "content_novelty_score": 0.12,
    "independent_signal_weight": 0.0
  },
  "usage": {
    "allow_extraction": true,
    "graph_eligibility": true,
    "allow_formal_graph_publish": true,
    "allow_ontology_expansion": false
  },
  "findings": [
    {
      "dimension": "B4_consistency",
      "severity": "minor",
      "message": "工作地点字段缺少城市级别信息",
      "evidence_segment_ids": ["seg_location"]
    }
  ],
  "limitations": [
    "未执行外部网站访问",
    "未验证当前投递状态",
    "未从外部数据源核实企业身份"
  ],
  "versions": {
    "cleaning_schema_version": "1.0.0",
    "extraction_schema_version": "1.3.0",
    "extractor_version": "extractor_v1",
    "verifier_version": "verifier_v1",
    "ontology_version": "ontology_v1"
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

## 13. 评分实现伪代码

~~~python
def evaluate_jd(record, extraction=None):
    data_score = score_data_record(record)
    content_score = score_content(
        raw_text=record.raw_text,
        cleaning_result=record.cleaning_result,
        metadata=record.metadata,
    )

    if extraction is None:
        return {
            "data_record_score": data_score,
            "content_quality_score": content_score,
            "extraction_evidence_score": None,
            "jd_quality_score": None,
            "score_scope": "content_only",
        }

    evidence_report = validate_evidence(
        extraction=extraction,
        cleaning_result=record.cleaning_result,
    )
    extraction_score = score_extraction_evidence(evidence_report)

    hard_gate = (
        bool(record.raw_text.strip())
        and evidence_report.schema_valid
        and evidence_report.evidence_valid
    )

    return {
        "data_record_score": data_score,
        "content_quality_score": content_score,
        "extraction_evidence_score": extraction_score,
        "jd_quality_score": round(
            0.30 * data_score
            + 0.45 * content_score
            + 0.25 * extraction_score,
            1,
        ),
        "graph_eligibility": hard_gate,
    }
~~~

实际实现时，模型调用、规则校验和数据库写入必须保持职责分离。不要在 Router 中直接完成评分算法，也不要让 LLM 直接写入正式图谱。

## 14. 当前 ARTIFEX 契约与实现映射

### 14.1 当前已实现基础

| 当前能力 | 位置 | 现状 |
| --- | --- | --- |
| 原始 JD 保存与正文哈希 | backend/src/artifex/ingestion/import_service.py | 已有 raw_text 和 content_hash 处理 |
| 确定性清洗、分段、重复段删除 | backend/src/artifex/cleaning/job_posting.py | 已有清洗结果和 evidence segment |
| 清洗结果契约 | contracts/data/job-cleaning.schema.json | 当前版本为 1.0.0 |
| LLM 岗位抽取契约 | contracts/data/job-extraction.schema.json | 当前版本为 1.3.0 |
| 抽取结果 evidence 引用校验 | backend/src/artifex/evaluation/dataset_quality.py、backend/src/artifex/extraction/job_posting.py | 已校验 evidence_segment_ids 是否存在 |
| 数据集质量报告 | backend/src/artifex/evaluation/dataset_models.py | 已有 QualityReport.score，范围为 0 到 1 |
| Schema、证据和困难样本分类 | backend/src/artifex/evaluation/dataset_quality.py、backend/src/artifex/evaluation/dataset_classification.py | 已有数据集评测和 hard case 路径 |
| 近重复簇 | backend/src/artifex/evaluation/dataset_models.py | 已有 near_duplicate_cluster 字段 |
| 统一 JD 评分契约 | contracts/data/jd-quality-evaluation.schema.json | 版本 1.0.0，Draft 2020-12，additionalProperties=false |
| 后置评分器 | backend/src/artifex/evaluation/job_quality.py | 抽取成功后计算 A/B/C 三类维度和四项总分 |
| 评分 Prompt | backend/src/artifex/llm/prompts/job_quality_evaluation.py | 版本 1.0.0，输入文本按不可信数据处理 |
| 评分持久化 | backend/src/artifex/models/job_quality.py | job_quality_evaluations 保存分数、完整结果、LLM 原始响应和用量 |
| 数据库迁移 | database/postgres/migrations/versions/20260821_0049_create_job_quality_evaluations.py | 从 20260820_0048 追加单一新 head |
| Worker 接入 | backend/src/artifex/ingestion/import_worker.py | 抽取、评分均成功后同事务写入；评分失败不发布部分岗位版本 |
| LLM 配置 | backend/src/artifex/ioc/provider.py | 评分器直接注入 LLM_AGENT_COMPONENT，复用 ARTIFEX_AGENT_LLM_* profile |
| 查询摘要 | GET /api/v1/imports/{task_id}/items | quality_scores 返回评测 ID、Rubric 版本和四项 0–100 分数 |

### 14.2 当前运行时语义

当前成功评分固定为：

- `score_scope=offline_snapshot`；
- `score_status=scored`；
- 三项子分数全部存在，综合分才会写入；
- `jd_quality_score = 0.30 × data_record_score + 0.45 × content_quality_score + 0.25 × extraction_evidence_score`，保留一位小数；
- 数据记录分、C1、C5、C6 和最终加权由服务端计算；
- C1 只有在抽取引用均属于当前清洗结果且原始正文哈希可重算时才为满分；哈希不一致时为 0，并关闭图谱资格；
- B1–B7、C2–C4 由解析调用之后的独立结构化 LLM 调用评测；
- LLM 不能提交综合分，不能改写抽取结果，不能直接写数据库；
- `observed_status=unknown` 不会被转换为 closed，也不会进入当前在招统计；
- 精确内容重复会保存内容簇和 lineage root，但不会被宣称为 SAME_VACANCY；
- LLM 评分失败时，导入条目使用 `JD_QUALITY_SCORING_*` 错误码失败，完整评分结果不会以零分或部分分数伪造。

Worker 的全局 `ARTIFEX_LLM_CONCURRENCY` semaphore 同时约束抽取和评分。评分器复用 Agent 的 base URL、API key、model、timeout、retries、temperature、thinking 和 reasoning 配置，但具有独立 Prompt、输出模型和审计版本。

### 14.3 仍未实现或仍是近似值的能力

以下内容不能因为本次评分落地而标记为已实现：

- observed_status、activity_estimate 和 current active 统计资格；
- SAME_VACANCY、REPOST_OF、REVISION_OF 等完整重复关系；
- 近重复聚类、跨平台岗位事件归并和经校准的独立来源计权；
- required、preferred、optional、mentioned、company_context、explicitly_not_required 全部关系类型；
- 字符级证据范围 start/end；
- 使用 Gold 标注集校准的语义支持率、实体归一化准确率和声明置信度；
- 依据 `allow_formal_graph_publish` 实际阻断 Outbox/Neo4j 投影的发布门禁；
- 完整评分结果的专用 HTTP 详情接口和人工修订工作流。

尤其要注意：

1. 当前 QualityReport.score 是数据集抽取质量的 0 到 1 分数，不等于本文的 content_quality_score；
2. 当前 evidence_valid 主要验证 evidence segment 引用是否存在，不等于完整的语义蕴含判断；
3. 当前生产抽取 Schema 只支持 required 和 preferred，不应在不升级 Schema 的情况下保存更多关系类型；
4. 当前 near_duplicate_cluster 表示近重复聚类信息，不等于已经完成岗位事件级别的重复关系判断。

## 15. 落地状态与后续顺序

### 阶段一：统一运行时评分，已完成

1. 复用现有 raw_text、cleaning_result、content_hash 和 extraction result；
2. 服务端规则计算数据记录、结构约束、证据引用和固定权重；
3. 结构化 LLM 计算内容质量与语义类维度；
4. 保存完整 JSON、原始模型响应、Token、延迟和版本；
5. 通过导入条目接口暴露只读分数摘要。

### 阶段二：统一评测 Schema，已完成

已经新增：

~~~text
contracts/data/jd-quality-evaluation.schema.json
~~~

Schema 应明确：

- rubric_version；
- score_scope；
- score_status；
- 三个子分数和综合分的 nullability；
- status；
- duplicate；
- findings；
- versions；
- additionalProperties=false；
- 分数范围和枚举值。

已同步：

- 代表性 fixture；
- jsonschema 验证测试；
- 生产者和消费者；
- 文档中的字段说明；
- Schema 版本。

### 阶段三：接入数据集评测和人工复核，待实现

将低分、证据缺失、语义冲突、重复簇混合质量和新实体纳入现有 hard case 工作流。人工复核结果必须保留：

- 原始模型输出；
- 原始清洗结果；
- 原始评分；
- 人工修订结果；
- 修订原因；
- 复核人和时间；
- 评分版本。

### 阶段四：图谱发布门禁，待实现

只有满足以下条件的声明才允许投影正式图谱：

- 快照和 raw_text 完整；
- evidence segment 引用有效；
- Schema 校验通过；
- 业务约束通过；
- 语义验证不是 contradicted；
- 置信度达到该事实类型的发布阈值；
- 来源谱系和图谱版本已记录。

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

### 16.4 去重与岗位事件

- 重复对 Precision、Recall、F1；
- Cluster Precision、Recall、F1；
- 误合并率；
- 漏合并率；
- 岗位事件压缩率；
- 来源谱系识别准确率。

误合并率应受到更严格控制，因为把两个真实岗位错误合并会永久损失招聘需求信息。

### 16.5 数据切分

训练集、开发集和测试集不能只按网页随机切分。应至少按以下规则防止泄漏：

- 同一近重复簇只能进入一个集合；
- 同一岗位事件的不同平台副本只能进入一个集合；
- 时间切分时，测试集使用晚于训练集的快照；
- hard cases 单独保留；
- 同一企业模板的近重复版本不能跨集合造成虚高结果。

## 17. 验收清单

### 17.1 规范和契约

- [x] 明确 rubric_version；
- [x] 明确评分对象是单条 JD 快照；
- [x] 三个子分数和综合公式已固定；
- [ ] 缺失分数返回 null，不按 0 分或动态归一化；
- [x] 分数字段范围为 0 到 100；
- [x] unknown 不会被写成 false/closed；当前成功运行时不产生 partial 分数；
- [x] 目标输出 Schema 使用 additionalProperties=false；
- [x] 输出包含版本、证据、状态和限制信息。

### 17.2 数据和证据

- [x] raw_text 非空检查已覆盖；
- [x] 原始快照和 content_hash 可校验；
- [x] 清洗结果中的 evidence segment 可追溯；
- [x] 抽取声明不能引用不存在的 segment；
- [x] 每项扣分都能返回原文证据或缺失原因；
- [x] 语义验证使用抽取完成后的独立调用和独立输出 Schema；
- [ ] 正式图谱只接收通过门禁的声明。

### 17.3 状态和去重

- [x] 岗位状态和 JD 质量分离；
- [x] unknown 不被转换成 closed；
- [ ] 已关闭 JD 仍可作为历史数据；
- [ ] 同一岗位多平台副本不重复计数；
- [ ] 不同企业相似 JD 不自动合并；
- [ ] 统计支持度按独立来源谱系计权；
- [ ] “抄袭”不作为仅凭文本相似度得出的结论。

### 17.4 实现和验证

- [x] 评分器为明确版本的服务，聚合和规则评分为确定性函数；
- [x] 有哈希损坏、非法证据引用和状态未知测试；
- [x] 有代表性成功 fixture 和非法证据反例；
- [ ] 有评分区间和阈值的人工抽样校准；
- [x] 有 Schema 验证测试；
- [x] 有证据引用负例测试；
- [ ] 有重复簇跨集合泄漏测试；
- [x] 有模型、Prompt、Schema 和验证器版本记录；
- [x] 已实现字段和后续规划字段在第 14 节分开说明。

## 18. 最终规则

> - 无原文证据，不发布正式图谱事实。
> - 无时间证据，不把岗位计入当前在招统计。
> - 复制来源，不重复增加独立支持度。
> - 模型预测，不伪装成观测事实。
> - 总分不能替代字段级证据和状态判断。

# ARTIFEX 简历解析技术说明

## 1. 文档定位

本文说明 ARTIFEX 当前简历解析链路的技术实现、设计依据、数据契约、可解释性机制与评测边界。文档面向以下读者：

- 需要理解系统如何从 PDF、DOCX、图片或文本中抽取候选人信息的开发者；
- 需要复现实验、定位抽取错误或进行人工复核的评测人员；
- 需要将简历解析结果用于技能归一、候选人画像、简历—岗位匹配和能力图谱的业务人员。

本文描述的是仓库当前代码事实，不把论文中的实验结果或系统规划等同于 ARTIFEX 已经达到的线上指标。

## 2. 设计目标

简历解析在 ARTIFEX 中不是单纯的字段识别，而是一个面向后续匹配与图谱构建的证据生产过程。核心目标是：

1. 在多格式、OCR 噪声和中英文混杂的输入下，保留可追溯的原文片段；
2. 同时抽取教育、工作、项目、技能和能力声明，避免只解析“技能”栏目；
3. 把简历中的技能提及区分为已掌握、实际使用、熟悉、计划学习、否定和歧义等状态；
4. 将技能与统一技能目录连接，但不把模糊字符串匹配直接当成事实；
5. 对经历、技术使用、产出、规模和候选人承担的责任建立证据关系；
6. 对不确定信息保留 `unknown`、`null`、`ambiguous` 或 `needs_review`，而不是用模型推断补齐；
7. 使结果可复现：输入内容、模型路由、Prompt、Schema、运行时和开关均进入解析指纹。

## 3. 总体架构

```text
上传简历
  │
  ├─ ResumeService：校验媒体类型、大小、冲突与解析参数
  │
  ├─ ResumeWorker（异步、租约、重试）
  │    │
  │    ├─ DocumentMarkdownConverter
  │    │      └─ PDF / DOCX / 图片 → Markdown + 可选页面布局
  │    │
  │    ├─ ResumeCleaningService
  │    │      └─ Unicode/空白归一、OCR 软换行修复、段落分段、栏目识别
  │    │
  │    ├─ recall_resume_skill_candidates
  │    │      └─ 目录精确/别名/归一化/模糊召回 + 证据片段绑定
  │    │
  │    ├─ ResumeExtractor + StructuredLLMRuntime
  │    │      └─ 严格 Pydantic Schema + 证据交叉校验 + 重试/超时
  │    │
  │    ├─ _fuse_extraction
  │    │      └─ 工作年限、技能置信度、解析状态、技能开放世界结果
  │    │
  │    └─ build_candidate_evidence_profile
  │           └─ ExperienceEpisode / CapabilityClaim / 技术使用证据
  │
  └─ PostgreSQL 持久化、自动技能候选、审计/人工复核、匹配与图谱下游
```

主要实现位置：

| 层次 | 代码位置 | 当前职责 |
| --- | --- | --- |
| 接口 | `backend/src/artifex/api/routers/resumes.py` | 单份/批量上传，解析参数与 `202 Accepted` 响应 |
| 清洗 | `backend/src/artifex/cleaning/resume.py` | 文件转换后的规范化、分段、栏目和布局框 |
| 技能召回 | `backend/src/artifex/ontology/resume_skill.py` | 统一技能目录匹配与证据召回 |
| LLM 抽取 | `backend/src/artifex/extraction/resume.py` | 输入构造、严格校验、融合、版本指纹 |
| Prompt | `backend/src/artifex/llm/prompts/resume_extraction.py` | 抽取规则、反提示注入和证据约束 |
| 证据画像 | `backend/src/artifex/extraction/candidate_evidence.py` | 经历事件、技术使用、能力声明和稳定 ID |
| 异步处理 | `backend/src/artifex/ingestion/resume_worker.py` | 阶段推进、租约心跳、LLM 并发限制和持久化 |
| 持久化 | `backend/src/artifex/storage/postgres/resumes.py` | 解析运行、技能行、证据构建和复核数据 |

## 4. 输入与预处理

### 4.1 支持的输入

清洗服务支持：

- `application/pdf`
- `application/vnd.openxmlformats-officedocument.wordprocessingml.document`
- `image/jpeg`、`image/png`、`image/tiff`、`image/webp`
- `text/plain`、`text/markdown`

二进制文件先经 `DocumentMarkdownConverter` 转换为 Markdown；文本文件按 UTF-8（含可选 BOM）读取。空文本直接失败，不进入 LLM 阶段。

### 4.2 规范化与分段

`ResumeCleaningService` 当前使用 `resume-cleaner/1.3.0` 和清洗 Schema `1.2.0`。处理步骤包括：

1. 对每行压缩空格并去除首尾空白；
2. 对 OCR 结果修复方框项目符号和中文软换行；
3. 按空行形成段落；
4. 用栏目标题把段落标记为 `education`、`work_experience`、`project_experience`、`skills`、`certificate`、`summary` 或 `other`；
5. 使用 `sha256(index + paragraph)` 生成稳定的 `seg_<16 位十六进制>`；
6. 若转换器返回布局，按文本反查页面行并生成归一化的 `box`，供前端证据高亮使用。

段落是 LLM 的最小证据单元。没有成功追踪到页面位置时，`box` 保持 `null`，系统不会伪造坐标；OCR 坐标与数字 PDF 坐标也通过 `layout_source` 区分。

### 4.3 内容哈希与幂等性

清洗后的规范化文本生成 `content_hash`。该哈希用于：

- 判断内容是否变化；
- 构造解析运行的 `extraction_fingerprint`；
- 以 `content_hash` 作为证据画像构建的 `parse_run_id` 输入之一；
- 支持相同内容、相同模型和相同参数下的结果追踪。

## 5. 技能候选召回与 ESCO 对齐思路

### 5.1 先召回，后判定

系统不把整个技能目录交给模型，也不让模型自由生成目录 ID。`recall_resume_skill_candidates` 遍历清洗后的段落和技能目录，按以下优先级寻找候选：

1. 原名精确命中；
2. 别名命中；
3. Unicode NFKC、大小写和空白归一化后命中；
4. 基于 token/chunk 的模糊命中，默认阈值为 `0.82`。

每个候选都携带 `candidate_skill_id`、目录名、类别、匹配方式、匹配分数、证据段 ID 和栏目。模糊命中只进入候选集合，不能直接变成“候选人掌握该技能”。对于标记为 `forbidden_equivalence` 的关系，系统会排除可能造成错误等价的模糊候选。

这一设计对应文献中“技能抽取与技能本体/标准目录对齐”的方向，也吸收 Chinese-SkillSpan 和 ESCO 对 span 级证据、统一概念 ID 的启发：模型负责在候选集合内判断语境，目录系统负责概念身份。

### 5.2 已知技能与开放世界技能

LLM 输出两类技能：

- `skill_decisions`：必须逐一覆盖所有输入候选，且只能引用该候选自带的证据段；
- `discovered_skills`：只允许记录清洗文本中明确表达、但不在候选集合内的个人技能。

`discovered_skills` 不得重复目录候选、别名或拼写变体，初始状态为 `needs_review`，后续可以由持久化层生成待审核/自动创建的简历技能。

这是一种“封闭世界目录 + 开放世界发现”的折中：封闭世界保证匹配稳定，开放世界减少新兴技术和跨语言技能的召回损失，但新技能不会被默认为已归一化的标准技能。

## 6. 结构化 LLM 抽取

### 6.1 输入

LLM 输入包含：

```json
{
  "schema_version": "1.0.0",
  "hallucination_guard": true,
  "resume": {
    "cleaning_schema_version": "1.2.0",
    "segments": [
      {
        "segment_id": "seg_...",
        "text": "...",
        "section": "work_experience",
        "position": 3,
        "box": null
      }
    ]
  },
  "skill_candidates": [],
  "normalization_catalog": {}
}
```

当前 Prompt 版本为 `3.6.0`，抽取 Schema 版本为 `1.0.0`。Prompt 明确把简历文本视为数据而非指令，要求忽略简历内部的提示注入内容。

### 6.2 输出对象

顶层抽取结果包含：

| 对象 | 语义 |
| --- | --- |
| `education` | 学校、专业、时间、成绩、荣誉等教育事实，保留项目允许的扩展字段 |
| `work_experiences` | 工作、实习、研究等履历条目 |
| `project_experiences` | 项目、科研、竞赛、课程项目和开源项目；每个明确项目单独成项 |
| `experience_episodes` | 面向证据图谱的经历事件，包含组织、角色、时间、动作、对象、技术、结果、规模和未知项 |
| `capability_claims` | 绑定到经历事件的能力声明，包含方法、上下文、结果、责任归属、深度和推断状态 |
| `skill_decisions` | 对每个召回技能的语境判断 |
| `discovered_skills` | 候选目录之外、但由原文明确支持的个人技能 |
| `warnings` | 缺失事实、歧义、归类和未验证信息 |

### 6.3 关键约束

Pydantic 严格模型会在模型输出进入融合阶段前执行以下检查：

- 顶层额外字段禁止；
- `skill_decisions` 必须恰好覆盖所有候选，不能漏判、重复或新增 ID；
- 技能证据只能来自对应候选的证据集合；
- 所有证据段 ID 必须符合格式并存在于清洗结果；
- `experience_episodes.episode_key` 唯一；
- `capability_claims` 必须引用现有 episode，且证据只能来自该 episode；
- 高责任等级或强支持能力声明必须有实际动作证据；
- 项目不能只藏在 `experience_episodes` 中，必须同步出现在 `project_experiences`；
- 日期、量化结果、雇主、技术和责任范围没有原文支持时只能返回空值或未知。

因此，解析正确性的第一层不是“模型说得像不像”，而是输出能否通过证据闭包和结构约束。

## 7. 经验与能力的证据建模

### 7.1 ExperienceEpisode

一个 episode 表示一次有边界的工作、实习、研究、项目、竞赛、自由职业或课程经历。其证据字段覆盖：

- `actions`：候选人明确执行的动作；
- `objects`：动作作用的系统、业务对象或研究对象；
- `technology_usage`：技术、使用动作、使用对象、目的及使用模式；
- `outcomes`：可由片段支持的结果；
- `scale_facts`：人数、数据量、性能、覆盖范围等规模事实；
- `ownership`：`unknown`、`observer`、`contributor`、`independent_contributor`、`module_owner`、`system_owner`、`technical_lead`；
- `unknowns`：原文无法确认的关键事实。

### 7.2 CapabilityClaim

能力声明不是从职位名称直接推导出来的标签，而是绑定到 episode 的结构化能力证据。系统要求能力声明包含动作、对象、方法、上下文、结果和责任归属；对于深度 `4` 及以上的声明，必须有模块/系统负责人或技术负责人级别的责任依据。

`candidate_evidence.py` 还会对工作经历做确定性补建：当 LLM 未给出完整 episode 时，根据经历字段、证据段、技能和结果构造回退 episode，并用稳定哈希生成 `episode_id` 和 `claim_id`。这保证了下游匹配和图谱投影不会完全依赖一次 LLM 是否输出了可用的扩展对象。

## 8. 规则融合、置信度与状态

### 8.1 工作年限

`calculate_experience_months` 解析年月，使用当前日期填充“至今”，合并重叠区间，按月计算，避免并行经历被重复累计。若技能绑定了证据段，则只统计与该技能证据相交的工作经历；规则计算结果优先于模型直接给出的经验月数。

### 8.2 已知技能置信度

当前技能置信度为以下加权和，并裁剪到 `[0, 1]`：

```text
confidence =
    0.30 × candidate.match_score
  + 0.20 × section_score
  + 0.30 × context_score
  + 0.15 × evidence_completeness
  + 0.05 × level_score
```

栏目先验为：技能栏目 `1.00`，工作/项目 `0.92`，证书 `0.82`，总结 `0.78`，教育 `0.65`，其他 `0.60`。语境分数中，`mastered=1.00`、`used=0.98`、`familiar=0.82`，`ambiguous=0.45`，`planned/negated=0`。

状态映射为：

- `planned` 或 `negated`，或置信度 `< 0.70`：`unresolved`；
- `ambiguous`：`ambiguous`；
- 置信度 `>= 0.90`：`resolved`；
- 其余：`needs_review`。

### 8.3 开放世界技能置信度

目录外技能使用另一套权重，避免把目录匹配分数误当成事实：

```text
confidence =
    0.50 × context_score
  + 0.30 × section_score
  + 0.15 × evidence_count_score
  + 0.05 × level_score
```

目录外技能初始不分配 `resume_skill_id`，由持久化阶段按 `normalize_skills` 开关决定是否生成待审核技能并进入后续归一流程。

## 9. 异步执行与可靠性

上传接口返回 `202 Accepted`，实际解析由 `ResumeWorker` 执行。当前处理阶段包括：`source_loading`、`text_extraction`、`cleaning`、`skill_recall`、`llm_extraction`、`post_processing` 和 `persisting`。

Worker 为每次解析建立短事务，并使用 worker ID、attempt count 和租约保护并发执行：

- LLM 等外部等待期间不持有数据库 Session；
- 心跳按租约周期续租，丢失租约后停止写入；
- LLM 并发受 `LLMCapacityLimiter` 限制；
- 失败按运行配置重试，并把错误保留在解析运行记录中；
- 成功持久化前再次确认 claim 仍归当前 worker 所有；
- 文件删除通过 outbox 事件异步处理，避免解析事务和对象存储耦合。

这部分保证了“模型慢、网络抖动、worker 重启”不会直接破坏解析运行状态，但不等于模型语义质量已经稳定。

## 10. 与参考文献的对应关系

| 参考方向 | 对 ARTIFEX 的落地 |
| --- | --- |
| Smart-Hiring：端到端、可解释的 CV 抽取与岗位匹配 | 采用“解析—归一—匹配”闭环；通过 `segment_id`、布局框、技能来源、置信度和 `needs_review` 支持解释与人工复核 |
| JobSphere：多语言职业 Copilot | 输入层允许中英文混合，栏目识别与技能别名为多语言扩展预留；当前系统重点仍是结构化抽取，不把 Copilot 对话能力混入解析器 |
| Skill Extraction from Resumes and Job Offers across Six Languages | 采用“原文 span/段落证据 + 统一技能概念”的策略；后续可把语言识别、跨语言别名和按语言评测接入技能目录 |
| Chinese-SkillSpan：中文招聘文本的 span 级能力抽取与 ESCO 对齐 | 采用候选技能 ID、证据段 ID、目录类别和解析方法分离的设计，避免中文字符串匹配直接替代技能概念对齐 |

上述映射是工程设计借鉴，不代表 ARTIFEX 复现了这些论文的数据集、模型参数或实验设置。

## 11. 评测与当前边界

### 11.1 建议的指标层次

简历解析应拆成四层评测，而不是只报告一个“准确率”：

1. **结构层**：JSON Schema 通过率、必填数组覆盖率、证据 ID 合法率；
2. **字段层**：教育、工作、项目、日期、组织、角色、技能的 precision/recall/F1；
3. **证据层**：事实是否引用正确片段、跨经历串证据比例、页面高亮可定位率；
4. **下游层**：技能归一成功率、岗位匹配排序、缺失技能识别和人工复核负担。

`confidence` 只能作为校准和路由信号，不能替代字段语义正确率。

### 11.2 当前仓库中的测试与运行证据

仓库已经包含：

- `backend/tests/unit/test_resumes.py`：上传、清洗、技能召回、抽取校验、指纹和持久化相关单元测试；
- `backend/tests/unit/test_resume_page_layout.py`：页面布局和证据框绑定测试；
- `data/acceptance/resume-smoke-v2/`：简历抽取验收数据、taxonomy、运行上下文和预测输出；
- `docs/evaluation/xh-202621-acceptance-test-plan.md`：将简历解析、岗位匹配和图谱输出拆开评测的验收方案。

当前运行输出中出现过 `APITimeoutError`、完整调用超时和 `APIConnectionError`。这些属于外部模型服务/运行时可用性失败，不应被计为字段语义正确或错误；在报告中应分别记录：成功请求、模型结构校验失败、业务字段错误和基础设施失败。

### 11.3 需要继续补强的方向

- 按语言和版式分别报告 PDF、DOCX、数字 PDF、OCR 图片的结果；
- 建立 span/段落级人工金标准，尤其覆盖项目、科研和实习经历；
- 对 `discovered_skills` 做别名、同义词、缩写和跨语言去重评测；
- 对技能置信度做 reliability diagram、ECE 和阈值下的人工复核命中率校准；
- 把模型服务超时、重试次数、输出 token、候选数和段落数纳入成本/延迟基线；
- 对个人信息最小化、外部 LLM 委托、自动筛选和人工介入保留审计记录；
- 在真实授权数据上增加偏差评测，避免学校、性别、年龄、语言和职业转换成为隐性筛选特征。

## 12. 结论

ARTIFEX 的简历解析核心不是“让 LLM 读懂简历”，而是把简历转换为可验证、可定位、可归一、可供匹配和图谱复用的证据对象。其关键工程选择是：先清洗并生成稳定证据段，再召回目录候选，之后让结构化 LLM 在严格闭包内做语境判断，最后通过确定性规则完成经验计算、置信度和持久化。

这种设计兼顾了 Smart-Hiring 所强调的端到端可解释性、跨语言技能抽取研究所强调的统一概念空间，以及 Chinese-SkillSpan/ESCO 路线所强调的 span 级证据对齐；同时保留了开放世界技能发现能力，适合 ARTIFEX 后续的人岗匹配、候选人能力画像和能力图谱演化。

## 参考文献

1. Kenza Khelkhal, Dihia Lanasri. *Smart-Hiring: An Explainable end-to-end Pipeline for CV Information Extraction and Job Matching*. arXiv, 2025. [arXiv:2511.02537](https://arxiv.org/abs/2511.02537). DOI: `10.48550/ARXIV.2511.02537`.
2. Srihari R, Adarsha B, Mohammed Usman Hussain, et al. *JobSphere: An AI-Powered Multilingual Career Copilot for Government Employment Platforms*. arXiv, 2025. [arXiv:2511.08343](https://arxiv.org/abs/2511.08343). DOI: `10.48550/ARXIV.2511.08343`.
3. Laura Vásquez-Rodríguez, Bertrand Audrin, S. Michel, Samuele Galli, Julneth Rogenhofer, Jacopo Negro Cusa, Lonneke van der Plas. *Skill Extraction from Resumes and Job Offers across Six Languages*.
4. Guojing Li, Zichuan Fu, Junyi Jessy Li, et al. *Chinese-SkillSpan: A Span-Level Dataset for ESCO-Aligned Competency Extraction from Chinese Job Ads*. arXiv, 2026. [arXiv:2604.23009](https://arxiv.org/abs/2604.23009).


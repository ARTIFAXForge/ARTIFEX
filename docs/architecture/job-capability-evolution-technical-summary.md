# 既有岗位能力动态更新：JD-heavy 历史技术实现总结

> **历史快照**：本文描述 `job-evolution/1.2` 的 JD-heavy 链路，不代表 2026-08-25
> 之后的当前实现。主线 `origin/main@6ae554d` 的岗位库主流程已经是
> `POST /api/v1/jobs/{job_id}/evolution/optimize`：读取当前岗位版本、真实岗位证据和缓存生态趋势，
> 调用有界 LLM 完整改写并逐项校验旧技能 retain/remove，然后直接发布不可变新 `JobVersion`；
> 当前算法为 `capability-evolution/3.2`，Prompt 为 `job-optimization/1.3.0`，响应固定
> `human_review_required=false`。现行总览见
> `docs/evaluation/current-implementation-status.md`，developer-ecosystem-first 的实现、实测和风险见
> `docs/evaluation/job-capability-ecosystem-evolution-report.md`。

> 下文文档快照：2026-08-23；分析版本：`job-evolution/1.2`；归一版本：
> `extraction-normalizer/1.1`；抽取器版本：`llm-job-extractor/1.5.0`；数据库迁移：
> `20260823_0057`；技能融合器：`JointOpenWorldSkillResolver`（OpenFuse）。

## 1. 历史结论（仅适用于 `job-evolution/1.2`）

当时的既有岗位能力动态更新形成了一个可验证的分析闭环：从 PostgreSQL 读取两个时间窗口内的
真实 JD 与技能证据，完成样本去重、抽取版本对齐、技能归一和数据就绪度检查，再运行确定性
统计检测；检测出的变化必须经过人工审批，才能发布该历史方案中的新版本并通知下游投影。
这不是当前 `optimizeAndPublishJob` 的直接发布流程。

该历史快照的可用性拆成两层判断：

| 层面 | 当时状态 | 结论 |
| --- | --- | --- |
| 检测、审批、版本发布代码 | 质量门槛、事务测试、迁移和纯计算性能均通过 | **有条件可用** |
| 技能实体稳定性 | 同文真实 JD 在现有归一后平均 Jaccard 仅 24.93%；优化后的 OpenFuse 只读计划提升到 26.40% | **不足以单独支撑更新判定** |
| 当时开发库的市场时序数据 | 181 条真实 JD 全部缺少 `published_at`，只有 91 份唯一内容，每个岗位版本仅 1 个来源 | **不可生成真实市场更新结论** |

该历史分析服务对此采用 fail-closed：数据不满足要求时返回 `409 EVOLUTION_NOT_READY` 和完整诊断，
不会把抽取差异、重复导入或来源变化写成岗位能力更新。

## 2. 历史系统边界

本能力分析的是：

> 在同一岗位、同一抽取口径、两个充分且可比的 JD 时间窗口中，某技能被岗位要求的占比是否
> 发生了统计显著且具有业务幅度的变化。

该 `1.2` 链路不负责：

- 直接从 JD 原文调用 LLM；分析使用已经落库的抽取结果和 Evidence；
- 证明市场变化的因果关系；
- 自动合并语义相似但存在歧义的技能；
- 在没有真实发布时间、充分样本或统一抽取 cohort 时强行输出结果；
- 直接改写已发布岗位版本；该能力后来由独立的 `optimizeAndPublishJob` 主流程实现；
- 直接写 Neo4j。PostgreSQL 是事实源，图谱等下游通过 Outbox 消费发布事件。

当前检测器实际输出 `added`、`removed`、`strengthened`、`weakened` 四类变化；静态契约中的
`renamed`、`merged`、`split` 为预留类型，不由 `job-evolution/1.2` 自动生成。

## 3. 总体架构与数据流

```text
RawJobPosting
  published_at / content_hash / source_id
        │
        ▼
JobVersionSource + succeeded ExtractionRun
  绑定 raw_posting_id + job_version_id
        │
        ▼
共同 extraction cohort 选择 + content_hash 去重
  model + prompt + schema + normalizer
        │
        ▼
JobVersionSkill + JobSkillEvidence + Evidence.raw_posting_id
  技能按真实 JD 归因，零技能 JD 仍计入分母
        │
        ▼
已审核 merge / alias + OpenFuse 高语境包装词解析
        │
        ▼
窗口诊断与 readiness 门禁
        │ ready
        ▼
两比例 z 检验 + 最小效应 + BH-FDR
        │
        ▼
JobEvolutionRun + JobEvolutionChange
        │ 人工审批
        ▼
新 published JobVersion + job.published Outbox
```

核心实现分层如下：

| 层 | 主要文件 | 职责 |
| --- | --- | --- |
| API | `backend/src/artifex/api/routers/evolution.py` | 鉴权、HTTP 状态和统一响应 envelope |
| 请求/响应模型 | `backend/src/artifex/api/schemas/evolution.py` | 窗口、来源、审批分区和字段边界校验 |
| 服务编排 | `backend/src/artifex/evolution/service.py` | 分析、摘要、结果映射和审批委托 |
| 样本策略 | `backend/src/artifex/evolution/windowing.py` | cohort、去重、归因、归一、诊断和 readiness |
| 变化算法 | `backend/src/artifex/evolution/detect.py`、`pipeline.py` | 两比例检验、变化分类和多重检验校正 |
| PostgreSQL 仓储 | `backend/src/artifex/storage/postgres/evolution.py` | 事实读取、运行落库、并发审批和版本发布 |
| 数据模型 | `backend/src/artifex/models/evolution.py` | 运行、变化、状态、约束和审计字段 |
| 数据库迁移 | `database/postgres/migrations/versions/20260823_0057_harden_job_evolution.py` | readiness、摘要、版本栅栏、证据字段与索引 |
| 抽取版本 | `backend/src/artifex/extraction/job_posting.py`、`revisions.py` | 固化 extractor/schema/normalizer 版本 |
| 技能融合 | `backend/src/artifex/ontology/skill_resolver.py`、`skill_abstain_reviewer.py` | 稀疏候选、确定性四分类、有界 LLM 复核和 complete-link 修复 |
| 静态契约 | `contracts/api/openapi.yaml` | 三个端点及公共 Schema |
| 评测工具 | `backend/tools/evaluate_job_evolution.py`、`evaluate_real_jd_replay.py`、`benchmark_job_evolution.py` | 合成 Gold、真实 JD 回放和性能基准 |

## 4. 输入样本口径

### 4.1 时间窗口

- API 接收自然日范围；仓储转换为半开区间 `[start 00:00, end + 1 day 00:00)`；
- 基准窗口必须早于当前窗口，二者不得重叠；
- 只读取与目标岗位关联且状态为 `published/approved` 的岗位版本；
- `source_ids` 可选，用于限定数据来源；最多 100 个，每项最多 200 字符且不得重复。

### 4.2 抽取 cohort

每条 JD 必须绑定成功的 `ExtractionRun`，且同时匹配：

- `raw_posting_id`；
- `job_version_id`；
- `model_name`；
- `prompt_version`；
- `schema_version`；
- `normalizer_version`。

系统在两个窗口中选择共同覆盖最均衡的 cohort。不同模型、Prompt、Schema 或归一版本的结果不会
混合计数，避免把抽取系统升级误判为市场变化。

### 4.3 去重、分母与证据归因

- cohort 内按 `content_hash` 去重，同文重复导入只计一次；
- 每个窗口的分母是选中 cohort 中的全部去重 JD；没有抽出技能的 JD 仍保留在分母；
- 技能分子通过 `JobVersionSkill -> JobSkillEvidence -> Evidence.raw_posting_id` 回溯到具体 JD；
- `evidence_ids` 保存可复核的 Evidence 主键；
- `source_posting_ids` 保存原始 JD 主键，二者不混用；
- 不把一个岗位版本的全部技能笛卡尔积到该版本的全部来源。

### 4.4 技能实体归一

岗位演化不会重新抽取 JD；它只消费已持久化的 `JobVersionSkill` 和 Evidence。归一顺序为：

1. 跟随已审核的 `merged_into_skill_id` 链；
2. 使用已登记的 `SkillAlias`；
3. 只有去掉包装词后的基础概念已在当前 Workspace 技能目录中精确存在时，才应用保守别名；
4. OpenFuse 对存量技能运行稀疏候选召回，只有同类别、同岗位领域且 sense 高度对齐的包装词对
   才判为 `EXACT`，再通过 complete-link 形成拟合并簇。

已覆盖的确定性例子包括：

- `Python编程 -> Python`；
- `PMP认证 -> PMP`；
- `5Why分析 -> 5Why`；
- `机械工程专业知识 -> 机械工程`。
- `8D问题解决法 -> 8D`；
- `IRDrop仿真分析 -> IRDrop仿真`；
- `Gerber文件处理 -> Gerber文件`；
- `业务建模能力 -> 业务建模`。

后四项不是无条件字符串裁剪：名称规则只负责召回，自动合并还要求 `category_score=1`、
`field_score>=0.99`、`context_score>=0.90`、`sense_score>=0.85` 且两侧 sense 覆盖均不低于
80%。系统仍不做通用字符串相似度强合并；`销售/销售能力`、`Python/Python数据分析`、
跨类别、低语境、复合/原子和一对多候选保持独立。

## 5. 数据就绪度门禁

以下条件必须全部满足，分析才会进入变化检测：

| 检查项 | 默认门槛 | 失败原因码 |
| --- | ---: | --- |
| 基准窗选中且去重的 JD | `>= 30` | `baseline_sample_too_small` |
| 当前窗选中且去重的 JD | `>= 30` | `current_sample_too_small` |
| 两窗存在共同 extraction cohort | 必须 | `no_common_extraction_cohort` |
| normalizer 版本已记录 | 必须 | `unversioned_normalizer` |
| 选中 cohort / 窗口唯一内容 | 两窗均 `>= 80%` | `*_cohort_coverage_low` |
| 至少有一条技能 Evidence 的选中 JD | 两窗均 `>= 80%` | `*_grounded_share_low` |
| 所有关联 JD 的 `published_at` 覆盖 | `>= 90%` | `published_at_coverage_low` |
| 两窗来源构成重合度 | `>= 80%` | `source_mix_shift_high` |

来源构成重合度为：

```text
source_mix_overlap = Σ min(p_baseline(source), p_current(source))
```

Readiness 响应同时返回原始数、内容去重数、选中数、重复数、缺抽取数、证据覆盖率、cohort 分布、
来源分布和发布日期覆盖率。数据团队可以据此补数，不需要从一个空结果反推原因。

## 6. 变化检测算法

对每个技能，比较它在基准窗和当前窗中的 JD 出现占比：

```text
z = (p_current - p_baseline)
    / sqrt(p_pool * (1 - p_pool) * (1 / n_baseline + 1 / n_current))
```

`job-evolution/1.2` 的默认守卫为：

| 参数 | 默认值 | 用途 |
| --- | ---: | --- |
| material presence | `15%` | 判断技能是否达到实质性出现 |
| emergence / absence | `5%` | 判断技能是否接近缺席或刚涌现 |
| 双尾 z 阈值 | `1.96` | 95% 显著性近似 |
| 最小窗口样本 | `30` | 拦截小样本波动 |
| 最小绝对占比变化 | `10` 个百分点 | 拦截大样本下业务意义很小的变化 |
| BH-FDR | `5%` | 控制同一岗位多技能检验的假发现率 |

变化分类：

- `added`：从不高于 5% 上升到至少 15%；
- `removed`：从至少 15% 下降到不高于 5%；
- `strengthened`：仍存在且需求占比显著上升；
- `weakened`：仍存在且需求占比显著下降。

单条变化的 `confidence = 1 - 双尾 p-value`，之后再应用请求中的 `min_confidence`，默认 0.75。
未通过任一守卫的技能视为稳定，不生成待审批变化。

## 7. 历史 API 与权限

以下三个端点仍作为 RoleCapability 分析兼容链路保留，但不是当前岗位库页面的更新主流程；
当前产品入口是 `/jobs/{job_id}/evolution/optimize`，成功后直接发布正式岗位版本。

| 端点 | 权限 | 成功语义 | 主要失败语义 |
| --- | --- | --- | --- |
| `POST /jobs/{job_id}/evolution/analyze` | `CATALOG_EDIT` | `200`，同步返回确定性分析结果 | `404 JOB_NOT_FOUND`；`409 EVOLUTION_NOT_READY` |
| `GET /jobs/{job_id}/evolution/latest` | `CATALOG_READ` | `200`，返回最新已落库运行 | `404 JOB_NOT_FOUND`；`404 EVOLUTION_NOT_FOUND` |
| `POST /jobs/{job_id}/evolution/{evolution_id}/approve` | `CATALOG_EDIT` | `200`，返回审批结果和应用版本 | `404 EVOLUTION_NOT_FOUND`；`409 EVOLUTION_APPROVAL_CONFLICT` |

API 通过 `require_workspace` 和数据库会话 Workspace Scope 实现租户隔离。请求模型还限制：

- 审批变化 ID 每组最多 1,000 个，每项最多 64 字符；
- reviewer 最多 200 字符；
- review note 最多 10,000 字符；
- approved/rejected ID 不得重复或交叉；仓储进一步要求二者完整覆盖本次运行的全部变化。

静态契约在 `contracts/api/openapi.yaml`，运行时 Pydantic 模型在
`backend/src/artifex/api/schemas/evolution.py`。同步分析已经使用 `200`，不再返回没有 Worker
消费的虚假 `202 task_id`。

## 8. 历史分析状态机、幂等与并发安全

```text
analyze ──没有变化──> no_change
   │
   └─检测到变化──> needs_review ──至少通过一条──> approved + 新 JobVersion
                                  └─全部拒绝────> rejected，不增加版本
```

### 8.1 分析幂等

- 分析开始时以 `SELECT ... FOR UPDATE` 锁定岗位头；
- `input_digest` 包含分析版本、岗位 ID、`base_job_version`、两窗口、来源、最低置信度和完整快照摘要；
- 快照摘要覆盖 readiness、窗口计数、Evidence、来源与选中内容哈希；
- 数据库唯一约束为 `(workspace_id, job_id, input_digest)`；
- 相同输入和事实快照重放时返回原运行，不重复生成变化。

### 8.2 审批与版本栅栏

- 审批时锁定 `JobEvolutionRun`；
- `approval_digest` 固化 reviewer、通过/拒绝集合和 review note；
- 相同审批请求可幂等重放，并返回 `idempotent_replay=true`；
- 已完成运行收到不同审批请求时返回冲突；
- `base_job_version` 必须仍同时等于岗位的 current/published 头版本，否则要求重新分析；
- 旧迁移运行和 readiness 未通过的运行不可审批。

至少通过一条变化时，事务会克隆当前已发布版本的职责、场景、技能、Evidence 和来源，应用通过的
技能变化，发布新的 `JobVersion`，更新岗位 current/published 头，并写入一个 `job.published`
Outbox 事件。全部拒绝只保存审计结果，不生成内容相同的新版本。

隔离 PostgreSQL 集成测试已验证：两个并发的相同审批最终只生成一个岗位版本和一个 Outbox 事件，
另一请求被识别为幂等重放。

## 9. 持久化模型与迁移

### `job_evolution_runs`

保存一次分析及审批审计，核心字段包括：

- 身份与范围：`evolution_id`、`workspace_id`、`job_id`；
- 输入：两窗口、`source_ids`、`confidence_min`、`base_job_version`；
- 可复现性：`analysis_version`、`input_digest`、`readiness`；
- 结果：窗口样本数、技能数、变化数、`status`；
- 审批：`reviewer`、`review_note`、`approval_digest`、`approved_at`、`applied_job_version`。

### `job_evolution_changes`

保存单条候选变化，核心字段包括：

- 技能和变化类型；
- 前后计数、占比、z 值和置信度；
- 更新摘要；
- `evidence_ids` 与原始 `source_posting_ids`；
- `pending/approved/rejected` 决策状态。

迁移 `20260823_0057` 增加了版本栅栏、算法版本、输入/审批摘要、readiness、Evidence 主键字段、
运行状态约束、分析幂等唯一约束，以及
`(workspace_id, published_at, source_id, content_hash)` 复合索引。旧运行回填为
`job-evolution/1.0` 和 `legacy_run_missing_readiness`，可以查询，但不能作为新版本审批依据。

## 10. 历史评测结果

### 10.1 固定种子合成 Gold

Gold 位于 `backend/tests/fixtures/job_evolution_golden.json`，包含 9 类场景、380 个批次、
10,250 个技能判断，SHA-256 为
`cccbc21bcfbe15171915d3ff07e6197b562e06a54180ca220ca7996978300747`。

| Profile | Precision | Recall | F1 | Macro-F1 | 稳定技能误报率 |
| --- | ---: | ---: | ---: | ---: | ---: |
| legacy-1.0 | 0.7583 | 0.8621 | 0.8069 | 0.8168 | 0.1363 |
| count-free-1.3 | **0.9896** | **0.9550** | **0.9720** | **0.9655** | **0.0050** |

正式门槛为 Precision >= 0.98、Recall >= 0.95、F1 >= 0.97、Macro-F1 >= 0.96、稳定技能
误报率 <= 0.01，当前全部通过。该 Gold 检验的是给定计数后的运营规则，不是外部市场真值。

### 10.2 数据库真实 JD 回放

真实回放选取相同 `content_hash`、跨模型、相同 prompt/schema/normalizer 且两侧均已发布的样本。
它用于检验抽取稳定性，不是时间先后或市场趋势评测。

| # | 真实岗位 | 技能数前 -> 后 | 当前 -> OpenFuse 回放 Jaccard | 实际对齐 / 剩余漂移 |
| ---: | --- | ---: | ---: | --- |
| 1 | AI coding agent 技术研究与应用实习生 | 16 -> 14 | 20.00% -> 20.00% | 无；仍有具体语言与“编程语言”的一对多粒度差异 |
| 2 | PCB Layout 主任工程师 | 14 -> 21 | 29.63% -> 40.00% | 对齐 `IRDrop仿真`、`Gerber文件` 两组；PCB 粒度仍不同 |
| 3 | 供应商质量开发工程师 | 15 -> 11 | 36.84% -> 44.44% | 对齐 `8D/8D问题解决法`；英语和跨部门沟通粒度仍不同 |
| 4 | 内容运营实习生 | 10 -> 13 | 15.00% -> 15.00% | 无；图片、排版、文案和活动策划仍漂移 |
| 5 | 商业产品经理 | 18 -> 15 | 65.00% -> 65.00% | 无；需求洞察、市场调研和建模范围仍不同 |
| 6 | 厂务机械经理 | 13 -> 13 | 23.81% -> 23.81% | 无；Office 一对多、运维范围和英语表达仍不同 |
| 7 | 后道原材料采购经理 | 8 -> 13 | 23.53% -> 23.53% | 无；供应链上下位、英语和跨部门沟通仍不同 |
| 8 | 商业分析 | 12 -> 11 | 76.92% -> 76.92% | 无；`问题解决/问题拆解与解决` 保留为范围变化 |
| 9 | 技术美术 | 18 -> 18 | 80.00% -> 80.00% | 无；DCC 与沟通理解仍未对齐，且需求类型漂移 |
| 10 | 工厂建设项目管理专员 | 19 -> 11 | 25.00% -> 30.43% | 对齐 `业务建模/业务建模能力`；中英别名和同义动词仍缺召回 |

固定 10 例在当前已落库归一下平均/中位 Jaccard 为 39.57%/27.32%；把优化后的 11 个
OpenFuse 拟合并簇只读回放后为 41.91%/35.22%，共有技能从 77 增至 81，假新增/假删除从
63/66 降至 59/62，但仍有 7/10 个岗位完全没有改善。全部 29 组同文双解析样本中，原始技能
ID、当前归一和 OpenFuse 回放的平均 Jaccard 依次为 21.78%、24.93%、26.40%，仍有 0/29
完全一致。
由于每侧只有 1 份同文 JD，两比例统计与 BH-FDR 没有形成足够变化证据，实际生成 0 条岗位更新建议；
这里不存在 30 条/窗口门禁，同 cohort 与版本一致性约束仍保留。

这个结果说明：实体归一有真实改善，但只能消除少量一对一包装词差异，不能抵消模型粒度漂移；
模型、Prompt、Schema、normalizer cohort 锁定必须保留；JD 数量只作为连续证据，不再是一票否决。

当时开发库事实快照：

- 原始 JD：181；唯一内容：91；
- `published_at` 缺失：181/181；
- 成功抽取、岗位版本和来源关系：169 组；
- 每个岗位版本来源数：最小 1、最大 1。

因此当前库只能做抽取稳定性回放，不能做真实跨期市场演化分析。

### 10.3 OpenFuse 实跑结果

本轮先运行未经修改的现有实现：

- 纯确定性 dry-run 读取 1,054 个有效技能、召回 1,330/554,931 个候选对，得到 0 个
  `EXACT`、0 个合并簇；
- 按现有分页上限只读跑完全部 274 个可 LLM 复核候选，共 5 页、18 次调用、75,443 input
  tokens、21,170 output tokens，0 个失败批次；模型报告 70 个 `EXACT`，0.95 门槛实际接受
  11 条边，complete-link 最终形成 9 个簇；
- 这 9 个簇回放到固定 10 条和全量 29 条同文 JD 时，集合指标没有变化，说明原候选排序没有
  命中这批岗位更新中的主要假差异。

优化后增加了“高语境包装词”候选。纯确定性只读计划召回 1,331 个候选，生成 11 个 `EXACT`
和 11 个互不冲突的拟合并簇；没有降低 LLM 的 0.95 接受阈值，也没有提交 Skill、Alias、Outbox
或 Neo4j 变更。真实效果就是上一节的 4 组对齐，不用“合并率”代替业务效果。

逐簇回查 Evidence 后，11 个拟合并对都能在真实 JD 证据中找到相同要求语句；其中 9 对来自
完全相同的 `content_hash`，例如 `8D/8D问题解决法`、`IRDrop仿真/IRDrop仿真分析` 和
`业务建模/业务建模能力`。另两对是 10 条银行网点同模板 JD 中的 `客户服务/客户服务能力`、
`营销推广/营销推广能力`，原始证据文本逐字相同。这个证据审计支持本轮 11 对没有明显误合并，
但它不是独立盲审 gold，不能据此外推自动合并 precision。

另将这 10 条“营业网点实习生”真实解析结果按稳定内容哈希序位补成 5/5 离线窗口，并把检测器
最小样本临时降为 5、关闭 FDR，仅用于同模板稳定性压力测试：优化前技能概念数 14，优化后 12；
两侧均输出 0 条变化。优化把早窗 `客户服务` 计数从 4/5 修正为 5/5，并合并营销推广包装词，
没有凭空制造趋势。该时间顺序是补齐的实验顺序，不是市场发布日期证据。

### 10.4 性能

Apple arm64、Python 3.12.13 的纯内存基准，不含 SQL 和网络：

| 场景 | P50 | P95 | 峰值内存 |
| --- | ---: | ---: | ---: |
| 每窗 10,000 JD、共 160,000 Evidence 行 | 85.10 ms | 85.79 ms | 12.40 MiB |
| 10,000 个技能变化检测 | 20.95 ms | 21.08 ms | 5.03 MiB |

窗口 P95 <= 1,500 ms、窗口峰值 <= 256 MiB、检测 P95 <= 500 ms 三项门槛均通过。生产 API
总延迟还包括 PostgreSQL 查询和连接池等待，不能把纯计算数字直接当成端到端 SLA。

## 11. 当时的验证状态

该历史实现快照当时已完成：

- 隔离运行的全量后端测试：1,836 passed、27 skipped；
- 隔离 PostgreSQL 集成测试：通过；覆盖 60 条时间线数据、别名归一、全拒不增版本、并发幂等、
  陈旧版本栅栏、旧运行拦截、Evidence/来源克隆和冲突重放；
- 迁移验证：`0056 -> 0057 -> 0056 -> 0057` 通过，单一 Alembic head 为 `20260823_0057`；
- 本次相关 Ruff、格式化、`compileall` 和 `git diff --check` 通过；
- OpenFuse 增量验证：`backend/tests/unit/test_skill_resolver.py` 39 passed；覆盖 4 组高语境包装词
  正例以及无 observation 时拒绝自动合并；
- 全历史 `backend/tools` 仍有 3 个与本能力无关的既有 Ruff 告警；仓库未配置 mypy/pyright。

## 12. 复现命令与产物

从仓库根目录执行：

```bash
uv run --project backend python backend/tools/evaluate_job_evolution.py
(cd backend && uv run python tools/evaluate_real_jd_replay.py)
(cd backend && uv run python tools/resolve_skills.py --dry-run --no-llm-review \
  --report /tmp/artifex-skill-resolution-plan.json)
(cd backend && uv run python tools/evaluate_real_jd_replay.py \
  --skill-resolution-report /tmp/artifex-skill-resolution-plan.json)
uv run --project backend python backend/tools/benchmark_job_evolution.py
ARTIFEX_LOG_FILE_ENABLED=false uv run --project backend \
  pytest -c backend/pyproject.toml backend/tests
```

主要产物：

- 完整实现与上线边界：`docs/research/job-capability-evolution-implementation.md`；
- 合成 Gold 报告：`backend/evaluation/job_evolution_report.md`；
- 真实 JD 10 例与全量同文回放：`backend/evaluation/job_evolution_real_jd_replay.md`；
- 性能报告：`backend/evaluation/job_evolution_performance.md`；
- PostgreSQL 事务测试：`backend/tests/integration/test_job_evolution_postgres.py`。

真实回放工具只读 PostgreSQL，不写库、不重新抽取 JD，也不导出 JD 原文。传入 Resolver 报告时
只在内存应用拟合并簇。`resolve_skills.py --dry-run` 会执行事务路径后整体回滚，不提交业务行，
但 PostgreSQL 序列可能正常前移；本轮报告实际使用的是无事务写入的只读内存计划。

## 13. 历史方案当时的上线前事项

按优先级排序：

1. 从可信来源补齐 `published_at`，禁止用 `collected_at` 冒充发布日期；
2. 把同一岗位概念的跨企业、跨来源、跨时间 JD 正确关联到同一 `job_id`，确保每窗至少 30 份
   去重且同 cohort 的有效样本；
3. 建立人工标注的真实跨期 Gold，评估地区、企业、来源、季节性和岗位分类偏差；
4. 为 SkillProfile 增加可比较的 JD `content_hash` 语境，补中英别名召回，并将一对一同义、上下位、
   一对多拆分分别建模；不能通过统一降低 0.95 阈值扩大合并；
5. 当时方案建议在灰度阶段保留人工审批；该产品决策已经被“直接发布后编辑、归档或恢复”取代，
   不再作为当前岗位更新主流程要求；
6. 增加包含 PostgreSQL 查询、连接池、并发请求和 Outbox 消费的端到端性能测试；
7. 数据量充足后再评估多窗口趋势、季节性分解和分层统计，不能直接用双窗口检验替代。

这条历史统计链路的对外口径仍应保持为：系统输出的是“在当前可比 JD 采样口径下，某技能需求占比
发生了可复核变化”，而不是“已经证明整个市场因某事件发生了能力变化”。当前直接优化链路应表述为
“基于现有岗位、生态趋势和证据生成并发布一个可追溯的新岗位版本”，同样不能冒充市场因果结论。

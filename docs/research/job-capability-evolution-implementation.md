# 既有岗位能力动态更新：实现、评测与上线边界

> 状态：`job-evolution/1.2` 已形成同步分析、显式就绪度、人工审批、岗位版本发布和
> Outbox 通知的可验证闭环。检测器本身达到离线质量门槛；当前开发库缺少真实发布日期和
> 同岗位跨期样本，因此**不能**用现有数据宣称市场岗位能力发生了变化，服务会 fail closed。

## 1. 产品结论

这项能力分成两个问题，必须分别验收：

1. 给定可信的两个岗位技能计数窗口，变化检测是否准确；
2. 数据库中的 JD 是否真的构成可比较的两个市场时间窗口。

第一项已达到门槛：固定种子合成运营 Gold 共 10,250 个技能判断，优化检测器 Precision
0.9918、Recall 0.9781、F1 0.9849、稳定技能误报率 0.0027。第二项当前不满足：开发库
181 条原始 JD 全部缺失 `published_at`，只有 91 份唯一内容，每个岗位版本只关联 1 条来源。
因此当前库可以用于抽取稳定性回放，不能用于真实市场时序结论。

可用性判断：

- **检测与审批代码可用**：质量门槛、迁移、并发审批和性能验收均通过；
- **当前数据不可直接出市场更新结论**：请求会返回 `409 EVOLUTION_NOT_READY` 及逐层诊断；
- **补齐数据后可灰度**：每窗至少 30 份去重 JD、统一抽取 cohort、发布日期覆盖、证据覆盖和
  来源构成同时过门槛，且每条变化仍需人工审批。

## 2. API 闭环

静态契约位于 `contracts/api/openapi.yaml`，运行时模型位于
`backend/src/artifex/api/schemas/evolution.py`。

| 端点 | 成功语义 | 主要失败语义 |
| --- | --- | --- |
| `POST /jobs/{job_id}/evolution/analyze` | `200`，同步、确定性地返回本次分析 | `404 JOB_NOT_FOUND`；`409 EVOLUTION_NOT_READY` |
| `GET /jobs/{job_id}/evolution/latest` | `200`，返回最新已落库分析 | 岗位不存在或尚无运行均为可区分的 `404` |
| `POST /jobs/{job_id}/evolution/{evolution_id}/approve` | `200`，返回审批状态、应用版本和是否为幂等重放 | `404`；`409 EVOLUTION_APPROVAL_CONFLICT` |

旧实现把同步数据库代码包装成 `202 task_id`，但没有 Worker 消费该任务；现在删除了虚假异步语义。
未就绪不会写入一个“空成功”运行，查询不到结果也不会伪造空对象。

状态机为：

```text
analyze ──无变化──> no_change
   │
   └─有变化──> needs_review ──至少通过一条──> approved + 新 published JobVersion
                              └─全部拒绝────> rejected，不生成新版本
```

## 3. 统计输入口径与就绪度

数据库仓储只读取事实行；纯策略集中在
`backend/src/artifex/evolution/windowing.py`，便于离线回放和性能基准。

### 3.1 窗口与归因

- 自然日请求转换为半开 datetime 区间 `[start 00:00, end+1 day 00:00)`，不对索引列做
  `date()` 强转；
- 只纳入 `published/approved` 岗位版本；
- 成功抽取必须同时匹配 `raw_posting_id + job_version_id`，同一组合只取最新完成运行；
- 两窗只能使用同一个 extraction cohort：`model_name + prompt_version + schema_version +
  normalizer_version`；
- cohort 内按 `content_hash` 去重，重复导入不会扩大分母或显著性；
- 技能分子只由 `JobVersionSkill -> JobSkillEvidence -> Evidence.raw_posting_id` 归因，不能再把
  一个版本的全部技能笛卡尔积到全部来源；
- 分母独立来自所选去重 JD，零技能 JD 仍保留在分母；
- `evidence_ids` 是真实 `Evidence` 主键，`source_posting_ids` 才是原始 JD 主键，两者不混用。

### 3.2 技能实体归一

顺序如下：

1. 跟随已审核 `merged_into_skill_id` 链；
2. 使用已登记 `SkillAlias`；
3. 仅当去包装后的基础概念已在当前 Workspace 目录中存在时，应用保守确定性别名。

`extraction-normalizer/1.1` 新增的包装词规则包括 `Python编程 → Python`、`PMP认证 → PMP`、
`5Why分析 → 5Why`、`机械工程专业知识 → 机械工程`。它不做模糊相似度合并，
`面向对象编程`、`Python数据分析`、`行业知识`、`学习能力` 等保持不变。抽取器版本同步提升为
`llm-job-extractor/1.5.0`，Import Worker 不再硬编码旧 normalizer 版本，因此缓存指纹和 cohort
都能区分新旧语义。

真实目录中 1,054 个未归档技能产生 34 组包装词碰撞、涉及 68 个技能；完整候选组保存在真实
回放 JSON 中供复核。没有采用通用去后缀或字符串相似度自动合并，因为真实样本存在
`PCB设计` 同时接近 `PCB布局设计` 和 `PCB堆叠设计` 这类一对多歧义。

### 3.3 Fail-closed 门槛

一次分析必须同时满足：

| 门槛 | 默认值 | 拒绝原因 |
| --- | ---: | --- |
| 基准窗去重且选中 cohort 的 JD | ≥ 30 | `baseline_sample_too_small` |
| 当前窗去重且选中 cohort 的 JD | ≥ 30 | `current_sample_too_small` |
| 两窗存在共同 extraction cohort | 必须 | `no_common_extraction_cohort` |
| normalizer 有版本 | 必须 | `unversioned_normalizer` |
| 选中 cohort / 窗口唯一内容 | 两窗均 ≥ 80% | `*_cohort_coverage_low` |
| 至少有一条技能 Evidence 的选中 JD | 两窗均 ≥ 80% | `*_grounded_share_low` |
| 所有关联 JD 的 `published_at` 覆盖 | ≥ 90% | `published_at_coverage_low` |
| 两窗来源占比分布直方图交集 | ≥ 80% | `source_mix_shift_high` |

来源构成重合度定义为 `Σ min(p_baseline(source), p_current(source))`。它拦截“基准窗来自来源 A、
当前窗换成来源 B”造成的伪趋势。响应会同时给出原始数、内容去重数、选中数、重复数、缺抽取数、
证据覆盖、cohort 分布、来源分布和发布日期覆盖，便于补数而不是猜原因。

## 4. 变化检测算法

`backend/src/artifex/evolution/{detect,pipeline}.py` 对每个技能比较两个窗口的需求占比：

`z = (p_current - p_baseline) / sqrt(p_pool(1-p_pool)(1/n_baseline + 1/n_current))`

`job-evolution/1.2` 的检测策略沿用已验证的 guarded-1.1 统计守卫，并加入上述实体归一与输入门禁：

- `presence_share = 0.15`，`emergence_share = 0.05`；
- 双尾 `|z| >= 1.96`；
- 绝对占比变化至少 10 个百分点；
- `added/removed` 必须跨越 5% 与 15% 的 material presence 边界；
- 同一岗位的全部技能检验使用 Benjamini-Hochberg，FDR 上限 5%；
- `confidence = 1 - two-sided p-value`，再应用请求的 `min_confidence`。

类型分别为 `added`、`removed`、`strengthened`、`weakened`；不满足门槛的技能保持稳定，不落一条
待审批变化。该方法适合“两个预先定义窗口的需求占比变化”，不能识别窗口内部季节性、短暂尖峰或
连续趋势形状。

## 5. 幂等、并发与版本发布

### 5.1 分析

- `SELECT ... FOR UPDATE` 锁定岗位，同一岗位的分析和版本应用串行化；
- 输入摘要包含算法版本、窗口、来源、置信度、窗口计数、证据、就绪度和所选内容哈希；
- 输入摘要和运行记录同时固化 `base_job_version`，用于审批时的岗位头版本栅栏；
- 数据库唯一约束为 `(workspace_id, job_id, input_digest)`；相同快照重放返回原运行。

### 5.2 审批

- 锁定 `JobEvolutionRun`；提交的 approved/rejected 集合必须互斥并完整覆盖本次全部变化；
- 旧运行或未通过就绪度的运行不可应用；岗位头版本变化、被归档或不再指向分析时的已发布版本时
  返回 `409`，必须重新分析；
- 完全相同的已完成审批返回 `idempotent_replay=true`；不同重复请求返回 `409`；
- 全部拒绝只写审计结果，不生成内容相同的新版本；
- 至少通过一条时，从岗位当前版本克隆职责、场景、未变技能和原证据，应用新增/删除/强化/弱化；
- 新版本直接为 `published`，同步更新 `current_version`、`published_version` 和岗位状态；
- 变化 Evidence 与新增来源一并挂接，并写入 `job.published` Outbox 事件供下游投影。

隔离 PostgreSQL 测试同时发起两份相同审批，最终只生成一个版本和一个 Outbox 事件；一份请求执行，
另一份被识别为幂等重放。测试也覆盖全量拒绝不增版本、真实 Evidence 克隆和包装词跨 ID 归一。

## 6. 数据库迁移

新迁移：`database/postgres/migrations/versions/20260823_0057_harden_job_evolution.py`，单一 Alembic
head 为 `20260823_0057`。它增加：

- `base_job_version`、`analysis_version`、`input_digest`、`readiness`、`approval_digest`；
- 运行状态 CheckConstraint 和输入摘要唯一约束；
- 独立的 `evidence_ids`，保留原 `evidence_raw_posting_ids` 作为来源帖子；
- `(workspace_id, published_at, source_id, content_hash)` 复合索引。

旧运行回填为 `job-evolution/1.0` 和结构完整的 `legacy_run_missing_readiness`，可查询但不能审批；
`base_job_version` 从当时岗位头回填，新运行必须显式写算法版本和就绪度。隔离本地数据库已用真实
旧行验证 `0056 -> 0057 -> 0056 -> 0057` 往返，`analysis_version` 无误导性 server default。

## 7. 评测结果

### 7.1 固定种子运营 Gold

评测集：`backend/tests/fixtures/job_evolution_golden.json`，SHA-256
`6e048298c1af3e5353c45b2d0835a33280cda97dbf5cd5857247174e954fe2b4`，9 类场景、380 个
批次、10,250 个技能判断。

| Profile | Precision | Recall | F1 | Macro-F1 | 稳定技能误报率 |
| --- | ---: | ---: | ---: | ---: | ---: |
| legacy-1.0 | 0.5804 | 0.8700 | 0.6963 | 0.7269 | 0.2137 |
| guarded-1.1 | 0.9918 | 0.9781 | 0.9849 | 0.9816 | 0.0027 |

正式门槛为 Precision ≥ 0.98、Recall ≥ 0.95、F1 ≥ 0.97、Macro-F1 ≥ 0.97、稳定技能误报率
≤ 0.01，当前全部通过。Gold 是对产品运营规则的合成检验，不是外部劳动力市场真值。

### 7.2 真实 JD 同文回放

只读查询开发 PostgreSQL，选出全部 29 组满足以下条件的真实样本：同一 `content_hash` 恰好两份、
跨模型、两侧均已发布、prompt/schema/normalizer 相同。固定其中 10 个岗位逐例展示。

| 指标 | 归一前 | `job-evolution/1.2` 归一后 |
| --- | ---: | ---: |
| 全量平均 Jaccard | 21.78% | 24.93% |
| 全量中位 Jaccard | 16.67% | 21.05% |
| 共有技能出现数 | 125 | 142 |
| 后侧 / 前侧独有技能 | 180 / 223 | 163 / 206 |
| 完全一致 | 0 / 29 | 0 / 29 |
| guarded 检测实际更新 | 0 | 0 |

确定性交替序位稳健性切分的两侧都提升：15 组子集 18.37% → 22.13%，14 组子集
25.42% → 27.94%。这不是盲测语义 Gold，只用于确认改进不是由单个样本驱动。

固定 10 个岗位归一后平均 / 中位 Jaccard 为 39.57% / 27.32%，仍有岗位名、领域和层级漂移。
由于每侧只有一份同文 JD，30 条/窗口和内容去重门槛将 29/29 组全部拦截，没有把模型抽取差异
解释为市场变化。详细 10 例见 `backend/evaluation/job_evolution_real_jd_replay.md`。

### 7.3 性能

Apple arm64、Python 3.12.13 的纯内存基准，不含 SQL/网络：

| 场景 | P50 | P95 | 峰值内存 |
| --- | ---: | ---: | ---: |
| 每窗 10,000 JD、共 160,000 Evidence 行 | 85.10 ms | 85.79 ms | 12.40 MiB |
| 10,000 个技能变化检测 | 20.95 ms | 21.08 ms | 5.03 MiB |

门槛分别为窗口 P95 ≤ 1,500 ms、峰值 ≤ 256 MiB、检测 P95 ≤ 500 ms，全部通过。生产总延迟仍会
主要受 PostgreSQL 查询和连接池影响，不能把纯计算基准外推为 API 端到端 SLA。

## 8. 复现与验收

从仓库根目录执行：

```bash
uv run --project backend python backend/tools/evaluate_job_evolution.py
(cd backend && uv run python tools/evaluate_real_jd_replay.py)
uv run --project backend python backend/tools/benchmark_job_evolution.py
ARTIFEX_LOG_FILE_ENABLED=false uv run --project backend \
  pytest -c backend/pyproject.toml backend/tests
uv run --project backend ruff check backend/src backend/tests \
  backend/tools/evaluate_job_evolution.py \
  backend/tools/evaluate_real_jd_replay.py \
  backend/tools/benchmark_job_evolution.py
```

真实回放工具把连接设为 read-only，不写 PostgreSQL、不重新调用 LLM、不导出 JD 原文。JSON/Markdown
连续运行的内容哈希一致；性能报告因机器调度允许波动。

最终全量后端测试为 1,831 passed、27 skipped；上述本次相关 Ruff 范围全绿。把整个历史
`backend/tools` 一并纳入 Ruff 时仍有 3 个既有告警，位于 `benchmark_gsm_skill_blocking.py` 和
`benchmark_skill_field_merge.py`，与岗位演化调用链无关，本次未扩大范围修改。

验收矩阵：

| 层 | 标准 | 当前结果 |
| --- | --- | --- |
| 检测质量 | 五项固定 Gold 门槛 | 通过 |
| 真实稳定性 | 同文回放不产生岗位更新 | 29/29 拦截，通过 |
| 实体归一 | 全量和两个稳健性子集均不退化 | 通过 |
| 事务 | 并发审批单版本、单 Outbox；全拒不增版本；陈旧/旧运行不可应用 | 通过 |
| 迁移 | 单 head；真实旧行回填；升级/降级/再升级 | 通过 |
| 性能 | 三项本地门槛 | 通过 |
| 当前库市场外部效度 | 有日期且同岗位具备两个充分窗口 | **未满足，服务拒绝分析** |

## 9. 上线前数据要求与剩余边界

上线数据至少需要：

1. 从可信来源补齐原始发布日期，不能用抓取时间冒充发布时间；
2. 把同一岗位概念的跨企业、跨来源 JD 关联到同一 `job_id`；
3. 保留 `content_hash`、抽取模型、prompt/schema/normalizer 版本和 Evidence；
4. 构建人工标注的真实跨期 Gold，复核来源、地区、企业和季节性偏差；
5. 灰度阶段保留人工审批，监控 `EVOLUTION_NOT_READY` 原因分布、建议接受率和回滚率。

即使上述条件满足，双窗口比例检验也不能单独证明因果关系。它输出的是“在当前采样口径下，岗位 JD
中某技能需求占比发生了可复核变化”，不是“市场因某事件导致技能变化”。

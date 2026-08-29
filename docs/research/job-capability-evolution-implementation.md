# 既有岗位能力演化 v2 · 历史实现与验收说明

> **历史基线说明（2026-08-25）**：本文保留 JD-heavy v2 的实现边界与旧验收证据。
> 当前主线 `origin/main@6ae554d` 已在其上实现 developer-ecosystem-first v3；最新架构、真实 12 源考察、
> Old vs New、时间回放、坏案例和性能结果见
> `docs/evaluation/job-capability-ecosystem-evolution-report.md`。本文中的 30/5/2
> readiness 仅代表历史方案；`capability-evolution/3.2` 已删除 JD、企业和来源计数门禁，并允许成熟生态热点通过已审核岗位族关系迁移，不要求旧岗位先出现热点关键词。

> **当前产品语义（2026-08-28）**：岗位库页面调用
> `POST /api/v1/jobs/{job_id}/evolution/optimize`，由 `job-optimization/1.3.0` 基于当前岗位、
> 岗位证据和缓存生态趋势完整生成新版，并在逐项校验旧技能 retain/remove 后直接发布不可变
> `JobVersion`；响应固定 `human_review_required=false`。下文的 analyze/latest/profile/approve
> 仍是后端兼容的独立 RoleCapability 画像分析链，不是当前用户更新岗位的必经流程。

> 状态：2026-08-24 已在独立 worktree 实现确定性主链、同 cohort 库内回放和叶子岗 WebSearch 补齐链路。
> 真实老岗位的历史窗与当前窗已补到同一抽取 cohort；当前仍不宣称达到效果层生产标准，因为
> 两窗有效样本、企业数和来源数仍未达到画像发布门槛。指定模型曾出现共享上游 429，持久化重试已验证可恢复。
> 核心边界：复用现有 Skill 抽取结果，但不修改抽取 Prompt、Skill、Evidence、
> `JobVersion` 或 `JobVersionSkill`。岗位能力画像是独立、可追溯、不可变的发布快照。

## 一、v2 历史技术路线

v2 当时采用“确定性统计分析 → 候选评审 → 独立画像发布”：

1. 从成功且已审核的 extraction cohort 读取 JD、岗位归类和既有 Skill/Evidence；
2. 叶子岗按 `normalized_name + field + level` 聚合同一逻辑岗位的全部独立 JD，而不是把
   `source_posting` 生成的每个 Job ID 当作不同岗位；只有父岗才按显式子岗位关系聚合；
3. 以原始 JD 为分母，零 Skill JD 也保留；
4. 按内容哈希去重，叠加来源、岗位置信度、Skill 置信度、时间衰减和企业权重上限；
5. 同时计算 30/90/180/365 天需求率、企业/来源支持数和有效样本量；
6. 当叶子岗任一窗口未达到统计门槛时，异步 WebSearch 只负责发现真实 JD URL；页面必须经
   受限抓取、现有 Import/Extraction、岗位归类复核和内容去重后，才可成为新的统计观测；
7. 使用迟滞、连续窗口、BH-FDR、多来源和多企业门槛形成候选；
8. 泛化词只作为 `context_only` 观测，不能直接进入画像；明确技术锚点可形成受限派生能力；
9. 父岗位只从显式叶子子岗位合成，并做岗位构成分解，子岗位增长默认不得上卷；
10. 人工审批完整划分候选，发布新的 `RoleCapabilityProfileVersion` 快照；该步骤仅属于兼容画像链，
    不等于当前岗位版本的业务发布流程；
11. PostgreSQL 是当前事实源。v2 不生成尚无消费者的 Neo4j Outbox 事件；图谱批量投影留到
   projector 与幂等测试同时落地时再启用。

旧版“审批后创建新 `JobVersion` 并改写岗位技能”的入口已永久抛错。这样能力演化不能反向污染
Skill 抽取层或传统岗位定义。

## 二、正确的数据归因

仓储入口：`backend/src/artifex/storage/postgres/role_capability.py`。

Skill 必须经过以下精确链路归属到同一次抽取：

```text
ExtractionRun
  -> JobVersion / Job
  -> RawJobPosting / DataSource
  -> JobVersionSkill
  -> JobSkillEvidence
  -> Evidence(extraction_id + raw_posting_id 均与该 Run 一致)
```

不能把一个 `JobVersion` 的全部 Skill 与全部原帖做笛卡尔组合。没有 Skill Evidence 的成功抽取仍会
生成 `PostingObservation(skills=())`，因此分母不会只剩“抽出了 Skill 的 JD”。

跨窗口只选择同时存在于基准窗与当前窗的同一 cohort：

```text
model_name + prompt_version + schema_version + normalizer_version
```

normalizer 未版本化、cohort 覆盖不足、`published_at` 覆盖不足、来源结构漂移、有效样本/企业/来源不足时，
分析仍可落库供诊断，但 `ready=false` 且所有候选不可发布。

## 三、防污染规则

### 3.1 泛化词

`AI / 人工智能 / 大模型 / 大数据 / 云计算 / 数字化 / 智能化` 默认是泛化语境，不是岗位能力。
即使出现率快速上涨，也固定为：

```text
requirement_level = excluded
scope = context_only
publishable = false
```

只有运维相关叶子岗位同时出现专属技术锚点（如 vLLM/CUDA）和运维锚点
（如 Kubernetes/Prometheus），且企业支持、语境得分、分差和动作证据达到门槛时，才可派生受限能力
`AI模型服务部署与运维`；原始 `AI` Skill 仍不发布。

### 3.2 父岗位

存在显式 `RoleTaxonomyRelation(parent -> child)` 时，直接映射到粗粒度父岗位的 JD 不参与父岗位画像。
父岗位按叶子岗位分别统计后执行 shift-share 分解：

```text
总变化 = 岗位内变化 + 岗位构成变化 + 交互项
```

至少满足子岗位覆盖、单一子岗位贡献上限和构成效应占比上限，才得到
`scope=parent_generalized`。否则只产生 `child_specialization` 事件，不能发布到父岗位。

### 3.3 稳定性与显著性

- 画像等级进入：连续 2/2/3 个窗口达到 Optional/Common/Core 门槛；
- 画像等级退出：连续 3 个窗口低于对应退出门槛；
- 趋势：最小需求率、百分点变化、增长倍数和连续方向共同约束；
- 多技能变化：使用 Benjamini-Hochberg FDR；未通过校正的波动不得晋升、降级或改变趋势；
- `confidence` 表示画像项证据强度；`change_confidence/change_p_value/change_significant`
  单独表示时间变化显著性，稳定但证据充分的画像项不再错误显示为置信度 0。

## 四、LLM 的隔离边界

LLM 不在统计和发布主决策链。`EvolutionContextClassifier` 只处理规则标记的低频歧义事件，输出固定
JSON Schema，只能：

- 在枚举中标注语境；
- SUPPORT / REFUTE / AMBIGUOUS；
- 引用输入中真实存在的 Evidence ID；
- 原样确认系统预先给定的派生能力。

它不能修改需求等级、趋势、统计值、Skill、画像候选或发布状态。证据文本按不可信数据处理并做长度、
数量和 Evidence ID 白名单限制。

为避免影响既有 Skill 抽取，演化语境使用独立的 `evolution_context` 场景。`.env` 的
`ARTIFEX_LLM_EVOLUTION_CONTEXT_PROFILE` 指向 git-ignored `llm.json` 的一个 profile；
其中 provider/model 的 `baseUrl`、字面量 `apiKey`、超时、重试、温度与 reasoning 设置都
集中定义。不要把 `/chat/completions` 写入 `baseUrl`；密钥不得写入仓库、日志、评测报告或异常文本。

### 4.1 WebSearch 补齐边界

生产候选 Web 补齐通过 `WebSearchService` 的 DuckDuckGo provider 完成，不再调用任何
OpenRouter server tool。LLM 只处理其受限语境分类输入；每次搜索保存 query、目标时间窗、
结果数和 notice，每条 citation 保存标题、摘要、URL、来源域名与排名。

URL 后续处理复用最新主线的共享 `WebSearchService`：

1. 先固定当前 Job 抽取的 model、prompt、schema、normalizer 为 `target_cohort`，按历史窗/当前窗逐条回放库内
   已有真实 JD；抽取指纹包含 normalizer，不能再用旧规范化结果伪装重跑成功；
2. 库内回放仍不足时，优先使用带 SSRF、端口、重定向、响应大小、超时和域并发限制的直接 HTTP fetch；
3. 页面不能静态解析时，最多 6 个 URL 进入现有 `Crawl4AIPageCrawler`，仍执行 robots、公开地址和
   内容上限校验；Crawl4AI 串行浏览器锁不会被错误放大为高并发；
4. 搜索摘要只作发现元数据。只有页面自身能给出岗位标题、公司、发布日期和至少 300 字正文时，
   才创建低信任 `WebSearch:{domain}` 数据源并进入现有 `ImportService`；
5. 导入后必须再次满足规范岗位名、field、level、岗位置信度、目标 cohort 和非重复内容约束；否则逐条拒绝；
6. 429/timeout 不终止补齐，按 60/120/240 秒持久化退避；所有旧 ImportTask 及错误保存在
   `import_attempts`，不能覆盖历史。

查询默认每个窗口 3 条、每条最多 10 个结果，搜索并发 3、页面并发 8、每个补齐任务最多回放
60 条库内 JD、最多处理 60 个 Web URL。
这些是资源上限，不代表会把 60 条结果加入统计。

## 五、v2 兼容 API 与审批语义

以下接口仍可用于统计分析和独立画像留痕，但当前岗位库主流程不会要求用户完成这次审批。

| 端点 | 语义 |
| --- | --- |
| `POST /jobs/{job_id}/evolution/analyze` | 先完成确定性分析；叶子岗不足时返回 `capsup_*` 补齐任务且状态为 `pending`，否则返回 `evol_*` |
| `GET /jobs/{job_id}/evolution/supplements/{supplement_run_id}` | 查询每次搜索、每个 URL、HTTP/Crawl4AI、导入重试、抽取归类与最终纳入决定 |
| `GET /jobs/{job_id}/evolution/latest` | 查询诊断、事件和全部候选 |
| `POST /jobs/{job_id}/evolution/{evolution_id}/approve` | 完整评审候选并发布独立画像快照，不创建 `JobVersion` |
| `GET /jobs/{job_id}/evolution/profile` | 查询最新已发布的不可变画像 |

审批时 `approved_candidate_ids` 与 `rejected_candidate_ids` 必须无交集并完整覆盖本次运行的全部候选。
允许全部拒绝并发布空画像，以表达真实移除；同一运行重复审批返回同一个版本，不重复建表行。

## 六、持久化

迁移：`20260824_0059_refactor_role_capability_evolution.py`、
`20260824_0060_add_role_capability_web_supplement.py` 和
`20260824_0061_pin_role_capability_target_cohort.py`；迁移链为
`20260823_0057 + 20260823_0058 -> 5cc2f6fc2da3 -> 20260824_0059 -> 20260824_0060 -> 20260824_0061`，
保持单 head。其中 `5cc2f6fc2da3` 是最新主线已提供的 Alembic mergepoint。

新增：

- `role_capability_candidates`：确定性候选与完整统计 payload；
- `role_capability_profile_versions`：岗位画像版本、算法版本、来源运行和哈希；
- `role_capability_profile_items`：不可变发布项；
- `skill_profile_policies`：不修改 canonical Skill 的画像适用策略；
- `role_taxonomy_relations`：显式父子岗位关系。
- `role_capability_supplement_runs`：补齐状态、固定的 `target_cohort`、触发诊断、全部搜索调用及失败计数；
- `role_capability_web_retrievals`：库内回放或 WebSearch 来源、每条 citation 的搜索、抓取、Crawl4AI、
  页面元数据、ImportTask 历史、指数退避、实际抽取 cohort、归类和纳入/拒绝决定。

扩展 `job_evolution_runs` 保存配置、诊断、事件、分析哈希、ready 状态和已应用画像版本。画像版本号通过
锁定 `Job` 聚合行分配；画像先 flush，再在同一事务回指运行，解决 FK 顺序并保持原子回滚。

## 七、可重复验收

### 7.1 确定性效果与压力

```bash
cd backend
uv run python tools/evaluate_role_capability_engine.py \
  --sizes 1000,10000,50000 --repeats 3
```

2026-08-24 固定合成对抗集结果：8/8 场景通过，泛化词误晋升率 0，父岗位污染率 0，顺序打乱后画像哈希
一致。200 个技能词表、每条 JD 10 个 Skill 的同一数据集上：

| JD 数 | 平均耗时 | 吞吐 |
| ---: | ---: | ---: |
| 1,000 | 31.2 ms | 32,001 JD/s |
| 10,000 | 228.9 ms | 43,695 JD/s |
| 50,000 | 1,175.8 ms | 42,523 JD/s |

第一次同数据结构实现为 50,000 JD / 6,935 ms；缓存窗口总权重、有效样本、企业/来源集合并一次构建
Skill 索引后提升约 5.9 倍。以上是本机纯算法结果，不包含 PostgreSQL 查询时间，也不等于真实市场质量。

### 7.2 指定模型实测

```bash
cd backend
uv run python tools/evaluate_evolution_context_llm.py
```

最终 Prompt `evolution-context/1.1.0` 在 `stealth/ox-alpha` 上 4/4 对抗场景通过（基础设施动作、模型研发
反例、业务背景反例、提示注入），共 4 次请求，无 repair；最近一次平均 4.36 秒/事件。LLM 延迟明显高于
确定性引擎，因此只保留为低频、显式调用的注释能力。

### 7.3 隔离 PostgreSQL 业务闭环

```bash
cd backend
uv run python tools/validate_role_capability_postgres.py
uv run python tools/audit_postgres_migration_state.py --isolated-roundtrip
```

临时数据库会自动创建并删除。已验证 180 条 JD（含 20 条零 Skill 分母）完成 migration → 读取 → 分析 →
落候选 → 审批 → 发布 → 幂等重放；`JobVersion` 始终 180 行、`JobVersionSkill` 始终 160 行，画像版本
1、画像项 1，运行报告读取到的单一迁移 head 为 `20260824_0061`。补齐表加入后，另以空白隔离库执行
`0060 -> 0061 -> 0060 -> 0061`；目标 cohort、来源类型与实际抽取 cohort 约束均通过，最后删除临时数据库。

### 7.4 库内老岗位与真实 WebSearch

从开发库选择逻辑叶子岗 `java开发工程师 / software_development / intermediate`，实际存在 2 条独立
JD、2 家企业、1 个来源，发布时间分别为 2024-10-11 与 2026-04-22。只复制这组真实数据及其
30 个 Skill、22 条 Evidence 到隔离数据库；初始分析正确聚合 2 条 JD，但基准窗和当前窗 ESS 都只有
1，`ready=false`。

第一轮使用较窄页面解析策略，真实观测如下：

| 指标 | 结果 |
| --- | ---: |
| OpenRouter WebSearch 调用 | 6 |
| URL citations | 60 |
| WebSearch 费用 | 0.0420 USD |
| WebSearch token | 27,437 |
| 进入直接 HTTP 抓取的去重 URL | 50 |
| Crawl4AI fallback | 6 |
| 页面级可审计且时间窗内 | 8 |
| 页面级标题匹配并排队导入 | 1 |

DuckDuckGo 的 6 次旧调用均返回 HTTP 202，已保留在同一任务的 search log。随后使用的
OpenRouter server tool 已在当前实现中删除，因此这一段仅是历史实验记录，不能作为当前数据源能力的
验证。60 条 citation 中 10 条为跨查询重复 URL，35 条页面无法形成单一可审计 JD，7 条抓取失败，
7 条在页面级岗位标题不匹配。唯一排队页面来自真实公开招聘页，标题为
`java开发工程师（2026届）`，公司为 `深圳市穗彩科技开发有限公司`，发布时间为 2026-01-31。

在扩大真实招聘页解析覆盖、修正中级岗位查询提示后，曾执行一轮 OpenRouter 搜索实验；该路径同样已
删除，不能作为当前 DuckDuckGo 方案的效果证据。当时页面级审计仍保留“查询窗口只影响召回、页面实际
发布日期重新划分 `observed_window`”的规则；新 provider 的质量与覆盖率需另行运行受控评测后再报告。

指定模型第一次导入因本地遗留 `reasoning=off` 返回 400，统一改为 `low` 后越过配置错误；随后一个候选
在 JD 质量评分阶段遭遇 OpenRouter 上游共享池 429。对账后系统保存原 ImportTask、错误码和错误正文，
60 秒到期后生成新的 replay ImportTask，证明持久化退避链可恢复且不覆盖历史。

为排除单页面偶发问题，继续处理另一家企业的候选。该任务成功完成正式 Import/Extraction/Quality 链：

| 指标 | 结果 |
| --- | --- |
| 抓取页面 | 智联招聘，上海坤德信息科技有限公司 |
| 页面发布时间 | 2026-08-20 |
| 最终规范岗位 | `java开发工程师 / software_development / intermediate` |
| 岗位归类置信度 | 0.93 |
| 内容独立性 | 非重复，`UNIQUE_WITHIN_CORPUS` |
| JD 综合质量 | 84.9 |
| 正式纳入决定 | `included`，原因 `role_validated_after_extraction` |
| 单条 Import 总耗时 | 98.4 秒 |
| 其中 LLM 等待/执行 | 90.2 秒 |
| ExtractionRun LLM 延迟 | 43.1 秒，2,815 input / 2,356 output token |

这证明 WebSearch 命中可以在严格复用既有抽取链后形成一条真实、可审计的新当前窗观测；但仍不能证明
效果层达到生产标准。基准窗没有新增合格样本，当前窗也只完成一条最终纳入，原始两个窗口 ESS 仍远低于
画像发布门槛；同时单条约 98 秒和同模型共享池 429 暴露了延迟与可用性风险。

将新观测与原岗位立即重算后，分析器关联到 3 条 JD，但最终仍只选择基准窗 1 条、当前窗 1 条，ESS 为
`1.0 / 1.0`，`ready=false`。原因不是检索结果被静默丢弃，而是线上新导入曾被错误硬编码为
`extraction-normalizer/1.0`，原有两条真实 JD 为 `1.1`，跨窗 cohort 门槛因此拒绝混算，当前窗 cohort
覆盖率为 0.5。已将 ImportWorker 改为写入代码事实源 `NORMALIZER_VERSION`（当前为 `1.2`）并增加持久化
回归；同时将 normalizer 纳入抽取指纹，避免回放继续命中旧缓存。

随后在同一隔离库按目标 cohort 逐条回放上述 3 个真实 raw posting，不复制或覆盖原文。3 个独立 ImportTask
均成功，实际 ExtractionRun 四元组全部为
`stealth/ox-alpha / 1.3.2 / 1.3.0 / extraction-normalizer/1.2`；岗位名、field、level、岗位置信度硬门槛
全部通过并记为 `included`。固定目标 cohort 重算后，基准窗 1 条、当前窗 2 条，cohort coverage 均为
1.0，ESS 为 `1.0 / 1.976`。因此“同 cohort 的历史/当前窗补齐”已闭环，但样本量仍未达到发布门槛。

为验证库内回放后仍不足会继续 WebSearch，又创建全新补齐任务。新查询携带精确 `after/before` 与
`-校招 -应届 -实习`，6 次 OpenRouter 调用得到 60 条 citation、30,501 token、0.0420 USD；页面阶段
产生基准窗 9 条、当前窗 8 条 ImportTask，6 个页面使用 Crawl4AI。实测发现响应头缺 charset 的
GB2312 历史招聘页会乱码，增加 HTML meta charset 检测后，国投证券 2024 社招页可直接 HTTP 解析出公司、
发布日期和 579 字正文。该页完整 Import/Extraction/Quality 成功，但模型归类为
`互联网应用java开发工程师 / software_development / junior`，最终因岗位名和 level 不一致被拒绝，未进入画像。
搜索仍会返回显式校招标题，因此又增加页面阶段就业轨道预过滤，减少无意义 LLM 调用；最终抽取硬门槛仍保留。

共享开发库位于最新主线 mergepoint `5cc2f6fc2da3`，本分支 head 为 `20260824_0061`。
审计工具以只读事务确认该差距且没有未知 revision；全链升级、`0061 -> 0060 -> 0061`
往返以及画像发布写验证均在临时独立数据库完成，未直接升级共享库。

### 7.5 代码回归

在 rebase 到 `origin/main@d4e69ef` 后重新验证：本次变更文件的 Ruff、静态/运行时 OpenAPI、
Alembic 单 head 与隔离库往返、`git diff --check` 和定向契约测试
均通过；排除仓库中既有且未被本分支修改的 `tests/unit/test_agent_runtime.py` 后，后端单元测试为
1,903 passed。该文件单独运行仍为 6 failed、19 passed，失败均为测试假数据返回 tuple，而运行时代码读取
`message_type` 属性；本分支相对 `origin/main` 未修改该运行时文件或对应测试。

## 八、主要入口

| 层 | 文件 |
| --- | --- |
| 领域契约/算法 | `backend/src/artifex/evolution/capability_schema.py`、`capability_engine.py` |
| 低频 LLM 注释 | `backend/src/artifex/evolution/context_classifier.py`、`llm/prompts/evolution_context.py` |
| 服务/传输 | `backend/src/artifex/evolution/service.py`、`service_types.py` |
| WebSearch 补齐 | `backend/src/artifex/evolution/web_supplement.py`、`supplement_worker.py`、`websearch/providers.py` |
| PostgreSQL | `backend/src/artifex/storage/postgres/role_capability.py`、`role_capability_supplement.py` |
| ORM/迁移 | `backend/src/artifex/models/evolution.py`、`database/postgres/migrations/versions/20260824_0059_refactor_role_capability_evolution.py`、`20260824_0060_add_role_capability_web_supplement.py`、`20260824_0061_pin_role_capability_target_cohort.py` |
| API | `backend/src/artifex/api/routers/evolution.py`、`api/schemas/evolution.py` |
| 测试 | `backend/tests/unit/test_capability_engine.py`、`test_evolution_context_classifier.py`、`test_role_capability_service.py` |

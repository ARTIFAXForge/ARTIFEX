# 既有岗位能力演化 v2 · 实现与验收说明

> 状态：2026-08-24 已在独立 worktree 实现并通过隔离 PostgreSQL 业务闭环。
> 核心边界：复用现有 Skill 抽取结果，但不修改抽取 Prompt、Skill、Evidence、
> `JobVersion` 或 `JobVersionSkill`。岗位能力画像是独立、可追溯、不可变的发布快照。

## 一、最终技术路线

主链采用“确定性统计分析 → 候选评审 → 独立画像发布”：

1. 从成功且已审核的 extraction cohort 读取 JD、岗位归类和既有 Skill/Evidence；
2. 以原始 JD 为分母，零 Skill JD 也保留；
3. 按内容哈希去重，叠加来源、岗位置信度、Skill 置信度、时间衰减和企业权重上限；
4. 同时计算 30/90/180/365 天需求率、企业/来源支持数和有效样本量；
5. 使用迟滞、连续窗口、BH-FDR、多来源和多企业门槛形成候选；
6. 泛化词只作为 `context_only` 观测，不能直接进入画像；明确技术锚点可形成受限派生能力；
7. 父岗位只从显式叶子子岗位合成，并做岗位构成分解，子岗位增长默认不得上卷；
8. 人工审批完整划分候选，发布新的 `RoleCapabilityProfileVersion` 快照；
9. PostgreSQL 是当前事实源。v2 不生成尚无消费者的 Neo4j Outbox 事件；图谱批量投影留到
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

为避免影响既有 Skill 抽取，新增独立 `EVOLUTION` LLM profile：

```dotenv
ARTIFEX_EVOLUTION_LLM_BASE_URL=https://openrouter.ai/api/v1
ARTIFEX_EVOLUTION_LLM_API_KEY=<仅通过密钥管理或本地环境注入>
ARTIFEX_EVOLUTION_LLM_MODEL=stealth/ox-alpha
ARTIFEX_EVOLUTION_LLM_TIMEOUT_SECONDS=90
ARTIFEX_EVOLUTION_LLM_MAX_RETRIES=2
ARTIFEX_EVOLUTION_LLM_TEMPERATURE=0
ARTIFEX_EVOLUTION_LLM_REASONING_EFFORT=low
```

不要把 `/chat/completions` 写入 base URL；运行时会在 `https://openrouter.ai/api/v1` 后追加具体路径。
密钥不得写入仓库、日志、评测报告或异常文本。

## 五、API 与审批语义

| 端点 | 语义 |
| --- | --- |
| `POST /jobs/{job_id}/evolution/analyze` | 同步完成确定性分析并返回运行 ID；`succeeded` 表示计算完成，是否可发布看 `latest.ready` |
| `GET /jobs/{job_id}/evolution/latest` | 查询诊断、事件和全部候选 |
| `POST /jobs/{job_id}/evolution/{evolution_id}/approve` | 完整评审候选并发布独立画像快照，不创建 `JobVersion` |
| `GET /jobs/{job_id}/evolution/profile` | 查询最新已发布的不可变画像 |

审批时 `approved_candidate_ids` 与 `rejected_candidate_ids` 必须无交集并完整覆盖本次运行的全部候选。
允许全部拒绝并发布空画像，以表达真实移除；同一运行重复审批返回同一个版本，不重复建表行。

## 六、持久化

迁移：`database/postgres/migrations/versions/20260824_0059_refactor_role_capability_evolution.py`，
父修订为主线来源发现迁移 `20260823_0058`。

新增：

- `role_capability_candidates`：确定性候选与完整统计 payload；
- `role_capability_profile_versions`：岗位画像版本、算法版本、来源运行和哈希；
- `role_capability_profile_items`：不可变发布项；
- `skill_profile_policies`：不修改 canonical Skill 的画像适用策略；
- `role_taxonomy_relations`：显式父子岗位关系。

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
1、画像项 1。rebase 前 `0056 -> 0058 -> 0056 -> 0058` 往返通过；迁移顺延到 `0059` 后需要重新执行
`0058 -> 0059 -> 0058 -> 0059` 验证。

### 7.4 当前开发库限制

只读审计显示开发库共 50 条成功抽取、`published_at` 覆盖 100%、cohort 唯一且版本完整，但只有 1 个
来源，并且每个岗位仅 1 条 JD；它必然被最小样本/来源门槛挡住，不能用于声称真实岗位演化效果。
该库记录的修订 `20260823_0057` 也不在此 worktree 的 Alembic 图中，因此不得直接迁移；合并前需要先
协调该未提交迁移并生成新的单 head。

### 7.5 代码回归

本次变更文件的 Ruff 与 `git diff --check` 均通过。除仓库中既有且未被本分支修改的
`tests/unit/test_agent_runtime.py` 外，后端测试为 1,804 passed、26 skipped；该文件单独运行仍为
6 failed、19 passed，失败均为假数据 tuple 与运行时代码期望对象属性不一致。全仓 Ruff 另有 4 个既有
问题，所在文件也均与 `origin/main` 一致。

## 八、主要入口

| 层 | 文件 |
| --- | --- |
| 领域契约/算法 | `backend/src/artifex/evolution/capability_schema.py`、`capability_engine.py` |
| 低频 LLM 注释 | `backend/src/artifex/evolution/context_classifier.py`、`llm/prompts/evolution_context.py` |
| 服务/传输 | `backend/src/artifex/evolution/service.py`、`service_types.py` |
| PostgreSQL | `backend/src/artifex/storage/postgres/role_capability.py` |
| ORM/迁移 | `backend/src/artifex/models/evolution.py`、`database/postgres/migrations/versions/20260824_0059_refactor_role_capability_evolution.py` |
| API | `backend/src/artifex/api/routers/evolution.py`、`api/schemas/evolution.py` |
| 测试 | `backend/tests/unit/test_capability_engine.py`、`test_evolution_context_classifier.py`、`test_role_capability_service.py` |

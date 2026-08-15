# 论文技能相似字段合并 E2E 说明

`backend/tools/run_paper_skill_merge_e2e.py` 是独立的端到端验证入口。它复用
`run_extraction_e2e.py` 的清库、导入、岗位发布、Outbox、Neo4j 同步和导出能力，
只替换技能解析/合并阶段：停用本进程内的规则 `SkillResolutionWorker`，改用
GSM blocking、E5/ESCO 双向召回和 LLM `EXACT` 判定。

它不切换生产 Worker，也不修改正式技能解析实现；但会清空并写入当前配置的开发/测试
PostgreSQL 和 Neo4j 业务数据，只能在隔离环境执行。

## 一、真实执行流程

```text
读取 input_jobs.jsonl
  ↓
创建 E2E 输出目录
  ↓
清空 PostgreSQL / Neo4j 业务数据
  ↓
恢复默认 Organization、Workspace 和岗位领域种子
  ↓
启动 TestClient 与内嵌 Worker
  ↓
创建 DataSource，提交岗位导入任务
  ↓
ImportWorker 并发清洗 JD、调用 JD 抽取 LLM、写入岗位/技能/Evidence
  ↓
等待导入任务完成
  ↓
拦截 skill.resolution.requested Outbox
  ↓
读取 active skill profiles
  ↓
GSM supervised meta-blocking 剪枝技能两两组合
  ↓
E5 编码技能名，加载 ESCO 词表
  ↓
E5/ESCO 双向召回，只保留同一 ESCO URI 同时命中 A/B 的候选
  ↓
并发调用 LLM 判定 EXACT / RELATED / DIFFERENT
  ↓
仅 EXACT pair 进入并查集连通分量
  ↓
选择保留技能，调用 SkillRepository.merge_skills() 合并 PostgreSQL
  ↓
写入 skill.merged Outbox，并将 skill resolution Outbox 标记 processed
  ↓
导入流程读取合并后的最终技能快照
  ↓
发布技能和岗位版本，等待岗位 Outbox 和 GraphSyncWorker
  ↓
导出 PostgreSQL、Neo4j、图谱 HTML 和完整报告
```

关键实现位置：

- `main()`：参数校验、停用规则 Worker、嵌入原有 pipeline；
- `_paper_candidates()`：GSM、E5/ESCO、LLM 判定和 EXACT pair 生成；
- `_apply_paper_merges()`：并查集、数据库合并和 Outbox 状态推进；
- `run_extraction_e2e.py::run_import_attempts()`：导入完成后等待替代的技能解析流程。

## 二、GSM、E5/ESCO 和 LLM

### GSM blocking

GSM 只负责减少进入 E5/ESCO 的技能 pair 数量，不负责最终合并。它读取
`--gsm-train-input` 和 `--gsm-train-gold`，训练轻量分类器，再按 `--gsm-top-n`、
`--gsm-threshold` 和 `--gsm-pruning` 剪枝。

默认值：GSM 开启，`--gsm-top-n=20`、`--gsm-threshold=0.50`、`--gsm-pruning=topn`。
GSM 错误删除的 pair 后续无法由 E5 或 LLM 恢复，因此必须关注 blocking recall。

### E5/ESCO 召回

对 GSM 保留的 pair，脚本使用本地 E5 模型编码技能名，从 ESCO 词表召回候选，分别
处理 A/B 两侧，再只保留同一 ESCO URI 同时命中两侧的候选。

- `--top-k`：每个技能从 ESCO 召回的候选数，不是并发数；
- `--batch-size`：E5 embedding 批大小，不是任务并发数。

### LLM 技能对判定

只对 ESCO 候选交集调用 LLM：

- `EXACT`：允许合并；
- `RELATED`：不合并；
- `DIFFERENT`：不合并。

只有 `EXACT` pair 会进入合并。关闭 `--llm-rerank` 时，脚本会拒绝从向量召回结果
直接写入合并。

## 三、并发模型和耗时解释

| 配置 | 作用 |
|---|---|
| `ARTIFEX_EXTRACTION_TASK_CONCURRENCY` | ImportWorker 同时处理的 JD/任务数 |
| `ARTIFEX_LLM_CONCURRENCY` | 导入阶段 JD 抽取 LLM 全局并发上限 |
| `ARTIFEX_DB_OPERATION_CONCURRENCY` | ImportWorker 数据库操作并发上限 |
| `--llm-concurrency` | 论文技能 pair 判定 LLM 并发 |
| `--batch-size` | E5 embedding 批大小 |

`run_extraction_e2e.py` 的 `processing_metrics.import_duration_seconds` 从提交导入任务开始，
一直统计到导入结果和 skill resolution Outbox 都完成。因此它不是纯 JD 抽取耗时，还包含
本脚本的 GSM、E5/ESCO、论文 LLM 判定和 PostgreSQL 技能合并阶段。

所以“导入耗时 148 秒”不能直接解释为 148 秒全部耗于 JD 抽取 LLM。应同时查看论文
结果 JSON 的 `candidate_pair_count`、`llm.requests`、`llm.success`、`exact_pair_count`、
`gsm.retained_pair_count` 和 `merges`。

## 四、运行命令

在 `backend/` 目录执行：

```powershell
$env:ARTIFEX_EXTRACTION_TASK_CONCURRENCY = "10"
$env:ARTIFEX_LLM_CONCURRENCY = "10"
$env:ARTIFEX_DB_OPERATION_CONCURRENCY = "5"

uv run python tools/run_paper_skill_merge_e2e.py pipeline -y `
  --input input_jobs.jsonl `
  --esco-csv ..\参考项目\ESCO\skills_en.csv `
  --esco-cache evaluation\esco_e5_passages.npz `
  --model-path D:\888\embeddingModel\e5-large-v2 `
  --batch-size 32 `
  --top-k 10 `
  --gsm `
  --gsm-top-n 10 `
  --llm-rerank `
  --llm-concurrency 10 `
  --llm-retries 2
```

`ARTIFEX_LLM_CONCURRENCY` 和 `--llm-concurrency` 分别作用于导入抽取阶段和论文技能
对判定阶段；同时提高会增加 API 限流、数据库连接和内存压力。数据库并发不能超过
PostgreSQL 连接池承载范围。

## 五、产物

每次运行生成：

```text
outputs/pipeline-e2e/<run_id>/
```

主要文件：

- `report.json`：完整 E2E 报告、导入统计、Outbox、发布和图谱校验；
- `api_transcript.json`：E2E API 调用记录；
- `postgres/`：PostgreSQL 各表 JSONL 和 manifest；
- `neo4j/full_graph.json`：完整图谱；
- `neo4j/job_graphs.json`：岗位子图；
- `neo4j/graph.html`：自包含图谱网页；
- `neo4j/manifest.json`：节点、关系和图谱导出统计。

论文阶段默认产物：

```text
backend/evaluation/paper_merge_e2e_results.json
backend/evaluation/paper_merge_e2e_report.md
```

论文 JSON 中重点字段：`skill_count`、`pair_count`、`candidate_pair_count`、
`exact_pair_count`、`merges`、`gsm` 和 `llm`。

## 六、结果判读和限制

1. `exact_pair_count` 不等于实际合并组数量；多个 EXACT pair 可能形成一个并查集分量。
2. `candidate_pair_count` 越少不代表越好，必须同时检查 GSM blocking recall。
3. `EXACT` 是论文判定器的可合并结论，不代表所有业务场景都适合合并。
4. 该入口复用了论文方法的核心候选和判定流程，不等同于论文原始实验的完整复现。
5. 正式切换生产前仍需独立配置开关、契约、迁移、并发测试、blocking recall 验证和回滚方案。

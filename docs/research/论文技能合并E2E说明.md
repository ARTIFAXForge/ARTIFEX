# 论文技能相似字段合并 E2E 说明

## 一、功能简介

`backend/tools/run_paper_skill_merge_e2e.py` 是一个独立的 ARTIFEX 端到端验证入口。

它复用现有 `run_extraction_e2e.py` 的岗位导入、清洗、LLM 抽取、自动发布、Outbox、Neo4j 同步和结果导出流程，但将原有的规则技能解析 Worker 替换为论文参考实现：

```text
E5 embedding
→ ESCO 双向召回
→ ESCO URI 去重
→ LLM 判定 EXACT / RELATED / DIFFERENT
→ 仅 EXACT 进入技能合并
```

论文版 E5/ESCO/LLM 候选替换只影响当前 E2E 进程，不会切换生产 Resolver。
抽取后自动发布、后台解析请求和整轮原子合并事务则复用公共运行时实现。

## 二、流程

完整流程如下：

```text
读取输入 JD
  ↓
清理 PostgreSQL / Neo4j 测试业务数据
  ↓
创建 DataSource 和导入任务
  ↓
ImportWorker 清洗 JD 并调用 LLM 抽取
  ↓
在抽取保存事务中直接发布 JobVersion 和关联 Skill
  ↓
写入 job.published / extraction.revision.changed Outbox，JD 可立即使用
  ↓
停用原规则 SkillResolutionWorker
  ↓
读取当前 PostgreSQL 技能画像
  ↓
根据 import task 找到本批触达的 skill
  ↓
只生成“本批 skill × 全部 active skill”及“本批 skill × 本批 skill”组合
  ↓
E5 对技能名进行 query 编码，对 ESCO 词表进行 passage 编码
  ↓
双向召回 ESCO 候选并按 URI 去重
  ↓
只保留同一 ESCO 候选同时命中 A/B 的技能对
  ↓
LLM 判定技能关系
  ↓
以完整链接约束构造 EXACT 合并簇，禁止通过未检查边做传递合并
  ↓
按审核状态、技能出现次数、规范名、skill_id 选择保留目标
  ↓
调用现有原子合并逻辑迁移别名、岗位技能关系和 Evidence
  ↓
写入 skill.merged Outbox
  ↓
GraphSyncWorker 同步 Neo4j
  ↓
导出 PostgreSQL、Neo4j 和 E2E 报告
```

脚本不会用技能合并阻塞 JD 发布：它先验证抽取结果已经是 `published` 并等待岗位
发布图事件，然后在最终图谱验证前等待后台技能解析请求和 `skill.merged` 图事件完成，
再重新读取 canonical skill ID。

### 技能画像快照复用

如果后续只需要反复测试 E5/ESCO 候选和 LLM 判定，不需要重复导入 JD，可以在完整
E2E 的论文合并开始前保存技能画像：

```bash
uv run python tools/run_paper_skill_merge_e2e.py pipeline -y \
  --input input_jobs.jsonl \
  --esco-csv /path/to/skills_en.csv \
  --model-path /path/to/e5-large-v2 \
  --skill-snapshot-output evaluation/paper_skill_profiles.json \
  --llm-rerank
```

之后使用 `reuse` 模式：

```bash
uv run python tools/run_paper_skill_merge_e2e.py reuse \
  --skill-snapshot evaluation/paper_skill_profiles.json \
  --esco-csv /path/to/skills_en.csv \
  --model-path /path/to/e5-large-v2 \
  --llm-rerank
```

快照保存的是技能 ID、名称、规范化名称、类别、状态、别名及岗位画像观察项；新生成
的快照还保存当前 import task 触达的 `focus_skill_ids`。`reuse` 会沿用该增量范围；旧版
快照没有这个字段时会安全回退为全量检查。
`reuse` 模式跳过清库、DataSource、ImportWorker、JD 抽取和 PostgreSQL 合并落库，
只复用这份技能画像运行论文候选检索与 LLM 判定；结果仍写入 `--paper-output` 和
`--paper-report`。这样重复调试批量大小、并发数或提示词时，不会再次产生 JD 抽取开销。

## 三、终端执行命令

在 `D:\888\ARTIFEX\backend` 目录执行：

```powershell
uv run python tools/run_paper_skill_merge_e2e.py pipeline -y `
  --input input_jobs.jsonl `
  --esco-csv ..\参考项目\ESCO\skills_en.csv `
  --esco-cache evaluation\esco_e5_passages.npz `
  --model-path D:\888\embeddingModel\e5-large-v2 `
  --llm-rerank
```

如果 JD 中包含中文技能名，可以追加翻译步骤：

```powershell
uv run python tools/run_paper_skill_merge_e2e.py pipeline -y `
  --input input_jobs.jsonl `
  --esco-csv ..\参考项目\ESCO\skills_en.csv `
  --model-path D:\888\embeddingModel\e5-large-v2 `
  --translate `
  --llm-rerank
```

常用参数：

| 参数 | 作用 |
| --- | --- |
| `--esco-csv` | ESCO `skills_en.csv` 路径，必填 |
| `--esco-cache` | ESCO passage embedding 缓存路径 |
| `--model-path` | 本地 `e5-large-v2` 模型目录，必填 |
| `--top-k` | 每个技能从 ESCO 召回的候选数，默认 40 |
| `--llm-rerank` | 启用 EXACT / RELATED / DIFFERENT 判定，默认启用 |
| `--translate` | 先调用 LLM 将中文技能名翻译为英文检索词 |
| `--llm-concurrency` | LLM 技能对判定并发数，默认 2 |
| `--llm-batch-size` | 一次 LLM 请求判定的技能对数量，默认读取 `ARTIFEX_SKILL_RESOLUTION_LLM_BATCH_SIZE`，否则为 16 |
| `--max-skills` | 全量模式限制全部技能数；增量模式限制本批 focus skill 数，默认 200 |
| `--paper-output` | 论文合并结果输出 JSON 路径 |
| `--skill-snapshot-output` | 完整 pipeline 在论文合并前保存技能画像快照 |
| `--skill-snapshot` | `reuse` 模式读取的技能画像快照 |

## 四、实现详情

### 1. 替换边界

脚本启动时只在当前 Python 进程内停用 `SkillResolutionWorker.run()`，因此原规则合并不会在本次 E2E 中抢先执行。ImportWorker、GraphSyncWorker 和其他 FastAPI 生命周期仍然正常运行。

### 2. 论文逻辑复用

论文逻辑直接复用 [evaluate_paper_skill_match.py](../../backend/tools/evaluate_paper_skill_match.py) 中的：

- `load_esco`
- `import_encoder`
- `run_esco`
- `translate_terms`
- `classify_skill_pairs`

其中只有 `classify_skill_pairs()` 返回 `EXACT` 的技能对会进入后续合并。

### 3. 数据库落库

合并阶段使用现有 `SkillRepository.merge_skills()`，不会自行复制底层迁移逻辑。该方法负责：

- 迁移技能别名；
- 迁移岗位技能关系；
- 迁移 Evidence 关联；
- 折叠同一岗位版本中的重复技能关系；
- 将源技能标记为 `archived`；
- 设置 `merged_into_skill_id`。

每个合并簇还会写入 `skill.merged` Outbox，供 Neo4j 同步 Worker 消费。

### 4. 增量候选范围

生产 `SkillResolutionWorker` 和本 E2E 都会从 `skill.resolution.requested` 的
`task_id` 出发，经 `ImportTaskItem → JobVersionSource → JobVersionSkill` 查询本批
触达的 active skill。设全库 active skill 数为 N，本批触达数为 K，需要检查的原始
技能对数量从 `N(N-1)/2` 降为：

```text
K(N-K) + K(K-1)/2
```

所以新增技能仍会和全部旧技能比较，同时新增技能之间也会比较；仅跳过与本批无关的
旧技能之间的重复检查。任务没有关联技能时直接产生空计划。手动解析命令不提供
`task_ids`，仍保留全量审计语义。

首次向空库导入时通常 K=N，因此仍然需要全量比较；主要收益出现在后续增量导入。

### 5. 目标技能选择

一个 EXACT 连通分量中，优先保留：

1. 审核状态优先级更高的技能（published、approved、needs_review、draft）；
2. 在当前岗位画像中出现次数更多的技能；
3. `normalized_name` 字典序更小的技能；
4. `skill_id` 字典序更小的技能。

这部分是持久化稳定性规则，不负责判断两个技能是否相似；相似性判断由论文流程负责。

### 6. 进度显示和输出

终端会显示：

- 参数解析和 Worker 替换状态；
- 技能画像数量；
- E5 模型和 ESCO 加载状态；
- 候选技能对数量；
- LLM 成功/失败数量；
- EXACT 数量；
- 完整链接合并簇数量；
- 每个 PostgreSQL 技能合并簇的暂存进度和整轮事务提交；
- 事务提交和结果文件路径。

论文阶段结果默认写入：

```text
backend/evaluation/paper_merge_e2e_results.json
```

原有完整 E2E 输出仍写入：

```text
backend/outputs/pipeline-e2e/<run_id>/
```

## 五、补充说明

1. 该脚本会清空配置目标 PostgreSQL 和 Neo4j 中的业务数据，只能用于隔离的开发或测试环境。
2. `--llm-rerank` 不建议关闭。脚本在未启用 LLM 判定时会主动拒绝写入合并，避免把向量候选误认为可合并结论。
3. E5/ESCO 全量模式仍近似平方增长；任务增量模式按本批 focus skill 缩小组合范围，并通过 `--max-skills` 限制 focus 数量。
4. `EXACT` 判定不代表每次运行一定发生合并；如果输入技能没有共享 ESCO 候选，或 LLM 没有判定为 EXACT，合并数可以为 0。
5. 本脚本目前是 E2E 验证入口，不代表生产技能解析逻辑已经切换。若要正式替换生产 Worker，需要进一步把论文逻辑抽取为业务模块，并补充契约、单元测试、数据库并发测试和独立配置开关。
6. 真实运行还需要 PostgreSQL、Neo4j、LLM API Key、ESCO CSV 和完整本地 E5 模型权重。仅通过 `ruff` 或 `py_compile` 不能证明真实服务链路可用。

# 论文技能合并 E2E 说明

## 一、功能简介

`backend/tools/run_paper_skill_merge_e2e.py` 是一个独立的 ARTIFEX 端到端验证入口。

它复用现有 `run_extraction_e2e.py` 的岗位导入、清洗、LLM 抽取、审核发布、Outbox、Neo4j 同步和结果导出流程，但将原有的规则技能解析 Worker 替换为论文参考实现：

```text
E5 embedding
→ ESCO 双向召回
→ ESCO URI 去重
→ LLM 判定 EXACT / RELATED / DIFFERENT
→ 仅 EXACT 进入技能合并
```

脚本只影响当前 E2E 进程，不会修改线上运行时的技能解析实现，也不会改写原有 `run_extraction_e2e.py`。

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
停用原规则 SkillResolutionWorker
  ↓
读取当前 PostgreSQL 技能画像
  ↓
生成技能两两组合
  ↓
E5 对技能名进行 query 编码，对 ESCO 词表进行 passage 编码
  ↓
双向召回 ESCO 候选并按 URI 去重
  ↓
只保留同一 ESCO 候选同时命中 A/B 的技能对
  ↓
LLM 判定技能关系
  ↓
将 EXACT 技能对构造成并查集
  ↓
按技能出现次数、规范名、skill_id 选择保留目标
  ↓
调用现有原子合并逻辑迁移别名、岗位技能关系和 Evidence
  ↓
写入 skill.merged Outbox
  ↓
发布岗位和技能
  ↓
GraphSyncWorker 同步 Neo4j
  ↓
导出 PostgreSQL、Neo4j 和 E2E 报告
```

脚本会等待技能解析请求被标记为 `processed`，之后原 E2E 才继续执行技能/岗位发布和图谱验证。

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
| `--max-skills` | 技能数量安全上限，默认 200 |
| `--paper-output` | 论文合并结果输出 JSON 路径 |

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

### 4. 目标技能选择

一个 EXACT 连通分量中，优先保留：

1. 在当前岗位画像中出现次数更多的技能；
2. `normalized_name` 字典序更小的技能；
3. `skill_id` 字典序更小的技能。

这部分是持久化稳定性规则，不负责判断两个技能是否相似；相似性判断由论文流程负责。

### 5. 进度显示和输出

终端会显示：

- 参数解析和 Worker 替换状态；
- 技能画像数量；
- E5 模型和 ESCO 加载状态；
- 候选技能对数量；
- LLM 成功/失败数量；
- EXACT 数量；
- 并查集合并数量；
- 每个 PostgreSQL 技能合并簇的写入进度；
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
3. E5/ESCO 阶段对技能做两两组合，复杂度随技能数近似平方增长，因此默认限制 `--max-skills=200`。
4. `EXACT` 判定不代表每次运行一定发生合并；如果输入技能没有共享 ESCO 候选，或 LLM 没有判定为 EXACT，合并数可以为 0。
5. 本脚本目前是 E2E 验证入口，不代表生产技能解析逻辑已经切换。若要正式替换生产 Worker，需要进一步把论文逻辑抽取为业务模块，并补充契约、单元测试、数据库并发测试和独立配置开关。
6. 真实运行还需要 PostgreSQL、Neo4j、LLM API Key、ESCO CSV 和完整本地 E5 模型权重。仅通过 `ruff` 或 `py_compile` 不能证明真实服务链路可用。

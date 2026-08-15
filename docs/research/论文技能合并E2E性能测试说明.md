# 论文技能合并 E2E 性能测试说明

## 功能简介

`backend/tools/benchmark_paper_skill_merge_e2e.py` 调用真实的
`run_paper_skill_merge_e2e.py`，测量完整链路的端到端耗时，而不是只测单独的 E5 函数。

## 测试范围

一次测试包含：

```text
应用启动
→ ImportWorker 导入和抽取
→ E5/ESCO 召回
→ LLM 技能对判定
→ PostgreSQL 技能合并
→ Outbox
→ Neo4j 同步
→ PostgreSQL / Neo4j 导出
```

脚本记录每次运行的墙钟时间、采样到的子进程 RSS、退出状态、论文合并统计和项目并发环境变量。

## 执行命令

必须显式确认这是破坏性 E2E：

```powershell
cd D:\888\ARTIFEX\backend

uv run python tools/benchmark_paper_skill_merge_e2e.py `
  --allow-destructive-e2e `
  --input input_jobs.jsonl `
  --esco-csv ..\参考项目\ESCO\skills_en.csv `
  --model-path D:\888\embeddingModel\e5-large-v2 `
  --llm-rerank `
  --runs 1
```

重复运行示例：

```powershell
uv run python tools/benchmark_paper_skill_merge_e2e.py `
  --allow-destructive-e2e `
  --input input_jobs.jsonl `
  --esco-csv ..\参考项目\ESCO\skills_en.csv `
  --model-path D:\888\embeddingModel\e5-large-v2 `
  --llm-rerank `
  --llm-concurrency 4 `
  --runs 3
```

## 输出

默认输出：

```text
backend/evaluation/paper_merge_e2e_performance.json
```

每次子运行的完整 E2E 输出位于该报告旁边的唯一目录中。报告中的 `mean_seconds`、`min_seconds` 和 `max_seconds` 只统计成功运行。

## 注意事项

1. 每次子运行都会清空配置的 PostgreSQL 和 Neo4j 业务数据，只能使用隔离测试环境。
2. 这个测试默认要求真实 LLM 判定；脚本拒绝 retrieval-only 模式，避免把候选召回误当成技能合并。
3. RSS 是按子进程输出行采样得到的近似峰值，不是操作系统级严格 peak RSS。
4. `--llm-concurrency` 只控制论文技能对判定；导入阶段的任务、LLM 和数据库并发仍来自 ARTIFEX 的 `.env` 配置。
5. 如果只想测 E5/ESCO 本地召回，不想清库，应使用现有的 `benchmark_skill_field_merge.py`。

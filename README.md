# ARTIFEX

多源异构数据驱动的岗位与能力图谱构建及动态演化分析系统。

ARTIFEX 从招聘站点、手工导入等多源 JD 出发，经清洗与证据分段、LLM 结构化抽取，
构建以技能点为粒度的岗位—能力图谱；在此基础上发现并生成新岗位、持续更新既有岗位的
能力要求，并以证据裁决的方式完成简历解析、人岗匹配与学习路径规划。

## 系统架构

```text
招聘站点 / 手工导入 / 生态趋势源
        │  采集（ingestion.source_discovery）
        ▼
清洗与证据分段（cleaning）──► LLM 结构化抽取（extraction / llm）──► 技能解析与质量评分（ontology / evaluation）
        │
        ▼
MySQL 8.4（事实源：InnoDB + ROW Binlog，无 Outbox 轮询表）
        │  ROW Binlog
        ▼
Canal Server (TCP) ──► Canal Adapter (Kafka Output Plugin，按实体 PK 分片) ──► Apache Kafka（artifex.canal.binlog）
        ├──► Consumer Group 1 (Java 21): 增量聚合 (agg_*) + Neo4j 图谱投影 + Redis 清缓存 + 故障恢复
        └──► Consumer Group 2 (Python):  微批削峰 + TEI Embedding ──► Qdrant v1.21.0（Dense + 原生 Sparse BM25）
异步任务（导入/质量评分/技能解析/Agent/简历清理）统一领取 MySQL 业务状态机 + 租约，不依赖 Outbox 轮询
        ▲
前端 React 工作台 ──► Nginx 分流 ──► Java 21 业务中台 / Python FastAPI + LangGraph
```

| 组件 | 技术 | 目录 |
| --- | --- | --- |
| 业务中台 | Java 21 虚拟线程、Spring Boot 3.4、MyBatis-Plus、Redisson、Kafka CDC | `backend-java/` |
| AI 推理与 Worker | Python 3.12、FastAPI、SQLAlchemy (aiomysql)、LangGraph、Dishka | `backend/` |
| 前端 | React 19、TypeScript、Vite、Tailwind | `frontend/` |
| 事实数据库 | MySQL 8.4（InnoDB + ROW Binlog + GTID，建表基线见 `database/mysql/`） | `database/mysql/` |
| CDC 同步与聚合 | Alibaba Canal Server + Canal Adapter（自定义 Kafka 输出插件）+ Apache Kafka（增量聚合与故障恢复） | `deployments/canal/`, `deployments/canal-adapter/` |
| 图谱投影 | Neo4j 5.26（Cypher 见 `database/neo4j/queries/`） | `database/neo4j/` |
| 向量与稀疏检索 | Qdrant v1.21.0（Dense + 原生 Sparse BM25 `Modifier.IDF`）+ TEI（BAAI/bge-m3） | `compose.yaml` |
| 部署 | Docker Compose（frontend / backend-java / backend / mysql / canal-server / canal-adapter / kafka / redis / neo4j / qdrant / embedding） | `compose.yaml`、`deployments/docker/` |

数据流水线各阶段并不放在独立目录，而是 `backend/src/artifex/` 下的包：
采集 `ingestion/`，清洗 `cleaning/`，抽取 `extraction/`，技能与领域本体 `ontology/`，
图投影 `graph/` 与 `storage/neo4j/`，新岗位发现 `discovery/`，既有岗位演化 `evolution/`，
简历与匹配 `matching/`，Agent `agent/`。流水线输出遵守 `contracts/data/*.schema.json`。

## 仓库结构

```text
backend/        FastAPI 服务、Worker、评测与验收脚本（tools/）、单元与集成测试
frontend/       React 工作台、Playwright E2E、mock API
contracts/      OpenAPI 契约与 JSON Schema（前后端唯一权威）
database/       MySQL 8.4 建表基线与运行时迁移、历史 PostgreSQL 迁移归档、Neo4j Cypher 查询
configs/        远程与本地 LoRA LLM profile 示例、职业领域字典
data/           验收金标数据包（data/gold/competition_acceptance_v1）、PDF 简历验收集（data/acceptance）
docs/           架构、评测报告、验收方案、部署与研究记录
deployments/    Docker 环境变量模板
benchmarks/     Agent 与匹配基准数据
scripts/        仓库级脚本
```

## 快速开始

### Docker Compose

```bash
cp deployments/docker/.env.example deployments/docker/.env
cp configs/llm.example.json configs/llm.json   # 填入真实 LLM API Key
docker compose --env-file deployments/docker/.env up -d --build
```

启动后访问 `http://127.0.0.1:8080`，健康检查 `http://127.0.0.1:8080/api/v1/health`，
LLM 与依赖的真实状态看 `/api/v1/health/dependencies`。首次部署请按
[手把手部署教程](docs/deployment/tutorial.md) 操作；完整说明（镜像、模型缓存、
可选 reranker、ARM64/GPU 覆盖）见 [`docs/deployment/docker.md`](docs/deployment/docker.md)。
使用 Qwen3.5-0.8B checkpoint-1600 本地抽取服务时，按
[`docs/deployment/local-lora-docker.md`](docs/deployment/local-lora-docker.md) 叠加 vLLM 配置。

### 本地开发

```bash
# 后端（需要本地 MySQL 8.4 / Neo4j / Qdrant / Kafka，见 database/mysql/README.md、backend/README.md）
cd backend && uv sync --dev && uv run python tools/setup_agent_checkpoints.py && uv run uvicorn artifex.main:app --reload

# 前端
cd frontend && npm ci && npm run dev          # 或 npm run dev:mock 使用 mock API
```

## 验收与测试报告

| 项目 | 结果 | 报告 |
| --- | --- | --- |
| JD 解析 | 契约门控语义正确率 94.00%，三轮一致 | [`docs/evaluation/20260902-report-jd-extraction.md`](docs/evaluation/20260902-report-jd-extraction.md) |
| 简历解析 | 两次全量语义准确率 0.9624 / 0.9670（100 份 PDF） | [`docs/evaluation/20260902-report-resume-extraction.md`](docs/evaluation/20260902-report-resume-extraction.md) |
| 人岗匹配 | matching_accuracy 0.980 [0.950, 1.000]，macro-F1 0.980 | [`docs/evaluation/20260902-report-resume-job-matching.md`](docs/evaluation/20260902-report-resume-job-matching.md) |
| Agent | 200 条测试集严格成功率 92.0% | [`docs/evaluation/20260902-report-agent-benchmark.md`](docs/evaluation/20260902-report-agent-benchmark.md) |
| MySQL 8.4 + Canal Adapter + Kafka 异步任务 | 集成 60 passed / 4 skipped，Java 9/9，Canal 实链路 1/1 | [`docs/architecture/mysql-cdc-async-tasks.md`](docs/architecture/mysql-cdc-async-tasks.md) |

验收方案与评分口径见 [`docs/evaluation/xh-202621-acceptance-test-plan.md`](docs/evaluation/xh-202621-acceptance-test-plan.md)，
合成回归数据包见 [`data/gold/competition_acceptance_v1/README.md`](data/gold/competition_acceptance_v1/README.md)。

## 质量门禁

CI（`.github/workflows/ai_pr_review.yml`）对每个 PR 执行：

```bash
# backend/
uv run ruff check src tests tools
uv run coverage run -m pytest            # 综合覆盖率门禁 70%（外部依赖用例按环境变量跳过）
# 集成测试：先应用 database/mysql/schema.sql 与 02_async_tasks.sql 到隔离 MySQL 8.4 并设置测试环境变量
uv run pytest tests/integration

# frontend/
npm run test:coverage                    # statements/lines/functions/branches 均 ≥ 60%
npm run lint && npm run build
npm run check:deployment && npm run check:artifacts && npm run check:perf
```

## 贡献

分支、提交与 PR 规范见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。界面改动须遵守
[`docs/rag/UI_MIGRATION_TRACKER.md`](docs/rag/UI_MIGRATION_TRACKER.md) 的 `ARTIFEX-WORKBENCH-BASELINE-V2` 基线，
接口以 [`contracts/api/openapi.yaml`](contracts/api/openapi.yaml) 为准。第三方依赖声明见
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

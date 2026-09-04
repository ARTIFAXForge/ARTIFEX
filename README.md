# ARTIFEX

多源异构数据驱动的岗位与能力图谱构建及动态演化分析系统。
参赛课题：科大讯飞 XH-202621「多源异构数据驱动岗位和能力图谱构建与动态演化分析研究」。

ARTIFEX 从招聘站点、手工导入等多源 JD 出发，经清洗与证据分段、LLM 结构化抽取，
构建以技能点为粒度的岗位—能力图谱；在此基础上发现并生成新岗位、持续更新既有岗位的
能力要求，并以证据裁决的方式完成简历解析、人岗匹配与学习路径规划。所有 AI 结论都
绑定来源证据片段，证据不足时 fail-closed。

## 核心功能

| 赛题条款 | ARTIFEX 对应能力 | 主要入口 |
| --- | --- | --- |
| ① 多源数据采集、清洗与新岗位发现 | 数据源探测/发现 Worker、批量导入、TXT/Markdown/HTML/DOCX/PDF/OCR 清洗、JD 五维质量评分、跨源内容复用识别；证据门控的「AI 新岗位生成」 | 数据源、导入、岗位库页面；`POST /api/v1/emerging-jobs/generate` |
| ② 既有岗位能力更新 | 生态趋势扫描 + 岗位证据召回 → 有界 LLM 改写 → 逐技能 retain/add/remove 裁决 → 原子发布不可变新版本 | 岗位库「AI 能力更新」；`POST /api/v1/jobs/{job_id}/evolution/optimize` |
| ③ 岗位—能力全景图谱 | PostgreSQL 事实 → Outbox → Neo4j 投影；领域/级别/技术栈多维视图、节点邻域、快照导出 | 图谱工作台、全景仪表盘 |
| ④ 简历解析与人岗匹配 | PDF/DOCX 解析 → 经历证据画像 → 岗位成功画像 → 逐要求证据裁决（`evidence-grounded/2.3.0`）→ 差距分析、追问与学习路径 | 人才库、匹配诊断报告 |
| Agent | LangGraph 编排的 Agent 运行时，25 个业务 Tool，R2 写操作需人工批准并留回执 | Agent 工作台 |

各项能力的实现边界、版本号与「可声称 / 不可声称」口径统一见
[`docs/evaluation/current-implementation-status.md`](docs/evaluation/current-implementation-status.md)。

## 系统架构

```text
招聘站点 / 手工导入 / 生态趋势源
        │  采集（ingestion.source_discovery）
        ▼
清洗与证据分段（cleaning）──► LLM 结构化抽取（extraction / llm）──► 技能解析与质量评分（ontology / evaluation）
        │
        ▼
PostgreSQL（事实源：岗位版本、技能、证据、简历、匹配、审计）
        │  outbox_events
        ├──► Neo4j 图投影（graph.sync_worker，database/neo4j/queries）
        └──► Qdrant 向量检索（embedding 由独立 TEI 服务提供）
        ▲
前端 React 工作台 ──► FastAPI（contracts/api/openapi.yaml 为唯一契约）──► Agent 运行时（LangGraph）
```

| 组件 | 技术 | 目录 |
| --- | --- | --- |
| 后端 API 与 Worker | Python 3.12、FastAPI、SQLAlchemy/Alembic、LangGraph、Dishka | `backend/` |
| 前端 | React 19、TypeScript、Vite、Tailwind | `frontend/` |
| 事实数据库 | PostgreSQL 17（迁移链见 `database/postgres/migrations/`） | `database/postgres/` |
| 图谱投影 | Neo4j 5.26（Cypher 见 `database/neo4j/queries/`） | `database/neo4j/` |
| 向量与嵌入 | Qdrant + Text Embeddings Inference（BAAI/bge-m3） | `compose.yaml` |
| 部署 | Docker Compose（frontend / backend / migration / postgres / neo4j / qdrant / embedding，可选 vLLM LoRA） | `compose.yaml`、`deployments/docker/` |

数据流水线各阶段并不放在独立目录，而是 `backend/src/artifex/` 下的包：
采集 `ingestion/`，清洗 `cleaning/`，抽取 `extraction/`，技能与领域本体 `ontology/`，
图投影 `graph/` 与 `storage/neo4j/`，新岗位发现 `discovery/`，既有岗位演化 `evolution/`，
简历与匹配 `matching/`，Agent `agent/`。流水线输出遵守 `contracts/data/*.schema.json`。

## 仓库结构

```text
backend/        FastAPI 服务、Worker、评测与验收脚本（tools/）、单元与集成测试
frontend/       React 工作台、Playwright E2E、mock API
contracts/      OpenAPI 契约与 JSON Schema（前后端唯一权威）
database/       PostgreSQL 迁移与数据设计、Neo4j Cypher 查询
configs/        远程与本地 LoRA LLM profile 示例、职业领域字典
data/           验收金标数据包（data/gold/competition_acceptance_v1）、PDF 简历验收集（data/acceptance）
docs/           架构、评测报告、验收方案、部署与研究记录
deployments/    Docker 环境变量模板
benchmarks/     Agent 与匹配基准数据
scripts/        仓库级脚本
```

## 快速开始

### Docker Compose（推荐评审使用）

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
# 后端（需要本地 PostgreSQL / Neo4j / Qdrant，见 backend/README.md）
cd backend && uv sync --dev && uv run alembic upgrade head && uv run uvicorn artifex.main:app --reload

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

验收方案与评分口径见 [`docs/evaluation/xh-202621-acceptance-test-plan.md`](docs/evaluation/xh-202621-acceptance-test-plan.md)，
合成回归数据包见 [`data/gold/competition_acceptance_v1/README.md`](data/gold/competition_acceptance_v1/README.md)。

## 质量门禁

CI（`.github/workflows/ai_pr_review.yml`）对每个 PR 执行：

```bash
# backend/
uv run ruff check src tests tools
uv run coverage run -m pytest            # 综合覆盖率门禁 70%
uv run pytest tests/integration/test_postgres_worker_coordination.py tests/integration/test_agent_control_plane.py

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

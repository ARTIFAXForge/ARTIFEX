# ARTIFEX Evidence RAG Phase 6 工作说明

> 历史 Phase 6 实施/验收快照：下文测试数、指标和当时服务状态不会自动刷新。
> 可观测与 Debug 契约可用源码核对；当前数据 readiness 和检索效果见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。

## 目标

在不改变 PostgreSQL、Qdrant、Sparse、Dense、RRF、Phase 4 Policy、Phase 5 Reranker 和 GraphRAG 职责的前提下，补齐可观测性、可复现评测和内部检索 Debug 能力。

## 已实现

- 新增可选 `RetrievalTelemetry` 适配器。OpenTelemetry、OTLP exporter 和 Phoenix 均为可选能力；未安装、未配置 endpoint 或 exporter 初始化失败时，检索继续使用 no-op telemetry。
- Settings 增加 `evidence_observability_enabled`、`evidence_otel_exporter_otlp_endpoint`、`evidence_trace_content_mode`、`evidence_debug_api_enabled`。默认关闭 Debug API，默认 trace content mode 为 `metadata`。
- Sparse repository、Dense/Qdrant retriever、PostgreSQL hydration、RRF fusion 已预留阶段 span 和结构化属性；没有把 evidence 原文或向量写入 metadata 模式。
- 新增 `backend/evals/evidence/evidence_eval_v1.jsonl`，包含 10 条固定 query 和 authoritative relevant Evidence ID。
- 新增 `artifex.evaluation.evidence_retrieval.evaluate_ranked_ids`，计算 Recall@5、Recall@10、MRR、Precision@5；新增 `tools/evaluate_evidence_metrics.py` 复算已保存 JSON 结果，并保留逐 query 明细。
- 新增 `POST /api/v1/internal/evidence/debug/search`。必须同时通过既有 workspace/access 控制和 `EVIDENCE_DEBUG_API_ENABLED=true` 开关；返回 Sparse、Dense、RRF、hard-filter、rerank、final 的 rank evolution 与 provenance。
- 现有前端新增 Evidence Debug 页面入口，调用上述内部接口展示各阶段排名。

## 配置示例

```env
ARTIFEX_EVIDENCE_OBSERVABILITY_ENABLED=false
ARTIFEX_EVIDENCE_OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:6006/v1/traces
ARTIFEX_EVIDENCE_TRACE_CONTENT_MODE=metadata
ARTIFEX_EVIDENCE_DEBUG_API_ENABLED=false
```

生产环境建议使用 `off` 或 `metadata`，不要使用 `full`；不要把 query、evidence content、locator 或 vector 写入日志和 trace attributes。

## 验证记录

- 纯 evaluator 单元测试已补充：固定 P@5 分母、无命中 MRR=0、Recall@5/10。
- 由于当前环境的 `uv` 默认缓存目录 `D:\Tools\uv\cache` 权限被拒，且离线缓存缺少部分 Python 3.14 解依赖，尚未完成本轮完整 backend test suite。
- 真实 HTTP E2E、Phoenix/OTLP 端到端和完整前端构建需要可用 PostgreSQL/Qdrant/Neo4j 及依赖安装环境；当前不能宣称 Phase 6 PASS。
- 原工作区已有的导出 JSON/Markdown、pytest 临时目录、runtime 输出和锁文件备份未纳入本次开发修改。

## 后续验收

1. 在可联网或已完成 lock 的环境运行 `uv lock`，随后执行后端 focused tests 和 full tests。
2. 启动真实依赖后运行 Phase 6 evaluator，分别比较 RRF、RRF+Policy、RRF+Reranker+Policy 的 Recall@5/10、MRR、P@5 和 latency。
3. 启动 Phoenix 或 OTLP collector 验证 exporter down 不影响 `/evidence/search`，并检查 privacy mode。
4. 开启 Debug API 后验证未授权、workspace mismatch、默认关闭和正常 rank evolution；完成 frontend build/test。

## 真实运行态验收（2026-08-25）

- `GET /api/v1/health`：PASS，HTTP 200。
- `GET /api/v1/health/dependencies`：PASS；PostgreSQL、Neo4j、Qdrant HTTP、LLM 均返回 `status=ok`。
- `POST /api/v1/evidence/search`：Sparse、Dense、Hybrid 均可用。验收 query 使用仓库内 10 条 JSONL，workspace 为 `ws_default`，top_k=10。
- HTTP 评测汇总：Sparse Recall@5=`0.7167`、MRR=`0.7643`、P@5=`0.4000`、平均延迟约 `1512ms`；Dense Recall@5=`0.7317`、MRR=`0.4833`、P@5=`0.3600`、平均延迟约 `1653ms`；Hybrid Recall@5=`0.7917`、MRR=`0.8333`、P@5=`0.4400`、平均延迟约 `8339ms`。
- 本次 Hybrid 真实请求暴露并修复了路由中 `telemetry.root` keyword-only 参数的调用错误；修复后 Hybrid HTTP 从 500 恢复为成功响应。
- Hybrid 10/10 条均返回 `rerank_degraded,rerank_failed`，因此本次不能宣称真实 BGE Reranker 已验收通过；当前配置 `ARTIFEX_EVIDENCE_RERANK_TIMEOUT_MS=3000`，服务端实际模型加载/推理超过该预算或发生 provider failure，需要单独处理后重跑。
- `POST /api/v1/internal/evidence/debug/search` 在默认开关关闭时返回 HTTP 404 / `DEBUG_DISABLED`，符合默认关闭要求；正常 Debug rank evolution 尚未验收，因为当前 `.env` 未开启该内部接口。
- 结论：基础真实检索链路 PASS；Phase 6 全量 PASS 暂不通过，阻断项为 Reranker 真实运行态和 Debug API 开启后的正向验收。

## 实施补强与最新验收（2026-08-25）

在上一轮提交的 Phase 6 基础上补齐了以下闭环能力：

- Root trace 默认增加 `query_hash`，默认不写入完整 Query；只有 `full` 内容模式才写入 Query。
- Hybrid HTTP 响应增加 `trace_id`；增加 `evidence.finalize` span 和最终结果数量属性。
- Debug API 增加 `trace_id` 和 `timings`，返回 `hybrid_ms`、`hard_filter_ms`、`rerank_ms`、`policy_ms`、`total_ms`。
- 新增 Telemetry 隐私、指标、Debug API 默认关闭、rank evolution 和 timings 单元测试。
- 修复评测测试文件与现有 Evidence Retrieval 测试的同名收集冲突。

代码级验证：

```text
Evidence RAG focused tests：18 passed
Telemetry privacy tests：PASS
Evaluator tests：PASS
Debug API disabled test：PASS
Debug API rank evolution/timings test：PASS
Frontend build：PASS
Frontend lint：PASS
git diff --check：PASS
```

真实运行态验证：

- `GET /api/v1/internal/evidence/debug/search` 在 8000 默认配置下返回 HTTP 404，证明 Debug API 默认关闭。
- 8000 当前 `/api/v1/health/dependencies` 返回 `unhealthy`，PostgreSQL、Neo4j、Qdrant 正常，LLM 的 resume profile 返回 `RateLimitError`。
- 使用 8002、`EVIDENCE_DEBUG_API_ENABLED=true`、Reranker OFF 的隔离服务尝试验证正向 Debug API，但启动健康检查因同一外部依赖状态失败，未进入真实 Debug 请求。
- 因此本轮不能宣称 Debug API 真实数据正向 E2E、Phoenix OTLP E2E、Phoenix Down E2E 或完整 Phase 6 PASS。

当前结论：

```text
Phase 6 code implementation：PASS
Phase 6 focused verification：PASS
Debug API default-off：PASS
Debug API live positive E2E：BLOCKED（外部 LLM health/rate-limit）
Phoenix OTLP E2E：NOT RUN
Phoenix failure isolation E2E：NOT RUN
GraphRAG regression：NOT RUN
Phase 6 overall：PARTIAL / NOT PASS YET
```

剩余工作必须在 LLM health 恢复、可用的真实依赖环境以及 Phoenix/OTLP collector 可访问后继续：开启 Debug API 做真实 rank evolution，完成 Phoenix root/span 验收、Phoenix down 隔离验证、三组实验对比和 GraphRAG 回归。

补充门禁记录：

- Backend Phase 6 focused tests：18 passed；相关新增源码 Ruff 检查通过。
- Frontend `npm run build`：PASS。
- Frontend `npm run lint`：PASS。
- Frontend `npm test`：115 tests passed，但 1 个既有 `MatchingPage.test.tsx` suite 因缺少其引用的 `src/features/matching/api.ts` 失败；该文件不属于 Phase 6 改动范围。
- 全量 backend Ruff 仍有仓库既有的 4 个非 RAG 问题，位于 `agent/contracts.py` 和 `tools/benchmark_*`，未在本阶段扩大范围修复。

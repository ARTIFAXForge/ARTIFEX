# ARTIFEX Phase 7：Unified Retrieval 工作说明

> 历史 Phase 7 工作快照：下文“实施中”是当次阶段状态，不是 2026-08-28
> 当前实现结论。主线已完成 SQL/Evidence/Graph 统一编排和 retrieval-only Graph 收口；
> 但工作区数据 readiness、版本隔离能否验收仍必须按新快照判定。现行唯一运行快照见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`；不得把本文的旧 `PARTIAL` 或后来的某次
> readiness 自动写成当前生产 PASS。

## 状态

当前状态：**实施中，尚未宣称 Phase 7 PASS**。

本阶段只增加统一检索编排层，不重写 Evidence RAG、GraphRAG、Qdrant、RRF、BGE Reranker、Evidence Policy，也没有新增数据库表或 migration。

## 2026-08-26 在线 Retrieval-only 收口

当前在线 Graph 路由已经改为纯检索：

- 固定使用 ARTIFEX PostgreSQL Evidence + Qdrant Hybrid Retrieval + Neo4j 一跳扩展；
- 不再注入 `StructuredLLMRuntime`，不生成答案，`answer` 兼容字段固定为 `null`；
- 不再在空结果、超时或错误后回退到 Microsoft GraphRAG Local Search；
- 删除旧 `GraphRAGBackendSelector` 及其公开导出，线上调用图中不存在隐式 vendor fallback 旁路；
- `version_id` 会传入 Evidence 检索；指定版本时跳过无法证明版本隔离的 Neo4j 当前态扩展；
- Microsoft GraphRAG Index/Local Search 仅保留在显式运维工具中；普通 readiness/bootstrap 不会隐式触发 completion model；
- `bootstrap_workspace_retrieval.py` 只有显式传入 `--with-microsoft-index` 才会构建 Microsoft 离线索引。

回答生成由上层 Agent 或其他明确的生成服务负责，不属于 RAG 数据平面的职责。

## 复用组件

| 现有组件 | Phase 7 用途 |
|---|---|
| `HybridEvidenceRetriever` | Evidence Adapter 的召回入口 |
| `EvidenceRetrievalPolicy` | Evidence hard filter、最终策略排序 |
| `EvidenceReranker` | 复用现有 BGE reranker |
| `GraphRAGRetriever` | Graph Adapter 的现有 GraphRAG 查询入口 |
| `RetrievalTelemetry` | Orchestrator spans 和故障隔离 |
| `AsyncSession` / Job models | allowlisted、parameterized SQL count 查询 |
| `AccessControlledRoute` / `require_workspace` | 统一 API 的认证和 workspace 权限 |

## 本次新增

- `backend/src/artifex/rag/unified_retrieval.py`
  - `RetrievalRequest` / `RetrievalResult`
  - `RoutePlan` / `RouteStatus` / `RetrievalBundle`
  - `RuleQueryRouter`
  - `SQLRetriever`
  - `EvidenceRetrieverAdapter`
  - `GraphRetrieverAdapter`
  - `RetrievalOrchestrator`
- `backend/src/artifex/api/schemas/unified_retrieval.py`
- `backend/src/artifex/api/routers/retrieval.py`
- `backend/evals/retrieval/router_eval_v1.jsonl`
- `backend/tools/evaluate_router_v1.py`
- `backend/tests/unit/test_unified_retrieval.py`
- `contracts/api/openapi.yaml` 的 `/retrieval/query` 计划契约

## 行为说明

- Router 只决定 `sql`、`evidence`、`graph`，不决定 Evidence 内部 Sparse/Dense/RRF/Reranker/Policy。
- 多路 Retriever 使用 `asyncio.gather` 并行执行，单路默认 30 秒超时。
- 单路失败时返回 partial bundle 并设置 `degraded=true`；所有选中路由都失败时返回整体 retrieval failure。
- `workspace_id` 必须同时匹配请求头和请求体，并继续传递到所有 Retriever。
- `version_id` 继续传递到 SQL/Evidence；当前 GraphRAG artifact 查询尚无 version filter，因此传入 version 时显式标记 `unsupported`，不伪造隔离结果。
- SQL V1 只执行固定的参数化 count 查询，不执行自然语言生成 SQL。

## 验证记录

### 已完成

- 新增 Router / Orchestrator fake retriever 单元测试。
- 新增 Router Eval 数据集和离线 evaluator。
- 保留现有 Evidence、GraphRAG、SQL API，不替换旧接口。
- `tests/unit/test_unified_retrieval.py`：4 passed。
- 新统一 API runtime OpenAPI：`/api/v1/retrieval/query` 已注册，operationId 为 `unifiedRetrievalQuery`。
- Phase 7 相关 Ruff 检查：通过。
- Router Eval v1：8 条，Exact Route Accuracy `1.0`，Under-routing `0.0`，Over-routing `0.0`。
- Phase 7 新增 API 的静态 OpenAPI 引用、响应状态和错误声明检查：通过。

### 尚未完成

- 全量 backend pytest 尚未完成；本次 focused pytest、Ruff 和 runtime OpenAPI 检查已完成。
- 真实 PostgreSQL/Qdrant/GraphRAG HTTP single/dual/triple-route E2E 尚未完成。
- 当前 GraphRAG implementation 不支持 version filter，因此 Version propagation 不能标记 PASS。
- 当前工作区存在既有 Phase 6 未提交修改和大量测试产物，未清理、未覆盖。

## PASS 判定

在真实 single/dual/triple-route HTTP E2E、workspace isolation、partial degradation、旧 Evidence/Graph/SQL 回归和 runtime OpenAPI 校验全部完成前，本阶段只能标记 `PARTIAL`，不能标记 `PASS`。

## 真实 HTTP E2E 记录（2026-08-25）

使用真实运行中的 API `http://127.0.0.1:8000`、`X-Workspace-ID: ws_default`，请求没有使用 Fake Retriever。

| 场景 | HTTP | RoutePlan | route_status | 结果 | degraded |
|---|---:|---|---|---|---|
| SQL single：`count jobs requiring Python` | 200 | `sql` | SQL success | SQL 1 条，约 170 ms | false |
| Evidence single：`what evidence proves AI Agent Engineer needs RAG` | 200 | `evidence` | Evidence success | Evidence 3 条，约 11.9 s | false |
| Graph single：`RAG 和 Vector Database 有什么关系？` | 503 | `graph` | Graph failed | 所有选中路由失败 | — |
| Evidence + Graph：`为什么 AI Agent Engineer 需要 RAG？` | 200 | `evidence, graph` | Evidence success / Graph failed | Evidence 3 条 | true |
| SQL + Evidence + Graph：三路中文综合查询 | 200 | `sql, evidence, graph` | SQL success / Evidence success / Graph failed | SQL 1 条、Evidence 3 条 | true |

Graph 失败的实际错误为 GraphRAG 运行时缺少 `ARTIFEX_LLM_MODEL`、`ARTIFEX_LLM_API_KEY`、`ARTIFEX_LLM_BASE_URL` 配置。该结果证明了 Orchestrator 的并行和 partial degradation 行为，但还不能证明 Graph backend 的真实成功检索。

## 后续验收结果与阻塞判定

- 旧 Evidence / Graph / SQL regression：56 passed。
- Full backend pytest：未通过，当前结果为 26 个失败；失败集中在既有 Agent runtime fixture、静态/运行时 OpenAPI 基线、migration head、websearch 编码、权限文件和质量评估基线，未发现 Phase 7 unified retrieval 单元测试失败。
- Graph version filter：判定为 **Phase 7 PASS blocking**。原因是 Phase 7 的验收标准明确要求 version propagation 和 workspace/version isolation；当前 Graph Adapter 在收到 `version_id` 时只能返回 `unsupported`，不能证明 Graph 结果属于指定版本。因此在 Graph 真实成功检索和 version filter 设计/实现/验证完成前，Phase 7 保持 `PARTIAL`。

## Live HTTP verification - follow-up

The request path was exercised against `http://127.0.0.1:8000` using the loopback development access path and `X-Workspace-ID: ws_default`:

| Scenario | HTTP | Route status | Result |
|---|---:|---|---|
| SQL single | 200 | SQL success | 1 SQL result, `degraded=false` |
| Evidence single | 200 | Evidence success | 3 evidence results, `degraded=false` |
| SQL + Evidence + Graph | 200 | SQL success / Evidence failed / Graph failed | 1 SQL result, `degraded=true` |
| Workspace header/body mismatch | 403 | rejected before retrieval | workspace isolation check passed |
| Graph single | 503 | Graph failed | all-selected-routes failure is surfaced |

The triple-route request proves the live `RuleQueryRouter -> RoutePlan -> RetrievalOrchestrator -> parallel retrievers -> RetrievalBundle` path and partial degradation behavior. The Graph route remains blocked by the running process not seeing `ARTIFEX_LLM_MODEL`, `ARTIFEX_LLM_API_KEY`, and `ARTIFEX_LLM_BASE_URL`; restart the API with `backend/.env` loaded before treating Graph retrieval as successful.

## Restart attempt after `.env` update

An isolated API instance was started on port `8001` with the current `.env` values inherited into the process. Startup did not complete: the lifespan health check reported PostgreSQL unavailable and the application exited before serving HTTP. Therefore the new configuration has not yet been proven by a fresh API process; the existing port `8000` process remains an older runtime.

## SelectorEventLoop live rerun

The API was then started on port `8001` with `asyncio.run(..., loop_factory=asyncio.SelectorEventLoop)`. PostgreSQL, Neo4j, and Qdrant health checks passed; the LLM health check had one profile rate-limited but the application started in degraded mode.

| Scenario | HTTP | Route status | Result |
|---|---:|---|---|
| SQL single | 200 | SQL success | 1 SQL result |
| Evidence single | 200 | Evidence empty | no evidence data in the configured workspace |
| Graph single | 503 | Graph failed | GraphRAG workspace does not exist for the configured workspace ID |
| SQL + Evidence + Graph | 200 | SQL success / Evidence empty / Graph failed | 1 SQL result, `degraded=true` |

This confirms the complete live orchestration path with the new process. The remaining blocker is data/bootstrap state: the configured workspace needs Evidence data and a GraphRAG workspace before Graph and Evidence can return populated results.

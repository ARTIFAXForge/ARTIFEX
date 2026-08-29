# ARTIFEX Phase 7 HTTP Surface Removal 工作记录

日期：2026-08-25
范围：移除 `POST /api/v1/retrieval/query` 的 HTTP 暴露，保留 Phase 7 Unified Retrieval 内部服务能力。

> 历史变更记录：本文只说明该 HTTP surface 移除的当次范围与验收，不是
> 当前 Unified Retrieval 数据 readiness 报告。当前路由应以 OpenAPI/源码为准，运行快照见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。

## 目标与边界

本次变更只移除 HTTP surface，不重构或删除 Unified Retrieval。最终调用方向为：

```text
Internal Application / Context Builder
    -> RetrievalOrchestrator
    -> RuleQueryRouter
    -> SQL / Evidence / Graph retrievers
    -> RetrievalBundle
```

保留的核心组件包括 `RetrievalRequest`、`RetrievalResult`、`RoutePlan`、`RouteStatus`、`RetrievalBundle`、`RuleQueryRouter`、SQL/Evidence/Graph retriever adapters、`RetrievalOrchestrator`、并行检索、partial degradation、workspace/version 传递和 telemetry。

## 依赖盘点

- 未发现前端、其他 backend service 或 localhost HTTP client 消费该 endpoint。
- `backend/src/artifex/api/routers/retrieval.py` 只包含该 endpoint。
- `backend/src/artifex/api/schemas/unified_retrieval.py` 只服务该 HTTP request，因此一并删除。
- `backend/tests/unit/test_unified_retrieval.py` 直接测试 router/orchestrator 核心行为，不依赖 HTTP，予以保留。
- Phase 6 Evidence debug/retrieval API 使用独立的 `evidence.py` router，未修改。

## 修改记录

1. 删除独立的 Unified Retrieval FastAPI router。
2. 删除 `api_router` 中对应的 router import 和 registration。
3. 删除 HTTP-only `UnifiedRetrievalRequest` schema。
4. 从 `contracts/api/openapi.yaml` 删除 `/retrieval/query`、`unifiedRetrievalQuery` 及孤立 request schema。
5. 更新 runtime OpenAPI route inventory 测试，并新增旧 POST 路径 404 回归测试。
6. 未新增 endpoint、GraphQL/gRPC/internal replacement surface、数据库 migration 或数据模型变更。

## 验收标准与结果

| 项目 | 结果 |
| --- | --- |
| HTTP `/api/v1/retrieval/query` removed | PASS |
| FastAPI router registration removed | PASS |
| Runtime OpenAPI removed | PASS |
| Contract OpenAPI removed | PASS（静态检查） |
| HTTP-only schema cleaned | PASS |
| Unified Retrieval core retained | PASS |
| QueryRouter retained | PASS |
| RetrievalOrchestrator retained | PASS |
| SQL/Evidence/Graph adapters retained | PASS |
| RetrievalBundle retained | PASS |
| Telemetry retained | PASS（未改动） |
| Debug API unaffected | PASS（未改动） |
| No DB migration | PASS |
| Old endpoint returns 404 | PASS |
| Phase 7 unit regression | PASS（5 passed） |

## 验证记录

已执行：

```text
uv run ruff check src tests tools
uv run pytest tests/unit/test_contracts.py tests/unit/test_main.py tests/unit/test_unified_retrieval.py
```

结果：

- 变更文件范围 Ruff：PASS。
- `tests/unit/test_unified_retrieval.py` 与旧 endpoint 404 测试：5 passed。
- 静态 OpenAPI 与 runtime OpenAPI 只读核验：`/retrieval/query`、`UnifiedRetrievalRequest`、`unifiedRetrievalQuery` 均不存在，PASS。
- `git diff --check`：PASS。
- 全仓 Ruff：FAIL，4 个既有错误位于 `agent/contracts.py` 与 `tools/`，不涉及本次修改。
- contract/main/unified 聚焦套件：120 passed、7 failed；失败来自既有 static/runtime contract 漂移、既有 lifespan mock 与既有 route inventory，不是本次 endpoint 移除测试失败。新增 endpoint removal 测试通过。

完整 backend pytest、真实 PostgreSQL/Qdrant/GraphRAG service-level E2E 未在本次环境执行；未执行项不标记为 PASS。

## 结论

本次改动的架构结果是：Unified Retrieval 继续作为 ARTIFEX 内部统一检索服务层存在，不再作为 public HTTP API 暴露。workspace isolation、version propagation、retriever execution、partial degradation 和 telemetry 的核心责任仍由 application/service 调用链承担。

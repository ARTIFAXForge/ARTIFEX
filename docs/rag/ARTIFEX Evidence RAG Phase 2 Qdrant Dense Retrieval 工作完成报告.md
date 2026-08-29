# ARTIFEX Evidence RAG Phase 2：Qdrant Dense Retrieval 工作完成报告

历史实施日期：2026-08-25

> 本文记录 Phase 2 首次交付，不是当前 RAG 总体状态。2026-08-27 后的在线 readiness、Outbox
> 增量索引、中英 sparse、去重/多样化和图路径实测见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`；本文的 collection、维度和数量只能按
> 当时环境解释。

## 一、返工结论

本次已按 Qdrant 方案重做 Phase 2，废弃未上线的 pgvector 设计，改为：

```text
PostgreSQL = Evidence / Knowledge / Provenance Truth
Qdrant     = Evidence Vector Projection / Dense Retrieval Index
```

未向 PostgreSQL 安装或依赖 `vector` extension，未创建 `knowledge_evidence_embeddings` 表，也未修改已有 Evidence 主表和 `evidence_id`。

## 二、已完成实现

- 新增独立 Qdrant collection：`artifex_evidence`。
- collection 使用现有 `ARTIFEX_EMBEDDING_DIMENSION`，当前真实环境为 1024 维，距离度量为 COSINE。
- 复用现有 `EmbeddingProvider`，没有增加第二套 embedding provider。
- 新增 `EvidenceVectorProjectionBuilder`：从 PostgreSQL 读取完整 provenance Evidence，构造稳定 search text，调用 embedding，再 upsert Qdrant。
- point ID 使用 Evidence ID 的确定性 UUID 映射，支持重复 rebuild、upsert 和追踪。
- payload 包含 workspace、evidence、version、content_hash、model、dimension、embedding_version、status。
- Dense 查询先在 Qdrant 做 workspace/version/status/model filter，再回 PostgreSQL hydration 和 provenance 最终校验。
- `POST /api/v1/evidence/search` 保留 Phase 1 兼容性，默认 sparse，支持 `retrieval_mode=dense` 和 `mode=dense`。
- Dense 返回 `dense_score` 和 `dense_rank`，Evidence 内容、confidence、Source URL、Version、Locator 均来自 PostgreSQL。
- Qdrant 不可用时只影响 Dense 模式，不影响 PostgreSQL Truth 和 Sparse 模式。

## 三、工具与校验

重建工具：`backend/tools/rebuild_evidence_embeddings.py`，支持 `--workspace-id`、`--version-id`、`--batch-size`、`--recreate`、`--dry-run`。

一致性校验：`backend/tools/validate_evidence_vector_index.py`，检查 eligible Evidence、Qdrant point、missing、orphan、content hash/model/version drift。

只读 Dense probe：`backend/tools/probe_evidence_dense.py`。

## 四、真实 Qdrant 验收

目标 workspace：`ws_default`。

Qdrant 服务检查通过。Collection 检查结果：`artifex_evidence`、dimension=1024、distance=COSINE。

Projection rebuild：

```json
{
  "eligible_evidence": 24,
  "embedded": 24,
  "upserted": 24,
  "failed": 0,
  "collection": "artifex_evidence"
}
```

首次使用 32 条批次时，embedding 服务拒绝大批次；改用 `--batch-size 4` 后 24 条全部成功。这属于 provider 批量限制，已通过 CLI 参数规避并记录。

Projection validator：

```json
{
  "eligible_evidence": 24,
  "qdrant_points": 24,
  "missing": [],
  "orphan": [],
  "stale": []
}
```

## 五、Dense Search / Detail HTTP 验收

调用 `POST /api/v1/evidence/search`，请求 `retrieval_mode=dense`，结果为 HTTP 200、results=5。

示例结果：

```text
evidence_id: kev_6992ec89185b42239c70cfa8502ba509
dense_score: 0.5485516
dense_rank: 1
version_id: kver_475cb775ea534c2e8352526dbead2c92
source_url: present
confidence: 0.8506
```

随后调用 `GET /api/v1/evidence/{evidence_id}?workspace_id=ws_default`，HTTP 200；detail 的 `evidence_id`、`version_id` 与 Dense Search 一致，`locator` 存在。

## 六、测试结果

- Ruff：Qdrant Dense、API、IOC、CLI、模型相关文件全部通过。
- Evidence retrieval、Embedding、IOC、契约、Qdrant 测试通过。
- Qdrant collection dimension/distance 检查通过。
- Projection 24/24 成功。
- Vector consistency：missing=0、orphan=0、stale=0。
- Dense Search 和 Evidence Detail HTTP E2E 通过。
- PostgreSQL provenance hydration 通过。

## 七、明确未实现项

本阶段没有实现 RRF、Hybrid 默认检索、Reranker、Query Router、Agent tool、GraphRAG 替换、第二套 Evidence Truth 或第二套 EmbeddingProvider。

## 八、最终状态

```text
Evidence API                 PASS
Sparse Retrieval             PASS
Provenance Chain             PASS
Qdrant Collection            PASS
Embedding Provider Reuse     PASS
Evidence Projection          PASS
Dense Retrieval              PASS
Workspace Filter             PASS
Version Filter               PASS
PostgreSQL Hydration         PASS
Projection Validator         PASS
Dense Score / Rank           PASS
```

旧的 pgvector Phase 2 方案已撤回；本报告是 2026-08-25 Phase 2 首次交付的历史实现说明，
现行总体状态应结合后续 readiness 报告和当前代码核对。

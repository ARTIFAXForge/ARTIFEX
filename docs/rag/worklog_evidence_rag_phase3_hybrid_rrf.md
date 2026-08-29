# Evidence RAG Phase 3 工作说明

> 历史 Phase 3 实施快照：本文保留 Hybrid/RRF 首次交付边界；正文“未实现
> Reranker/Policy”等只属于该阶段，后续 Phase 4—7 已扩展主线。当前实测见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。

## 范围

本次实现将现有 PostgreSQL Sparse Evidence Retrieval 与 Qdrant Dense Evidence Retrieval 组合为 `HybridEvidenceRetriever`，通过 Reciprocal Rank Fusion（RRF）按 `evidence_id` 去重、排序，并在返回前重新从 PostgreSQL 做权威 hydration。

未实现 Agent、Query Router、Reranker、GraphRAG 融合、Evidence Quality Policy，也未修改 Evidence 主表或引入新的 Embedding Provider。

## 已完成

- `POST /api/v1/evidence/search` 支持 `sparse`、`dense`、`hybrid`，默认模式为 `hybrid`。
- Hybrid 分支使用 `asyncio.gather` 并行调用 Sparse 与 Dense。
- 默认 `sparse_top_k=20`、`dense_top_k=20`、`rrf_k=60`，均通过 Settings 配置。
- 支持单路失败降级：`sparse_only` / `dense_only`；两路失败返回明确的 503。
- 结果 metadata 保留两路 rank/score 与 `rrf_score`；当前 Sparse repository 尚未输出 FTS 原始 score，因此 `sparse_score` 保留为 `null`。
- 保留 workspace、version、active status 过滤，并对融合候选执行 PostgreSQL 最终校验。
- 更新 OpenAPI 契约和 Phase 3 实现说明。

## 验证记录

本次实际结果：

```text
uv run pytest tests/unit/test_evidence_retrieval.py
uv run pytest tests/unit/test_contracts.py tests/unit/test_main.py
uv run ruff check src tests tools
git diff --check
```

- `test_evidence_retrieval.py`: 8 passed。
- `test_contracts.py`: 通过。
- `test_main.py`: 121 passed，1 个既存失败：OpenAPI 路由清单与当前 checkout 已注册的额外路径不一致。
- 变更文件级 Ruff：通过；全仓 Ruff 的 4 个错误均位于既存未改文件。
- `git diff --check`：通过（仅有 Git 的换行格式提示）。

## 当前限制

Phase 3 方案要求的 20 条评估集、Recall@5/10、MRR 与 Sparse/Dense/Hybrid 对比尚未在本次代码变更中新增；需要真实 evidence corpus 与可用 Qdrant/Embedding 服务后补充评估资产。GraphRAG Regression 和真实服务 E2E 也未执行。

# ARTIFEX GraphRAG 第一阶段工作说明

> 历史 Phase 1 实施快照：下文只说明当时动态知识到 Microsoft GraphRAG
> 输入/本地检索的边界。当前在线 Graph 已收口为 PostgreSQL/Qdrant/Neo4j
> retrieval-only，现行状态见 `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。

## 1. 本次实现范围

本次按《ARTIFEX GraphRAG 第一阶段实现方案》完成 PostgreSQL 动态知识到 GraphRAG 输入和本地检索的第一阶段边界：只接收现有动态知识落库链路产生的当前有效事实，不引入 ESCO、O*NET、JD、Resume 等静态或项目知识导入。

## 2. 实现链路

```text
KnowledgeStoreRepository
  -> DynamicKnowledgeProjectionProvider
  -> GraphRAGDocument
  -> GraphRAGExporter(JSONL)
  -> GraphRAGWorkspace
  -> GraphRAGIndexer.build()
  -> GraphRAGRetriever.local_search()
  -> GraphRAGRetrievalResult
```

PostgreSQL 仍是事实源。Provider 只选择 `KnowledgeVersion=active`、`KnowledgeDocument=active`、当前有效关系、有效实体和已有证据；workspace 条件始终参与查询。当前写入链路要求只有 `KnowledgeStatus.ACCEPTED` 才能生成这些事实，因此没有新增并行的 accepted 状态。

## 3. 文件职责

- `backend/src/artifex/rag/graphrag/models.py`：ARTIFEX 自有 Document contract、知识分类和稳定 `projection_hash`。
- `provider.py`：通过现有 PostgreSQL repository 组装当前动态知识；限制 Evidence 数量/长度并保留回查 ID。
- `exporter.py`：以 UTF-8、稳定 ID 排序导出一行一个 Document 的 JSONL。
- `workspace.py`：集中管理 input/output/cache/prompts/settings 路径，不散落文件路径。
- `indexer.py`：执行 full initial build；预留但明确拒绝 phase-two `update()`；真实 Microsoft GraphRAG 通过可选 adapter 接入。
- `retriever.py`：隔离 vendor response，提供 Local Search 结果；无真实 adapter 时使用确定性的本地 JSONL 检索，便于测试。
- `backend/tests/unit/test_graphrag_phase_one.py`：accepted-only、deterministic、Evidence/Source 关联、knowledge class、workspace 隔离、JSONL、Index/Search 测试。
- `backend/tests/smoke/test_graphrag_smoke.py`：仅设置 `ARTIFEX_GRAPHRAG_SMOKE=1` 时运行的成本隔离 smoke 边界。

## 4. 真实 Microsoft GraphRAG 接入

当前锁定版本为 `graphrag==3.1.1`。真实接入由 `microsoft_adapter.py` 封装：它把 JSONL 转换为 vendor `input/vendor/*.txt`，调用 `graphrag index --root <workspace> --method standard`，检查退出码、超时和 `entities/relationships/text_units/communities/community_reports` 核心 artifacts；Local Search 使用 3.1.1 的 `graphrag.api.local_search` 和官方 `DataReader`。Initial Index 和 Local Search 等待期间会在 stderr 显示带已用时间的动态进度条。

生产 Indexer/Retriever 不再使用 JSONL fallback。JSONL 仅是 ARTIFEX 中间输入，`metadata/document_metadata.jsonl` 保存 knowledge/version/entity/relation/evidence/source 等回查信息。Fake adapter 只用于单元测试，真实 smoke test 需要显式设置 `ARTIFEX_GRAPHRAG_SMOKE=1`。

仍明确不实现 Neo4j/Qdrant 自研索引、增量更新、Outbox consumer、watermark、Query Router、融合检索和最终回答生成。

## 5. 验证

已执行 Python compile 检查、ruff 检查，并在工作区临时目录运行：14 项 GraphRAG/dynamic RAG 单测全部通过；进度显示修改后的 GraphRAG 单测 5 项全部通过。GraphRAG 3.1.1 官方 settings loader 验证通过。真实 smoke test 未执行，因为它需要真实 LLM/embedding API 配置并产生费用。

```text
cd backend
uv run pytest tests/unit/test_graphrag_phase_one.py tests/unit/test_dynamic_rag_pipeline.py tests/unit/test_dynamic_rag_production.py
ARTIFEX_GRAPHRAG_SMOKE=1 uv run pytest tests/smoke/test_graphrag_smoke.py
```

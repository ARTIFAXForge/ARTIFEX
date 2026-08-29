# ARTIFEX GraphRAG Full E2E

> 历史运行产物：下列 PASS 只属于生成该文件的当次 `ws_default` 运行，不是自动刷新的当前监控。
> 当前在线 Graph 查询为 PostgreSQL/Qdrant/Neo4j retrieval-only；Microsoft GraphRAG Index/Local Search
> 是显式离线运维路径。现行 readiness 见 `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。

- Status: **PASS**
- Workspace: `ws_default`
- Query: AI Agent Engineer why need RAG

## Stages

- DYNAMIC_KNOWLEDGE_EXTRACTION: **SKIPPED** (79 ms)
- KNOWLEDGE_GATE_POSTGRES_READ: **PASS** (4718 ms)
- GRAPHRAG_PROJECTION_AND_INDEX: **PASS** (73856 ms)
- LOCAL_SEARCH: **PASS** (10475 ms)

## Visualization

- URL: http://127.0.0.1:5173/app/graphrag

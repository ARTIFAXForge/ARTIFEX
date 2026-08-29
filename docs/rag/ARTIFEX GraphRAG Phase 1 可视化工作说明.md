# ARTIFEX GraphRAG Phase 1 可视化工作说明

> 历史 Phase 1 实施快照：本文描述的 Microsoft GraphRAG parquet 可视化是开发者/
> 演示能力，不是当前在线 Graph readiness 的唯一来源。当前在线路径和实测见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。

## 本次完成内容

本次按《ARTIFEX GraphRAG Phase 1 可视化方案》实现了开发者/演示用途的只读可视化能力。页面只读取 Microsoft GraphRAG 3.1.1 已生成的 `entities`、`relationships`、`communities`、`text_units` parquet artifacts 和 ARTIFEX `document_metadata.jsonl` sidecar，不会在打开页面时重建索引，也不会生成第二套图谱。

### 后端

- 新增 `GraphRAGVisualizationService`，负责 workspace 隔离、真实产物读取、统计、节点/关系转换、社区筛选、1/2-hop 邻居裁剪和 200 节点/500 边规模保护。
- 新增开发者接口：
  - `GET /api/v1/dev/graphrag/{workspace_id}/graph`
  - `GET /api/v1/dev/graphrag/{workspace_id}/entities/{entity_id}`
  - `GET /api/v1/dev/graphrag/{workspace_id}/relationships/{relationship_id}`
  - `POST /api/v1/dev/graphrag/{workspace_id}/query`
  - `GET /api/v1/dev/evidence/{workspace_id}/{evidence_id}`：按 workspace 和 `evidence_id` 读取 Evidence 正文及其来源。
- 接口沿用现有 `AccessControlledRoute` 和 `catalog.read` 权限。查询接口复用 `GraphRAGRetriever.local_search`，不通过字符串猜测查询结果对应的节点。
- 新增 `Settings.graphrag_storage_path`，默认值为 `runtime/graphrag`；没有数据库迁移或写入操作。

### 前端

- 新增工作台路由 `/app/graphrag` 和导航入口。
- 页面包含真实索引统计、workspace/index 状态、社区过滤、节点名称搜索（回车聚焦）、1/2-hop 邻居、SVG 图展示、节点/关系详情、知识/证据/来源 ID 和 local search 查询台。
- 点击节点或关系后，页面使用返回的真实 `evidence_ids` 请求 Evidence 接口，右侧展示证据正文、摘录、来源名称/ID、来源 URL 和发布时间/采集时间。
- 当图规模超过限制时显示明确告警；页面不提供 rebuild、编辑、删除和运维按钮。

## 验证

- 后端 Ruff：通过。
- 后端 Python `compileall`：通过。
- GraphRAG 可视化单元测试：覆盖社区/两跳筛选、sidecar ID 关联和 workspace 路径越界。
- 前端 `npm run build`：通过。

## 已知边界

当前 detail 接口展示 sidecar 中可可靠取得的知识、证据和来源 ID；证据全文仍应通过既有 ARTIFEX 证据接口查看。真实 GraphRAG 查询和 parquet 读取要求对应 workspace 已完成 Phase 1 index，缺失或损坏 artifacts 会返回错误，不会静默降级为模拟数据。
# 一键真实 E2E

新增 `backend/tools/graphrag_full_e2e.py`，从 `backend` 目录执行：

```powershell
$env:UV_CACHE_DIR = "D:\888\ARTIFEX\.uv-cache"
uv run python -u tools/graphrag_full_e2e.py --workspace ws_default --query "哪些技能与数据工程相关？"
```

脚本会复用真实动态知识抽取，然后读取 PostgreSQL accepted knowledge，生成 GraphRAG projection，执行 Microsoft GraphRAG Index 和 Local Search，并在仓库根目录生成 `graphrag_full_e2e.md` 与 `graphrag_full_e2e.json`。

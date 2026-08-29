# ARTIFEX Evidence RAG Phase 1 集成验证报告

> 历史验证说明：本文只记录 2026-08-24 `feature/rag-new` 的 Phase 1 恢复与验证，不是当前主线
> RAG 完成度。现行在线 retrieval readiness 和增量索引状态见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。

## 验证时间

2026-08-24

## 验证范围

工作分支：`feature/rag-new`

本次按以下顺序恢复并验证 Evidence RAG Phase 1：

1. 恢复 `evidence_retrieval.py`
2. 恢复 `test_evidence_retrieval.py`
3. 将 `EvidenceSearchRequest` 修正为项目严格请求模型
4. 执行 Ruff
5. 执行 Evidence 单元测试
6. 执行 OpenAPI Contract Test
7. 验证 Alembic migration
8. 验证 Live API E2E

## 已完成

### 代码恢复与修正

- 恢复 `backend/src/artifex/storage/postgres/evidence_retrieval.py`。
- 恢复 `backend/tests/unit/test_evidence_retrieval.py`。
- `EvidenceSearchRequest` 改为继承 `StrictRequestModel`，保留分页和查询长度约束。
- 补回 GraphRAG provenance 实现，使相关应用路由可以正常导入。
- 对 Evidence 与 GraphRAG 路由补充错误响应声明，并同步更新静态 OpenAPI 合约。

### 静态与自动化验证

执行的检查：

```text
uv run ruff check src/artifex/api/routers/evidence.py src/artifex/api/schemas/evidence.py src/artifex/storage/postgres/evidence_retrieval.py src/artifex/rag/graphrag/provenance.py src/artifex/api/routers/graphrag_visualization.py tests/unit/test_evidence_retrieval.py tests/unit/test_contracts.py
uv run pytest tests/unit/test_evidence_retrieval.py tests/unit/test_contracts.py -q
```

结果：

- Ruff：通过。
- Evidence retrieval 单元测试：通过。
- OpenAPI Contract Test：通过。
- 应用运行时 OpenAPI 可以生成，Evidence 路径已包含 search、detail 以及既有开发接口。
- `uv run alembic heads`：通过，当前 migration head 为 `20260824_0066`。

### 0066 迁移修复

首次执行 `20260824_0066` 时，PostgreSQL 报错：

```text
cannot use generated column "search_text" in column generation expression
```

原因是 `search_vector` 生成列引用了另一个生成列 `search_text`。现已修复迁移脚本和 SQLAlchemy 模型：`search_vector` 直接基于 `evidence_text` 与 `source_url` 生成，避免生成列嵌套引用。

修复后的代码检查已通过。由于原迁移使用事务，首次失败应已回滚，数据库版本仍应为 `20260824_0065`。

## 尚未完成的验证

### PostgreSQL migration

项目当前已能连接外部 PostgreSQL。首次执行 `0066` 时迁移 SQL 报错并回滚，当前数据库版本应仍为 `0065`。项目配置连接到：

```text
82.156.80.251:5432
```

连接被当前环境拒绝（Windows socket permission denied / 10013），因此没有执行真实数据库迁移，也没有把该结果误记为通过。当前尚未提供可访问的隔离 PostgreSQL 实例，所以“隔离 PostgreSQL 验 migration”仍待执行。

### Live API E2E

由于没有可访问的数据库和完整运行时依赖，尚未启动服务执行真实的 Evidence search/detail 请求。因此 workspace 隔离、version/status 过滤、中文检索和 provenance 返回仍需在隔离环境中验证。

## 结论

Evidence RAG Phase 1 的缺失源码、单元测试和严格请求模型已经补回；Ruff、Evidence 单元测试和 OpenAPI Contract Test 已通过。当前状态是“代码与静态/单元/契约验证完成，真实 PostgreSQL 与 Live API 集成验证待执行”，不能标记为完整 E2E 通过。

## 后续执行方案

准备一个可访问的隔离 PostgreSQL，并在 backend 目录执行：

```powershell
uv run alembic upgrade head
uv run alembic current
uv run alembic heads
```

确认数据库版本为 `20260824_0066` 后，启动 API，使用测试 workspace/version/status 数据调用：

```text
POST /api/v1/evidence/search
GET  /api/v1/evidence/{evidence_id}
```

最后补充真实请求响应、过滤结果、中文检索结果和迁移日志到本报告。

## 2026-08-24 本轮复验补充

本轮使用可访问网络权限重新验证了数据库和 API：

- `uv run alembic current`：成功，当前版本为 `20260824_0066`。
- `uv run alembic heads`：成功，head 为 `20260824_0066`。
- API 使用 Windows Selector 事件循环启动成功。
- 启动健康检查：PostgreSQL、Neo4j、Qdrant、LLM 均为 `ok`。
- `GET /openapi.json`：HTTP 200。
- `GET /api/v1/health`：HTTP 200。
- `POST /api/v1/evidence/search`：HTTP 403。请求已到达 Evidence 路由，但当前测试请求没有有效认证/工作区授权凭据，因此未进入真实检索结果断言。

因此，PostgreSQL migration 和 API 启动级 E2E 已验证通过；Evidence 搜索和详情接口的授权后真实数据 E2E 仍需要一个有效的测试用户、workspace ID 以及对应认证凭据。

### 使用正确开发 workspace 的复验结果

使用 `.env` 配置的 `ws_default` 重新请求：

```text
POST /api/v1/evidence/search
X-Workspace-ID: ws_default
workspace_id: ws_default
```

结果为 HTTP 200，检索逻辑已实际执行，响应结构正常；当前数据库没有匹配到“测试”关键词的证据，因此 `results` 为空数组。

## 真实数据 E2E 复验结果

### 搜索关键词

在 API 已启动、workspace 使用 `ws_default` 的情况下，实际执行了以下查询：

```text
RAG、Python、LangChain、岗位、技能、证据、数据、检索、agent
```

所有请求均返回 HTTP 200，但结果数量均为 0。

### 数据库只读盘点

对当前 PostgreSQL 做只读检查后发现：

- `dynamic_knowledge_entity_evidence`：27 条，全部属于 `ws_default`。
- `evidences`：683 条，全部属于 `ws_default`。
- `job_skill_evidences`：1507 条，全部属于 `ws_default`。
- `knowledge_versions`：0 条。
- `knowledge_documents`：0 条。
- `knowledge_sources`：0 条。

Evidence 检索实现要求 `dynamic_knowledge_entity_evidence` 与 active 的 version、document、source 关联；由于后三张关联表为空，27 条 projection evidence 全部被过滤，无法返回非空结果。

### 详情接口

使用数据库中已存在的 projection evidence ID：

```text
kev_86a8b9b52ebd47b6a255c343c9267928
```

请求：

```text
GET /api/v1/evidence/kev_86a8b9b52ebd47b6a255c343c9267928?workspace_id=ws_default
X-Workspace-ID: ws_default
```

结果：HTTP 404。原因与搜索一致：详情查询也要求完整的 version/document/source provenance 关联。

### Workspace 隔离

使用 `other-workspace` 作为 header 和 body 的 workspace，API 返回 HTTP 403，workspace 隔离生效。

### Version 过滤

使用不存在的 `version_id` 查询时，接口返回 HTTP 200、空结果集，version hard filter 生效。当前没有可用于验证 active/inactive version 对比的数据，因为 `knowledge_versions` 表为空。

### 中文检索

已实际请求 `岗位`、`技能`、`证据`、`数据`、`检索` 等中文 query。接口均正常返回 HTTP 200，但由于 provenance 关联缺失，无法据此评估 PostgreSQL FTS 与 ILIKE fallback 的真实 recall。

## E2E 结论

API、数据库连接、workspace 隔离、version 过滤和检索路由链路均已验证；当前阻塞点是数据库集成数据不完整，而不是关键词选择或 API 配置。要完成“非空搜索 + GET 详情 + provenance 完整性”验收，需要先为现有 27 条 `dynamic_knowledge_entity_evidence` 补齐对应的 `knowledge_versions`、`knowledge_documents`、`knowledge_sources` active 记录，或重新执行能同时写入 projection 与 provenance 的导入/生成流程。此次测试未直接修改数据库数据。

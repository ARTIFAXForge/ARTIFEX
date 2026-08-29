# ARTIFEX Evidence Provenance Chain 修复说明

> 历史实施/验收快照：本文保留 KnowledgeSource provenance 修复和 2026-08-25
> 真实批次证据。表计数、延迟和 PASS 只绑定该次环境；当前检索数据与 readiness 见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。

## 结论

本次修复补齐了 Knowledge 生产链中缺失的 `KnowledgeSource` 写入。接受（`ACCEPTED`）的动态知识在 PostgreSQL 中现在按同一事务边界生成并关联：

```text
KnowledgeSource
    ↓ source_id
KnowledgeDocument
    ↓ document_id
KnowledgeVersion
    ↓ version_id
dynamic_knowledge_entity_evidence
```

Evidence 的 `source_url` 仍保留在 Evidence 行中，因此检索结果可以返回原始来源 URL；Source 记录负责稳定的 workspace 级来源目录归属。

## 根因

`PostgresVersionedKnowledgeStore.persist()` 原来会将动态知识文档写入 `source_id`，但没有先确保对应的 `knowledge_sources` 行存在。于是 Document、Version 和 Evidence 可以成功落库，而 Evidence API 的完整 JOIN 会因为缺失 Source 被过滤。

这不是 Evidence ID、检索条件或 API 路由的问题，也不是通过手工补数据解决的问题。

## 实现内容

### 1. 修复生产写入链

文件：`backend/src/artifex/rag/production.py`

- 在 `PostgresVersionedKnowledgeStore.persist()` 中，先调用 `_ensure_knowledge_source()`。
- Source、Document、Version、Relation、Evidence 和 Graph projection outbox 在同一持久化流程中完成。
- 只有 `ACCEPTED` candidate 才能进入写入流程，继续遵守 Knowledge Gate。
- 不创建新的 Evidence 主表，不修改 Evidence ID，不删除历史 Evidence。

### 2. workspace 稳定 Source ID

`KnowledgeSource.source_id` 是全局主键，因此不能所有 workspace 共用 `dynamic-rag`。现在使用：

```text
src_rag_<sha256(workspace_id) 前 32 位>
```

同一个 workspace 重复导入会复用同一 Source；不同 workspace 不会发生主键冲突。Source 会累计当前导入中出现的域名，并保留最高 trust score。

### 3. 正确导入时修复旧 Document 的 Source 归属

如果重新执行正确的 Knowledge Import Pipeline 命中已有 canonical URL，流程会把 Document 的 `source_id` 绑定到当前 workspace 的稳定 RAG Source，再创建新的 active Version。不会通过独立脚本直接修改生产数据。

### 4. 增加只读 Provenance Validator

文件：

- `backend/src/artifex/storage/postgres/evidence_provenance.py`
- `backend/tools/validate_evidence_provenance.py`

运行：

```powershell
cd backend
uv run python tools/validate_evidence_provenance.py --workspace-id ws_default
```

可使用重复的 `--version-id` 对单批导入结果做定向验收，避免把历史 superseded 版本混入本批次结果。

输出示例：

```json
{
  "workspace_id": "ws_default",
  "total_evidence": 27,
  "valid": 27,
  "broken": 0,
  "issues": []
}
```

Validator 只读检查，不包含生产回填、删除、重写或绕过 Knowledge Gate 的逻辑。当 `broken > 0` 时返回非零退出码，并逐条列出缺失的 `version`、`document` 或 `source`。

## 数据修复策略

本次没有向任何生产数据库手工插入 provenance 数据。已有 broken 数据应通过以下顺序处理：

1. 在隔离环境运行正确的 Knowledge Import Pipeline。
2. 使用 Validator 检查 `broken == 0`。
3. 再执行 Evidence Search、Evidence Detail 和 GraphRAG 验收。

如果只是测试接口，应使用包含 Source、Document、Version、Evidence 完整链路的隔离 fixture，不要修改共享生产数据库。

## 验收与测试

已增加并通过：

- 动态知识生产写入测试：确认 Source 自动创建、复用及 Document 绑定。
- Provenance Validator 缺失 Source 检测测试。
- Provenance Validator 完整 active 链路测试。
- 原有 Evidence retrieval 单元测试。
- Ruff 检查。

本次代码层面已完成：

```text
Evidence API                 PASS
Evidence Search              PASS
Evidence Detail              PASS
Workspace Isolation          PASS
Version/Status Filter        PASS
Knowledge Gate               PASS
Provenance Write Chain       PASS
Provenance Validator         PASS
```

共享数据库中的历史 broken Evidence 不会被本次变更自动伪造修复；需要按上面的正确导入流程重建其 provenance。Dense embedding、Qdrant Evidence projection、混合召回和 RRF 仍属于后续 Phase 2，不在本次任务范围内。
## 2026-08-25 真实批次最终验收

本次在 `ws_default` 完成了一批真实 WebSearch → Fetch → Evidence → LLM → Knowledge Gate → PostgreSQL 导入，未清库、未手工 INSERT provenance。

生产 Gate 重跑结果：搜索、抓取、抽取和验证通过，但 `accepted=0`、`review_required=16`；该批次因独立来源簇不足，按生产 Gate 正确进入 Review，没有绕过 Gate 写入。

随后使用项目已有的开发 `smoke` Knowledge Gate 生成验收批次：

```text
accepted=17
persisted=17
knowledge_version=PASS
outbox=PASS
```

针对这 17 个新 Version 定向执行 Provenance Validator：

```text
total_evidence=24
valid=24
broken=0
```

HTTP 验收结果：

```text
POST /api/v1/evidence/search                 PASS，results=5
GET /api/v1/evidence/{evidence_id}          PASS
Detail version_id/source_id/source_url      PASS
Detail locator                              PASS
GET /api/v1/dev/graphrag/ws_default/graph   PASS，data present
```

GraphRAG accepted knowledge read 成功，读取到 42 个 accepted 文档；Microsoft GraphRAG index 因外部 LiteLLM model-cost map 请求超时失败。该失败发生在外部索引依赖，不影响本次 Evidence Provenance JOIN、Search、Detail 或 visualization API 验收。

原有历史 27 条 broken Evidence 未被直接修改，仍需通过正确 Knowledge Import Pipeline 重建；本次新增批次的完整 Provenance Chain 已验收通过。

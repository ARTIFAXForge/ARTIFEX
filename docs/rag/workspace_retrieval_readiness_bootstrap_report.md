# ARTIFEX Workspace Retrieval Readiness + Bootstrap 工作报告

> 状态边界：下列 `51/24` Evidence、collection 名称、延迟和检索指标是 2026-08-27 当次
> `ws_default` 实测快照，不是会自动更新的当前监控值。代码能力可以按当前主线引用；数据库数量和
> benchmark 数字只能带日期引用，若用于正式提交需在锁定环境重新运行 readiness 与评测。

> 2026-08-26 更新：在线 Graph readiness 现由 ARTIFEX PostgreSQL/Qdrant/Neo4j
> retrieval-only 链路判定，不再以 Microsoft GraphRAG artifacts 或 Local Search
> 作为上线前提。默认 bootstrap 不调用 completion model；只有显式传入
> `--with-microsoft-index` 才构建 Microsoft 离线索引。下文较早的 Microsoft
> GraphRAG readiness 记录保留为历史实验结果。

## 2026-08-27 RAG 检索强化与实测

本轮完成 embedding 熔断/本地 provider、readiness、Outbox 增量 Qdrant、
中英 sparse、去重/多样化和受控图路径。测试使用本地
`intfloat/e5-large-v2`（MPS、1024 维、E5 query/passage 前缀），写入独立
collection `artifex_evidence_local_e5_1024`，没有覆盖原远程 embedding 索引。

真实 `ws_default` readiness：PostgreSQL Evidence `51` 行，其中当前有效
provenance `24` 行；Qdrant `24/24`，missing/orphan/stale 均为空，dense 与
hybrid 均 ready。一次确定性 Outbox 重投影事件处理结果为 `processed`，
`attempt_count=1`、`retry_count=0`、`last_error=null`。

`evidence_eval_v2.jsonl` 共 20 条查询，由 10 个检索意图的英文与中文配对组成，
因此中英分组可比较，但不能当作 20 个独立业务意图。最终结果如下：

| 方案 | R@5 | R@10 | MRR | nDCG@10 | P@5 | Top-5 重复率 | 文档数 | 域名数 | 平均延迟 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| sparse raw | 0.9042 | 0.9042 | 0.975 | 0.9181 | 0.51 | 0.36 | 4.05 | 2.25 | 1289.9 ms |
| sparse + policy | 0.9167 | 0.9167 | 0.975 | 0.9265 | 0.52 | 0 | 3.0 | 2.7 | 1291.0 ms |
| dense only | 0.6583 | 0.7583 | 0.6588 | 0.6599 | 0.37 | 0.29 | 3.75 | 2.4 | 993.3 ms |
| hybrid + policy | 0.9167 | 0.9167 | 0.975 | 0.9221 | 0.52 | 0 | 4.2 | 3.6 | 2897.4 ms |

hybrid 使用 sparse:dense=`3:1`、sparse anchor=`5`，policy 读取 anchor 后的最终
rank，避免重新打乱权威 sparse 前缀。移除一次重复 PostgreSQL hydration 后，
hybrid-policy 平均延迟由 `4613.5 ms` 降到 `2897.4 ms`（约 `37.2%`），质量
指标不变。当前本地 E5 的 dense-only 中文 R@5 为 `0.6083`，所以 dense 只作为
受控补充，不应替代中文 sparse。

真实 retrieval-only GraphRAG 查询返回 Evidence/Entity/Relation/Provenance 各
`6` 条，图结果经 PostgreSQL 当前证据校验；`answer=null`、
`completion_llm_used=false`、`embedding_model_used=true`。

## 1. 任务范围

本次修补没有重新设计 Phase 7，也没有修改 `RuleQueryRouter`、`RetrievalOrchestrator` 或 `RetrievalBundle`。目标是补齐 Retrieval Data Plane 的诊断和幂等准备能力：

```text
Workspace
  -> Structured SQL Ready
  -> Evidence Ready
  -> GraphRAG Ready
  -> Unified Retrieval 返回真实数据
```

## 2. 现有实现复用清单

| 数据平面 | 复用实现 |
|---|---|
| SQL | Phase 7 `SQLRetriever` 及现有 Job/JobVersion 查询 |
| Evidence PostgreSQL / Sparse | `EvidenceRetrievalRepository`、现有 workspace/version/status 过滤和 FTS/ILIKE fallback |
| Qdrant | `EvidenceVectorProjectionBuilder`、`validate_evidence_vector_index`、既有 `artifex_evidence` collection、`EmbeddingProvider` |
| GraphRAG source | `KnowledgeStoreRepository`、`DynamicKnowledgeProjectionProvider` |
| GraphRAG workspace/index | `GraphRAGWorkspace`、`GraphRAGIndexer`、`GraphRAGExporter`、现有 Microsoft GraphRAG adapter |
| Graph search | `GraphRAGRetriever` |
| Telemetry | 继续使用现有 `RetrievalTelemetry`；本次未新增 telemetry 系统 |

没有复制 ingestion、WebSearch、Knowledge Gate、embedding 或 GraphRAG indexing pipeline。

## 3. 新增文件

- `backend/src/artifex/rag/workspace_retrieval_readiness.py`
  - `WorkspaceRetrievalReadinessService`
  - `WorkspaceRetrievalBootstrapService`
  - SQL/Evidence/Graph readiness data model
  - 明确的 bootstrap failure code
- `backend/tools/check_workspace_retrieval.py`
  - 检查指定 workspace 的 SQL、Evidence、Sparse、Qdrant、GraphRAG 状态
- `backend/tools/bootstrap_workspace_retrieval.py`
  - 只复用现有投影和 GraphRAG index pipeline
  - 幂等执行，缺少 source data 时只报告，不生成业务数据
- `backend/tests/unit/test_workspace_retrieval_readiness.py`
  - readiness、source missing、projection/index 调用、幂等、Graph artifact 检查
- 本工作报告

没有新增数据库表、字段或 Alembic migration。

## 4. Readiness 判定

### SQL

执行现有参数化 `SQLRetriever` count 查询，验证数据库连接、workspace scope 和结构化查询链路。

### Evidence

按以下顺序诊断：

1. PostgreSQL Evidence 总数
2. active version/document/source provenance 数量
3. Sparse smoke query
4. Qdrant projection 一致性：`missing`、`orphan`、`stale`
5. Dense smoke query
6. Hybrid readiness

PostgreSQL 没有 Evidence 时返回 `empty`，不会自动生成 Evidence。

### GraphRAG

检查：

- workspace directory
- `input/documents.jsonl`
- `output/entities.parquet`
- `output/relationships.parquet`
- `output/text_units.parquet`
- local search smoke

Graph version filter 继续报告 `version_filter_supported=false`，没有伪造版本隔离能力。

## 5. 真实 workspace 验证

目标 workspace：`ws-fxo2fd6qbswl21ej`

### BEFORE

| 项目 | 实际结果 |
|---|---|
| SQL | `ready`，查询链路正常；published job count 为 0 |
| PostgreSQL Evidence | `0` |
| Valid Evidence | `0` |
| Sparse | `ready`，查询可执行但没有匹配结果 |
| Qdrant expected/projected | `0 / 0` |
| Dense / Hybrid | `false / false` |
| Graph workspace | 不存在 |
| Graph input/index/search | `false / false / false` |
| Overall | `partial` |

### Bootstrap

Bootstrap 执行结果：

- `evidence_source_data_missing`：跳过 Evidence projection
- `graph_source_data_missing`：跳过 GraphRAG index
- PostgreSQL Truth 未被修改
- 未创建伪造 Qdrant points
- 未创建空 GraphRAG 业务索引

### AFTER

状态与 BEFORE 一致，符合“没有 validated source data 时不得自动制造业务数据”的要求。当前 workspace 需要先通过既有 ingestion/extraction/Knowledge Gate 流程产生 validated Evidence/Graph source data，之后再运行 bootstrap。

## 6. 幂等与失败处理

已覆盖：

- 已全部 ready 时返回 `already_ready`
- Evidence source data 缺失时不调用 projector
- Graph source data 缺失时不调用 indexer
- Qdrant projection 缺失/过期时才调用 projector
- Graph workspace/index 未 ready 且 source data 存在时才调用 indexer
- projection/index failure 保留明确错误，不统一吞成 500
- workspace path 使用安全 ID 和根目录边界检查

## 7. 验证记录

### 本地 focused checks

```text
Ruff: passed
Readiness/Phase 7 unit tests: passed
```

### 既有回归

```text
56 passed
```

覆盖 Evidence retrieval、GraphRAG phase one、Graph service/projection、Neo4j graph、PostgreSQL、Phase 7 unified retrieval。

### 真实服务检查

使用 SelectorEventLoop 启动方式访问远程 PostgreSQL、Neo4j、Qdrant 和 LLM 配置，readiness CLI 和 bootstrap CLI 均执行完成。

## 8. 已知限制

- 当前 workspace 没有 validated PostgreSQL Evidence，因此 Evidence/Qdrant/Hybrid 无法变成 `ready`。
- 当前 workspace 没有 GraphRAG source data，因此不能安全创建 GraphRAG workspace/index。
- GraphRAG 当前不支持 Knowledge Version filter；readiness 仅报告该限制。
- 本次没有新增内部 HTTP API，使用显式 CLI，避免扩大认证和 API surface。

## 9. 最终状态

```text
SQL       READY
Evidence  NOT_READY / EMPTY
Graph     NOT_READY / MISSING
Overall   PARTIAL
```

这是当前真实数据状态，不是测试造数结果。后续应先完成既有 validated knowledge 生产，再执行：

```powershell
python tools/bootstrap_workspace_retrieval.py --workspace ws-fxo2fd6qbswl21ej
python tools/check_workspace_retrieval.py --workspace ws-fxo2fd6qbswl21ej
```

然后重新执行 Phase 7 single/dual/triple HTTP E2E。
# Latest live bootstrap update (2026-08-25)

The real command was rerun against `ws_default` after the initial readiness
implementation:

```powershell
.venv\Scripts\python.exe tools\bootstrap_workspace_retrieval.py --workspace ws_default
```

The first run exposed two runtime compatibility issues, both fixed in the
GraphRAG adapter:

1. `Settings` loads `.env`, while the vendor adapter reads process environment
   variables directly. The adapter now bridges `ARTIFEX_LLM_*`, embedding, and
   `QWEN_STRUCTURED_*` values for the current process without persisting or
   logging secrets.
2. The project virtual environment contained `graphrag.exe`, but its Scripts
   directory was not on `PATH` for direct script execution. The adapter now
   falls back to the executable beside `sys.executable`.

The real index then ran for about 394 seconds and processed the existing 42
document inputs (progress reached 42/43). Evidence remained ready: 51
PostgreSQL rows, 24 valid rows, and Qdrant 24/24. The GraphRAG vendor process
ultimately exited with code 1 after an upstream model rate-limit event and
LiteLLM/Pydantic response-serialization warnings. `text_units` was produced,
but `entities.parquet` and `relationships.parquet` were not complete, so the
readiness result correctly remains `partial` and no false-ready state is
reported.

This is now an external model-provider throughput/response-compatibility
limitation, not a missing ARTIFEX configuration or missing GraphRAG CLI.

## 2026-08-25 continuation acceptance record

The requested continuation was executed against the real `ws_default` workspace.

### BEFORE readiness

- SQL: `ready`; published job count `0`.
- Evidence: `ready`; PostgreSQL total `51`, valid `24`.
- Sparse: ready, `15` matches.
- Qdrant: projected `24`, expected `24`, missing/orphan/stale all empty.
- Dense: ready, `5` matches; Hybrid: ready.
- Graph source/input: ready, `42` documents.
- Graph workspace: exists; index/search: not ready.
- Overall: `partial`.

### Bootstrap execution

The existing `WorkspaceRetrievalBootstrapService` and `GraphRAGIndexer` were
used. Evidence projection was skipped because the existing 24 valid Evidence
rows already matched 24 Qdrant points. GraphRAG indexing ran against the
existing validated source and reached the extraction stage, but the vendor
process exited with code 1. The live log records upstream rate limiting and
LiteLLM/Pydantic response-shape warnings. No new knowledge, Evidence rows,
embeddings, database tables, or alternate index pipeline were created.

### AFTER readiness

The result remained unchanged at `partial`: `text_units` was available, while
`entities.parquet` and `relationships.parquet` were incomplete/missing from
the validated artifact set; local Graph search was therefore not accepted.

### Verification

Focused regression tests passed, covering workspace readiness/bootstrap,
Unified Retrieval, Evidence/Qdrant, GraphRAG, graph projection/service,
Neo4j, and PostgreSQL tests. Ruff and `git diff --check` passed.

The full backend pytest suite was also executed. It completed with failures in
existing agent API/runtime, contract/OpenAPI, migration-head, extraction
fixture, permissions, job-quality, application lifespan, and web-search tests.
Those failures are outside the changed retrieval/GraphRAG files; the focused
retrieval and GraphRAG regression set remained green.

### Final acceptance status

`PARTIAL / BLOCKED BY EXTERNAL PROVIDER`

Phase 7 single/dual/triple live E2E was intentionally not run because the
required SQL + Evidence + Graph readiness gate is not green. Graph version
filter support remains explicitly `false`; no version isolation was faked.

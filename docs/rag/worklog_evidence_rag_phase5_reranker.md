# ARTIFEX Evidence RAG Phase 5 工作说明

> 历史 Phase 5 快照：本文的“HTTP 尚未执行”后续已由
> `docs/rag/worklog_phase5_reranker_http_e2e_acceptance.md` 取代。后续真实 HTTP 验收的结论仍是
> `PARTIAL/FAIL`：CPU 下 20 候选 Cross-Encoder 可超过 30 秒并触发 fallback，不得包装为
> Phase 5 生产 PASS。当前 RAG 实测快照见 `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。

## 1. 范围与当前结论

本阶段在现有 `Sparse/Dense -> RRF -> PostgreSQL Hydration -> Evidence Policy` 链路上增加 Cross-Encoder Reranker。没有重做召回、RRF、Qdrant、GraphRAG 或 Evidence 数据模型。

当前结论：**代码与离线测试完成，Phase 5 暂不标记 PASS**。真实 `BAAI/bge-reranker-v2-m3` 模型运行、真实 HTTP E2E、在线评测和 latency 对比仍需在具备模型文件及 PostgreSQL/Qdrant 服务的环境执行。

2026-08-25 已补做真实模型与真实数据评测；HTTP 服务仍因外部依赖健康检查失败而未完成，因此本结论仍保持不变。

## 2. 修改文件

- `backend/pyproject.toml`：增加 `FlagEmbedding>=1.3.5,<2`。
- `backend/uv.lock`：锁定 `flagembedding 1.4.2` 及其运行依赖。
- `backend/src/artifex/rag/reranker.py`：新增 `RerankerProvider`、`RerankDocument`、`RerankResult`、`BGERerankerProvider` 和 `EvidenceReranker`。
- `backend/src/artifex/rag/hybrid_retrieval.py`：补充 `rrf_rank` 与 rerank score 字段。
- `backend/src/artifex/rag/evidence_policy.py`：拆出 reranker 前的 hard filter；Policy 优先使用 `rerank_score`，否则使用 RRF 分数归一化结果。
- `backend/src/artifex/core/settings.py`：增加 reranker feature flag、模型、候选数、输出数、batch、FP16、timeout 与最终 TopK 配置。
- `backend/src/artifex/ioc/provider.py`：以 APP 生命周期提供 BGE provider，以 REQUEST 生命周期提供 `EvidenceReranker`。
- `backend/src/artifex/api/routers/evidence.py`：接入 `RRF -> hard filter -> reranker -> policy`，失败时回退 RRF + Policy，并输出 degraded 标记。
- `backend/src/artifex/api/schemas/evidence.py`、`contracts/api/openapi.yaml`：增加 `rrf_rank`、`rerank_raw_score`、`rerank_rank`、`rerank_score`、`final_rank`。
- `backend/tests/unit/test_evidence_reranker.py`：新增 batch、语义排序、异常 fallback、空候选测试。
- `backend/tests/unit/test_config.py`：更新依赖锁检查，保留 OCR 使用 ONNX Runtime 的约束，同时允许 Phase 5 的 Torch/Transformers 运行依赖存在。

## 3. Provider 与模型

业务层只依赖：

```python
RerankerProvider.rerank(
    query: str,
    documents: list[RerankDocument],
    top_k: int,
) -> list[RerankResult]
```

实际实现使用：

```text
FlagEmbedding.FlagReranker
BAAI/bge-reranker-v2-m3
```

Provider 是 APP 级单例，模型懒加载一次并复用；根据 CUDA 可用性自动选择 FP16，否则使用 CPU 精度。模型加载失败不会阻止应用启动。

输入文本只包含 entity/relation subject、source title 和 evidence text，不包含 UUID、workspace、version、timestamp、locator 或内部状态。

## 4. 配置

当前默认配置（环境变量前缀为 `ARTIFEX_`）：

```text
ARTIFEX_EVIDENCE_RERANK_ENABLED=false
ARTIFEX_EVIDENCE_RERANK_PROVIDER=bge
ARTIFEX_EVIDENCE_RERANK_MODEL=BAAI/bge-reranker-v2-m3
ARTIFEX_EVIDENCE_RERANK_CANDIDATE_K=20
ARTIFEX_EVIDENCE_RERANK_OUTPUT_K=10
ARTIFEX_EVIDENCE_FINAL_TOP_K=8
ARTIFEX_EVIDENCE_RERANK_BATCH_SIZE=20
ARTIFEX_EVIDENCE_RERANK_USE_FP16=true
ARTIFEX_EVIDENCE_RERANK_TIMEOUT_MS=3000
```

关闭 flag 时不调用 Provider；开启后超时、模型加载失败、推理异常或无效返回均回退到 RRF 候选并继续执行 Policy。

## 5. API retrieval metadata

`POST /api/v1/evidence/search` 保持不变。开启 reranker 后，每条结果可携带：

```json
{
  "sparse_rank": 2,
  "dense_rank": 1,
  "rrf_rank": 1,
  "rrf_score": 0.0323,
  "rerank_raw_score": null,
  "rerank_rank": 1,
  "rerank_score": 0.91,
  "final_rank": 1
}
```

`rerank_score` 目标范围为 `0..1`；`policy_score` 继续由 Evidence Policy 负责最终质量评分。上述数值为响应形状示例，非本次真实模型运行结果。

## 6. 验证结果

已完成：

- Ruff：通过，涉及 reranker、Hybrid、Policy、API、IOC、配置和测试文件。
- 单元/契约测试：`155 passed`。
- 其中新增及 Evidence 回归测试：`17 passed`。
- OpenAPI 静态契约测试：通过。
- 无数据库迁移；未修改 PostgreSQL Truth、Qdrant collection、Embedding 逻辑或 GraphRAG。

未完成：

- 真实 BGE smoke test、真实 PostgreSQL/Qdrant 评测和 Phase 5 Recall/MRR/Precision@5 Eval 已完成。
- 真实 Evidence HTTP E2E 尚未完成；当前 API 启动被 PostgreSQL、Qdrant、Neo4j 和 LLM 健康检查阻断。
- 当前 CPU 环境的 reranker latency 过高，尚未完成 GPU 环境对比。
- 全量 `test_main.py` 中仍有仓库既有的 generated OpenAPI route inventory mismatch（额外 dev evidence/SSO 路由），不是本阶段字段契约失败。

## 8. 真实模型与真实数据结果

真实模型加载命令成功：

```text
model: BAAI/bge-reranker-v2-m3
device: CPU
load: about 1.76 s (standalone smoke)
Chinese relevance score: 0.9959508496889732
Chinese unrelated score: 0.00001905054484362765
```

真实 PostgreSQL/Qdrant/Embedding 评测使用 10 条 Query，结果文件为 `exports/artifex_evidence_eval_v1_phase5_real.json`：

| 模式 | Recall@5 | Recall@10 | MRR | Precision@5 | Reranker latency | Total latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Hybrid RRF + Policy OFF | 0.8750 | 0.8750 | 0.9000 | 0.5000 | - | 4.13 s |
| Hybrid RRF + Policy ON | 0.8417 | 0.8417 | 0.9000 | 0.4800 | - | 4.13 s |
| Hybrid + Reranker + Policy | 0.8833 | 0.8833 | 1.0000 | 0.4800 | 53.46 s | 57.59 s |

Reranker 10/10 条 Query 均 `rerank_degraded=false`、`rerank_failed=false`。本次评测临时使用 120 秒 timeout，仅用于获得真实排序指标；`.env` 中的生产 timeout 仍为 3000ms。

HTTP E2E 启动失败原因：当前机器无法访问配置的 PostgreSQL `82.156.80.251:5432`，同时 Qdrant、Neo4j 和 LLM 健康检查也失败；API lifespan 因 `PostgreSQL is unavailable` 主动退出。因此未虚报 HTTP 200、source URL、version、locator/detail API 结果。

真实结果说明：Reranker 提升了 MRR，但 Precision@5 没有提升，且 CPU 延迟不可接受。建议在 GPU 环境重新评测；在当前 CPU 环境保持 `ARTIFEX_EVIDENCE_RERANK_ENABLED=false` 或将其视为自动 fallback 能力。

## 7. 后续验收命令

在具备网络/模型缓存及 PostgreSQL、Qdrant、Embedding 服务的环境执行：

```powershell
$env:ARTIFEX_EVIDENCE_RERANK_ENABLED="true"
uv sync --dev
uv run python -c "from FlagEmbedding import FlagReranker; FlagReranker('BAAI/bge-reranker-v2-m3', use_fp16=False)"
uv run pytest tests/unit/test_evidence_reranker.py tests/unit/test_evidence_retrieval.py
```

随后执行真实 hybrid HTTP E2E、Phase 3 query set 的 OFF/OFF、OFF/ON、ON/ON 对比，以及 Sparse/Dense/RRF/Reranker/Policy/Total latency 记录。完成这些证据后，才可将本阶段标记为 `Phase 5 PASS`。

# ARTIFEX IQS Search Precision 工作记录

日期：2026-08-23
分支：`feature/rag-new`

> 历史分支快照：本文的 IQS 结果、阈值、计数和 E2E 只属于当时分支与环境。
> 不得把文中“当前”解释为 2026-08-28 主线实时状态。

## 任务边界

按任务文档完成两项最小能力：IQS 返回后的 SearchHit Embedding Rerank，以及 Fetch 后进入 Dynamic Knowledge Extraction 前的正文 Chunk Relevance Gate。没有替换 IQS，也没有引入 Search Agent、LLM Reranker、CrossEncoder、数据库 Schema 改造或新的 Claim/Knowledge Gate。

## 修改内容

- `backend/src/artifex/rag/websearch/relevance.py`：复用现有 EmbeddingProvider，批量计算 task text 与 `title + snippet` 的 cosine similarity，按分数降序排序。
- `backend/src/artifex/rag/websearch/document_gate.py`：实现轻量文字分块、chunk embedding 相似度、最大 chunk 分数 Gate 和 Top-N chunk 选择。
- `backend/src/artifex/rag/websearch/core.py`：增加 feature flags、阈值、Fetch Top-K；将 Rerank 接入 SearchOrchestrator，并记录 Search Precision 统计和每个候选的判定日志。
- `backend/src/artifex/rag/discovery.py`：在现有 Fetch → Extraction 边界接入 Document Gate；通过后只将 Top relevant chunks 交给现有 extractor。
- `backend/src/artifex/rag/contracts.py`：增加 Rerank、Fetch、Document Gate 计数指标。
- `backend/.env.example`：补充六个可配置项。
- `backend/tests/unit/test_search_precision_gate.py`：覆盖排序、相关正文通过和低相关正文拒绝。

## 配置

```text
WEB_SEARCH_LOCAL_RERANK_ENABLED=true
WEB_SEARCH_RERANK_MIN_SCORE=0.45
WEB_SEARCH_FETCH_TOP_K=5
DOCUMENT_RELEVANCE_GATE_ENABLED=true
DOCUMENT_RELEVANCE_MIN_SCORE=0.50
DOCUMENT_RELEVANT_CHUNKS_TOP_K=3
```

关闭任一 flag 时保留原有流程；没有注入 Embedding Provider 时也保留原有兼容路径。Embedding 调用异常会进入 `SEARCH_RERANK_FAILED` 或 `DOCUMENT_RELEVANCE_FAILED` 可观测错误。

## 验证记录

- `uv run ruff check ...`：PASS。
- 聚焦测试：`22 passed`，PASS，包含新测试和既有 WebSearch/Knowledge Discovery 测试。
- 真实 IQS Precision@5 对比：本轮未执行，因此不能声称 `real IQS precision evaluation PASS`。现有真实 E2E 报告显示此前存在 LinkedIn 451/999 和抽取失败，且当前环境未提供可确认的 IQS 与 Embedding 运行凭据；需要在真实服务环境执行 3~5 个任务并人工标注 baseline/reranked Top5 后再校准阈值。

## 尚未解决

真实 Precision@5、Fetch 数量变化、Document Gate reject 数量和 Extraction 实际进入文档数量尚未获得新的可比基线；这些属于真实服务评估，不由本地单元测试替代。

## 2026-08-23 真实 E2E 执行结果

已运行 `backend/tools/real_websearch_dynamic_knowledge_e2e.py`，并补充 E2E 工具将现有 Embedding Provider 注入 `KnowledgeDiscoveryService`。

- IQS：3 次真实 provider call，10 个原始 SearchHit，去重后 5 个。
- Rerank：未完成，`rerank_accepted=0`；错误为 `EmbeddingError`。
- Fetch：成功 2 个，失败 3 个（包含 HTTP 451/403/999）。
- Document Gate：2 个已抓取文档均因 EmbeddingError 未完成 Gate，不是有效 reject。
- Extraction：未实际进入，`candidate_count=0`。
- 根因：`ARTIFEX_EMBEDDING_BASE_URL` 指向的 `127.0.0.1:18001` 无法连接。

因此本次 E2E 证明 IQS 真实链路可调用，但没有产生可用于比较的 `IQS Precision@5` 与 `Reranked Precision@5`。启动 Embedding 服务后需要再次运行，并人工标注原始 Top5 与 Reranked Top5。

## 2026-08-23 真实 E2E 重跑结果

使用更新后的 `qwen3.7-text-embedding` 配置再次执行：

- IQS：3 次调用，10 个原始结果，去重后 5 个。
- Rerank：`rerank_accepted=0`，`fetch_selected=5`，仍为 `EmbeddingError`。
- Fetch：成功 3 个，失败 2 个。
- Document Gate：0 个 accepted、0 个 rejected；3 个成功抓取文档均在 Gate embedding 调用处失败。
- Extraction / Validation：FAIL，未获得可比较的 Precision 或知识产出结果。

结论：本次重跑仍未验证新模型效果。当前 `ARTIFEX_EMBEDDING_BASE_URL=http://127.0.0.1:18001/v1` 不可用；需要启动对应兼容服务，或提供 `qwen3.7-text-embedding` 所属服务商的 OpenAI-compatible Base URL 后再重跑。

## 2026-08-23 真实 E2E（删除 AutoDL 地址后）

- IQS：3 次调用，11 个原始结果，去重后 5 个。
- Fetch：成功 4 个，失败 1 个。
- Rerank：`rerank_accepted=0`、`fetch_selected=5`，Embedding 请求失败。
- Document Gate：0 个 accepted、0 个 rejected；4 个文档均在 Embedding 调用处失败。
- Extraction / Validation：FAIL。
- 直接请求当前默认 API 地址 `https://api.siliconflow.cn/v1/embeddings` 返回 `401 Unauthorized`。

结论：当前 API Key 未被该 Base URL 接受，尚未产生可比较的 Reranked Precision@5。需要配置该 Key 对应服务商的兼容 Base URL，或使用该服务商签发的 Key 后再执行 E2E。

## 2026-08-23 真实 E2E（阿里云 DashScope 配置）

- IQS：3 次调用，10 个原始结果，去重后 5 个。
- Fetch：5 个全部成功。
- Rerank：`rerank_accepted=0`、`fetch_selected=5`，EmbeddingError。
- Document Gate：0 个 accepted、0 个 rejected；5 个文档均在 Embedding 调用处失败。
- Extraction / Validation：FAIL。
- 直接请求 `https://dashscope.aliyuncs.com/compatible-mode/v1/embeddings` 使用当前模型返回 `400 InvalidParameter: Required body invalid`。

结论：当前 `Qwen3-Embedding-0.6B` 与该阿里云兼容接口的请求不匹配，尚未产生可比较的 Precision@5。CSV 中提供了业务空间专属兼容地址；如继续使用该 API Key，应改用该 Workspace 专属 Base URL，并按百炼支持的模型名（如 `text-embedding-v4`）验证。

## 2026-08-23 真实 E2E（Workspace 专属地址 + text-embedding-v4）

- 配置：`https://ws-fxo2fd6qbswl21ej.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`，模型 `text-embedding-v4`，维度 1024。
- IQS：3 次调用，10 个原始结果，去重后 5 个。
- Rerank：成功，`rerank_accepted=7`；`fetch_selected=5`。
- Fetch：5 个全部成功。
- Document Gate：4 个通过，0 个明确 reject；1 个文档因 EmbeddingError 处理失败。
- Extraction：PASS。
- Validation：PASS。
- 其余错误：1 个单文档 Gate EmbeddingError，未阻断主流程。

结论：Workspace 专属地址和 `text-embedding-v4` 已成功打通真实 Rerank → Fetch → Document Gate → Extraction → Validation 链路。本次没有人工标注 IQS 原始 Top5，因此仍不能声称真实 Precision@5 数值提升；但功能链路已从 EmbeddingError 阻塞恢复为可运行状态。

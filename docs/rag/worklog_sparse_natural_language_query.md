# ARTIFEX Evidence RAG Phase 1：Sparse Natural Language Query 修复说明

> 历史 Sparse 修复快照：本文保留当次查询归一化和四模式评测证据；后续中英
> sparse、dense、hybrid、policy 和多样化已继续演进。当前指标见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。

## 范围

本次只修复 Sparse Query Construction。Dense、Qdrant、EmbeddingProvider、RRF、Evidence Retrieval Policy、Knowledge Gate、Evidence Truth、provenance schema、migration 和 Eval Gold 均未修改。

## 实现

- 新增 `artifex.rag.sparse_query.SparseQueryNormalizer`，使用 `re`、`unicodedata` 和固定的小型停用短语/技术词集合。
- 对 Sparse 输入执行 NFKC、空白归一化、英文技术词/多词技术短语/中文技术短语提取，并拆分 primary terms 与 context terms。
- primary terms 至少命中一个才进入候选；context terms 只用于轻量排序，不会单独制造候选。
- 用参数化的 `websearch_to_tsquery` OR 检索替代完整自然语言 Query 的 AND-like `plainto_tsquery`。
- 中文技术短语通过 token-level `ILIKE` fallback 参与匹配。
- `Document.title`、Evidence text、Source name、Source URL 参与逐词匹配，title primary match 权重最高。
- `EvidenceRow.sparse_score` 传递真实 Sparse score；Hybrid 保留该 score，API Sparse 响应暴露 `sparse_score`。
- 对 `检索增强`/`检索增强生成` → `RAG`、`向量数据库` → `Vector Database`、`模型微调` → `微调` 提供 deterministic alias，不修改原始 Query；Dense/Hybrid 仍接收原始自然语言 Query。
- Sparse 排序使用 `sparse_score DESC, evidence_id ASC`，不使用 confidence 作为 tie-breaker。

## 测试与真实回归

单元测试：

```text
pytest tests/unit/test_sparse_query.py tests/unit/test_evidence_retrieval.py
13 passed
ruff check 相关 Sparse/Hybrid/API/测试文件
通过
```

使用未修改的 `artifex_evidence_eval_v1.json`、`ws_default` 和 Top5 进行只读 PostgreSQL 回归：

| Query | 返回数 | 命中 Ground Truth |
|---|---:|---:|
| Q01 Python | 5 | 4 |
| Q02 LlamaIndex | 5 | 2 |
| Q03 AutoGen | 5 | 2 |
| Q04 Semantic Kernel | 5 | 2 |
| Q05 RAG + 向量数据库 | 5 | 2 |
| Q06 LangChain / LangGraph | 5 | 5 |
| Q07 检索增强语义 Query | 5 | 4 |
| Q08 部署/工程化 | 5 | 3 |
| Q09 模型微调 | 5 | 2 |
| Q10 Agent 技术 | 5 | 2 |

修复前 10 条自然语言 Query 全部返回 0 条；修复后 10 条均返回 5 条。

## 四模式评估结果

使用原始 `artifex_evidence_eval_v1.json` 重跑完成，当时结果文件记为
`exports/artifex_evidence_eval_v1_result_after_sparse_fix.json`；该 JSON 未随当前仓库保留，
本 Markdown 不能替代原始结果做机器复算。

| Run | Recall@5 | MRR | Avg Confidence@5 |
|---|---:|---:|---:|
| sparse | 1.000 | 0.950 | 0.817852 |
| dense | 0.715 | 0.500 | 0.848514 |
| hybrid_policy_off | 0.975 | 0.950 | 0.823772 |
| hybrid_policy_on | 0.942 | 0.950 | 0.829160 |

Sparse 已从修复前的 Recall@5=0、MRR=0 恢复到 1.000/0.950。Policy On 相比 Policy Off 的平均 Confidence@5 从 0.823772 提升到 0.829160，MRR 保持不变；Recall@5 下降约 0.033，未出现大幅系统性下降，但 Q05/Q06 等 Query 仍需后续针对 Policy candidate window 继续观察。

## 评估边界

Sparse 召回恢复不等于 Sparse 必须超过 Dense。最终四模式 Recall@5/MRR 需使用原始评估文件重新运行并记录；不得修改 Query、relevant IDs、Dense model、RRF k 或 Policy weights。

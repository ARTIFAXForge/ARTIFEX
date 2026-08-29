# ARTIFEX Evidence RAG Phase 3-4 Mini Eval v1 工作说明

> 历史 Mini Eval v1 快照：下文 10 Query、Gold Evidence ID 和指标只适用于当时
> `evidence_eval_v1`。当前评测集、数据就绪状态和检索实测见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`，不得将 v1 数字写成当前准确率。

## 1. 文档要求与执行范围

附件 `artifex_evidence_eval_v1.json` 是评估数据集与指标规范，不是运行时业务规则。执行范围包括：读取 `ws_default` 的 10 条 Query，分别运行 `sparse`、`dense`、`hybrid_policy_off`、`hybrid_policy_on`，计算 TopK=5 的 Recall、MRR、Confidence、Source Trust 和 Freshness，并保存逐 Query 结果。

不在本次范围内：修改 Gold Evidence、修改 Knowledge Gate、修复数据库历史 broken Evidence、伪造缺失评估数据，或为了提高分数调整运行时权重。

## 2. 实现内容

- 新增 `backend/tools/evaluate_evidence_rag.py`。
- 复用现有 PostgreSQL Sparse、Qdrant Dense、`HybridEvidenceRetriever` 和 `EvidenceRetrievalPolicy`，不新增检索后端或数据迁移。
- Hybrid 评估先取得最多 20 个 RRF candidates，再分别截取 policy off 的 RRF Top5 与 policy on 的 Policy Top5。
- 输出每个 Query 的返回 Evidence IDs、Recall@5、MRR 及三项平均质量指标，并生成 JSON 结果文件。
- Windows 下显式使用 `SelectorEventLoop`，避免 psycopg async 与 ProactorEventLoop 不兼容。

## 3. 评估结果

当时结果文件记为 `exports/artifex_evidence_eval_v1_result.json`，但该 JSON 未随当前仓库保留；
本 Markdown 不能替代原始结果做机器复算。

| Run | Recall@5 | MRR | Avg Confidence@5 | Avg Source Trust@5 | Avg Freshness@5 |
|---|---:|---:|---:|---:|---:|
| sparse | 0.000 | 0.000 | 0.000000 | 0.000000 | 0.000000 |
| dense | 0.715 | 0.500 | 0.848514 | 0.650000 | 1.000000 |
| hybrid_policy_off | 0.715 | 0.500 | 0.848514 | 0.650000 | 1.000000 |
| hybrid_policy_on | 0.715 | 0.500 | 0.848514 | 0.650000 | 1.000000 |

结论：`hybrid_policy_on` 相比 `hybrid_policy_off` 的 10 条 Query Top5 完全一致，因此 Recall@5/MRR 没有下降，也没有在当前数据上产生可观察的质量提升。该结果不是失败证据：附件明确说明当前 24 条 Evidence 的 Source Trust 均为 0.65、时间窗口高度集中、Version 均为 active，数据不足以区分 Source Trust、Freshness 和 Version 排序效果。

Sparse 为 0 的结果已原样记录，未修改 Query 或 Gold 标签以人为提高 baseline；这表明当前自然语言 Query 与 PostgreSQL sparse 查询的匹配能力需要单独分析，不应归因于 Phase 4 Policy。

## 4. 验证记录

```text
python tools/evaluate_evidence_rag.py \
  --dataset D:\C_new_download\artifex_evidence_eval_v1.json \
  --output ..\exports\artifex_evidence_eval_v1_result.json
```

- 真实 PostgreSQL/Qdrant/Embedding 评估：10/10 Query 完成。
- 评估工具 Ruff：通过。
- 输出 JSON：可由 Python `json.loads` 读取，包含 10 条 Query 结果。
- 运行期间仅执行只读检索；没有写入 PostgreSQL、Qdrant 或修改 Gold 数据。

## 5. 后续建议

若要验证 Policy 的质量提升，需要补充具有不同 confidence、source trust、published/fetched 时间和 version preference 的评估样本；当前数据只能证明 Policy 没有改变这组 Query 的相关性排序。

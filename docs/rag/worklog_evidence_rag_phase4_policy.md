# Evidence RAG Phase 4：Evidence Retrieval Policy 开发工作记录

> 历史 Phase 4 实施快照：本文保留 Policy 首次交付边界和当次测试；后续
> Reranker、可观测性、Unified Retrieval 和检索强化已进入其他阶段。当前实测见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。

## 范围与边界

本阶段在 Phase 3 `HybridEvidenceRetriever` 完成 PostgreSQL hydration 后增加独立的 `EvidenceRetrievalPolicy`。Policy 只负责已找到 Evidence 的校验、归一化、排序和 TopK，不重新执行 FTS、Qdrant、Embedding 或 Knowledge Gate，也不修改 Evidence/Knowledge Truth，不新增数据库迁移。

## 已完成

- 新增 `EvidencePolicySettings`，支持 `ARTIFEX_EVIDENCE_POLICY_*` 环境变量、权重范围校验和总权重不超过 1。
- 新增 hard filter：workspace、active version/document/source、provenance ID 一致性；低 confidence、低 trust、较旧证据和低 RRF 只参与 soft ranking。
- 新增 RRF candidate-set min-max normalization、confidence/source/freshness/version score 与 V1 加权 policy score。
- freshness 按 published → fetched → created 取时间，缺失时使用可配置 neutral score 0.70；version 当前数据模型只暴露 active 状态，因此合法版本使用 1.0。
- Hybrid API 接入 Policy，响应增加 `policy_score` 和 `retrieval.policy` explainability metadata；Policy 异常 fallback 到原 RRF 顺序并标记 `policy_degraded`。
- 接入 OpenTelemetry `evidence.policy` span（若 provider 可用），记录候选数量、过滤数量、返回数量和 enabled 状态；不记录原文或 query。
- 新增 Policy 单元测试，覆盖排序、降权不丢弃、hard filter、稳定排序、配置拒绝和 disabled flag。

## 验证记录

执行结果：

```text
uv run pytest tests/unit/test_evidence_policy.py tests/unit/test_evidence_retrieval.py
uv run pytest tests/unit/test_contracts.py tests/unit/test_main.py
uv run ruff check src tests tools
git diff --check
```

- `test_evidence_policy.py` + `test_evidence_retrieval.py`：13 passed。
- `ruff check`（本阶段变更文件）：通过。
- `test_contracts.py` + `test_main.py`：121 passed，1 failed；失败为既有 OpenAPI 路由清单与当前 checkout 额外注册路由不一致，不是本阶段 Policy 断言失败。
- `git diff --check`：通过（仅有 Git 的换行格式提示）。

尚未执行的真实 Qdrant/PostgreSQL、5–10 条 Query Recall@5/MRR 对照和 live OpenTelemetry collector 验证，需要对应服务与评估语料；本阶段没有新增 migration，因此无 migration round-trip。

## 未实现（按方案明确排除）

Reranker、Query Router、Agent、GraphRAG 路由、LLM Judge、Debug UI、新向量库、新 Policy Service 和新的数据库表/迁移。

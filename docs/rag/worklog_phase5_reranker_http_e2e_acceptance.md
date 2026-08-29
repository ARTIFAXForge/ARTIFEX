# ARTIFEX Phase 5 Reranker 真实 HTTP E2E 验收说明

> 历史运行快照：本文的 `PARTIAL/FAIL`、超时、降级数和延迟只属于当次
> CPU/20 候选/30 秒配置与 10 Query 数据。它能证明 fallback 合约和当时性能瓶颈，
> 不能自动外推为当前服务可用性或检索准确率。现行 readiness/检索快照见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。

## 1. 验收范围

本轮按照 Phase 5 Reranker 验收要求，对已经运行的 `8000` 后端执行真实 HTTP Hybrid Retrieval 验收。未修改 Sparse、Dense、RRF、Policy、Reranker 实现或验收参数。

- API：`POST /api/v1/evidence/search`
- Workspace：`ws_default`
- Retrieval mode：`hybrid`
- Top K：5
- 数据集：`backend/evals/evidence/evidence_eval_v1.jsonl`
- Query 数量：10（Q01–Q10）
- Reranker：`BAAI/bge-reranker-v2-m3`
- 运行设备：CPU
- 生效超时：30,000 ms

## 2. 运行环境证据

8000 服务健康检查：PASS。

```text
GET /api/v1/health -> 200
GET /api/v1/health/dependencies -> 200
PostgreSQL -> ok
Qdrant -> ok
Neo4j -> ok
LLM -> ok
```

服务日志确认本次进程完成 BGE READY：

```text
2026-08-25 18:09:23 event=evidence_reranker_ready
model=BAAI/bge-reranker-v2-m3
device=cpu
fp16_effective=false
load_ms=9320
warmup_ms=28240
timeout_ms=30000
max_length=256
query_max_length=128
```

## 3. 单 Query Smoke

Python Query 真实 HTTP：PASS。

- HTTP：200
- results：5
- `degraded_mode`：null
- `rerank_failed`：false
- `rerank_degraded`：false
- 返回结果包含 `rerank_rank` 和 `rerank_score`
- 日志：`event=evidence_reranker_inference_completed`
- 20 candidates inference：17,357 ms

Q07、Q08 在完整评测中的运行结果见下节；本轮未开启 debug API，因此服务未提供完整 candidate window，不能对当前 Q07/Q08 做“候选生成还是 BGE 排序”二分结论。

## 4. 10 Query HTTP 结果

当时结果文件记为 `exports/artifex_evidence_eval_v1_phase5_http.json`，但它未随当前仓库保留；
本 Markdown 不能替代原始 JSON 做机器复算。

| Query | HTTP | 结果数 | 总耗时 | Reranker 状态 |
| --- | ---: | ---: | ---: | --- |
| Q01 | 200 | 5 | 23,376 ms | PASS |
| Q02 | 200 | 5 | 25,186 ms | PASS |
| Q03 | 200 | 5 | 24,224 ms | PASS |
| Q04 | 200 | 5 | 26,547 ms | PASS |
| Q05 | 200 | 5 | 28,058 ms | PASS |
| Q06 | 200 | 5 | 34,727 ms | FAIL，timeout + degraded |
| Q07 | 200 | 5 | 35,199 ms | FAIL，timeout + degraded |
| Q08 | 200 | 5 | 34,359 ms | FAIL，timeout + degraded |
| Q09 | 200 | 5 | 33,756 ms | FAIL，timeout + degraded |
| Q10 | 200 | 5 | 35,129 ms | FAIL，timeout + degraded |

HTTP 汇总：

```text
HTTP 200：10/10
Reranker failure count：5
Reranker degraded count：5
Recall@5：0.7917
Recall@10：0.7917
MRR：0.8333
Precision@5：0.4400
Average Confidence@5：0.8284
P50 total latency：30,907 ms
P95 total latency：35,167.5 ms
```

Q06–Q10 的服务日志均为同一类失败：

```text
event=evidence_reranker_failed
candidate_count=20
timeout_ms=30000
exception_type=TimeoutError
exception_message=evidence reranker timed out after 30000ms
```

## 5. A/B 基线状态

要求中的 A 组（Hybrid + Policy，Reranker OFF）本轮未能通过第二个隔离 HTTP 进程取得。尝试在 8001 启动 Reranker OFF 服务时，服务启动健康检查报告 PostgreSQL、Qdrant、Neo4j 不可用并退出；该隔离进程没有进入 HTTP Evaluation，因此不能把它当作 A 组结果。

仓库已有的历史直连基线文件为 `exports/phase5_live_baseline_after_model.json`，其中 `hybrid_policy_on` 的历史指标为 Recall@5 0.8417、MRR 0.9000；它不是本轮同一时刻的 HTTP OFF 对照，故仅作参考，不能替代 A/B 同批验收。

## 6. 结论

```text
Backend 8000：PASS
PostgreSQL：PASS
Qdrant：PASS
BGE Ready：PASS
Device：cpu
CUDA Available：false

Python Query：PASS
Q07：FAIL（30s timeout，fallback）
Q08：FAIL（30s timeout，fallback）
rerank_score：PASS（成功 Query 中存在）
rerank_rank：PASS（成功 Query 中存在）
degraded：YES（Q06–Q10）

Fallback Contract：PASS（HTTP 未变为 500，保留结果并标记 degraded）
Phase 5 Reranker：PARTIAL
CPU Production Performance：NOT RECOMMENDED
HTTP E2E：FAIL
```

根因不是模型未加载：BGE READY、短 Query 推理均成功。当前根因是 CPU 对 20 条候选的真实 Cross-Encoder 推理耗时接近或超过 30 秒，长 Query/长 Evidence 触发 timeout，随后进入 fallback。按照任务要求，本轮不调大 timeout、不调小 candidate window、不修改模型或 Ground Truth；下一步应由人工确认性能目标与验收策略后再决定修复或参数调整。

## 7. 执行命令

```powershell
cd D:\888\ARTIFEX\backend
\.venv\Scripts\python.exe tools\evaluate_evidence_http_phase5.py `
  --base-url http://127.0.0.1:8000 `
  --label hybrid_reranker_policy_on `
  --output ..\exports\artifex_evidence_eval_v1_phase5_http.json
```

## 8. 变更与验证记录

- 新增 HTTP 验收工具：`backend/tools/evaluate_evidence_http_phase5.py`
- 新增结果：`exports/artifex_evidence_eval_v1_phase5_http.json`
- 新增本文档
- 未提交代码、未修改 Reranker 参数、未修改 Ground Truth
- 8001 OFF 基线尝试失败原因：隔离进程启动依赖检查失败；全量 A/B 对照仍未完成
- `git diff --check`：PASS

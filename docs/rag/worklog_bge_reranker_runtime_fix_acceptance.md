# BGE Reranker 真实运行态修复与验收工作说明

> 历史中间验收：本文完成 BGE provider 独立运行诊断，但当时真实 HTTP Hybrid
> 仍待重启。后续已执行 HTTP 评测，结论为部分查询在 CPU/20 候选/30 秒下超时并降级，
> 见 `docs/rag/worklog_phase5_reranker_http_e2e_acceptance.md`。因此下文“待复验”是时序中间状态。

## 任务范围

本次只处理 `BAAI/bge-reranker-v2-m3` 在真实 Hybrid Retrieval 中持续 `rerank_failed` 的运行态问题，不改 Sparse、Dense、RRF、PostgreSQL、Qdrant、Neo4j、GraphRAG 或 Debug API 安全模型。

## 根因证据

独立诊断脚本：`backend/tools/diagnose_evidence_reranker.py`。

真实本地环境结果：

```text
Python             3.12.11
FlagEmbedding      1.4.2
torch              2.13.0+cpu
CUDA available     false
CUDA device count 0
effective device   cpu
fp16 effective     false
model load         约 1.7~3.0s
warmup             约 5.5~12.6s
```

短 passage、20 candidates：

```text
first inference   1515ms
second inference  1505ms
```

长 passage（每条 10000 字符，token budget=256）即使做 token 截断后：

```text
3 candidates      约 2949ms
20 candidates     约 25000~25881ms
```

因此旧配置 `3000ms` 同时覆盖 lazy model load 和线上推理时，必然出现 timeout/fallback。长 Evidence 还会显著增加 CPU Cross Encoder 推理成本。

## 已完成代码改动

- BGE provider 增加 `auto/cpu/cuda/cuda:0` device 配置，并记录实际 device、CUDA 可用性、FP16 requested/effective、load latency、warmup latency。
- 模型 load 不再被在线 `rerank timeout` 取消；在线 timeout 只包围 inference。
- 增加真实 startup warmup：加载模型并执行一次 score，输出 `INITIALIZING/READY/FAILED` 状态日志。
- 增加 `evidence.rerank` telemetry 属性：candidate count、query length、passage length、device、FP16、timeout、success、degraded、exception type。
- Reranker 失败使用 `logger.exception` 记录 provider 原始异常、request 相关上下文、设备、候选数和耗时，不再只输出 `rerank_failed`。
- 使用底层 tokenizer 对 query/passage 做 token 级截断，默认 passage 512 tokens、query 256 tokens；本地验收配置使用 256/128。
- 新增独立诊断脚本，覆盖 3-pair、20-pair 首次和第二次 inference。
- `.env` 本地验收配置调整为：

```env
ARTIFEX_EVIDENCE_RERANK_DEVICE=auto
ARTIFEX_EVIDENCE_RERANK_MAX_LENGTH=256
ARTIFEX_EVIDENCE_RERANK_QUERY_MAX_LENGTH=128
ARTIFEX_EVIDENCE_RERANK_TIMEOUT_MS=30000
```

## 验证结果

- `tests/unit/test_evidence_reranker.py`：4/4 PASS。
- 独立 BGE Runtime Diagnostic：模型加载、warmup、3-pair、20-pair 两次 inference 均 PASS，score/rank 均存在。
- 旧 8000 服务仍返回 `rerank_degraded,rerank_failed`，因为它是旧进程，尚未重新加载本次代码和 `.env`。
- 尝试启动独立 8002 HTTP 实例时，直接 uvicorn 启动器使用 Windows ProactorEventLoop，导致 psycopg 报 `Psycopg cannot use the 'ProactorEventLoop'`，应用未进入 HTTP 验收阶段；这属于启动器/事件循环环境问题，不是 BGE provider 根因。
- 现有 8000 服务此前的 PostgreSQL、Neo4j、Qdrant、LLM health check 均通过；独立脚本/实例的 PostgreSQL 失败不能与 Reranker failure 混为一谈。

## 当前验收结论

```text
BGE model runtime       PASS（独立真实 provider）
Device diagnosis        PASS（确认 CPU）
Warmup                  PASS（独立诊断）
20-pair inference       PASS（30s timeout 下）
Rerank score/rank       PASS（独立诊断）
真实 HTTP Hybrid        待重启后复验
10 Query HTTP Eval      待单 Query HTTP PASS 后复验
Phase 6 overall         NOT PASS YET
```

## 下一步验收

1. 使用项目现有兼容 Windows SelectorEventLoop 的启动方式重启 8000 后端，使本次代码和 `.env` 生效。
2. 先请求 `Python` Hybrid 单 Query，确认 `degraded_mode=null`、`rerank_rank` 和 `rerank_score` 存在。
3. 确认日志包含 `event=evidence_reranker_ready` 和 `event=evidence_reranker_inference_completed`。
4. 再运行固定 10 Query HTTP Eval，分别保存 RRF baseline 与 RRF+BGE 结果，记录 Recall@5/10、MRR、P@5、P50/P95、failure/degraded count。

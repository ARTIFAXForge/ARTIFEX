# ARTIFEX Smoke Knowledge Gate 测试报告

> 历史测试说明：本文记录一次 smoke profile 实现和受外部 LLM 连接阻断的运行，不代表当前
> GraphRAG/Evidence RAG 的整体可用性；也不能把随后其他链路的成功反写成这次 E2E 已通过。

## 1. 结论

已按《ARTIFEX Smoke Knowledge Gate 测试方案》实现独立的 Knowledge Gate smoke profile，并完成静态检查和单元测试。

本次真实 smoke E2E 已成功启用 smoke profile 并打印安全告警，但由于当前执行环境的 LLM HTTP 请求返回 `APIConnectionError`，流程停在任务理解阶段，没有进入真实 Knowledge Gate、PostgreSQL、GraphRAG 或可视化验收。因此本报告结论是：

> Smoke profile 实现和配置边界通过；真实全链路本次受外部 LLM 连接阻断，不能宣称 E2E 通过。

## 2. 实现内容

- 新增 `KnowledgeGateProfile`：`production`、`smoke`。
- 默认 profile 始终为 `production`。
- 只有显式设置 `ARTIFEX_KNOWLEDGE_GATE_PROFILE=smoke` 才会启用 smoke。
- production 阈值保持：`minimum_evidence_count=3`、`minimum_independent_source_clusters=2`。
- smoke 仅放宽两个阈值：`1`、`1`；Evidence 非空、Claim-Evidence 绑定、基础 schema 校验、workspace 隔离和 rejected 状态约束仍保留。
- smoke 启用时打印：

  ```text
  KNOWLEDGE_GATE_PROFILE=SMOKE
  WARNING: Smoke knowledge gate is enabled.
  This mode is intended for development/testing only.
  ```

- Accepted candidate metadata 和 KnowledgeDocument metadata 会记录 `gate_profile`，没有新增数据库 migration。
- 动态知识 E2E 报告包含 `gate_profile` 以及 accepted/review/rejected 计数。
- 失败时脚本返回退出码 `1`，避免“阶段失败但终端显示 0”的误判。

## 3. 验证结果

### 单元测试

执行：

```powershell
$env:UV_CACHE_DIR = "D:\888\ARTIFEX\.uv-cache"
uv run pytest tests/unit/test_knowledge_gate_profile.py tests/unit/test_dynamic_rag_pipeline.py -q
```

结果：`8 passed`。

Ruff 检查通过。

### 真实 Smoke E2E

执行环境显式设置了：

```text
ARTIFEX_KNOWLEDGE_GATE_PROFILE=smoke
```

终端已确认输出 smoke 警告，但实际阶段结果为：

```text
TASK_UNDERSTANDING: FAIL
SEARCH_PLANNING: NOT_REACHED
EVIDENCE: NOT_REACHED
KNOWLEDGE_GATE: NOT_REACHED
POSTGRES_PERSISTENCE: NOT_REACHED
```

错误：`APIConnectionError`。因此本次没有写入新的 smoke accepted knowledge，也没有执行 GraphRAG Projection 或 Index。

## 4. 后续执行条件

先确保 job LLM endpoint 可由当前 Python HTTP 客户端访问，再重新执行：

```powershell
Set-Location D:\888\ARTIFEX\backend
$env:UV_CACHE_DIR = "D:\888\ARTIFEX\.uv-cache"
$env:ARTIFEX_KNOWLEDGE_GATE_PROFILE = "smoke"
uv run python -u tools/real_websearch_dynamic_knowledge_e2e.py
```

只有报告同时满足以下条件，才继续 GraphRAG：

```text
gate_profile=smoke
accepted_count > 0
POSTGRES_PERSISTENCE=PASS
KNOWLEDGE_VERSION=PASS
OUTBOX=PASS
```

随后执行 GraphRAG Projection、Microsoft GraphRAG 3.1.1 Index、Local Search，并打开 `/app/graphrag` 完成节点/关系和 Evidence 回溯验收。

## 5. 恢复生产配置

Smoke 测试结束后必须恢复：

```powershell
$env:ARTIFEX_KNOWLEDGE_GATE_PROFILE = "production"
```

Smoke accepted knowledge 仅用于验证集成链路，不代表生产知识质量通过。

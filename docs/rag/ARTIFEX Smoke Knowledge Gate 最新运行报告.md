# ARTIFEX Smoke Knowledge Gate 历史运行报告

> 文件名保留历史兼容，但本文已经不是“最新状态”。该次运行停在外部 DeepSeek 连接；后续 RAG
> readiness 和本地 Embedding 实测已经单独完成，见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。下文失败事实仅属于当次 smoke run。

## 结论

本次运行已修复 PostgreSQL 持久化接口缺失问题。`KnowledgeStoreRepository` 已补充 `add_entity()`，相关代码检查和单元测试通过。

该次真实 E2E 被外部 DeepSeek HTTP 连接阻断，因此当时尚未完成网页搜索、Knowledge Gate、PostgreSQL 写入和 GraphRAG 后续阶段。

## 本次修复

- 修复 Windows Psycopg 异步模式与 Proactor 事件循环不兼容问题。
- 修复 `KnowledgeStoreRepository` 缺少 `add_entity()` 导致的持久化异常。
- 增强 LLM 失败报告，保留底层连接错误信息。
- 修正知识发现单元测试，使其显式使用 Smoke Gate 配置。

## 验证结果

```text
Ruff: passed
相关单元测试: 20 passed
Python compile: passed
```

此前真实运行暴露的错误：

```text
'KnowledgeStoreRepository' object has no attribute 'add_entity'
```

该错误已修复。

## 当次真实 E2E 状态

运行配置：

```text
ARTIFEX_KNOWLEDGE_GATE_PROFILE=smoke
```

当次运行结果：

```text
TASK_UNDERSTANDING: FAIL
SEARCH_PLANNING: NOT_REACHED
IQS_SEARCH: NOT_REACHED
FETCH: NOT_REACHED
EVIDENCE: NOT_REACHED
LLM_EXTRACTION: NOT_REACHED
VALIDATION: NOT_REACHED
KNOWLEDGE_GATE: NOT_REACHED
POSTGRES_PERSISTENCE: NOT_REACHED
KNOWLEDGE_VERSION: NOT_REACHED
OUTBOX: NOT_REACHED
```

当次错误：

```text
APIConnectionError: Connection error.
```

本机检测到 `api.deepseek.com` 无法建立 HTTPS 连接，因此这是外部 LLM 网络、代理、Endpoint 或凭据问题，不是当前 PostgreSQL 持久化代码问题。

## 报告文件

- `real_websearch_dynamic_knowledge_e2e.md`
- `real_websearch_dynamic_knowledge_e2e.json`

## 重新运行命令

```powershell
Set-Location D:\888\ARTIFEX\backend
$env:UV_CACHE_DIR = "D:\888\ARTIFEX\.uv-cache"
$env:ARTIFEX_KNOWLEDGE_GATE_PROFILE = "smoke"
uv run python -u tools\real_websearch_dynamic_knowledge_e2e.py
```

LLM Endpoint 恢复可访问后，流程才会继续进入 Search、Evidence、Knowledge Gate、PostgreSQL 和 Outbox 阶段。

# ARTIFEX GraphRAG Community Reports 切换 qwen3.7-plus 任务说明

> 历史任务书：本文记录 Microsoft GraphRAG `create_community_reports` 的一次修复目标，
> 不是当前上线状态。后续 structured-output 适配与受外部 Provider 限速的实测见
> `docs/rag/worklog_graphrag_qwen_structured_output_fix.md` 和
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。当前在线 Graph 路径为
> PostgreSQL/Qdrant/Neo4j retrieval-only，Microsoft GraphRAG Index/Local Search 是显式离线运维能力，
> 不是在线 readiness 必要条件。

## 1. 任务目标

修复 ARTIFEX 当前 GraphRAG Index 在 `create_community_reports` 阶段的真实 E2E 阻塞问题。

本次只将 `community_reports` Workflow 切换到阿里云百炼 OpenAI-compatible API 的 `qwen3.7-plus`，并验证其对 GraphRAG 原生 `CommunityReportResponse` JSON Schema 的支持。

成功标准：

```text
现有 Dynamic Knowledge / PostgreSQL / GraphRAG Projection 保持不变
extract_graph 继续使用现有稳定模型
summarize_descriptions 继续使用现有稳定模型
community_reports 使用 qwen3.7-plus
CommunityReportResponse Structured Output Smoke Test 通过
GraphRAG Index exit_code = 0
GraphRAG Local Search = PASS
```

## 2. 已确认的根因

当前输入链路已经完成：

```text
Dynamic Knowledge
  -> GraphRAG Projection
  -> Text Units
  -> Extract Graph
  -> Summarize Descriptions
  -> Cluster Graph
  -> Create Community Reports
  -> FAIL
```

当前失败不是 JSON 文本无法解析，而是结构化响应不满足 GraphRAG 原生 Schema：

```text
litellm.JSONSchemaValidationError
CommunityReportResponse.findings validation failed
finalize_community_reports -> KeyError: community
GraphRAG Index exit_code = 1
```

典型异常响应的 `findings` 内容被破坏，出现空对象及非法字符串片段；`rating: 7.5` 和 Markdown 包裹不是根因。

当前实际 GraphRAG 版本和配置必须以 checkout 与运行时 workspace 为准，不得直接套用其他版本的 YAML。

## 3. 范围与非目标

### 允许修改

- GraphRAG workspace 配置生成逻辑。
- GraphRAG completion model 配置。
- `.env.example` 或配置说明中的非敏感变量名。
- `community_reports` 路由配置。
- Structured Output Smoke Test 工具及测试。
- GraphRAG E2E 报告中与本任务直接相关的统计字段。

### 明确禁止

- 不重构 GraphRAG。
- 不升级或降级 `graphrag`、`litellm`。
- 不修改 PostgreSQL、Dynamic Knowledge、Evidence、Knowledge Gate 或 Projection。
- 不删除或清空现有 GraphRAG cache、workspace、artifacts。
- 不把所有 GraphRAG Workflow 都切换到 `qwen3.7-plus`。
- 不修改 GraphRAG 原生 `CommunityReportResponse` Schema。
- 不加入 `json_repair`、正则修复、静默过滤非法 `findings` 或默认填充字段。
- 不把 API key 写入源码、`settings.yaml`、测试报告、日志或 Git。

## 4. 目标模型与路由

目标模型：

```text
model = qwen3.7-plus
```

目标调用链：

```text
GraphRAG
  -> LiteLLM
  -> Alibaba Cloud Model Studio OpenAI-compatible API
  -> qwen3.7-plus
  -> JSON Schema Structured Output
  -> CommunityReportResponse
```

环境变量要求：

```env
QWEN_STRUCTURED_MODEL=qwen3.7-plus
QWEN_STRUCTURED_BASE_URL=<Alibaba Cloud Model Studio OpenAI-compatible endpoint>
QWEN_STRUCTURED_API_KEY=<local only>
```

如果项目已经有正确的 `DASHSCOPE_API_KEY`，优先复用它，不要为同一个密钥创建重复变量。所有真实密钥只允许存在于本地 `.env`，不得写入文档或提交记录。

## 5. Model Routing 要求

需要在当前 GraphRAG 版本支持的配置结构中增加一个独立 completion model。不能假设其他版本的字段名称，必须先验证当前 `settings.yaml` 可以被已安装版本解析。

目标逻辑如下：

```yaml
completion_models:
  existing_qwen:
    # 当前已有稳定模型配置
    ...

  community_structured:
    type: litellm
    model_provider: openai
    model: ${QWEN_STRUCTURED_MODEL}
    api_key: ${QWEN_STRUCTURED_API_KEY}
    api_base: ${QWEN_STRUCTURED_BASE_URL}

extract_graph:
  completion_model_id: existing_qwen

summarize_descriptions:
  completion_model_id: existing_qwen

community_reports:
  completion_model_id: community_structured
```

上面是目标语义，不是要求盲目复制的固定 YAML。最终字段必须符合当前已安装 GraphRAG 版本。

必须确认：

- `existing_qwen` 仍可加载。
- `community_structured` 可加载。
- embedding model 仍可加载。
- `extract_graph` 解析到原有模型。
- `summarize_descriptions` 解析到原有模型。
- `community_reports` 解析到 `community_structured`。
- 不存在 unknown model、invalid provider、invalid field 或 missing env var。

## 6. Structured Output 要求

必须复用 GraphRAG 当前真实的 `CommunityReportResponse` Schema，不得手写一个简化 Schema。

目标响应结构至少必须满足：

```json
{
  "title": "string",
  "summary": "string",
  "rating": 7.5,
  "rating_explanation": "string",
  "findings": [
    {
      "summary": "string",
      "explanation": "string"
    }
  ]
}
```

请求必须保持 JSON Schema Structured Output 语义：

```json
{
  "response_format": {
    "type": "json_schema",
    "json_schema": {
      "name": "...",
      "strict": true,
      "schema": {}
    }
  }
}
```

不能将其降级为只有：

```json
{"type": "json_object"}
```

`temperature: 0` 可以作为稳定性设置，但不能替代 JSON Schema 约束。`enable_thinking: false` 只有在当前 GraphRAG/LiteLLM 调用链明确支持时才可尝试，不能凭猜测加入导致请求失败的参数。

## 7. Smoke Test 计划

正式运行 GraphRAG Index 前，先执行独立 Structured Output Smoke Test，不得用完整 Index 充当 API 连通性测试。

### 阶段一：1 次请求

验证：

- HTTP status = 200。
- model reachable = PASS。
- response non-empty = PASS。
- 无认证失败。
- 无 unsupported model。

### 阶段二：5 次请求

验证相同 schema 和真实请求参数在短样本上稳定。

### 阶段三：20 次请求

必须达到：

```text
20 / 20 JSON parse PASS
20 / 20 CommunityReportResponse validation PASS
20 / 20 findings is list PASS
20 / 20 findings[*] is object PASS
20 / 20 findings[*].summary PASS
20 / 20 findings[*].explanation PASS
JSONSchemaValidationError = 0
```

Smoke Test 必须记录但不得记录密钥：

```text
model
base_url host
HTTP status
latency
finish_reason
input tokens
output tokens
schema validation result
findings count
exception type
```

如出现 `length`，需要检查输出是否被截断；如 `finish_reason=stop` 仍然 Schema 失败，记录为 Structured Output Failure。

如果 Smoke Test 出现任意 `JSONSchemaValidationError`，先停止正式 Index，先定位请求参数、`response_format`、LiteLLM 传参及百炼响应。

## 8. Cache 与正式 Index

必须保留现有 cache 和 workspace：

```text
backend/runtime/graphrag/ws_default/cache
backend/runtime/graphrag/ws_default/output
backend/runtime/graphrag/ws_default/input
```

当前已知运行统计约为：

```text
requests = 385
cache_hits = 352
success = 353
failures = 32
```

预期行为：

```text
extract_graph 成功结果 -> cache hit
summarize_descriptions 成功结果 -> cache hit
community_reports 失败请求 -> 使用 qwen3.7-plus 重新生成
新成功 Community Reports -> 写入对应 cache namespace
```

必须检查 model instance、completion model ID 和 model name 的 cache namespace 关系，避免把 `qwen-max` 失败结果误当成 `qwen3.7-plus` 成功结果。不得人为改写已有 `extract_graph` 或 `summarize_descriptions` 的 model instance。

## 9. 正式 E2E 验收

Smoke Test 通过后，运行：

```powershell
cd D:\888\ARTIFEX\backend

uv run python -u tools\graphrag_full_e2e.py `
  --workspace ws_default `
  --query "哪些技能与 AI Agent Engineer 相关？" `
  --skip-discovery
```

正式验收必须记录：

- start time。
- finish time。
- process exit code。
- cache hits。
- LLM requests。
- LLM successes。
- LLM failures。
- Community Reports 生成数量。
- `JSONSchemaValidationError` 数量。
- `community_reports.parquet` 或当前版本对应 artifact 是否存在且有数据。
- Local Search 是否成功。
- answer 是否非空。
- 是否仍有 `KeyError: 'community'`。

成功标准：

```text
GRAPHRAG_INDEX_EXIT_CODE = 0
GRAPHRAG_INDEX = PASS
GRAPHRAG_LOCAL_SEARCH = PASS
JSONSchemaValidationError = 0
community report rows > 0
community 字段存在
title / summary / report content 字段存在
```

`GraphRAG Initial Index finished` 只表示进度任务结束，不得作为成功依据；最终以进程 `exit_code = 0` 和 E2E 报告 `status = PASS` 为准。

## 10. 交付物

完成后需要提供：

1. 配置变更文件清单。
2. Model Routing 最终值：
   - `extract_graph -> ...`
   - `summarize_descriptions -> ...`
   - `community_reports -> qwen3.7-plus`
   - `embedding -> ...`
3. Structured Output Smoke Test 报告。
4. GraphRAG Index E2E 报告。
5. Local Search E2E 结果。
6. Cache 复用统计。
7. Remaining Issues，并明确归类为 `MODEL`、`GATEWAY`、`LITELLM`、`GRAPHRAG`、`CACHE`、`CONFIG` 或 `NETWORK`。

## 11. 回滚条件

出现以下任一情况时，不得继续消耗完整 Index 请求，应停止并报告：

- Smoke Test `JSONSchemaValidationError > 0`。
- qwen3.7-plus 认证失败或模型不存在。
- 实际请求被降级为 `json_object`。
- `community_reports` 没有解析到独立模型。
- 现有 `extract_graph` 或 `summarize_descriptions` cache 被重建。
- API key 出现在源码、settings、日志、traceback 或报告。

回滚只能恢复 `community_reports` 的原有 model routing，不得删除 cache、workspace 或已有 artifacts。

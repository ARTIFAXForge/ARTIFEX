# GraphRAG / Qwen structured-output 兼容性修复工作文档

> 历史工作快照：本文的“当前结论”属于当次 Microsoft GraphRAG indexing 排障。
> 适配器后续已进入代码，但当次完整 index 仍受外部模型限速/响应兼容性阻断；
> 不得把定向测试通过写成完整 indexing PASS。当前在线检索已改为
> PostgreSQL/Qdrant/Neo4j retrieval-only，现行数据与 readiness 只见
> `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`。

## 1. 当前结论

本次 GraphRAG indexing 的主要缺陷已经定位：不是 \`qwen3.7-plus\` 模型选择错误，也不是 API Key 认证失败，而是 GraphRAG 发送的 structured-output 参数格式与当前 Qwen 兼容接口不一致。

当前链路为：

\`\`\`text
GraphRAG CommunityReportsExtractor
  -> response_format=CommunityReportResponse
  -> graphrag-llm / LiteLLM 转换为 Pydantic JSON Schema
  -> Qwen 兼容 endpoint
  -> 空响应
  -> LiteLLM JSONSchemaValidationError
\`\`\`

因此失败集中发生在 \`create_community_reports\` 阶段；前面的 \`extract_graph\` 已经完成，并不能证明整个 indexing 成功。

## 2. 运行基线

当前虚拟环境已确认的版本：

| 组件 | 版本 |
| --- | --- |
| \`graphrag\` | \`3.1.1\` |
| \`graphrag-llm\` | \`3.1.1\` |
| \`litellm\` | \`1.92.0\` |
| \`pydantic\` | \`2.13.4\` |
| \`pydantic-settings\` | \`2.15.0\` |

项目依赖已将 GraphRAG 固定在 \`3.1.1\`，因此当前问题不是 GraphRAG 低于兼容修复版本导致的旧版本问题。

当前模型分工：

\`\`\`ini
ARTIFEX_LLM_MODEL=deepseek-r1-distill-qwen-7b
QWEN_STRUCTURED_MODEL=qwen3.7-plus
\`\`\`

- 普通 GraphRAG completion 使用 \`deepseek-r1-distill-qwen-7b\`。
- Community report 的结构化输出使用 \`qwen3.7-plus\`。

## 3. 现象与证据

日志中已出现：

\`\`\`text
litellm.JSONSchemaValidationError: returned an invalid response=
No report found for community: ...
\`\`\`

同时：

1. \`extract_graph\` 已完成全部文档处理。
2. \`create_community_reports\` 在 community report 汇总阶段重试或停滞。
3. 终端显示 \`GraphRAG Initial Index finished\` 不等于全流程成功。
4. 成功必须同时满足进程退出码为 \`0\)、核心 parquet 存在、readiness 为 ready，并且 local search 能返回 \`answer\` 和 \`context\`。

## 4. 为什么当前配置仍然失败

当前配置包含：

\`\`\`yaml
call_args:
  extra_body:
    enable_thinking: false
\`\`\`

这只能关闭 thinking，不能把 GraphRAG 传入的 Pydantic response schema 改成 Qwen 所需的 JSON mode。

GraphRAG 的 community report 调用实际携带：

\`\`\`python
response_format=CommunityReportResponse
\`\`\`

这会被 \`graphrag-llm / LiteLLM\` 转换成完整 JSON Schema。当前 Qwen 兼容 endpoint 应使用：

\`\`\`json
{
  "response_format": {
    "type": "json_object"
  }
}
\`\`\`

Qwen JSON mode 还要求 prompt 明确要求 JSON 输出；GraphRAG 的 community report prompt 已包含 JSON 输出说明，因此主要缺口是请求参数映射。阿里云文档也要求 JSON mode 使用 \`response_format.type=json_object\`，并建议关闭 thinking：[Qwen Structured Output 文档](https://www.alibabacloud.com/help/en/model-studio/qwen-structured-output)。

## 5. 修复边界与实施方案

### 5.1 修复原则

- 只在 GraphRAG adapter / provider call boundary 处理 Qwen 特殊参数。
- 不修改业务层的 community report schema。
- 不 monkey patch 业务代码或全局 LiteLLM。
- 不删除 GraphRAG cache；修复后优先复用 cache。
- 不通过继续提高并发来掩盖 structured-output 兼容性问题。

### 5.2 Provider 参数映射

对 \`QWEN_STRUCTURED_MODEL\` 对应的 structured profile，在当前 adapter 或调用边界统一生成：

\`\`\`yaml
call_args:
  response_format:
    type: json_object
  extra_body:
    enable_thinking: false
\`\`\`

建议结构化报告调用使用 \`temperature: 0\`；\`max_tokens\` 按 endpoint 限制设置并先用小请求验证。

特别注意：仅在 \`call_args\` 中增加一个默认 JSON mode 开关可能不够。GraphRAG 在 completion 调用时显式传入的 \`response_format=CommunityReportResponse\` 可能覆盖 model config 中的同名参数。因此必须确认最终发给 LiteLLM 的请求确实是 \`type=json_object\)，而不是 Pydantic schema。若 \`graphrag-llm\` 没有 provider hook，应在现有 adapter 的调用边界做参数归一化，而不是改业务调用方。

### 5.3 限流配置

当前并发目标为 \`8\`，在 structured-output 修复完成前不再提高并发。

保留：

- 有界重试和指数退避。
- completion 与 embedding 分开设置 rate limit。
- RPM/TPM 使用 endpoint 实际配额以下的安全值。
- 429 重试不能无限等待，最终错误需保留原始响应和请求阶段。

限流只能解决上游 429，不能解决空响应导致的 \`JSONSchemaValidationError\`，两类问题必须分开判断。

## 6. 执行顺序

### 阶段 A：停止并保留现场

1. 若 indexing 仍卡在 community report 重试，先停止当前进程。
2. 不删除：

\`\`\`text
runtime/graphrag/ws_default/cache/extract_graph
runtime/graphrag/ws_default/cache/summarize_descriptions
\`\`\`

3. 保存本次 \`indexing-engine.log\`，用于区分修复前后的新增错误。

### 阶段 B：实施 adapter 修复

1. 在 Qwen structured provider 配置边界加入 JSON object mode。
2. 保留 \`enable_thinking: false\`。
3. 记录最终发送给 LiteLLM 的 \`response_format\` 类型。
4. 添加单元测试，覆盖 Qwen profile、普通 completion 隔离，以及显式 schema 被 provider 归一化的场景。

### 阶段 C：重新运行 indexing

\`\`\`powershell
cd D:\888\ARTIFEX\backend
$env:PYTHONPATH="src"
.venv\Scripts\python.exe tools\bootstrap_workspace_retrieval.py --workspace ws_default --with-microsoft-index
\`\`\`

必须等待进程正常退出，不能以进度条显示 \`finished\` 代替成功判断。

### 阶段 D：验证产物和 readiness

确认以下文件全部存在且可读：

\`\`\`text
runtime/graphrag/ws_default/output/entities.parquet
runtime/graphrag/ws_default/output/relationships.parquet
runtime/graphrag/ws_default/output/text_units.parquet
runtime/graphrag/ws_default/output/communities.parquet
runtime/graphrag/ws_default/output/community_reports.parquet
\`\`\`

执行：

\`\`\`powershell
.venv\Scripts\python.exe tools/check_workspace_retrieval.py --workspace ws_default
\`\`\`

目标：

\`\`\`yaml
overall: ready
Graph: READY
\`\`\`

然后通过项目实际的 \`GraphRAGRetriever\` / Settings 初始化路径执行一次 local search，必须返回非空 \`answer\` 和 \`context\`，且没有 \`GraphRAGArtifactValidationError\`、LiteLLM/Pydantic 错误、缺少 parquet 或未恢复的 429。

## 7. 日志和回归验收

\`\`\`powershell
Select-String runtime\graphrag\ws_default\logs\indexing-engine.log \`
  -Pattern "RateLimitError|JSONSchemaValidationError|ValidationError|Traceback|No report found" \`
  -CaseSensitive:$false
\`\`\`

验收标准：

- 不再出现新的 \`JSONSchemaValidationError\`。
- 不再出现 \`No report found for community\`。
- 没有未恢复的 429 或 traceback。
- 五个核心 parquet 全部生成。
- community artifacts 可被 readiness 检查识别。
- local search 返回 \`answer\` 和 \`context\`。
- cache 仍存在且可复用。

本地回归：

\`\`\`powershell
.venv\Scripts\python.exe -m pytest tests\unit\test_graphrag_phase_one.py -q
.venv\Scripts\ruff.exe check src\artifex\rag\graphrag tests\unit\test_graphrag_phase_one.py
\`\`\`

## 8. 独立风险：Qdrant dense readiness

此前出现过 \`DenseEvidenceUnavailable\` / \`dense_ready=false\`。这属于 Qdrant dense retrieval 或 embedding 侧的独立问题，不是本次 Qwen structured-output 缺陷的证据。

验收时分开记录：

1. GraphRAG 图和 community artifacts 是否 \`READY\`。
2. dense retrieval 是否可用。

即使 community report 修复成功，dense readiness 仍可能需要单独补充 embedding、Qdrant collection 或索引验证。

## 9. 回滚策略

如果 adapter 修复导致普通 completion 受影响：

1. 只回滚 Qwen structured profile 的参数映射。
2. 保留 cache 和日志。
3. 不删除 output，不执行全量清理。
4. 用最小 community report 请求复现，并保留最终请求参数继续修复 adapter 边界。

## 10. 完成定义

只有以下条件全部满足，才能宣布完成：

\`\`\`text
adapter 已将 Qwen structured request 映射为 JSON object mode
并发/限流配置仍有效
index 进程 exit code = 0
五个 GraphRAG parquet 存在
community reports 无缺失
readiness overall = ready
Graph = READY
local search 返回 answer + context
回归测试和 Ruff 通过
\`\`\`

当前状态：缺陷已定位，版本和调用链已确认；Qwen JSON object adapter 已实现并通过 focused test、Ruff 和配置加载验证。完整 indexing 尚未完成，原因是当前执行环境禁止连接外部 PostgreSQL/Qdrant/模型 endpoint；解除该环境限制后仍需执行完整 indexing 和上述验收流程。

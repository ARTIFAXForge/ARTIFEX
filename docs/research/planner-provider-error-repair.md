# PLANNER_PROVIDER_ERROR 排查与修复说明

> 历史事件边界：本文只解释 `run_id=agrun_1ac8b930fd404da8be3be0ad343e4e92`
> 当时的日志缺口和修复。它不表示 2026-08-28 当前 Provider 健康、Agent E2E 或部署状态；
> 当前运行时能力见 `docs/architecture/agent-runtime-spec.md`，服务可用性必须用新 Run 复验。

## 任务目标

针对 `run_id=agrun_1ac8b930fd404da8be3be0ad343e4e92`，沿 Agent Runtime → Planner → Provider Adapter → LLM Client 调用链定位最原始异常，并完善 Planner 的 Provider 错误诊断。

## 排查结论

### ROOT CAUSE

旧日志中没有目标 `run_id`、Planner 异常栈或 Provider 响应 body，因此无法对该历史 run 还原到具体的原始异常文本。

已有运行日志能确认：请求进入了 Agent session/run，实际 Provider 为 DeepSeek（`https://api.deepseek.com/chat/completions`），并收到 HTTP 200。旧实现没有在 Planner 捕获 `APIError` 时记录异常详情，所以最终只向事件流暴露了 `PLANNER_PROVIDER_ERROR`。

结合调用链，最可能的失败点不是网络连接或 HTTP 状态，而是 OpenAI-compatible SDK 在 HTTP 200 后解析 Provider 响应时抛出的 `APIResponseValidationError`，或者之后的结构化 JSON 校验失败。旧代码将前者归入通用 `PLANNER_PROVIDER_ERROR`，丢失了失败阶段和 Provider 原始摘要。

### FAILURE LAYER

```text
Agent Runtime
  -> AgentQueryGraph
    -> StructuredAgentTurnPlanner.plan
      -> OpenAICompatibleRuntime.run
        -> AsyncOpenAI.chat.completions.create
          -> Provider HTTP 200
          -> SDK response validation / structured-output validation
```

`APIResponseValidationError` 发生在 LLM Client 收到响应之后、Planner 生成 `PlannedTurn` 之前；它不是工具注册、Session checkpoint 或单上下文存储问题。

### ACTUAL PLANNER CONFIG

从现有运行日志确认的非敏感配置：

| 项目 | 值 |
|---|---|
| Provider endpoint | `https://api.deepseek.com/chat/completions` |
| Provider | DeepSeek / OpenAI-compatible |
| structured output | Planner 使用 JSON schema prompt；仅在运行时策略为 `json_object` 时发送 `response_format` |
| tools | Planner 将工具目录放入提示词，当前调用链没有把工具作为 OpenAI `tools` 参数直接发送 |
| API key | 从配置注入，未读取、未写日志 |

模型名、超时和完整请求参数由部署配置决定；修复后的错误日志会记录模型、脱敏 base URL、超时、请求能力、工具数量和结构化策略，但不会记录 API key、Authorization 或完整 prompt/body。

## 修复内容

1. 在 `AgentRunRequest → PlannerRequest` 透传 `request_id`，让 Planner 日志能和 HTTP 请求关联。
2. 在 `OpenAICompatibleRuntime` 暴露实际 `base_url` 与配置超时，并由 `create_llm_runtime` 传入。
3. Planner 捕获 `APIError` 时记录安全诊断：
   - `run_id`、`request_id`、失败阶段；
   - Provider、model、脱敏 base URL、timeout；
   - output strategy、request capabilities、工具数量、tool choice、response format；
   - HTTP status、异常类型、Provider code/type/param；
   - Provider request ID（异常字段或响应头中的 `x-request-id`/`request-id`）；
   - Provider body 中限定字段的摘要，最多 500 字符。
4. 对 `APIResponseValidationError` 返回专门的 `PLANNER_PROVIDER_RESPONSE_INVALID`，同时用 `raise ... from error` 保留最原始异常链。
5. 摘要仅保留 `message/error/code/type/param` 等安全字段，并对 Bearer token、`sk-...` 形式的密钥做脱敏和长度限制。

> 该错误模型参考了 `D:\824\caludecode\claw-code-main\rust\crates\api\src\error.rs`：Provider 错误保留 HTTP status、类型、消息、有限 body 和可重试属性，而不是只保留一个通用错误码。

## TESTS

已执行：

```text
uv run ruff check src/artifex/agent/planner.py src/artifex/llm/runtime.py \
  src/artifex/llm/model.py tests/unit/test_agent_planner.py tests/unit/test_llm_model.py
结果：All checks passed

uv run pytest tests/unit/test_agent_planner.py tests/unit/test_llm_model.py -q
结果：101 passed
```

新增/更新测试覆盖：

- `APIResponseValidationError` 映射为 `PLANNER_PROVIDER_RESPONSE_INVALID`；
- 日志包含 run/request/status 等诊断字段；
- 日志不泄露 Bearer token、API key；
- runtime 实际配置能够传递到 Provider boundary；
- 现有 Planner 与 LLM runtime 行为保持通过。

另外尝试执行 Agent runtime/query 回归集时，6 个既有 runtime 测试在 `_load_attempt_context` 读取测试 fake 返回的 tuple 时失败（`tuple` 没有 `message_type`）；失败位置与本次 Provider 诊断改动无关，Planner 与 LLM runtime 的目标测试仍全部通过。

## RESULT

修复后，新发生的 Provider 失败不再只能看到 `PLANNER_PROVIDER_ERROR`；可以根据 `stage`、异常类型、status、Provider request ID 和安全摘要继续定位。对于目标历史 run，由于原始日志未保存这些字段，无法事后补造具体 Provider body；应使用本分支重新触发同一请求，新的日志即可确认是响应协议解析失败、结构化输出校验失败还是实际 HTTP/API 错误。

本次修改位于分支 `feature/planner-provider-observability`。工作区原有的 `backend/uv.lock` 变更未修改、未纳入本任务判断。

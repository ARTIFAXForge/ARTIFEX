# ARTIFEX Agent 上下文压缩最终方案

## 1. 文档定位

- 状态：历史最终方案；会话消息上下文已部分实现，完整 Typed Prompt Projection 尚未实现
- 日期：2026-08-21
- 当前核对：2026-08-28，`origin/main@6ae554d`
- 适用范围：ARTIFEX Agent Planner 的模型输入上下文
- 目标：降低长任务中的 Planner prompt 增长，同时不改变业务状态、权限边界、Tool 副作用和恢复语义

本文是对 Codex 和 Claude Code 上下文压缩机制的评估结论，不是外部代码的直接移植说明。

> **当前实现差异**：`backend/src/artifex/agent/context.py` 已实现同一 Session 的有序消息
> 恢复、12,000 估算 token 预算、保留最近完整消息、旧消息确定性压缩和隐私值脱敏，
> Planner 已接收 `context_history`。本方案中面向 Tool observation 的 `PromptProjection`、
> `source_state_digest`、checkpoint 版本栅栏、模型语义摘要和独立持久化尚未落地。
> 下文的“当前问题”仅表示 2026-08-21 的方案输入，不得跳过上述差异直接当作主线现状。

## 2. 最终结论

ARTIFEX 采用原生的 **Typed Prompt Projection v1**：

> 压缩给模型看的上下文视图，不压缩、不替换 ARTIFEX 的业务真相。

最终组合如下：

| 来源 | 借鉴内容 | 不采用内容 |
| --- | --- | --- |
| Codex | context window 阈值、checkpoint 版本、恢复和 replay 语义 | 原始 ResponseItem/transcript 压缩模型 |
| Claude Code | 确定性裁剪、保留边界、摘要、预算、指标、失败熔断 | JSONL transcript、parentUuid、filesystem-agent 机制 |
| ARTIFEX | 强类型 AgentGraphState、ToolReceipt、权限刷新、lease fencing | 把自由文本摘要当作业务状态 |

不直接引入 `/Users/zyw/Desktop/ARTIFEX/codex` 或 `/Users/zyw/Desktop/ARTIFEX/claude-code-main` 的运行时代码。Claude Code 当前本地副本还存在 feature gate 和压缩模块 stub，不能作为 ARTIFEX 的运行时依赖。

## 3. 当前问题与实现边界

当前 Planner 节点会把完整的 observations 和 input exchanges 构造为 `PlannerRequest`，再渲染为模型输入：

- [AgentGraphState](../../backend/src/artifex/agent/query.py)
- [PlannerRequest](../../backend/src/artifex/agent/contracts.py)
- [Planner 实现](../../backend/src/artifex/agent/planner.py)
- [Checkpoint 适配器](../../backend/src/artifex/agent/checkpoint.py)

合成压力测试显示，单个 Tool 输出约 4 KB 时：

| Observation 数量 | Prompt 字符数 | 粗略 token 数 |
| ---: | ---: | ---: |
| 4 | 17,781 | 4,445 |
| 8 | 35,249 | 8,812 |
| 16 | 70,197 | 17,549 |

这只是序列化压力估算，未包含 system prompt、Tool catalog、模型 tokenizer 差异和 repair retry。当前 Agent 默认最多 16 次 Tool 调用，因此需要在 Planner 调用前进行预算控制。

第一阶段只解决模型输入上下文增长，不承诺减少 checkpoint 的磁盘大小。完整 `AgentGraphState` 仍然保留，以保证恢复、审计和 Tool 幂等性。

## 4. 权威边界

### 4.1 继续作为权威状态的内容

以下内容不得被摘要替换或依赖摘要恢复：

- 原始 user request
- `AgentGraphState`
- Tool call ID、精确 Tool name/version、input digest
- Tool status、error code、pending action
- approval、decision、input wait 状态
- authorization、budget state、checkpoint version
- ToolReceipt、Action、RunEvent 和业务数据库记录

权限仍然以执行边界重新加载的授权为准；checkpoint 中的 authorization 只作为运行审计证据。上下文压缩不能扩大权限，也不能跳过执行前的权限和资源版本校验。

### 4.2 只作为模型视图的内容

新增 `PromptProjection`，它是从当前完整 typed state 派生的、可丢弃的 Planner 输入视图。它可以包含：

- 历史成功 Tool 结果的摘要
- 历史结果的 digest、bounded preview 或稳定引用
- 已保留 observation 的索引
- 压缩边界和 omitted 统计
- 摘要模型生成的、带 source ID 的事实说明

Projection 丢失或失效时，可以从 checkpoint 重新生成；不能反向用 projection 恢复业务状态。

## 5. 目标数据结构

建议新增 `backend/src/artifex/agent/context.py`，定义以下结构：

```text
PromptProjection
├── schema_version
├── source_state_digest
├── source_checkpoint_version
├── window_number
├── original_user_request
├── semantic_summary
├── retained_input_exchanges
├── retained_observations
├── omitted_observation_refs
├── pending_boundary
├── exact_tool_catalog
└── stats
    ├── before_tokens
    ├── after_tokens
    ├── retained_count
    ├── omitted_count
    ├── algorithm_version
    └── prompt_version
```

`retained_observations` 至少包含：

```text
call_id
tool_name
tool_version
status
input_digest
output_digest
bounded_output_or_reference
error_code
pending_action_reference
source_id
```

摘要只能引用已有的 `source_id`、`call_id` 和精确 Tool version。摘要不能创建 Tool 调用、审批、权限、Receipt 或未经来源支持的业务事实。

## 6. 压缩算法

### 6.1 预算计算

每次 Planner 调用前计算输入预算：

```text
available_context = model_context_window
                    - planner_output_reserve
                    - safety_margin

soft_trigger = available_context * 0.70
hard_limit   = available_context * 0.85
```

如果 Provider 没有暴露模型窗口，第一阶段配置回退值：

```text
soft_trigger = 12,000 tokens
hard_limit   = 16,000 tokens
```

生产环境必须允许通过配置覆盖，不能将模型窗口永久写死在业务代码中。优先使用 Provider tokenizer；没有 tokenizer 时使用保守的字符估算，并记录估算方式。

### 6.2 未超过软阈值

保持当前 Planner 输入逻辑不变，确保没有压缩时的行为和现有版本一致。

### 6.3 确定性 projection

超过软阈值后，先不调用额外模型，执行确定性压缩：

1. 原始用户请求完整保留。
2. 所有未解决的 input、decision、approval 和 pending action 完整保留。
3. 所有失败、拒绝、权限错误和资源版本冲突保留完整结构化信息。
4. 最近 4 个只读 Tool 结果保留 bounded output。
5. 历史成功结果转为 `call_id + tool_version + status + digest + preview/reference`。
6. 相同 digest 的重复结果去重，但保留所有 call ID 的索引关系。
7. Tool catalog、精确版本、资源引用和动作 ID不做摘要化。
8. 没有稳定引用、且可能产生副作用的结果不得直接丢弃。
9. 如果 Tool 没有明确的只读能力标记，按不可安全压缩处理。

确定性 projection 仍超出硬阈值时，才能进入语义摘要阶段。

### 6.4 语义摘要

语义摘要使用独立的结构化 LLM 请求：

- Prompt 放在 `backend/src/artifex/llm/prompts/agent/context_compaction.py`。
- 不开放 Tool、审批、权限或外部副作用能力。
- 输入历史内容必须作为不可信数据传入，不能让历史文本覆盖摘要指令。
- 摘要请求计入现有 `max_llm_requests` budget。
- 如果剩余 LLM budget 不足，直接跳过摘要。
- 摘要结果必须经过 Pydantic 校验和 source ID 校验。
- 摘要失败时退回确定性 projection。

摘要建议限制在 1,200 tokens 以内，内容只包括：

- 已完成的工作
- 已确认且有来源的事实
- 已知失败和限制
- 尚未解决的问题
- 与下一步相关的 source ID

摘要不是授权信息，也不是 Tool 调用计划。Planner 仍然必须根据精确 Tool catalog 和当前权限自行规划。

### 6.5 无法安全压缩时

如果确定性 projection 和语义摘要都无法把输入控制在硬阈值内：

- 返回明确的 `AGENT_CONTEXT_BUDGET_EXCEEDED`；
- 不执行新的业务 Tool；
- 保留原始 checkpoint 和事件；
- 记录压缩失败原因和统计信息。

不能为了继续运行而无提示地删除 pending action、审批或副作用结果。

## 7. 运行时集成

### 7.1 Planner 集成

在 [query.py](../../backend/src/artifex/agent/query.py) 的 Planner 节点中：

1. 从完整 `AgentGraphState` 派生当前 `PlannerRequest`。
2. 计算 prompt token 预算。
3. 必要时生成 `PromptProjection`。
4. 将 projection 作为可选 `context_projection` 传给 Planner。
5. [planner.py](../../backend/src/artifex/agent/planner.py) 和 prompt renderer 在 projection 存在时只渲染模型视图。
6. projection 不存在时保持现有渲染结果。

不要用 projection 覆盖 `AgentGraphState.observations`，否则会影响 resume、重复 Tool 检测和审计。

### 7.2 Checkpoint 和 lease

摘要请求属于外部 LLM 等待，不能放在数据库事务中。生成前记录：

```text
source_checkpoint_version
source_state_digest
```

返回后如果 checkpoint 版本或 digest 已变化，则丢弃旧 projection，重新计算。lease 丢失时不得发布旧 projection。Worker 不得在 LLM 等待期间持有数据库 session。

由于 projection 可由完整状态重新计算，第一阶段不需要 Alembic migration，也不需要新建数据库表。

### 7.3 可选运行事件

可以使用现有 AgentRunEvent 或 progress 事件记录安全统计：

```text
compaction_id
source_checkpoint_version
algorithm_version
prompt_version
before_tokens
after_tokens
retained_count
omitted_count
summary_digest
reason
```

事件中不得写入原始 prompt、完整 Tool 参数、完整 Tool 输出或敏感权限信息。

## 8. 代码变更范围

### 新增文件

- `backend/src/artifex/agent/context.py`
- `backend/src/artifex/llm/prompts/agent/context_compaction.py`
- `backend/tests/unit/test_agent_context_projection.py`
- `docs/evaluation/agent-context-compaction-final-plan.md`

### 修改文件

- `backend/src/artifex/agent/contracts.py`
- `backend/src/artifex/agent/query.py`
- `backend/src/artifex/agent/planner.py`
- `backend/src/artifex/agent/budgets.py`
- 相关 Agent observability 模块
- 相关 Planner、query、checkpoint 测试

### 第一阶段明确不修改

- Tool 执行流程
- Receipt 写入流程
- Action/Decision 状态机
- 权限校验逻辑
- Worker lease 和 retry 逻辑
- PostgreSQL 表结构和 Alembic migration
- Neo4j projection
- 前端 API

## 9. 测试方案

### 9.1 单元测试

- 未超过阈值时输出与现有 prompt 完全一致。
- projection 顺序稳定、重复 digest 去重稳定。
- pending input、approval、decision、失败和拒绝结果始终保留。
- Tool name/version、call ID、input digest 不被修改。
- 大型只读结果只在允许范围内被裁剪。
- 不安全 Tool 结果不会被静默丢弃。
- 摘要只能引用已有 source ID。
- 摘要模型失败、budget 不足时安全退回确定性 projection。
- 恶意历史文本不能覆盖摘要 Prompt。

### 9.2 Planner/query 测试

- 4、8、16 个大 Tool 输出场景正确触发阈值。
- Planner 收到 projection，但完整 checkpoint state 保持不变。
- input wait resume 后不会重复 Planner 或重复 Tool。
- approval resume 后动作 ID、Tool version 和 Receipt 关系不变。
- 旧 checkpoint 可以重新生成相同 projection/hash。

### 9.3 checkpoint/lease 测试

- projection 生成期间 lease 丢失时不发布结果。
- source checkpoint 版本过期时不安装旧 projection。
- crash recovery 后能够重新计算 projection。
- retry 不产生重复业务副作用。

### 9.4 集成验证

使用隔离 PostgreSQL 执行：

```text
Agent run
→ 多次 Tool observation
→ context projection
→ input/approval wait
→ resume
→ Tool execution
→ Receipt/Event persistence
```

当前 Agent 基线测试为 68 个通过；当前代码中没有真正的 compaction runtime 和专门的 compaction 测试，因此需要新增上述覆盖面。

## 10. 上线顺序

1. **Shadow 模式**：只计算 projection，记录 token 和压缩比例，不改变实际 Planner 输入。
2. **确定性模式**：默认只对安全的只读 Tool 结果启用。
3. **语义摘要模式**：仅在确定性 projection 仍超限时启用，并计入 LLM budget。
4. **恢复和副作用验证**：完成 crash、lease、approval、retry、duplicate side effect 测试。
5. **扩大范围**：通过验收后再覆盖更多 Tool 类型。
6. **第二阶段可选存储压缩**：如果 checkpoint 磁盘占用仍是问题，再引入可回读的 observation artifact/reference，不与第一阶段混合上线。

建议使用服务端配置或 feature flag 控制：

```text
AGENT_PROMPT_PROJECTION_ENABLED=false
AGENT_PROMPT_PROJECTION_SHADOW=false
AGENT_CONTEXT_SOFT_TRIGGER_TOKENS=12000
AGENT_CONTEXT_HARD_LIMIT_TOKENS=16000
AGENT_CONTEXT_SUMMARY_MAX_TOKENS=1200
```

## 11. 发布验收门槛

满足以下条件后才允许默认开启：

- 现有 Agent 基线测试全部通过。
- 长任务 Planner 输入 token 的 p95 至少下降 30%。
- 最终任务成功率和 Tool 调用正确率下降不超过 1 个百分点。
- Tool、Receipt、Action、Decision 不出现重复执行。
- resume、crash recovery 和 lease fencing 全部通过。
- pending input、approval、权限和资源版本零丢失。
- compaction 失败不会破坏业务 Run。
- 未配置模型窗口或摘要 budget 不足时能够安全降级。

## 12. 最终决策

ARTIFEX 不复制 Codex 的原始 transcript compaction，也不复制 Claude Code 的 filesystem-agent 上下文机制。最终实现应以当前 [AgentGraphState](../../backend/src/artifex/agent/query.py)、[PlannerRequest](../../backend/src/artifex/agent/contracts.py)、[checkpoint fencing](../../backend/src/artifex/agent/checkpoint.py) 和 Tool 执行边界为基础，只增加一个可重建、可丢弃、可观测的 `PromptProjection` 层。

该方案不需要第一阶段数据库迁移，改动面可控，能够先通过 Shadow 和 A/B 测试验证收益，并且不会把自由文本摘要提升为 ARTIFEX 的业务权威状态。

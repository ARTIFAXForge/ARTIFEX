# Agent 前端接入 API 文档

> 文档版本：2026-08-16
> Stream 协议版本：artifex-agent-stream/1.0
> Message 内容版本：artifex-agent-message/1.0
> 适用范围：当前 checkout 中已实现的 Agent Session、Run 控制、结构化追问、事件恢复和 Workspace WebSocket 下行。
> 当前产品模式：只支持 ask_me。

本文是前端联调指南。公共路径、请求/响应 envelope、状态枚举和 HTTP 状态码以
[contracts/api/openapi.yaml](../../contracts/api/openapi.yaml) 为准；结构化消息
content 的具体形状以本文和后端 Agent 输入契约为准。本文只描述当前已经注册并由
运行时代码承接的接口，不把规划中的 Decision、Approval、Tool 或 Artifact API
写成已实现接口。

## 0. 当前实现边界

当前可用能力：

- 创建 Agent Session；
- 在 Session 下创建一个异步 Agent Run；
- 查询 Run 快照；
- 查询 Session 消息和 Run 事件；
- 等待并提交 1–3 个结构化追问；
- 请求暂停、恢复和取消；
- 通过 Workspace 全局事件游标做 HTTP 恢复；
- 通过只下行 WebSocket 接收实时事件；
- Run 完成后通过 assistant_message 读取最终文本。

当前不能调用或不能依赖的能力：

- 只有 mode=ask_me 能创建 Run；review_for_me 和 full_access 当前会被拒绝；
- waiting_decision 虽然是公共状态枚举的一部分，但当前没有 Decision 查询、批准、
  拒绝或升级接口；
- 当前没有 matching.create_match、ActionRequest、ActionDecision、ToolReceipt、
  Artifact 或审批 API；
- 当前没有 assistant.delta 或 token 级流式输出；
- WebSocket 不接受客户端业务消息，所有写操作都走 HTTP；
- Agent HTTP 和 WebSocket 都不接受 API Key。

因此，前端当前应实现“提交任务 → 等待 Agent → 展示追问 → 提交答案 →
展示最终回答/失败状态”的闭环。审批工作台、自动批准和业务写 Tool 应等后续契约
落地后再接入。

## 1. 地址、传输和总体原则

### 1.1 API Base URL

静态 OpenAPI 的 server base 是 /api/v1，文档中的路径默认都相对于这个 base。
实际 HTTP 地址为：

~~~text
https://example.com/api/v1/agent/...
~~~

当前前端 API client 默认读取 VITE_API_BASE_URL，未配置时使用 /api/v1。业务代码
通常传给 apiRequest 的是 /agent/...，不要重复拼接 /api/v1。

WebSocket 地址与 HTTP 使用同一个 API base，只把协议从 http/https 换成 ws/wss：

~~~text
wss://example.com/api/v1/agent/events?workspace_id=ws_default&after_sequence=0
~~~

如果 API 部署在独立域名，WebSocket 必须基于 API base 的 origin 构造，不能无条件
使用当前页面 origin。已有前端辅助函数
frontend/src/features/agent/agentStream.ts 中的 buildAgentStreamUrl 和
frontend/src/api/client.ts 中的 resolveApiUrl 可作为实现参考。

### 1.2 HTTP、WebSocket 和恢复职责

| 通道 | 用途 | 是否允许客户端写入 |
| --- | --- | --- |
| HTTP GET | 首次加载、消息/事件历史、断线恢复、最终状态校准 | 否 |
| HTTP POST | 创建 Session/Run、提交答案、暂停、恢复、取消 | 是 |
| WebSocket | 服务端实时下行当前用户在该 Workspace 的 Agent 事件 | 否 |

前端不要使用 setInterval 轮询 Run 快照。HTTP POST 返回的是“命令已接受后的当前
快照”，不是最终执行结果；后续状态通过 WebSocket 或 HTTP 恢复事件推进。

推荐的创建顺序：

1. 确认当前 Workspace 和 Session Cookie 已就绪；
2. 建立 Workspace WebSocket；
3. 创建 Session（或复用已有 Session）；
4. 携带新的 Idempotency-Key 创建 Run；
5. 用 Run 事件和 Session 消息各做一次初始 hydrate，覆盖创建响应和实时事件之间
   的竞态；
6. 后续只通过事件更新状态，遇到断线或游标缺口时再走 HTTP 恢复。

## 2. 鉴权、Workspace 和请求头

### 2.1 HTTP 鉴权

生产/共享环境使用 Session Cookie。浏览器 fetch 必须携带：

~~~typescript
fetch(url, {
  credentials: 'include',
})
~~~

所有 Agent HTTP 请求都要带当前 Workspace：

~~~http
X-Workspace-ID: ws_default
~~~

Agent 路由要求当前身份拥有 agent.run 权限，并且资源属于当前 Workspace。服务端还
会校验 Session 对应的 Run/Session owner；当前用户不能通过修改路径 ID 读取其他用户
创建的 Session 或 Run。

Session Cookie 身份的非安全方法（POST）需要：

~~~http
X-CSRF-Token: <session-csrf-token>
~~~

GET 不需要 CSRF Header。现有 frontend/src/api/client.ts 会在请求方法不是
GET/HEAD/OPTIONS/TRACE 且 API request context 中有 csrfToken 时自动添加它。

Agent 路由显式禁止 API Key。不要发送：

~~~http
Authorization: Bearer <api-key>
~~~

如果同时发送 Session Cookie 和 API Key，身份层会拒绝请求。开发环境可能在 loopback
和 dev_auto_login 配置下允许无凭证访问配置的开发 Workspace；这只适用于本地开发，
前端不能把它当作生产鉴权方式。

### 2.2 WebSocket 鉴权

浏览器 WebSocket 不能设置 X-Workspace-ID 或 Authorization 自定义 Header，因此
Workspace 放在查询参数：

~~~text
/api/v1/agent/events?workspace_id=ws_default&after_sequence=1041
~~~

服务端不会信任 query 参数本身，而会在握手时和连接存续期间复核：

- Session Cookie 是否有效；
- Origin 是否符合服务端的同源校验；
- 当前身份是否属于 workspace_id；
- 当前身份是否拥有 agent.run；
- 复核时身份是否仍是同一个 actor。

WebSocket 只允许 Session Cookie，不允许 API Key，也不需要 CSRF Header。浏览器会
自动携带同源 Cookie 和 Origin。

### 2.3 通用请求头

| Header | HTTP GET | HTTP POST | 说明 |
| --- | --- | --- | --- |
| Accept | 建议 application/json | 建议 application/json | 现有 API client 会自动添加 |
| Content-Type | 无 body 时不需要 | application/json | JSON body 时必填 |
| X-Workspace-ID | 必填 | 必填 | 当前 Workspace |
| X-CSRF-Token | 不需要 | Session Cookie 身份必填 | dev_auto_login 本地例外 |
| Idempotency-Key | 不需要 | Run/答案/控制接口必填 | 1–200 字符，重试必须复用 |

Idempotency-Key 没有要求固定前缀，但应使用不可预测且不会重复的字符串。网络错误
或响应丢失时，必须用原 Key 重试；不要因为第一次响应未知就生成第二个 Key。

## 3. 统一响应 Envelope

### 3.1 成功

所有 Agent HTTP 成功响应都使用：

~~~json
{
  "success": true,
  "data": {},
  "error": null,
  "meta": {
    "request_id": "req_01J...",
    "timestamp": "2026-08-16T10:00:00Z"
  }
}
~~~

meta.timestamp 是带时区的 ISO 8601 时间。meta.request_id 用于日志关联，前端不
应把它当作业务 ID。

### 3.2 失败

~~~json
{
  "success": false,
  "data": null,
  "error": {
    "code": "AGENT_INPUT_STATE_CONFLICT",
    "message": "输入回答与 Agent Run 当前挂起点不匹配",
    "details": [
      {
        "field": "expected_checkpoint_version",
        "reason": "当前版本已变化"
      }
    ]
  },
  "meta": {
    "request_id": "req_01J...",
    "timestamp": "2026-08-16T10:00:01Z"
  }
}
~~~

前端必须按 error.code 和 HTTP status 分支，不要按中文 message 判断业务状态。
error.details 是可选数组；每个 detail 通常包含 field 和 reason，未来允许增加
字段。

### 3.3 通用错误

| HTTP | code | 处理 |
| --- | --- | --- |
| 400 | VALIDATION_ERROR | 修正 body、query、path 或缺失 Header；查看 error.details |
| 401 | HTTP_401 | Session 缺失、无效或过期；刷新登录态或跳转登录 |
| 403 | HTTP_403 | Workspace、角色、agent.run 或 CSRF 校验失败 |
| 404 | AGENT_SESSION_NOT_FOUND / AGENT_RUN_NOT_FOUND | 清理本地资源状态并重新加载 |
| 409 | Agent 专用冲突码 | 先读取最新快照/消息，再决定重试或生成新操作 |
| 503 | AGENT_RUNS_UNAVAILABLE | Worker、Checkpointer 或 Run lease 未就绪；稍后重试 |
| 500 | HTTP_500 | 展示通用失败提示，并保留 request_id 给排查使用 |

未登录请求会先经过鉴权，所以不要期待一个带 body 字段错误的 400 响应。

## 4. HTTP API 总览

| 方法 | 路径（相对 /api/v1） | 成功 | Idempotency-Key | 前端用途 |
| --- | --- | --- | --- | --- |
| POST | /agent/sessions | 201 | 否 | 创建 Session |
| GET | /agent/sessions/{session_id}/messages | 200 | 否 | Session 消息历史/恢复 |
| POST | /agent/sessions/{session_id}/runs | 202 | 是 | 创建并排队 Run |
| GET | /agent/runs/{run_id} | 200 | 否 | Run 快照校准 |
| POST | /agent/runs/{run_id}/messages | 202 | 是 | 提交当前结构化追问答案 |
| GET | /agent/runs/{run_id}/events | 200 | 否 | Run 级事件历史/恢复 |
| POST | /agent/runs/{run_id}/pause | 202 | 是 | 请求暂停 |
| POST | /agent/runs/{run_id}/resume | 202 | 是 | 恢复 paused Run 或撤回暂停请求 |
| POST | /agent/runs/{run_id}/cancel | 202 | 是 | 请求取消 |
| GET | /agent/events | 200 | 否 | Workspace 级事件恢复 |
| WebSocket | /agent/events | 服务端帧 | 不适用 | Workspace 级实时下行 |

所有路径参数必须使用 URL path encoding。例如 run_id 中出现斜线时不能直接拼接
原始字符串。

### 4.1 按接口划分的错误矩阵

| 接口 | 400 | 404 | 409 | 503 |
| --- | --- | --- | --- | --- |
| POST /agent/sessions | VALIDATION_ERROR | — | — | — |
| GET /agent/sessions/{session_id}/messages | VALIDATION_ERROR | AGENT_SESSION_NOT_FOUND | — | — |
| POST /agent/sessions/{session_id}/runs | VALIDATION_ERROR | AGENT_SESSION_NOT_FOUND | AGENT_RUN_IDEMPOTENCY_CONFLICT / AGENT_RUN_STATE_CONFLICT | AGENT_RUNS_UNAVAILABLE |
| GET /agent/runs/{run_id} | — | AGENT_RUN_NOT_FOUND | — | — |
| POST /agent/runs/{run_id}/messages | VALIDATION_ERROR | AGENT_RUN_NOT_FOUND | AGENT_MESSAGE_IDEMPOTENCY_CONFLICT / AGENT_INPUT_STATE_CONFLICT | AGENT_RUNS_UNAVAILABLE |
| GET /agent/runs/{run_id}/events | VALIDATION_ERROR | AGENT_RUN_NOT_FOUND | — | — |
| POST /agent/runs/{run_id}/pause | VALIDATION_ERROR | AGENT_RUN_NOT_FOUND | AGENT_CONTROL_IDEMPOTENCY_CONFLICT / AGENT_RUN_STATE_CONFLICT | — |
| POST /agent/runs/{run_id}/resume | VALIDATION_ERROR | AGENT_RUN_NOT_FOUND | AGENT_CONTROL_IDEMPOTENCY_CONFLICT / AGENT_RUN_STATE_CONFLICT | AGENT_RUNS_UNAVAILABLE |
| POST /agent/runs/{run_id}/cancel | VALIDATION_ERROR | AGENT_RUN_NOT_FOUND | AGENT_CONTROL_IDEMPOTENCY_CONFLICT / AGENT_RUN_STATE_CONFLICT | — |
| GET /agent/events | VALIDATION_ERROR | — | — | — |

所有接口还可能返回 401、403 或 500；错误 envelope 的结构见 3.2。表中“—”表示
当前 Router 没有为该接口声明这个业务错误，不代表网络层永远不会出现对应 HTTP
状态码。

## 5. 公共数据模型

### 5.1 AgentSession

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| session_id | string | Session ID |
| workspace_id | string | 所属 Workspace |
| created_by_actor_id | string | 创建者 actor ID |
| title | string \| null | 可选标题；创建时省略或传 1–200 个非空字符 |
| created_at | ISO date-time | 创建时间 |
| updated_at | ISO date-time | 最后更新时间 |

### 5.2 AgentRun

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| run_id | string | Run ID |
| session_id | string | 所属 Session |
| supervision_session_id | string | 此 Run 唯一监督会话 ID；前端不需要自行创建 |
| workspace_id | string | 所属 Workspace |
| created_by_actor_id | string | 创建者 actor ID |
| workflow_name | string | 1–200 字符；只允许 A–Z/a–z/数字/下划线/点/冒号/短横线 |
| workflow_version | string | 1–32 字符；格式类似 1、1.2 或 1.2.3 |
| purpose | string | 1–20,000 个非空字符 |
| requested_mode | ask_me | 用户请求的监督模式；当前固定 ask_me |
| effective_mode | ask_me | 服务端实际执行模式；当前固定 ask_me |
| requested_reasoning_effort | enum \| null | 请求的思考强度 |
| effective_reasoning_effort | enum \| null | 服务端实际采用的思考强度 |
| status | AgentRunStatus | 当前状态，见 5.3 |
| revision | integer >= 1 | Run 快照版本；事件乱序时只接受不下降的版本 |
| command_sequence | integer >= 0 | 监督控制命令序号 |
| last_event_sequence | integer >= 0 | Run 内最后事件序号 |
| pending_input_id | string \| null | waiting_input 时的挂起输入 ID |
| pending_input_version | integer \| null | 当前问题版本；无挂起输入时为 null |
| checkpoint_version | integer \| null | 当前权威 Checkpoint head 版本 |
| budget_limits | AgentBudget | 本次 Run 的预算上限 |
| budget_usage | AgentBudgetUsage | 当前预算消耗 |
| terminal_reason | string \| null | 终态原因；非终态通常为 null |
| error_code | string \| null | 失败或人工修复错误码；正常运行通常为 null |
| created_at | ISO date-time | 创建时间 |
| updated_at | ISO date-time | 最后更新时间 |

requested_reasoning_effort 和 effective_reasoning_effort 的可选值：

~~~text
off | minimal | low | medium | high | xhigh | max
~~~

省略 reasoning_effort 时，effective 值由服务端配置决定，也可能为 null。显式传入
的值不会被静默降档；当前模型不支持该值时，创建 Run 返回 409
AGENT_RUN_STATE_CONFLICT。

### 5.3 AgentRunStatus

| 状态 | 前端含义 | 是否终态 |
| --- | --- | --- |
| queued | 已接受，等待 Worker | 否 |
| running | Worker 正在执行 | 否 |
| waiting_input | 等待结构化问题答案 | 否 |
| waiting_decision | 等待 Decision；当前没有可用提交接口 | 否 |
| paused | 已暂停，可恢复 | 否 |
| cancelling | 已请求取消，等待 Worker 收敛 | 否 |
| completed | 已完成，读取 assistant_message | 是 |
| failed | 执行失败，查看 error_code/terminal_reason | 是 |
| manual_repair | 自动恢复耗尽，需要人工处理 | 是 |
| cancelled | 已取消 | 是 |

终态集合是 completed、failed、manual_repair、cancelled。前端不能只把
completed 当作“停止状态”。

### 5.4 AgentBudget 和 AgentBudgetUsage

请求 budget 可省略字段；服务端会填充默认值：

| 字段 | 默认值 | 有效范围 |
| --- | --- | --- |
| max_turns | 8 | 1–100 |
| max_llm_requests | 12 | 1–200 |
| max_tool_calls | 16 | 0–500 |
| max_repeated_action | 2 | 1–20 |

AgentBudgetUsage 的字段均为非负整数：

~~~json
{
  "turns": 1,
  "llm_requests": 1,
  "input_tokens": 420,
  "output_tokens": 96,
  "tool_calls": 0
}
~~~

budget 是 Run 创建请求的一部分。使用相同 Idempotency-Key 重试时，不能只改变
budget 或其中一个字段。

### 5.5 AgentMessage

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| message_id | string | 消息 ID |
| session_id | string | 所属 Session |
| run_id | string \| null | 所属 Run；当前 Run 交互消息通常不为 null |
| sequence | integer >= 1 | Session 内消息序号 |
| role | user \| assistant \| system | 消息角色 |
| message_type | enum | 消息类型，见下表 |
| content_schema_version | string | 当前实现为 artifex-agent-message/1.0 |
| content | object | 根据 message_type 解析 |
| pending_input_id | string \| null | input_request/input_response 的关联 ID |
| created_at | ISO date-time | 创建时间 |

message_type 与 content 的公共形状：

| message_type | role | content |
| --- | --- | --- |
| user_message | user | { text: string } |
| assistant_message | assistant | { text: string } |
| system_message | system 或 assistant | 当前按 { text: string } 读取 |
| input_request | assistant 或 system | 见 5.6 |
| input_response | user | 见 5.7 |

未知 message_type 或未知 content 字段必须保留，不要因为新增字段导致整个消息
列表解析失败。已知类型按本文形状读取。

### 5.6 input_request content

服务端持久化的结构化追问消息如下：

~~~json
{
  "pending_input_id": "input_01J...",
  "pending_input_version": 1,
  "checkpoint_version": 4,
  "questions": [
    {
      "question_id": "target_job",
      "prompt": "要与哪个目标岗位进行匹配？",
      "options": []
    },
    {
      "question_id": "confidence",
      "prompt": "你希望优先采用哪种匹配口径？",
      "options": [
        {
          "label": "严格匹配",
          "description": "只看明确的硬性要求"
        },
        {
          "label": "综合匹配",
          "description": "同时考虑可迁移技能"
        }
      ]
    }
  ]
}
~~~

字段规则：

| 字段 | 规则 |
| --- | --- |
| pending_input_id | 1–64 字符；与 AgentMessage.pending_input_id 和 AgentRun.pending_input_id 一致 |
| pending_input_version | 正整数；同一个挂起问题的版本 |
| checkpoint_version | 正整数；必须是服务端已经发布的 Checkpoint 版本 |
| questions | 1–3 项；question_id 必须唯一 |
| question_id | 1–200 字符；只能使用字母、数字、下划线、点、冒号、短横线，且不能以符号开头 |
| prompt | 非空文本 |
| options | 空数组表示自由文本；非空时必须是 2–4 项，label 不重复 |
| options[].label | 非空文本 |
| options[].description | 可选的非空文本；允许 null |

options 是 UI 选择提示，不是新的答案类型。提交时 answers 的值始终是字符串；
后端当前校验的是问题 ID 集合和非空字符串，不会强制答案必须等于某个 option.label。

问题数、问题 ID 和 checkpoint 由服务端决定，前端不能修改后提交。前端应优先
从最新的 input_request message 读取这些字段，并用 AgentRun 快照中的 pending
字段做一致性校验/兜底。

### 5.7 input_response content

提交答案后，Session 消息历史中会出现：

~~~json
{
  "pending_input_id": "input_01J...",
  "pending_input_version": 1,
  "checkpoint_version": 4,
  "answers": {
    "target_job": "软件工程师",
    "confidence": "综合匹配"
  }
}
~~~

answers 必须：

- 至少有 1 个键，最多 3 个键；
- key 满足 question_id 的标识符规则；
- 每个 value 是 1–20,000 个字符的非空字符串；
- 与当前 input_request 的 question_id 集合完全一致，不能漏答、添加额外问题或
  更换问题版本。

### 5.8 AgentRunEvent 和 Workspace Event

Run 级事件：

| 字段 | 说明 |
| --- | --- |
| event_id | 事件 ID，去重身份 |
| run_id | 所属 Run |
| sequence | Run 内递增序号，Run 级恢复游标 |
| stream_sequence | Workspace 全局递增序号，WebSocket/Workspace 恢复游标 |
| event_type | 见 8.2 |
| payload | 事件附加数据 |
| created_at | 事件创建时间 |

Workspace Event 在 Run 事件基础上增加：

| 字段 | 说明 |
| --- | --- |
| stream_sequence | Workspace 全局游标 |
| session_id | 所属 Session |
| run_id | 所属 Run |
| run_sequence | 对应 Run 的 sequence |
| run | Run 的轻量投影，可为 null |
| message | 事件关联的完整消息，可为 null |
| payload | 事件附加数据 |
| occurred_at | 事件发生时间 |

run 投影只有 run_id、session_id、status、revision、last_event_sequence，不是
完整 AgentRun。收到 event.run 时只更新这些投影字段；不要用它覆盖完整快照中的
budget、pending_input 或 terminal metadata。

## 6. Session API

### 6.1 创建 Session

请求：

~~~http
POST /api/v1/agent/sessions
Accept: application/json
Content-Type: application/json
X-Workspace-ID: ws_default
X-CSRF-Token: <csrf-token>
~~~

body 可省略，或传：

~~~json
{
  "title": "候选人与岗位匹配分析"
}
~~~

title 为 null 或省略都合法；额外字段会导致 400 VALIDATION_ERROR。

成功响应是 201，data 为 AgentSession。创建 Session 没有 Idempotency-Key，网络
重试可能创建两个 Session；前端应在一次页面操作中保存成功返回的 session_id。

完整 mock：

- [agent-session-create-request.json](../../contracts/api/examples/agent-session-create-request.json)
- [agent-session-created.json](../../contracts/api/examples/agent-session-created.json)

### 6.2 查询 Session 消息

~~~http
GET /api/v1/agent/sessions/{session_id}/messages?after_sequence=0&limit=100
X-Workspace-ID: ws_default
~~~

query 参数：

| 参数 | 默认 | 范围 | 说明 |
| --- | --- | --- | --- |
| after_sequence | 0 | >= 0 | 只返回 sequence 大于该值的消息 |
| limit | 100 | 1–200 | 单页最大消息数 |

data：

~~~json
{
  "items": [],
  "after_sequence": 0,
  "next_after_sequence": 0,
  "has_more": false
}
~~~

消息按 sequence 升序返回。循环读取时：

1. 处理 items；
2. 保存 next_after_sequence；
3. has_more 为 false 时停止；
4. has_more 为 true 但 next_after_sequence 没有前进时停止并报告异常，避免死循环。

此接口用于首次加载和恢复，不用于周期轮询。Run 页通常还需要根据消息
message_type 和 run_id 过滤出当前 Run 的消息。

## 7. Run API

### 7.1 创建并排队 Run

~~~http
POST /api/v1/agent/sessions/{session_id}/runs
Accept: application/json
Content-Type: application/json
X-Workspace-ID: ws_default
X-CSRF-Token: <csrf-token>
Idempotency-Key: run_01J...
~~~

请求 body：

~~~json
{
  "workflow_name": "person_job_matching",
  "workflow_version": "1",
  "purpose": "分析候选人与岗位的匹配情况",
  "mode": "ask_me",
  "reasoning_effort": "high",
  "user_message": "请分析这位候选人是否适合目标岗位",
  "budget": {
    "max_turns": 8,
    "max_llm_requests": 12,
    "max_tool_calls": 16,
    "max_repeated_action": 2
  }
}
~~~

请求字段：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| workflow_name | 是 | 固定业务 Workflow 名称；当前实现由后端注册表承接 |
| workflow_version | 是 | Workflow 版本字符串 |
| purpose | 是 | 任务用途和目标；1–20,000 个非空字符 |
| mode | 否 | 只能是 ask_me，省略时默认 ask_me |
| reasoning_effort | 否 | off/minimal/low/medium/high/xhigh/max；省略使用服务端默认 |
| user_message | 是 | 用户给 Agent 的初始任务；1–20,000 个非空字符 |
| budget | 否 | 各字段使用 5.4 的默认值和范围 |

服务端在同一事务中创建 Run、SupervisionSession、首条 user_message、
run.created 事件和 Outbox 唤醒记录。成功返回 202，data.status 初始通常是
queued，data.last_event_sequence 初始为 1。

幂等行为：

- 相同 Workspace、Session、actor 和 Idempotency-Key 下，携带相同请求摘要的重试
  返回同一个 Run 快照；
- 同一个 Key 携带不同 workflow、purpose、mode、reasoning_effort、user_message
  或 budget 时返回 409 AGENT_RUN_IDEMPOTENCY_CONFLICT；
- 首次请求可能因为 Worker/Checkpointer/lease 未就绪返回 503
  AGENT_RUNS_UNAVAILABLE；若服务端实际已持久化而响应丢失，使用原 Key 重试；
- 不能用新的 Key 自动创建第二个 Run 来“绕过”未知结果。

当前 mode 传 review_for_me 或 full_access 会返回 409
AGENT_RUN_STATE_CONFLICT，不会静默降级为 ask_me。

完整 mock：

- [agent-run-create-request.json](../../contracts/api/examples/agent-run-create-request.json)
- [agent-run-accepted.json](../../contracts/api/examples/agent-run-accepted.json)

### 7.2 查询 Run 快照

~~~http
GET /api/v1/agent/runs/{run_id}
X-Workspace-ID: ws_default
~~~

成功返回 200 和完整 AgentRun。此接口用于：

- 首次打开已有 Run；
- 创建响应后的状态校准；
- WebSocket 断线恢复后校准；
- 事件已被清理时的最终一致性校准；
- 提交答案发生 AGENT_INPUT_STATE_CONFLICT 后刷新表单。

不要固定间隔请求此接口。

### 7.3 提交结构化追问答案

只有 Run.status=waiting_input 且页面已经拿到对应 input_request 时才提交。

~~~http
POST /api/v1/agent/runs/{run_id}/messages
Accept: application/json
Content-Type: application/json
X-Workspace-ID: ws_default
X-CSRF-Token: <csrf-token>
Idempotency-Key: answer_01J...
~~~

请求 body：

~~~json
{
  "pending_input_id": "input_01J...",
  "pending_input_version": 1,
  "expected_checkpoint_version": 4,
  "answers": {
    "target_job": "软件工程师"
  }
}
~~~

注意：

- 请求字段名是 expected_checkpoint_version；
- 持久化到 input_response message content 后字段名是 checkpoint_version；
- pending_input_id、pending_input_version、expected_checkpoint_version 必须来自
  页面当前显示的 input_request/Run 快照；
- 后端会再次校验问题集合，前端不能只提交自己认为相关的问题；
- 这条接口只代表回答问题，不代表批准动作、授权变更或业务写入。

成功返回 202 和更新后的 Run 快照，通常 status 会回到 queued，并产生
run.input_received 事件。相同 Key 和相同请求可安全重试；同 Key 不同答案返回
409 AGENT_MESSAGE_IDEMPOTENCY_CONFLICT。

冲突处理：

| code | 原因 | 前端处理 |
| --- | --- | --- |
| AGENT_MESSAGE_IDEMPOTENCY_CONFLICT | Key 已绑定另一份答案 | 不覆盖原操作；需要新用户操作时生成新 Key |
| AGENT_INPUT_STATE_CONFLICT | 问题、版本或 Checkpoint 已变化 | 重新 GET Run 和 Session messages，使用最新问题重新渲染 |
| AGENT_RUN_NOT_FOUND | Run 不存在或当前 actor 无权访问 | 清理页面状态并提示资源不可用 |
| AGENT_RUNS_UNAVAILABLE | 当前不接受输入唤醒 | 保留原答案和原 Key，稍后重试 |

完整 mock：

- [agent-message-submit-request.json](../../contracts/api/examples/agent-message-submit-request.json)
- [agent-message-accepted.json](../../contracts/api/examples/agent-message-accepted.json)

### 7.4 查询 Run 事件

~~~http
GET /api/v1/agent/runs/{run_id}/events?after_sequence=0&limit=100
X-Workspace-ID: ws_default
~~~

参数范围与 Session 消息分页相同。Run 级游标使用 event.sequence：

- after_sequence 是 Run 内的 sequence；
- next_after_sequence 也是 Run 内的 sequence；
- 每条记录中的 stream_sequence 只能用于跨 Workspace 事件恢复，不能替代 Run
  sequence；
- items 按 sequence 升序返回。

完整 mock：

- [agent-run-events.json](../../contracts/api/examples/agent-run-events.json)

### 7.5 暂停、恢复和取消

三个控制接口的 body 都可省略。需要携带 reason 时：

~~~json
{
  "reason": "用户主动暂停"
}
~~~

reason 是 1–1,000 个非空字符。reason 不会原样写入事件 payload；事件中只会有
服务端计算的 reason_digest。

请求形式：

~~~http
POST /api/v1/agent/runs/{run_id}/pause
POST /api/v1/agent/runs/{run_id}/resume
POST /api/v1/agent/runs/{run_id}/cancel
X-Workspace-ID: ws_default
X-CSRF-Token: <csrf-token>
Idempotency-Key: control_01J...
Content-Type: application/json
~~~

三个接口都返回 202 和当前 Run 快照。这个快照可能只是控制命令落库后的中间
状态，最终结果以事件为准。

控制语义：

| 操作 | 可接受状态 | 结果 |
| --- | --- | --- |
| pause | queued | 直接进入 paused，产生 run.paused |
| pause | running | 先产生 run.pause_requested；Worker 收敛后产生 run.paused |
| pause | waiting_input/waiting_decision | 409；不改写挂起上下文 |
| resume | paused | 进入 queued，产生 run.resumed，并重新唤醒 Worker |
| resume | running 且已有暂停请求 | 撤回暂停请求，产生 run.pause_cancelled |
| resume | queued/running 且没有暂停请求 | 幂等 no-op，返回当前快照 |
| cancel | queued/paused/waiting_input/waiting_decision | 直接进入 cancelled，产生 run.cancelled |
| cancel | running | 先进入 cancelling，产生 run.cancel_requested；Worker 后续收敛 |
| cancel | cancelling/cancelled | 幂等 no-op |
| cancel | completed/failed/manual_repair | 409；终态不可取消 |

同一个控制 Key 重试时，操作类型、run_id 和 reason 必须全部一致，否则返回
409 AGENT_CONTROL_IDEMPOTENCY_CONFLICT。pause、resume、cancel 使用不同操作时
不要复用同一个 Key。

## 8. Workspace 事件恢复 API

### 8.1 查询 Workspace 事件

~~~http
GET /api/v1/agent/events?after_sequence=1040&limit=100
X-Workspace-ID: ws_default
~~~

data 结构：

~~~json
{
  "items": [
    {
      "event_id": "agevt_01J...",
      "stream_sequence": 1041,
      "session_id": "agsess_01J...",
      "run_id": "agrun_01J...",
      "run_sequence": 12,
      "event_type": "run.started",
      "run": {
        "run_id": "agrun_01J...",
        "session_id": "agsess_01J...",
        "status": "running",
        "revision": 2,
        "last_event_sequence": 12
      },
      "message": null,
      "payload": {
        "status": "running",
        "revision": 2
      },
      "occurred_at": "2026-08-16T10:00:03Z"
    }
  ],
  "after_sequence": 1040,
  "next_after_sequence": 1041,
  "has_more": false,
  "head_sequence": 1041
}
~~~

过滤和游标规则：

- 只返回当前登录 actor 创建的 Run 事件，不返回 Workspace 其他成员的 Agent
  事件内容；
- stream_sequence 是 Workspace 全局递增序号；
- 服务端先按全局序号扫描窗口，再按 owner actor 过滤，因此 items 可能为空，
  但 next_after_sequence 仍会前进；
- limit 限制扫描窗口，不保证返回 items 数量等于 limit；
- 必须保存 next_after_sequence，而不是用最后一条 item 的 stream_sequence；
- 即使 items 为空，只要 next_after_sequence 前进也必须继续下一页；
- head_sequence 是服务端当前事件日志头部，不是页面已经应用的游标；
- 该接口用于首次加载、断线恢复和缺口修复，不用于周期轮询。

### 8.2 事件类型和 payload

事件类型完整集合：

~~~text
run.created
run.started
run.progress
run.tool_called
run.tool_result
run.retry_scheduled
run.input_requested
run.input_received
run.action_requested
run.action_decided
run.tool_succeeded
run.tool_failed
run.pause_requested
run.pause_cancelled
run.paused
run.resumed
run.cancel_requested
run.cancelled
run.completed
run.failed
run.manual_repair
run.manual_repair_summary
~~~

payload 是 object，不应被当作完整 Run 快照。当前稳定可用的字段如下：

| event_type | payload 中应关注的字段 |
| --- | --- |
| run.created | workflow_name、workflow_version、requested_mode、effective_mode、requested_reasoning_effort、effective_reasoning_effort、status、revision、message_id |
| run.started | status、revision、attempt_count、recovered、reclaimed、recovery_count |
| run.progress | phase、summary、node；可能带 call_id、tool_name、tool_version、status、error_code 等安全摘要 |
| run.tool_called | phase、summary、node、call_id、tool_name、tool_version、status、input_digest、risk_level |
| run.tool_result | phase、summary、node、call_id、tool_name、tool_version、status、input_digest、error_code、action_id、action_version、approval_required、result_keys、output_digest |
| run.retry_scheduled | status、revision、attempt_count、recovery_count、retry_at、error_code |
| run.input_requested | status、revision、pending_input_id、pending_input_version、checkpoint_version、question_count、message_id |
| run.input_received | status、revision、pending_input_id、pending_input_version、checkpoint_version、answer_count、message_id |
| run.action_requested | status、revision、action_id、action_version、action_digest、tool_name、tool_version、risk_level、summary、checkpoint_version |
| run.action_decided | status、revision、action_id、action_version、action_digest、decision_id、decision_source、decision_outcome |
| run.tool_succeeded | status、revision、action_id、action_version、decision_id、receipt_id、receipt_status、output_digest |
| run.tool_failed | status、revision、action_id、action_version、decision_id、receipt_id、receipt_status、output_digest、error_code |
| run.pause_requested | status、revision、reason_digest（若请求提供 reason） |
| run.pause_cancelled | status、revision、reason_digest（若请求提供 reason） |
| run.paused | status、revision；Worker 事件可能还带 attempt_count/recovery_count |
| run.resumed | status、revision、reason_digest（若请求提供 reason） |
| run.cancel_requested | status、revision、reason_digest（若请求提供 reason） |
| run.cancelled | status、revision、reason_digest（若请求提供 reason） |
| run.completed | status、revision、message_id、checkpoint_version |
| run.failed | status、revision、attempt_count、recovery_count、error_code、terminal_reason |
| run.manual_repair | status、revision、attempt_count、recovery_count、error_code、terminal_reason |
| run.manual_repair_summary | status、revision、attempt_count、recovery_count、error_code、terminal_reason、message_id、content_hash |

message_id 存在时，Workspace event.message 会带出对应的持久化消息。最终回答
的 run.completed 通常关联 assistant_message；input_requested 关联
input_request；input_received 关联 input_response；manual_repair_summary 关联
服务端自动生成的 assistant_message。该事件由服务端在 manual_repair 落库后
自动产生，不需要也不允许前端追加一个修复 POST。

## 9. WebSocket 只下行协议

### 9.1 建立连接

推荐使用当前 Workspace 的本地游标：

~~~typescript
const apiBase = new URL('/api/v1', window.location.href)
const wsUrl = new URL('/api/v1/agent/events', window.location.href)
wsUrl.protocol = apiBase.protocol === 'https:' ? 'wss:' : 'ws:'
wsUrl.searchParams.set('workspace_id', workspaceId)
wsUrl.searchParams.set('after_sequence', String(afterSequence))

const socket = new WebSocket(wsUrl)
~~~

如果 API base 不是页面同源路径，以上代码需要改为基于实际 API base 的 URL；
不要把独立 API 域名替换成 window.location.host。

连接成功且 cursor 可恢复时，第一帧是 connection.ready：

~~~json
{
  "type": "connection.ready",
  "schema_version": "artifex-agent-stream/1.0",
  "connection_id": "agconn_01J...",
  "generation": 1,
  "workspace_id": "ws_default",
  "head_sequence": 1041,
  "heartbeat_interval_ms": 30000
}
~~~

ready.head_sequence 只是握手时的日志头部。前端不能因为收到 ready 就把本地
“已应用游标”直接改成 head_sequence。

### 9.2 agent.event

~~~json
{
  "type": "agent.event",
  "schema_version": "artifex-agent-stream/1.0",
  "event": {
    "event_id": "agevt_01J...",
    "stream_sequence": 1042,
    "session_id": "agsess_01J...",
    "run_id": "agrun_01J...",
    "run_sequence": 13,
    "event_type": "run.input_requested",
    "run": {
      "run_id": "agrun_01J...",
      "session_id": "agsess_01J...",
      "status": "waiting_input",
      "revision": 5,
      "last_event_sequence": 13
    },
    "message": {
      "message_id": "agmsg_01J...",
      "session_id": "agsess_01J...",
      "run_id": "agrun_01J...",
      "sequence": 4,
      "role": "assistant",
      "message_type": "input_request",
      "content_schema_version": "artifex-agent-message/1.0",
      "content": {
        "pending_input_id": "input_01J...",
        "pending_input_version": 1,
        "checkpoint_version": 4,
        "questions": [
          {
            "question_id": "target_job",
            "prompt": "候选人要匹配哪个岗位？",
            "options": []
          }
        ]
      },
      "pending_input_id": "input_01J...",
      "created_at": "2026-08-16T10:01:00Z"
    },
    "payload": {
      "status": "waiting_input",
      "revision": 5,
      "pending_input_id": "input_01J...",
      "pending_input_version": 1,
      "checkpoint_version": 4,
      "question_count": 1,
      "message_id": "agmsg_01J..."
    },
    "occurred_at": "2026-08-16T10:01:00Z"
  }
}
~~~

处理顺序：

1. 校验 frame.type 和 schema_version；
2. 根据 event_id 或 stream_sequence 去重；
3. 对 event.run 按 revision 做不下降合并；
4. 对 event.message 按 message_id 做去重并按 sequence 排序；
5. 如果事件属于当前页面的 Session/Run，更新时间线和表单；如果属于当前 actor
   的其他 Session/Run，不更新当前页面但仍推进 Workspace 游标；
6. 所有 UI 处理完成后持久化已经成功应用的 stream_sequence。

不要把 payload 当作 message 或完整 Run 的替代品。

当前 Agent 使用 ainvoke，不发送 assistant.delta。最终回答在 run.completed
关联的 assistant_message 中出现。

### 9.3 connection.heartbeat

服务端大约每 30 秒发送：

~~~json
{
  "type": "connection.heartbeat",
  "schema_version": "artifex-agent-stream/1.0",
  "head_sequence": 1042,
  "sent_at": "2026-08-16T10:01:30Z"
}
~~~

心跳不需要回复。它只证明连接和服务端事件扫描仍然存活。head_sequence 是
服务端日志头部，不代表前端已经应用了该头部的每一条可见事件；不要仅凭心跳
推进“已应用游标”。如果页面需要显示延迟，可单独记录 head_sequence。

### 9.4 connection.resync_required

当 after_sequence 早于事件保留窗口，或大于当前 head_sequence 时，服务端发送：

~~~json
{
  "type": "connection.resync_required",
  "schema_version": "artifex-agent-stream/1.0",
  "reason": "cursor_gap",
  "requested_after_sequence": 1000,
  "available_from_sequence": 1020,
  "head_sequence": 1042
}
~~~

随后以 1008 关闭连接。客户端必须先通过 HTTP GET /agent/events 恢复，再重新
建立 WebSocket：

1. 正常情况下从当前已应用游标 requested_after_sequence 读取；
2. 如果游标已经被清理，从 available_from_sequence - 1 开始读取；
3. 如果本地游标大于 head_sequence，不能继续使用未来游标；将恢复起点限制在
   head_sequence，等待后续新事件；
4. 循环直到 has_more=false，并使用每页返回的 next_after_sequence；
5. 恢复结束后，以最终 next_after_sequence 重连；
6. 若旧事件已清理，不能仅靠事件重建完整 UI；对当前 Run 调用 GET
   /agent/runs/{run_id}，对当前 Session 调用 GET /agent/sessions/{session_id}/messages。

恢复接口不返回一个专门的“旧事件已清理”错误；available_from_sequence 是客户端
选择恢复起点的依据。

### 9.5 客户端不允许发送业务帧

不要调用 socket.send 发送 JSON、答案、pause、resume 或 cancel。服务端收到任意
业务消息后会以 1008 关闭连接。所有业务写入都必须使用 HTTP。

### 9.6 WebSocket 关闭码

| 关闭码 | 服务端含义 | 前端处理 |
| --- | --- | --- |
| 1008 | 客户端发送了业务帧，或 cursor 需要 resync | 停止当前 socket，先走 HTTP 恢复再重连 |
| 1011 | 服务端事件流暂时不可用 | 保留游标并指数退避重连 |
| 4400 | 其他握手参数/协议错误 | 停止自动重试，修正参数后再连接 |
| 4401 | Session 缺失、无效或周期复核失效 | 停止重连，刷新登录态 |
| 4403 | Origin、Workspace 成员关系或 agent.run 权限失败 | 停止重连并提示无权访问 |
| 1000/1006/其他 | 浏览器或网络导致的普通断开 | 保留游标并指数退避重连；页面主动关闭时不重连 |

推荐退避序列为 1s、2s、4s、8s……，上限 30s。4401/4403/4400 不应无限重试。

## 10. 前端恢复和状态管理

### 10.1 游标必须分开

至少维护三类游标：

| 游标 | 用途 | 存储范围 |
| --- | --- | --- |
| message sequence | Session 消息分页 | Session |
| run sequence | 单个 Run 事件分页 | Run |
| stream_sequence | WebSocket 和 Workspace 恢复 | Workspace |

绝不能把 Run 的 sequence 传给 /agent/events，也不能把 stream_sequence 传给
/agent/runs/{run_id}/events。

当前前端 stream helper 使用按 Workspace 隔离的 localStorage key：

~~~text
artifex:agent-stream-cursor:<workspace_id>
~~~

只保存成功应用的 Workspace 游标。切换 Workspace 时必须：

1. 关闭旧 WebSocket；
2. 停止旧 Workspace 的重试任务；
3. 清理内存中的旧 Run/Session 视图；
4. 读取新 Workspace 的游标；
5. 用新 workspace_id 建立连接。

不要把 Session Cookie、CSRF Token、答案或完整消息内容放进游标存储。

### 10.2 首次加载和新建任务

首次打开已有 Run：

~~~text
读取 Workspace 游标
  → 建立 WebSocket
  → GET /agent/runs/{run_id}
  → GET /agent/sessions/{session_id}/messages
  → GET /agent/runs/{run_id}/events（需要补齐 Run 时间线时）
  → 将实时事件和历史按 ID/sequence 合并
~~~

新建任务：

~~~text
建立 WebSocket
  → POST /agent/sessions（没有当前 Session 时）
  → POST /agent/sessions/{session_id}/runs
  → 并行 GET Run events + Session messages 做 hydrate
  → 等待 WebSocket 后续事件
~~~

创建响应和 WebSocket 事件可能以任意顺序到达。合并逻辑必须按 ID 去重，不能
因为先收到 run.created 就丢弃后到的创建响应，也不能因为后收到相同事件就重复
添加时间线。

### 10.3 waiting_input 表单

只有以下条件同时成立时显示问题表单：

- AgentRun.status 是 waiting_input；
- 有 message_type=input_request 的消息；
- 消息 pending_input_id 与 Run.pending_input_id 一致，或 Run 暂无该字段；
- content 中的 pending_input_version 和 checkpoint_version 都是正整数；
- questions 至少解析出一项。

提交前对每个问题做本地校验；提交 body 时使用消息/快照中的原始版本。答案提交
期间禁用重复提交，但网络重试必须复用同一个 answer Idempotency-Key。

收到 run.input_received 后只清除对应 run_id 的 pending 状态；不要清除页面上
另一个 Run 的问题。收到新的 run.input_requested 时，以新 pending_input_id
替换旧表单。

### 10.4 事件到 UI 的映射

| 事件 | UI 行为 |
| --- | --- |
| run.created | 创建 Run 卡片，记录 run_id |
| run.started | 显示执行中 |
| run.progress | 追加进度摘要；不覆盖更高 revision 的 Run 快照 |
| run.tool_called | 展示工具调用的安全摘要，不展示原始参数 |
| run.tool_result | 展示工具结果的安全摘要；若关联 Action，更新对应 Action 状态 |
| run.retry_scheduled | 显示重试中；可展示 retry_at |
| run.input_requested | 展示 input_request 问题表单 |
| run.input_received | 清理当前问题提交态，等待下一轮 |
| run.action_requested | 展示待决策 Action，并绑定 action_id/action_version |
| run.action_decided | 更新 Action 决策结果并清理待决策绑定 |
| run.tool_succeeded | 展示 Action 执行成功并清理待决策绑定 |
| run.tool_failed | 展示 Action 执行失败并清理待决策绑定 |
| run.pause_requested | 显示暂停请求中 |
| run.pause_cancelled | 显示暂停已撤回，保持执行中 |
| run.paused | 禁用执行中的按钮，显示已暂停 |
| run.resumed | 显示重新排队/执行中 |
| run.cancel_requested | 显示取消中，避免重复点击 |
| run.cancelled | 进入取消终态 |
| run.completed | 读取关联 assistant_message 并显示最终回答 |
| run.failed | 展示失败状态、error_code 和 terminal_reason |
| run.manual_repair | 展示需要人工修复；不要自动创建新 Run |
| run.manual_repair_summary | 读取关联 assistant_message，展示服务端生成的失败信息和失败原因 |

事件里的 run 投影可能比当前 HTTP 快照旧。按 revision 合并时，旧投影不能覆盖
新状态；发生不确定时以 GET /agent/runs/{run_id} 为准。

## 11. 推荐 TypeScript 类型

下面的类型是前端对公共 Agent API 的最小映射。时间字段使用 ISO string；API
client 仍应在运行时校验关键 frame，而不是只依赖 TypeScript。

~~~typescript
export type ReasoningEffort =
  | 'off'
  | 'minimal'
  | 'low'
  | 'medium'
  | 'high'
  | 'xhigh'
  | 'max'

export type AgentRunStatus =
  | 'queued'
  | 'running'
  | 'waiting_input'
  | 'waiting_decision'
  | 'paused'
  | 'cancelling'
  | 'cancelled'
  | 'completed'
  | 'failed'
  | 'manual_repair'

export type AgentQuestionOption = {
  label: string
  description?: string | null
}

export type AgentInputQuestion = {
  question_id: string
  prompt: string
  options: AgentQuestionOption[]
}

export type AgentInputRequestContent = {
  pending_input_id: string
  pending_input_version: number
  checkpoint_version: number
  questions: AgentInputQuestion[]
}

export type AgentInputResponseContent = {
  pending_input_id: string
  pending_input_version: number
  checkpoint_version: number
  answers: Record<string, string>
}

export type AgentMessage = {
  message_id: string
  session_id: string
  run_id: string | null
  sequence: number
  role: 'user' | 'assistant' | 'system'
  message_type:
    | 'user_message'
    | 'assistant_message'
    | 'system_message'
    | 'input_request'
    | 'input_response'
  content_schema_version: 'artifex-agent-message/1.0' | string
  content: Record<string, unknown>
  pending_input_id: string | null
  created_at: string
}

export type AgentRun = {
  run_id: string
  session_id: string
  supervision_session_id: string
  workspace_id: string
  created_by_actor_id: string
  workflow_name: string
  workflow_version: string
  purpose: string
  requested_mode: 'ask_me'
  effective_mode: 'ask_me'
  requested_reasoning_effort: ReasoningEffort | null
  effective_reasoning_effort: ReasoningEffort | null
  status: AgentRunStatus
  revision: number
  command_sequence: number
  last_event_sequence: number
  pending_input_id: string | null
  pending_input_version: number | null
  checkpoint_version: number | null
  budget_limits: {
    max_turns: number
    max_llm_requests: number
    max_tool_calls: number
    max_repeated_action: number
  }
  budget_usage: {
    turns: number
    llm_requests: number
    input_tokens: number
    output_tokens: number
    tool_calls: number
  }
  terminal_reason: string | null
  error_code: string | null
  created_at: string
  updated_at: string
}
~~~

请求类型：

~~~typescript
export type CreateAgentRunRequest = {
  workflow_name: string
  workflow_version: string
  purpose: string
  mode?: 'ask_me'
  reasoning_effort?: ReasoningEffort | null
  user_message: string
  budget?: Partial<AgentRun['budget_limits']>
}

export type SubmitAgentMessageRequest = {
  pending_input_id: string
  pending_input_version: number
  expected_checkpoint_version: number
  answers: Record<string, string>
}
~~~

### 11.1 Envelope 解包

业务 API client 可以将成功 envelope 解包成 data，但错误必须保留 status、code、
message、details 和 request_id：

~~~typescript
type ApiEnvelope<T> = {
  success: boolean
  data: T | null
  error: {
    code: string
    message: string
    details?: Array<{ field?: string; reason?: string }>
  } | null
  meta: {
    request_id: string
    timestamp: string
  }
}
~~~

不要让一个失败的事件页覆盖此前已经成功加载的消息；恢复失败时保留当前 UI，
显示“正在恢复/连接异常”，并根据关闭码选择重连、重新登录或停止。

## 12. 完整联调伪代码

下面是一个不绑定 React 的最小流程，展示请求边界和游标处理：

~~~typescript
async function startAgentRun(
  sessionId: string | null,
  workspaceId: string,
  userMessage: string,
) {
  // 伪代码：按 10.1 的规则构造实际 AgentEventStream，并先调用 start()。
  const stream = new AgentEventStream({
    workspaceId,
    afterSequence: readAgentStreamCursor(workspaceId),
    onEvent: handleAgentEvent,
    onStatusChange: handleStreamStatus,
    recover: recoverWorkspaceEvents,
  })
  stream.start()

  const session = sessionId
    ? { session_id: sessionId }
    : await agentApi.createSession({ title: '人岗匹配分析' })

  const idempotencyKey = createIdempotencyKey('run')
  const run = await agentApi.createRun(
    session.session_id,
    {
      workflow_name: 'person_job_matching',
      workflow_version: '1',
      purpose: '分析候选人与岗位的匹配情况',
      mode: 'ask_me',
      user_message: userMessage,
    },
    idempotencyKey,
  )

  await Promise.all([
    hydrateRunEvents(run.run_id),
    hydrateSessionMessages(run.session_id),
  ])
  return run
}

async function answerCurrentInput(run: AgentRun, input: AgentInputRequestContent) {
  const key = createIdempotencyKey('answer')
  return agentApi.submitMessage(
    run.run_id,
    {
      pending_input_id: input.pending_input_id,
      pending_input_version: input.pending_input_version,
      expected_checkpoint_version: input.checkpoint_version,
      answers: collectAndValidateAnswers(input.questions),
    },
    key,
  )
}
~~~

生产实现必须补充：

- 页面卸载时关闭 socket 和 retry timer；
- Workspace 切换时销毁旧 stream；
- frame 运行时校验；
- event_id/sequence 去重；
- 断线恢复分页上限和无进展保护；
- 409/503 的用户反馈；
- 登录过期和权限撤销处理。

## 13. Mock、代码和契约索引

权威契约与 mock：

- [静态 OpenAPI](../../contracts/api/openapi.yaml)
- [API Contracts README](../../contracts/api/README.md)
- [Session 创建请求](../../contracts/api/examples/agent-session-create-request.json)
- [Session 创建响应](../../contracts/api/examples/agent-session-created.json)
- [Run 创建请求](../../contracts/api/examples/agent-run-create-request.json)
- [Run 创建响应](../../contracts/api/examples/agent-run-accepted.json)
- [追问答案请求](../../contracts/api/examples/agent-message-submit-request.json)
- [追问答案响应](../../contracts/api/examples/agent-message-accepted.json)
- [Session 消息页](../../contracts/api/examples/agent-session-messages.json)
- [Run 事件页](../../contracts/api/examples/agent-run-events.json)
- [Workspace 事件页](../../contracts/api/examples/agent-workspace-events.json)
- [WebSocket ready](../../contracts/api/examples/agent-stream-ready.json)
- [WebSocket event](../../contracts/api/examples/agent-stream-event.json)
- [WebSocket resync](../../contracts/api/examples/agent-stream-resync-required.json)

后端实现：

- [Agent Router](../../backend/src/artifex/api/routers/agent.py)
- [Agent API Schema](../../backend/src/artifex/api/schemas/agent.py)
- [Agent 输入契约](../../backend/src/artifex/agent/contracts.py)
- [Agent 控制服务](../../backend/src/artifex/agent/control.py)
- [Workspace 事件恢复](../../backend/src/artifex/agent/stream.py)
- [Run/Checkpoint Worker](../../backend/src/artifex/agent/worker.py)
- [持久化事件投影](../../backend/src/artifex/storage/postgres/agent.py)

前端实现参考：

- [Agent API client](../../frontend/src/features/agent/api.ts)
- [Agent 类型和消息辅助函数](../../frontend/src/features/agent/types.ts)
- [Agent 事件流](../../frontend/src/features/agent/agentStream.ts)
- [Agent Run hook](../../frontend/src/features/agent/useAgentRun.ts)
- [Agent 手动联调页](../../frontend/src/features/agent-test/AgentTestPage.tsx)

实现侧注意：当前 frontend/src/features/agent/types.ts 仍有历史辅助类型与后端
公共契约不完全一致的地方，包括 options 的旧字符串映射和 Run 的 reasoning 字段
缺失。新页面应按本文和 OpenAPI 定义对齐类型；手动联调页不是公共契约的替代品。

## 14. 前端交付检查清单

请求：

- [ ] HTTP 使用 /api/v1 base，或通过现有 apiRequest 传入 /agent/...；
- [ ] fetch 使用 credentials: include；
- [ ] 所有 Agent HTTP 请求带当前 X-Workspace-ID；
- [ ] Session Cookie 的 POST 带 X-CSRF-Token；
- [ ] 创建 Run、提交答案、pause、resume、cancel 都带稳定的 Idempotency-Key；
- [ ] 重试同一业务操作时复用原 Key 和原 body；
- [ ] path/query 参数经过 URL encoding；
- [ ] 不在 Agent HTTP 中发送 API Key；

消息和状态：

- [ ] options 按对象数组解析，不按字符串数组假设；
- [ ] input_request 的问题 ID、pending_input_version 和 checkpoint_version 原样保存；
- [ ] answers 覆盖全部问题且每个值为非空字符串；
- [ ] assistant_message 从 content.text 读取最终答案；
- [ ] waiting_decision 显示为未支持的等待状态，不渲染不存在的审批按钮；
- [ ] 事件 projection 按 revision 合并，不覆盖完整 Run 字段；
- [ ] run.completed 之后读取关联 assistant_message；
- [ ] run.failed/manual_repair 显示 error_code/terminal_reason；

事件和恢复：

- [ ] WebSocket 使用 workspace_id 和 after_sequence query；
- [ ] WebSocket 不发送任何业务消息；
- [ ] ready/heartbeat 的 head_sequence 不直接当作已应用游标；
- [ ] 只用 stream_sequence 作为 Workspace 游标；
- [ ] 事件按 event_id/stream_sequence 去重；
- [ ] 事件恢复分页使用 next_after_sequence，即使 items 为空也不能停早；
- [ ] 1008 先 HTTP resync 再重连；
- [ ] 4401/4403/4400 停止无意义的自动重试；
- [ ] 切换 Workspace 时关闭旧连接并隔离旧游标；
- [ ] 事件历史缺失时用 GET Run + GET Session messages 校准。

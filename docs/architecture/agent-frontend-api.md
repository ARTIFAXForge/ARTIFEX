# Agent 前端接入 API 文档

> 版本：`artifex-agent-stream/1.0`
> 适用范围：`ask_me` Agent，会话、Run、结构化追问、状态事件和 Workspace 事件流。
> 当前实现：2026-08-28 已核对后端与前端；Session、Run、追问、暂停/恢复/取消和
> Workspace WebSocket 已进入正式 `/app` 工作台。R2 Action 人工批准/拒绝后端已实现，
> 前端目前只在开发态 `/agent-test` 验证页接入，尚待迁入正式工作台。
> `review_for_me` / `full_access` 仍未开放。

## 1. 接入原则

Agent 采用下面的传输边界：

| 传输 | 负责内容 |
| --- | --- |
| HTTP | 创建会话、创建 Run、提交答案、暂停、恢复、取消、首次加载和断线恢复 |
| WebSocket | 服务端实时下行已提交的 Agent 事件 |
| GET | 首次加载、断线恢复、事件缺失修复和状态校准；不用于周期轮询 |

前端不要通过 WebSocket 发送业务消息，也不要使用 `setInterval` 轮询 Run 状态。HTTP 写入成功后，Run 的后续状态和消息通过 WebSocket 事件更新。

OpenAPI 文件位于 [`contracts/api/openapi.yaml`](../../contracts/api/openapi.yaml)，其中的 `servers.url` 是 `/api/v1`。因此本文使用的实际 HTTP 地址为：

```text
https://example.com/api/v1/agent/...
```

WebSocket 地址为：

```text
wss://example.com/api/v1/agent/events?workspace_id=ws_default&after_sequence=0
```

## 2. 鉴权和请求约定

### 2.1 HTTP

浏览器请求必须携带现有 Session Cookie：

```javascript
credentials: "include"
```

所有 Agent HTTP 请求都需要：

```http
X-Workspace-ID: ws_default
```

以下改变状态的请求还需要现有 CSRF Token：

```http
X-CSRF-Token: <csrf-token>
```

Agent 交互接口不接受 API Key。前端不要在 Agent 请求中发送：

```http
Authorization: Bearer <api-key>
```

### 2.2 WebSocket

浏览器 WebSocket 不能自定义 `X-Workspace-ID` 和 `Authorization` Header，因此 Workspace 通过查询参数传递：

```text
GET /api/v1/agent/events?workspace_id=ws_default&after_sequence=1041
```

服务端不会直接信任这个参数，会重新校验：

- Session Cookie 是否有效；
- Origin 是否与 Host 同源；
- 当前用户是否属于 Workspace；
- 当前角色是否具有 `agent.run` 权限。

WebSocket 只允许使用 Session Cookie，不允许使用 API Key。浏览器会自动发送同源 Cookie 和 Origin，不需要也不能在 `new WebSocket()` 中设置 Header。

## 3. 统一 HTTP 响应格式

成功响应统一为：

```json
{
  "success": true,
  "data": {},
  "error": null,
  "meta": {
    "request_id": "req_xxx",
    "timestamp": "2026-08-14T10:00:00Z"
  }
}
```

失败响应统一为：

```json
{
  "success": false,
  "data": null,
  "error": {
    "code": "AGENT_RUN_STATE_CONFLICT",
    "message": "Agent Run 当前状态不允许该操作"
  },
  "meta": {
    "request_id": "req_xxx",
    "timestamp": "2026-08-14T10:00:00Z"
  }
}
```

前端应根据 `error.code` 做分支，不要根据中文 `message` 判断业务状态。

## 4. HTTP API 列表

| 方法 | 路径 | 成功状态 | 前端用途 |
| --- | --- | --- | --- |
| `POST` | `/agent/sessions` | `201` | 创建 Agent 会话 |
| `GET` | `/agent/sessions/{session_id}/messages` | `200` | 首次加载或恢复会话消息 |
| `POST` | `/agent/sessions/{session_id}/runs` | `202` | 创建并排队 Run |
| `GET` | `/agent/runs/{run_id}` | `200` | 首次加载或 WebSocket 重连后的快照校准 |
| `GET` | `/agent/actions/{action_id}` | `200` | 读取待审批 Action 的脱敏摘要和精确版本 |
| `POST` | `/agent/actions/{action_id}/decision` | `202` | 提交绑定摘要与版本的批准/拒绝决定 |
| `POST` | `/agent/runs/{run_id}/messages` | `202` | 提交结构化追问答案 |
| `GET` | `/agent/runs/{run_id}/events` | `200` | Run 级事件恢复 |
| `POST` | `/agent/runs/{run_id}/pause` | `202` | 请求暂停 |
| `POST` | `/agent/runs/{run_id}/resume` | `202` | 请求恢复 |
| `POST` | `/agent/runs/{run_id}/cancel` | `202` | 请求取消 |
| `GET` | `/agent/events` | `200` | Workspace 级事件恢复 |
| `GET` | `/agent/operations/observation` | `200` | 查询本机 Agent 观测摘要 |
| `GET` | `/agent/operations/rollout` | `200` | 查询当前 Workspace 放量状态 |

创建会话当前不要求 `Idempotency-Key`；创建 Run、提交答案、提交 Action 决定、暂停、恢复和取消必须使用 `Idempotency-Key`。建议每次用户操作生成新的 Key，并在网络重试时复用同一个 Key。

## 5. 会话 API

### 5.1 创建会话

```http
POST /api/v1/agent/sessions
X-Workspace-ID: ws_default
X-CSRF-Token: <csrf-token>
```

请求体可选：

```json
{
  "title": "人岗匹配任务"
}
```

返回 `201`，`data` 为 `AgentSession`：

```json
{
  "session_id": "agsess_xxx",
  "workspace_id": "ws_default",
  "created_by_actor_id": "user_xxx",
  "title": "人岗匹配任务",
  "created_at": "2026-08-14T10:00:00Z",
  "updated_at": "2026-08-14T10:00:00Z"
}
```

### 5.2 查询会话消息

```http
GET /api/v1/agent/sessions/{session_id}/messages?after_sequence=0&limit=100
X-Workspace-ID: ws_default
```

参数：

| 参数 | 必填 | 说明 |
| --- | --- | --- |
| `after_sequence` | 否 | 只返回大于该会话消息序号的消息，默认 `0` |
| `limit` | 否 | `1..200`，默认 `100` |

返回 `data.items` 按 `sequence` 升序排列：

```json
{
  "items": [
    {
      "message_id": "agmsg_xxx",
      "session_id": "agsess_xxx",
      "run_id": "agrun_xxx",
      "sequence": 13,
      "role": "assistant",
      "message_type": "input_request",
      "content_schema_version": "artifex-agent-message/1.0",
      "content": {
        "pending_input_id": "agin_xxx",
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
      "pending_input_id": "agin_xxx",
      "created_at": "2026-08-14T10:01:00Z"
    }
  ],
  "after_sequence": 0,
  "next_after_sequence": 13,
  "has_more": false
}
```

`message_type` 当前值包括：

```text
user_message
assistant_message
system_message
input_request
input_response
```

## 6. Run API

### 6.1 创建 Run

建议先连接 WebSocket，再调用此接口，以避免错过 `run.created`：

```http
POST /api/v1/agent/sessions/{session_id}/runs
X-Workspace-ID: ws_default
X-CSRF-Token: <csrf-token>
Idempotency-Key: run_01J...
Content-Type: application/json
```

请求体：

```json
{
  "workflow_name": "person_job_matching",
  "workflow_version": "1",
  "purpose": "分析候选人与岗位的匹配情况",
  "mode": "ask_me",
  "user_message": "请分析这个候选人是否适合该岗位",
  "budget": {
    "max_turns": 8,
    "max_llm_requests": 12,
    "max_tool_calls": 16,
    "max_repeated_action": 2
  }
}
```

当前只支持 `mode: "ask_me"`。返回 `202`，`data` 为当前 `AgentRun` 快照。创建 Run、首条用户消息、`run.created` 和 Outbox 唤醒事件在同一事务中完成。

同一个 `Idempotency-Key` 重试相同请求会返回同一个 Run；同一个 Key 携带不同请求会返回：

```text
409 AGENT_RUN_IDEMPOTENCY_CONFLICT
```

### 6.2 查询 Run 快照

```http
GET /api/v1/agent/runs/{run_id}
X-Workspace-ID: ws_default
```

只用于：

- 首次打开已有 Run；
- WebSocket 重连后校准状态；
- 事件缺失后的最终一致性修复。

不要周期性请求此接口。

`AgentRun.status` 当前值：

```text
queued
running
waiting_input
waiting_decision
paused
cancelling
cancelled
completed
failed
manual_repair
```

### 6.3 提交追问答案

```http
POST /api/v1/agent/runs/{run_id}/messages
X-Workspace-ID: ws_default
X-CSRF-Token: <csrf-token>
Idempotency-Key: answer_01J...
Content-Type: application/json
```

请求体：

```json
{
  "pending_input_id": "agin_xxx",
  "pending_input_version": 1,
  "expected_checkpoint_version": 4,
  "answers": {
    "target_job": "软件工程师"
  }
}
```

答案必须同时匹配当前 Run 的：

- `pending_input_id`；
- `pending_input_version`；
- `expected_checkpoint_version`；
- 当前问题集合。

回答成功返回 `202` 和 Run 快照，并产生 `run.input_received` 事件。相同幂等键重试会返回当前 Run 快照；载荷不同返回：

```text
409 AGENT_MESSAGE_IDEMPOTENCY_CONFLICT
```

挂起点或 Checkpoint 已变化返回：

```text
409 AGENT_INPUT_STATE_CONFLICT
```

### 6.4 Run 事件历史

```http
GET /api/v1/agent/runs/{run_id}/events?after_sequence=12&limit=100
X-Workspace-ID: ws_default
```

Run 级事件使用 `sequence` 游标。每条事件还包含 Workspace 级的 `stream_sequence`：

```json
{
  "event_id": "agevt_xxx",
  "run_id": "agrun_xxx",
  "sequence": 13,
  "stream_sequence": 1042,
  "event_type": "run.input_requested",
  "payload": {},
  "created_at": "2026-08-14T10:01:00Z"
}
```

不要把 Run 内 `sequence` 当作 Workspace WebSocket 的游标。

### 6.5 暂停、恢复、取消

三个控制接口都使用相同格式：

```http
POST /api/v1/agent/runs/{run_id}/pause
POST /api/v1/agent/runs/{run_id}/resume
POST /api/v1/agent/runs/{run_id}/cancel
X-Workspace-ID: ws_default
X-CSRF-Token: <csrf-token>
Idempotency-Key: control_01J...
Content-Type: application/json
```

请求体可省略；如果提供原因：

```json
{
  "reason": "用户主动暂停"
}
```

成功返回 `202` 和 Run 快照。状态变化通过 WebSocket 下发：

```text
run.pause_requested
run.paused
run.pause_cancelled
run.resumed
run.cancel_requested
run.cancelled
```

同一个控制 Key 重试必须复用原始 `reason` 和原始操作类型；否则返回：

```text
409 AGENT_CONTROL_IDEMPOTENCY_CONFLICT
```

### 6.6 Action 查询与人工决定

Run 进入 `waiting_decision` 后，先使用 Run 快照或 `run.action_requested` 的
`pending_action_id` 查询服务端保存的脱敏摘要：

```http
GET /api/v1/agent/actions/{action_id}
X-Workspace-ID: ws_default
```

前端必须确认返回的 `run_id`、`action_id`、`action_version` 和当前 Run 一致，再向用户展示
`tool_name`、`tool_version`、`risk_level` 与 `summary`。原始 Tool 入参不由此接口下发。

批准或拒绝使用：

```http
POST /api/v1/agent/actions/{action_id}/decision
X-Workspace-ID: ws_default
X-CSRF-Token: <csrf-token>
Idempotency-Key: decision_01J...
Content-Type: application/json
```

```json
{
  "outcome": "approve",
  "expected_action_digest": "<64 lowercase hex characters>",
  "expected_action_version": 1,
  "reason": "已核对脱敏摘要"
}
```

`outcome` 只接受 `approve` / `deny`。摘要或版本已经变化、Action 不再等待决定时返回
`409 AGENT_ACTION_STATE_CONFLICT`；权限在提交时会再次校验，失败返回
`403 AGENT_ACTION_PERMISSION_DENIED`。`202` 只表示 Decision、事件与唤醒消息已经持久化，
不表示 Tool 已成功产生业务结果；页面必须继续等待 `run.action_decided`、
`run.tool_succeeded` / `run.tool_failed` 以及最终 Run 状态。

### 6.7 Workspace 事件恢复

```http
GET /api/v1/agent/events?after_sequence=1040&limit=100
X-Workspace-ID: ws_default
```

返回：

```json
{
  "items": [
    {
      "event_id": "agevt_xxx",
      "stream_sequence": 1041,
      "session_id": "agsess_xxx",
      "run_id": "agrun_xxx",
      "run_sequence": 12,
      "event_type": "run.started",
      "run": {
        "run_id": "agrun_xxx",
        "session_id": "agsess_xxx",
        "status": "running",
        "revision": 2,
        "last_event_sequence": 12
      },
      "message": null,
      "payload": {
        "status": "running",
        "revision": 2
      },
      "occurred_at": "2026-08-14T10:00:03Z"
    }
  ],
  "after_sequence": 1040,
  "next_after_sequence": 1041,
  "has_more": false,
  "head_sequence": 1041
}
```

Workspace 事件页中的：

- `stream_sequence`：Workspace 内全局递增游标；
- `run_sequence`：该 Run 内递增序号；
- `head_sequence`：服务端当前已提交日志头部。

## 7. WebSocket 下行协议

### 7.1 建立连接

```javascript
const workspaceId = "ws_default";
const afterSequence = 1041;
const scheme = location.protocol === "https:" ? "wss" : "ws";
const socket = new WebSocket(
  `${scheme}://${location.host}/api/v1/agent/events` +
    `?workspace_id=${encodeURIComponent(workspaceId)}` +
    `&after_sequence=${afterSequence}`,
);
```

同源页面下，浏览器会自动携带 Session Cookie。不要给 WebSocket 添加业务 Header，也不要发送 API Key。

### 7.2 `connection.ready`

鉴权成功且游标可用时，服务端首先发送：

```json
{
  "type": "connection.ready",
  "schema_version": "artifex-agent-stream/1.0",
  "connection_id": "agconn_xxx",
  "generation": 1,
  "workspace_id": "ws_default",
  "head_sequence": 1041,
  "heartbeat_interval_ms": 30000
}
```

`head_sequence` 只是建立连接时的日志头部。前端应以实际收到的 `agent.event.event.stream_sequence` 更新恢复游标。

### 7.3 `agent.event`

```json
{
  "type": "agent.event",
  "schema_version": "artifex-agent-stream/1.0",
  "event": {
    "event_id": "agevt_xxx",
    "stream_sequence": 1042,
    "session_id": "agsess_xxx",
    "run_id": "agrun_xxx",
    "run_sequence": 13,
    "event_type": "run.input_requested",
    "run": {
      "run_id": "agrun_xxx",
      "session_id": "agsess_xxx",
      "status": "waiting_input",
      "revision": 5,
      "last_event_sequence": 13
    },
    "message": {
      "message_id": "agmsg_xxx",
      "session_id": "agsess_xxx",
      "run_id": "agrun_xxx",
      "sequence": 13,
      "role": "assistant",
      "message_type": "input_request",
      "content_schema_version": "artifex-agent-message/1.0",
      "content": {
        "pending_input_id": "agin_xxx",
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
      "pending_input_id": "agin_xxx",
      "created_at": "2026-08-14T10:01:00Z"
    },
    "payload": {
      "pending_input_id": "agin_xxx"
    },
    "occurred_at": "2026-08-14T10:01:00Z"
  }
}
```

当前事件类型：

```text
run.created
run.started
run.retry_scheduled
run.input_requested
run.input_received
run.pause_requested
run.pause_cancelled
run.paused
run.resumed
run.cancel_requested
run.cancelled
run.completed
run.failed
run.manual_repair
```

前端处理事件时应同时使用 `event.event_type` 和 `event.run`：

- `run` 是事件对应的持久化 Run 状态投影，可能为 `null`；
- `message` 是事件关联的持久化消息，可能为 `null`；
- `payload` 是事件类型相关的附加数据，不能替代 `run` 或 `message`；
- 可以用 `event_id` 或 `stream_sequence` 去重。

当前引擎使用 `ainvoke`，所以暂不发送 `assistant.delta`。最终回答会持久化为 `assistant_message`，并通过 `run.completed` 的关联消息恢复。

### 7.4 `connection.heartbeat`

服务端约每 30 秒发送应用层心跳：

```json
{
  "type": "connection.heartbeat",
  "schema_version": "artifex-agent-stream/1.0",
  "head_sequence": 1042,
  "sent_at": "2026-08-14T10:01:30Z"
}
```

心跳不需要回复。收到心跳可以更新连接健康状态，但不能把 `head_sequence` 直接当成已处理游标。

### 7.5 `connection.resync_required`

当客户端游标早于服务端仍保留的最早事件，或者游标大于当前日志头部时，服务端发送：

```json
{
  "type": "connection.resync_required",
  "schema_version": "artifex-agent-stream/1.0",
  "reason": "cursor_gap",
  "requested_after_sequence": 1000,
  "available_from_sequence": 1020,
  "head_sequence": 1042
}
```

随后连接以 `1008` 关闭。前端应调用 HTTP 恢复接口：

```http
GET /api/v1/agent/events?after_sequence=1000&limit=100
X-Workspace-ID: ws_default
```

恢复完成后，从 HTTP 返回的 `next_after_sequence` 重新建立 WebSocket。若旧事件已经被清理，服务端只能从 `available_from_sequence` 开始返回；此时应结合 `GET /agent/runs/{run_id}` 做最终状态校准。

### 7.6 连接关闭码

| 关闭码 | 含义 | 前端处理 |
| --- | --- | --- |
| `1008` | 客户端发送业务消息，或游标需要恢复 | 停止当前连接；按 resync 流程恢复后重连 |
| `1011` | 服务端事件流暂时不可用 | 指数退避重连，并保留上次成功游标 |
| `4401` | Session Cookie 缺失、无效或过期 | 跳转登录或刷新登录态 |
| `4403` | Origin、Workspace 或权限校验失败 | 停止重连并提示无权访问 |
| `4400` | 其他握手参数错误 | 修正参数后再连接 |

## 8. 推荐的前端状态和恢复流程

### 8.1 页面首次打开

```text
进入 Workspace/会话页面
  → 读取本地 lastStreamSequence
  → 建立 WebSocket
  → GET /agent/sessions/{session_id}/messages
  → GET /agent/events?after_sequence=lastStreamSequence（需要时）
  → 更新页面状态
```

新建任务时：

```text
建立 WebSocket
  → POST /agent/sessions
  → GET 会话消息
  → POST /agent/sessions/{session_id}/runs
  → 等待 WebSocket 的 run.created/run.started/... 事件
```

### 8.2 断线恢复

前端只持久化已经成功处理的 `stream_sequence`，例如：

```javascript
function applyEvent(frame) {
  const event = frame.event;

  // 先做 event_id/stream_sequence 去重，再更新 UI。
  if (event.run) updateRun(event.run);
  if (event.message) updateMessage(event.message);
  updateEventTimeline(event);

  lastStreamSequence = event.stream_sequence;
  localStorage.setItem(
    `agent:last-stream-sequence:${event.session_id}`,
    String(lastStreamSequence),
  );
}
```

重连时使用上一次成功处理的游标：

```javascript
function connectAgentStream(workspaceId, afterSequence) {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  const url = new URL(`${scheme}://${location.host}/api/v1/agent/events`);
  url.searchParams.set("workspace_id", workspaceId);
  url.searchParams.set("after_sequence", String(afterSequence));

  const socket = new WebSocket(url);
  socket.onmessage = (message) => {
    const frame = JSON.parse(message.data);

    if (frame.type === "connection.ready") {
      markStreamConnected(frame.connection_id);
      return;
    }
    if (frame.type === "agent.event") {
      applyEvent(frame);
      return;
    }
    if (frame.type === "connection.heartbeat") {
      markStreamHealthy(frame.head_sequence);
      return;
    }
    if (frame.type === "connection.resync_required") {
      socket.close();
      recoverWorkspaceEvents(frame.requested_after_sequence);
    }
  };
  return socket;
}
```

`recoverWorkspaceEvents()` 应循环读取 `has_more`，每一页成功应用后使用 `next_after_sequence` 请求下一页；全部应用后再建立 WebSocket。重连建议使用指数退避，例如 `1s → 2s → 4s → 8s`，并设置最大退避上限。

### 8.3 事件和消息的 UI 映射

| 事件 | 页面行为 |
| --- | --- |
| `run.created` | 创建 Run 卡片，记录 `run_id` |
| `run.started` | 显示运行中 |
| `run.retry_scheduled` | 显示重试中和下一次尝试时间 |
| `run.input_requested` | 从 `message.content.questions` 渲染问题表单 |
| `run.input_received` | 清除提交中的问题状态，显示已收到答案 |
| `run.action_requested` | 读取 `pending_action_id` 并加载服务端脱敏摘要，显示批准/拒绝界面 |
| `run.action_decided` | 显示决定结果，等待后续 Tool 与 Run 事件，不提前包装为执行成功 |
| `run.tool_succeeded` | 显示 Tool 已产生成功回执；最终业务事实仍可按资源 API 回读 |
| `run.tool_failed` | 显示 Tool 执行失败与安全错误摘要，不自动重复批准 |
| `run.pause_requested` | 显示暂停请求中 |
| `run.paused` | 禁用运行中的操作，显示已暂停 |
| `run.pause_cancelled` / `run.resumed` | 恢复运行状态 |
| `run.cancel_requested` | 显示取消中 |
| `run.cancelled` | 结束 Run 并显示已取消 |
| `run.completed` | 读取关联的 `assistant_message` 并显示结果 |
| `run.failed` | 显示失败原因和错误码 |
| `run.manual_repair` | 显示需要人工修复，不要自动重试 |

## 9. 常见错误码

| HTTP | 错误码 | 处理建议 |
| --- | --- | --- |
| `400` | `VALIDATION_ERROR` | 修正请求字段、查询参数或缺失 Header |
| `401` | 通用未登录错误 | 刷新登录态或跳转登录 |
| `403` | 通用权限/CSRF 错误 | 检查 Workspace 和 CSRF Token |
| `404` | `AGENT_SESSION_NOT_FOUND` / `AGENT_RUN_NOT_FOUND` | 清理失效页面状态，重新加载资源 |
| `409` | `AGENT_RUN_IDEMPOTENCY_CONFLICT` | 不要复用已绑定其他请求的 Run Key |
| `409` | `AGENT_MESSAGE_IDEMPOTENCY_CONFLICT` | 不要复用已绑定其他答案的 Message Key |
| `409` | `AGENT_CONTROL_IDEMPOTENCY_CONFLICT` | 使用与原操作相同的控制参数重试，或生成新 Key |
| `409` | `AGENT_INPUT_STATE_CONFLICT` | 重新 GET 消息/Run，使用最新追问版本 |
| `409` | `AGENT_RUN_STATE_CONFLICT` | 以最新 Run 快照为准，不强行覆盖状态 |
| `409` | `AGENT_ACTION_STATE_CONFLICT` | 重新 GET Action/Run，不能对旧版本重复决定 |
| `403` | `AGENT_ACTION_PERMISSION_DENIED` | 当前主体或业务权限不足，停止提交决定 |
| `503` | `AGENT_RUNS_UNAVAILABLE` | 等待服务恢复；不要快速循环重试 |

## 10. 前端实现检查清单

- [x] HTTP 请求使用 `/api/v1`，并带 `credentials: "include"`。
- [x] HTTP 请求带 `X-Workspace-ID`；写请求带 `X-CSRF-Token`。
- [x] 创建 Run、提交答案、Action 决定、暂停、恢复、取消都带 `Idempotency-Key`。
- [x] WebSocket 使用 `workspace_id` 查询参数，不发送 API Key。
- [x] WebSocket 建立后再创建 Run，避免错过首个事件。
- [x] 只使用 `stream_sequence` 作为 Workspace 恢复游标。
- [x] 收到事件后先去重，再更新 UI，最后持久化游标。
- [x] 断线后通过 GET 恢复，再用恢复后的游标重连。
- [x] `connection.resync_required` 后不直接从旧游标重连。
- [x] 不通过 WebSocket 发送业务消息。
- [x] 不使用 `setInterval`、`startPolling` 做 Run 周期轮询。
- [x] 开发态 `/agent-test` 的 R2 Action 只展示服务端脱敏摘要，并绑定最新 `action_digest` / `action_version` 决策。
- [x] 同一 R2 Action 决策交互已在正式 `/app` Agent 工作台（`ExecutionStream` + `useAgentRun.decideAgentAction`）。
- [ ] 在真实部署补 Worker/Receipt E2E：HTTP 成功不等于领域资源已落终态。

## 11. 参考契约和示例

- [静态 OpenAPI](../../contracts/api/openapi.yaml)
- [Workspace 事件恢复示例](../../contracts/api/examples/agent-workspace-events.json)
- [WebSocket ready 示例](../../contracts/api/examples/agent-stream-ready.json)
- [WebSocket event 示例](../../contracts/api/examples/agent-stream-event.json)
- [WebSocket resync 示例](../../contracts/api/examples/agent-stream-resync-required.json)
- [后端 Agent Router](../../backend/src/artifex/api/routers/agent.py)
- [事件流查询与恢复服务](../../backend/src/artifex/agent/stream.py)
- [当前 Agent 运行时规格](./agent-runtime-spec.md)
- [当前实现与报告口径](../evaluation/current-implementation-status.md)

# API Contracts

本目录保存前后端共同遵守的 API 契约。

## 文件说明

```text
contracts/api/
├── openapi.yaml
└── examples/
```

- `openapi.yaml`：接口路径、请求参数、响应结构、错误响应和 schema 定义。
- `examples/`：前端可直接使用的 mock JSON，所有文件都使用统一响应格式。
- Agent 前端联调总指南见 [Agent 前端接入 API 文档](../../docs/architecture/agent-frontend-api.md)，包括 HTTP/WS、消息 content、状态机、幂等和断线恢复。
- `/agent/events` 的 `x-websocket`：描述只下行的 Workspace Agent 事件流、
  鉴权、查询参数、服务端消息和关闭码；WebSocket 不属于 OpenAPI 原生能力，
  因此使用扩展字段记录契约。

## 前端开发方式

前端后端未完成时，优先使用 `examples/` 中的数据完成页面和交互。

建议流程：

1. API client 的类型和字段以 `openapi.yaml` 为准。
2. 页面开发时使用 `examples/*.json` 作为 mock 响应。
3. 后端接口完成后，将 mock base URL 切换为真实 API base URL。
4. 如果真实响应和 `openapi.yaml` 不一致，以契约为准修正后端或提交契约变更。

## Mock 覆盖范围

当前示例覆盖：

- 服务健康检查。
- 数据源列表、导入任务和逐条失败明细。
- 岗位列表和岗位详情。
- 新岗位发现候选。
- 既有岗位能力演化。
- 技能列表。
- 岗位图谱和领域全景图谱。
- 简历解析。
- 人岗匹配。
- 改进建议和学习路径。
- 评测集、评测结果和失败样本。
- 审计日志。
- Agent 会话、Run、消息、Run 事件和 Workspace 事件恢复。
- Agent WebSocket ready、event 和 resync-required 服务端帧。
- 参数校验错误。

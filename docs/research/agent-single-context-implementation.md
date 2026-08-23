# Agent 单上下文实现工作说明

## 目标

让同一个 `agent_session` 下的多次 Run 共享有序对话上下文。Session 的持久化消息序列是唯一事实来源；每次 Run 恢复时加载此前已完成的用户、助手和系统消息，并将其投影给 Planner。

## 已实现内容

- 新增 `artifex.agent.context`：定义上下文消息、轻量 token 估算和有序历史裁剪。
- `DurableAgentGraphRunner` 在启动 Run 时按 `agent_messages.sequence` 加载当前 Session 的历史，不把当前用户消息重复放入历史。
- 历史写入 LangGraph 初始 checkpoint，后续工具调用、追问恢复和崩溃恢复继续使用同一份上下文。
- Planner 请求新增 `context_history`，模型可以同时看到历史消息、当前用户消息、工具观察和追问回答。
- 默认上下文预算为 12,000 个估算 token；超过预算时保留最新完整消息，并插入明确的压缩标记，避免静默丢失上下文。
- `/agent-test` 页面在对话标题区域显示“单上下文”、消息数量和估算 token 数，现有会话消息恢复/全量校准流程继续生效。
- 调试面板现在分开展示 Session 总消息数和当前 Planner 上下文条数，并可展开查看实际上下文文本、角色、序号和 token 估算。

## 数据与边界

上下文只读取 `agent_messages` 中的 `user_message`、`assistant_message` 和 `system_message`。`input_request` 与 `input_response` 仍由现有挂起输入协议处理，工具调用与工具结果仍由 Run 的 checkpoint、观察和事件记录负责。这样不会创建第二套历史存储，也不会改变已有 API 路径、消息序列或幂等语义。

当前压缩是 provider-neutral 的确定性裁剪，会保留最新消息并添加 `[Earlier conversation compacted: ...]` 标记；后续若接入模型摘要器，只需替换上下文压缩函数，不改变 Session、Run 和前端协议。

## 验证记录

- 后端：`uv run ruff check`（单上下文相关文件）通过。
- 后端：`tests/unit/test_agent_context.py`、`test_agent_query.py`、`test_agent_planner.py` 共 33 项通过。
- 前端：`npm run build` 通过。
- 前端全量测试：350 项通过，1 项既有 `agentLogic` 未知事件标签断言失败，与本次单上下文改动无关。
- 前端 `npm run lint` 在本机长时间无输出后停止，未取得可报告的退出结果。
- 浏览器页面验证：浏览器运行时未能连接本地页面，阻塞原因为受信路径错误；页面构建产物已通过 TypeScript/Vite 构建验证。

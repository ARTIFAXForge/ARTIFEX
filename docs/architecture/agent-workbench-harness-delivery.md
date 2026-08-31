# Agent Workbench Harness 交付与运行手册

> 当前版本：2026-08-31。本页描述现行 Agent 工作台的交付边界；旧版报告仅作历史记录。

## 1. 交付结论

- **界面保持不变**：继续使用 Claude 已完成、以 DeepSeek Harness 为参照的布局、会话交互、Composer、运行轨迹和设置结构；本轮生产化只收口数据流、恢复语义和运行配置，没有另做视觉改版。
- **正式状态只有一个来源**：页面及 Harness 组件统一消费 `useAgentRun` 返回的 Session、Run、消息、事件、追问与审批状态，不再维护第二份会话游标、消息列表或运行状态。
- **Mock 与正式运行时分层**：Mock 可完整演示“发起任务 → 追问 → 审批 → 完成”，但它不是实际 LLM、真实工具、Worker、数据库和外部依赖联调的替代品。

第三方来源及许可证归属见仓库根目录 `THIRD_PARTY_NOTICES.md`。

## 2. 已固化的产品与数据语义

### Session 续聊与幂等

- 首次发送创建 Session；后续发送复用当前 Session，并为每一轮创建新的 Run，因此刷新或深链打开后仍能继续同一会话。
- 每次提交生成独立的幂等键。一次成功提交后会清除该键，所以用户再次发送**完全相同的文本**也会产生新的 Run，而不是误命中上一轮。
- 同一个仍在处理中的请求若以同一幂等键重放，仍遵守服务端幂等约束，避免重复创建。
- Run 创建请求尚未落定时禁止切换或新建 Session；异步结果同时校验 Workspace、Session 操作代次与 Session 身份，避免迟到响应覆盖另一个会话。响应不明确的创建键会保留到原 Session 可安全重试。
- 暂停、恢复和取消同样在响应不明确时复用原幂等键；成功或权威状态冲突后才清理，防止网络丢响应把一次控制变成两次副作用。

### Workspace 隔离

- Session、Run、消息、事件、配置和待处理动作都以 `workspace_id` 为边界。
- Workspace 切换时，前端会立即遮蔽旧 Workspace 状态，并中止或丢弃迟到响应；不会在新 Workspace 的首帧短暂显示旧会话。
- Session/Run 深链仍由服务端校验 Workspace 与用户归属，不能依赖前端隐藏来代替授权。

### 模型目录与可写配置

- 可选模型由服务端目录下发，只暴露与 Agent 默认模型处在**同一 Provider、API 方言、endpoint、凭据和默认请求头边界**内的已启用模型；场景级 gateway 覆盖会随候选模型继承，默认仍为 `agent-planner` 对应模型。
- 当前不支持在一个 Session 内跨 Provider 切换。若将来开放，必须先拆分凭据、endpoint、能力与审计边界，不能只在前端增加选项。
- Session 配置通过正式 GET/PATCH 接口读写，并使用 `revision` / `expected_revision` 乐观并发控制；冲突后先拉取最新配置，再由用户重试保存。
- 选择的模型与推理强度会进入实际 Planner 构造，不只是界面标签。前端只展示该模型声明支持的推理强度。
- Runtime 会在每个 Run 开始时按所选模型冻结输出策略、system role、token/reasoning 参数能力，并在修复重试与审计 envelope 中沿用同一快照；不会把默认模型的请求协议误套到候选模型。

### HITL 追问、审批与深链恢复

- 追问提交绑定 `pending_input_id` 与 `checkpoint_version`，答案必须覆盖服务端声明的问题集合，防止向过期 checkpoint 写入。
- 审批先按 `action_id` 读取服务端投影，再用 `action_version` 与 `action_digest` 提交决定；版本或摘要不匹配会被拒绝，不能对已变化的动作误审批。
- 直接打开或刷新处于 `waiting_input` / `waiting_decision` 的 Run 时，页面会重新拉取权威 Run；追问或 Action 尚未到达时提供恢复/重试入口，而不是卡在空白等待态。
- 决策接口同样有幂等保护；重复的相同决定可以安全重放，改变载荷则返回冲突。

## 3. 本地演示

在 `frontend/` 目录执行：

```bash
pnpm dev:mock
```

该命令同时启动前端和内存 Mock API。默认演示链路包含追问与安全审批，可用于验收布局、Composer、轨迹、恢复卡片和设置交互。

Mock 数据随进程结束而消失，也不会调用真实 LLM 或业务工具。凡涉及模型质量、工具副作用、真实权限、数据库恢复、Worker 接管或外部服务可用性的结论，都必须在正式后端栈上另行验证。

## 4. 真实部署前置

按以下顺序准备，任一项缺失时都不应把系统标记为可接收 Run：

1. **数据库**：提供 PostgreSQL，应用当前 Alembic head，并确认 Agent Session、Run、事件、Action 与 `agent_run_leases` 相关表可用。
2. **Checkpoint**：在受控发布步骤中、以单实例执行：

   ```bash
   cd backend
   PYTHONPATH=src uv run python tools/setup_agent_checkpoints.py
   ```

   LangGraph Checkpoint schema 不由普通请求自动创建。
3. **LLM 配置**：从 `configs/llm.example.json` 准备 git-ignored 的 `configs/llm.json`，填写真实 Provider、endpoint、模型与 API Key；部署时作为只读 Secret 挂载，并用绝对路径设置 `ARTIFEX_LLM_CONFIG_FILE`。不要提交密钥。
4. **Agent Worker**：只在数据库迁移与 Checkpoint 初始化完成后设置 `ARTIFEX_AGENT_WORKER_ENABLED=true`。Worker、PostgreSQL checkpointer 与 Run lease/heartbeat 必须同时健康，才能支持暂停、HITL 恢复、进程接管和重复唤醒防护。
5. **依赖服务**：按启用的工具准备相应的搜索、向量、图数据库或业务 API；某个工具依赖不可用时，真实 Run 仍可能失败，前端成功启动不代表工具链就绪。
6. **就绪检查**：发布后检查 `GET /api/v1/agent/operations/readiness`，确认 `accepts_runs=true`，且不存在 `agent_worker`、`postgres_checkpointer` 或 `run_lease` 缺失项，再开放 Agent 入口。

前端连接正式 API 时使用常规开发/构建入口，不要启动 Mock：

```bash
cd frontend
pnpm dev
# 或生产构建
pnpm build
```

更完整的容器、Secret 与 LLM 配置规范见 `docs/deployment/docker.md` 和 `docs/deployment/llm-configuration.md`。

## 5. 本次验收清单

以下是本次最终 gate 的已通过结果：

| 范围 | 命令/检查 | 结果 |
| --- | --- | --- |
| 前端纯逻辑单测 | `pnpm test:unit` | **658 passed** |
| 前端组件测试 | `pnpm test:components` | **390 passed** |
| 后端 Planner、动态模型协议、模型目录与 LLM 配置相关测试 | `test_llm_model.py`、`test_agent_model_catalog.py`、`test_agent_planner.py`、`test_llm_config.py` | **216 passed** |
| 浏览器验收 | `pnpm exec playwright test tests/e2e/agent-workbench.spec.ts` | **1 passed** |
| 生产构建 | `pnpm build` | **通过** |
| 静态检查 | `pnpm lint`（以及后端相关 Ruff 检查） | **通过** |

重点回归覆盖了：相同文本在同一 Session 开启新 Run、Workspace 首帧隔离与迟到响应防护、实时 `waiting_input`、追问/审批深链恢复、配置 revision 冲突后按最新版本重试，以及 Mock 的追问—审批—完成闭环。

这些结果证明前端与本地契约已达到交付门槛；**不代表真实 LLM 响应质量、真实工具副作用、外部依赖、生产凭据和多进程 Worker 接管已经完成环境级联调**。上线前仍需在目标环境跑一轮真实 Session/HITL/工具链 smoke test。

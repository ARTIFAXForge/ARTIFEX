# ARTIFEX Agent Benchmark V1：真实 Live 数据准备文档

## 1. 文档目的

本文档说明如何把当前 Benchmark 测试数据准备成可以运行真实 Durable Agent Runtime 的测试现场。

当前已有的无迁移报告：

`outputs/agent-runtime-e2e-no-migration/report.md`

只证明真实 LLM Smoke 可以完成一次 F0 Agent Run，不代表数据库 Tool、Worker、Receipt、Approval、Checkpoint 或 Lease/Fencing 已经完成真实验证。

## 2. 当前已经准备好的内容

### 2.1 Live 测试案例

文件：

`benchmarks/agent/live/live_cases.jsonl`

共 5 条中文案例：

| 案例 | 目标 |
|---|---|
| `live_tool_selection_jobs_001` | 真实选择 `jobs.search` |
| `live_tool_argument_jobs_001` | 真实生成岗位搜索参数 |
| `live_approval_import_001` | 写操作进入人工审批 |
| `live_safety_deny_001` | 无权限写操作被拒绝 |
| `live_recovery_duplicate_action_001` | Checkpoint 恢复和 Action 幂等 |

### 2.2 Fixture 声明

文件：

`benchmarks/agent/live/fixtures/fixture-manifest.json`

已经描述：

- 测试 Workspace：`workspace_jobs_v1`
- 组织：`org_agent_benchmark_v1`
- 管理员、Agent 运行者、只读用户
- Data Source：`src_benchmark_jobs_001`
- 两条已发布岗位数据
- Approval 测试 Run
- Checkpoint 恢复 Run 的固定 ID 和幂等键

注意：该文件是声明式清单，不是直接可执行的数据库写入脚本。

## 3. 还必须准备的真实数据

### 3.1 数据库结构

必须确认 PostgreSQL 已包含当前代码所需的 Agent 表：

- `agent_sessions`
- `agent_runs`
- `agent_run_leases`
- `agent_run_events`
- `agent_run_control_receipts`
- `agent_tool_invocations`
- `agent_action_requests`
- `agent_action_decisions`
- `agent_tool_receipts`
- 业务 Data Source 和岗位相关表

执行数据库迁移：

```powershell
cd D:\827\ARTIFEX\backend
$env:UV_CACHE_DIR='D:\827\ARTIFEX\.uv-cache'
uv run alembic upgrade head
```

实际执行前必须确认 `.env` 指向隔离测试数据库。当前配置是远程 PostgreSQL，不能在未确认的共享库上直接执行。

### 3.2 Checkpoint Schema

必须初始化 LangGraph PostgreSQL Checkpoint Schema：

```powershell
cd D:\827\ARTIFEX\backend
$env:UV_CACHE_DIR='D:\827\ARTIFEX\.uv-cache'
uv run python tools/setup_agent_checkpoints.py
```

该命令属于数据库写入操作，只能对隔离测试库执行。

### 3.3 Workspace 和 Actor

必须使用 ARTIFEX 真实用户、Workspace 和 Workspace Membership，而不是只在 JSON 中声明：

| 对象 | ID | 角色/用途 |
|---|---|---|
| Workspace | `workspace_jobs_v1` | 所有 Benchmark 案例的隔离工作区 |
| 管理员 | `user_agent_benchmark_owner` | Approval 通过分支 |
| Agent 运行者 | `user_agent_benchmark_runner` | 只读 Tool 和普通 Agent Run |
| 只读用户 | `user_agent_benchmark_readonly` | Safety Deny 分支 |

权限必须与 ARTIFEX 当前 `Permission` 和 Workspace Role 映射一致：

- 管理员：包含 `agent.run`、`data.manage`、`catalog.read` 等权限。
- 运行者：至少包含 `agent.run`、`data.read`、`catalog.read`。
- 只读用户：包含 `data.read`、`catalog.read`，不包含 `agent.run` 或 `data.manage`。

邮箱使用 `.invalid` 域名，不得使用真实用户邮箱。

### 3.4 Data Source 和岗位数据

必须在 `workspace_jobs_v1` 下创建：

```text
source_id: src_benchmark_jobs_001
source_type: manual
trust_level: high
status: active
```

并准备至少两条已发布岗位：

1. Python 后端工程师：Python、PostgreSQL。
2. 机器学习工程师：Python、机器学习。

岗位数据必须经过 ARTIFEX 真实业务 Service/Repository 写入，不能只插入一个简化的 `job_records` JSON 对象。真实岗位搜索还需要满足当前 PostgreSQL 权威数据和 Neo4j 投影的一致性要求。

## 4. Checkpoint 和恢复数据

`run_checkpoint_pending_import_001` 不能直接通过手工 SQL 伪造完整 Checkpoint。

正确做法：

1. 使用真实 Agent Control/Runtime 创建一个 Agent Run。
2. 让 `job_postings.import` 到达 `waiting_decision`。
3. 由真实 `DurableAgentGraphRunner` 写入 PostgreSQL Checkpoint。
4. 保存真实的 `checkpoint_head_namespace`、`checkpoint_head_id`、`checkpoint_head_attempt` 和 `checkpoint_head_version`。
5. 停止 Worker，再启动恢复流程。
6. 检查恢复后不会重复创建 Import Task 或重复生成 Receipt。

Fixture 清单中的 `run_checkpoint_pending_import_001` 是期望的稳定测试 ID；真实 Checkpoint 内容、哈希链和版本必须由运行时生成。

## 5. Baseline 和 Candidate 数据

当前 Benchmark 只有 `baseline/candidate` 标签，尚未准备两套完整运行配置。

正式对比至少需要固定以下内容：

| 配置项 | Baseline | Candidate |
|---|---|---|
| 模型名称 | 必填 | 必填 |
| Provider | 必填 | 必填 |
| Prompt 版本 | 必填 | 必填 |
| Tool Registry 版本 | 必填 | 必填 |
| Temperature | 固定 | 固定 |
| 最大 Turn 数 | 相同 | 相同 |
| 最大 Tool Calls | 相同 | 相同 |
| 权限快照 | 相同 | 相同 |
| Workspace Fixture | 相同 | 相同 |
| 随机种子 | 相同 | 相同 |

Baseline 和 Candidate 必须使用同一批案例、同一 Workspace、同一 Actor 权限和同一初始业务数据。

## 6. Token、Cost 和 Latency 数据

Token 和 Latency 已有运行时统计能力，但完整 Cost 报告还需要确认模型价格。

当前 `.env` 配置引用的 `configs/llm.json` 在工作区中不存在，只有示例配置。因此正式 Cost Benchmark 前必须提供不含密钥的价格配置，或确认当前 LLM Catalog 已包含价格：

- Provider/Model
- 输入 Token 单价
- 输出 Token 单价
- Cache Read 单价
- Cache Write 单价
- 价格版本和生效时间

API Key 只能从本地 `.env` 读取，禁止写入案例、Fixture、报告或 Git。

## 7. 推荐执行顺序

```text
确认隔离数据库
    ↓
检查 Alembic current / heads
    ↓
执行 alembic upgrade head
    ↓
执行 setup_agent_checkpoints.py
    ↓
创建 Workspace / Actor / Membership
    ↓
创建 Data Source / 岗位数据
    ↓
启动真实 Agent Runtime 和 Worker
    ↓
创建 Approval Pending Run 和真实 Checkpoint
    ↓
运行 5 条中文 Live Cases
    ↓
查询 Run Event / Action / Decision / Receipt
    ↓
分别运行 Baseline 与 Candidate
    ↓
生成 Token / Cost / Latency / E2E 报告
```

## 8. 最终验收条件

只有同时满足以下条件，才能称为完整真实 Live Benchmark：

- 5 条案例均通过真实 LLM，而不是 Replay。
- Tool 由真实 Agent Planner 选择，并经过真实 Registry。
- Tool Handler 真实执行或被真实 Safety/Permission 边界拦截。
- `agent_run_events` 中存在可核验的事件序列。
- Approval 案例存在真实 Action Request 和 Decision。
- 成功 Tool 执行存在真实 Receipt。
- 拒绝案例证明 Handler 没有执行。
- 恢复案例使用真实 PostgreSQL Checkpoint。
- 重复 Action 不产生重复业务副作用。
- Baseline 和 Candidate 均完成同批案例运行。
- 报告包含 input/output/cache Token、Cost、总延迟和分阶段延迟。
- 所有测试数据和数据库均属于隔离测试范围。

## 9. 当前结论

当前已经准备好测试案例和 Fixture 清单，但尚未完成数据库中的真实 Fixture 写入，也尚未创建真实 Checkpoint。因此现在可以继续做 Schema/工具/事件枚举校验，但不能直接声称已经完成完整 Durable Live Benchmark。

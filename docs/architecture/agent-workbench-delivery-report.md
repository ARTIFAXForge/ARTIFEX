> 当前版本见 [`agent-workbench-harness-delivery.md`](./agent-workbench-harness-delivery.md)，本文保留为历史记录。

# Agent 工作台 · 交付报告

> **2026-08-30：本报告描述的三栏界面已改版成对话式。** 工件面板、意图标签、执行模式开关
> 与左栏数据源页脚已删除，设计画板 1b/1c/1d 对应的界面不再存在。报告里关于运行时数据层
> （Session、Run、事件、追问、R2 审批）的验证仍然成立；关于界面形态的部分只当历史读。
>
> 配套阶段一审计见 [`agent-workbench-gap-analysis.md`](./agent-workbench-gap-analysis.md)。
> 本文只记录**已验证的事实**：每条结论都有测试命令或真实请求作为证据。

---

## 一、设计覆盖矩阵（落地状态）

设计交付包 `design_handoff_agent_window/` 共 5 张画板。1e 是规范图，不落地。

| 画板 | 状态 | 说明 |
| --- | --- | --- |
| **1a 主界面 · 新岗位发现** | ✅ 已落地 | 三栏壳（顶栏 46 / 任务轨道 250 / 执行流 560 / 工件面板 flex）、用户指令卡、执行阶段块、工具调用卡（折叠↔展开）、Agent 结论、进度行、意图 pill、指令输入、工件标签栏、裁决条 |
| **1b 变更 diff + 逐项裁决** | ✅ 已落地（工件面板内） | `变更记录` tab 渲染真实 `EvolutionEventData`（`+ ~ −` 符号 + 虚实边框），并提供**逐项**采纳/忽略，提交到真实 `approveJobEvolution` |
| **1c 全景图谱** | ⚠️ 部分 | `能力图谱` tab 渲染真实 `getJobGraph` 的技能关系与证据边计数。**未做力导向画布**：仓库已有 `GraphsPage` / `GraphRAGVisualizationPage` 承担该职责，重写会造出第二套图渲染 |
| **1d 匹配诊断** | ⚠️ 部分 | `匹配报告` tab 渲染真实 `MatchDetail`：52px 总匹配度 + 6px 进度条、维度匹配 2×2、技能缺口、加分项。**未做左栏简历上传与学习路径时间轴**：上传属简历解析窗口范围（C6） |
| **1e 信息架构** | — | 规范图，按设计不落地 |

### 逐区域覆盖（1a 基准）

| 区域 | 状态 | 数据来源 |
| --- | --- | --- |
| 顶栏品牌 / 面包屑 | ✅ | `intent.label` + `run.purpose` |
| 运行胶囊（呼吸点 + 计时） | ✅ | `run.status` + `run.created_at` 秒级计时 |
| 模型胶囊 | ⚠️ 替换 | 后端不暴露模型名（C7）；改显 `effective_mode · workflow@version` |
| 暂停 / 恢复 / 取消 | ✅ | 真实端点，按状态机禁用 |
| 任务轨道分组（运行中/今天/昨天/更早） | ✅ | **新增** `listAgentSessions` |
| 任务状态点（实心呼吸/空心/虚线） | ✅ | `latest_run.status` |
| 搜索任务 | ✅ | 客户端过滤当前页 |
| 数据源条 | ✅ | `GET /data-sources`（真实计数，非设计稿的 5/5） |
| 执行模式开关 | ⚠️ 禁用 | 后端 DB 硬约束仅 `ask_me`（C1），`自动执行` 渲染但禁用并标注原因 |
| 用户指令卡 | ✅ | `AgentMessage` role=user |
| 约束回显 chip | ❌ 未渲染 | 后端无结构化 params 字段，不伪造 |
| 执行计划 6 步 `4/6` | ⚠️ 替换 | 后端无 plan/steps（C2）；改为**执行阶段** `n/4`，取自真实 `ProgressPhase` |
| 工具卡折叠态 | ✅ | 服务端 `summary` + 由事件对算出的耗时 |
| 工具卡展开态 | ⚠️ 受安全边界约束 | 给出 tool/version/status/risk/耗时/result_keys/call_id/SHA-256 摘要 + 一行说明为何没有原文（C3） |
| Agent 结论 | ✅ | `assistant_message` |
| 证据 chip | ❌ 未渲染 | 事件 summary 剥离实体 ID（C4），改由工件面板的证据 tab 提供真实溯源 |
| 进度行 | ✅ | `budget_usage.tool_calls / budget_limits.max_tool_calls` + 计时 |
| 等待补充输入 | ✅ | `pending_input` 表单，绑定 version + checkpoint |
| 等待审批 | ✅ | Action 卡，绑定 `action_version` + `action_digest` |
| 工件标签栏 5 tab | ✅ | 无产出的 tab 保持禁用并说明原因 |
| 裁决条 | ✅ | 真实 `approveJobEvolution`；无可裁决项时禁用并说明 |
| `＋` / `简历 JD 上传` | ❌ 未渲染 | Agent 无附件接口（C6） |
| 加载骨架 / 空态 / 错误态 | ✅ | 实块骨架、描边空态、`#43434B` 边框 + `!` 前缀（不用红色） |
| WS 断开/重连/补拉/resync | ✅ | 复用 `useAgentRun` + `AgentEventStream` |
| 权限不足 | ✅ | `agent.run` 控制输入，`catalog.edit` 控制裁决 |
| 桌面 / 窄屏 | ✅ | 1440 / 1279 / 1023 / 719 四档断点 |

---

## 二、实际完成的页面与组件

新建目录 `frontend/src/features/agent-workbench/`（Agent 独占，零冲突）：

| 文件 | 行数 | 职责 |
| --- | --- | --- |
| `AgentWorkbenchPage.tsx` | 486 | 三栏壳、顶栏、状态编排、Run 深链同步 |
| `AgentWorkbenchPage.css` | 1224 | 设计令牌全量照抄 + 四档响应式 |
| `TaskTrack.tsx` | 232 | 任务轨道：分组、状态点、搜索、数据源条 |
| `ExecutionStream.tsx` | 561 | 执行阶段、工具卡、结论、审批卡、追问表单、进度行 |
| `ArtifactPanel.tsx` | 741 | 5 个 tab + 逐项裁决 + 裁决条 |
| `Composer.tsx` | 97 | 意图 pill + 指令输入 |
| `intents.ts` | 60 | 四种意图定义 |
| `artifactApi.ts` | 168 | 岗位演化读取与裁决提交 |
| `workbenchLogic.ts` | 468 | 纯函数：工具卡合成、阶段推导、任务分组、工件路由 |
| `workbenchLogic.test.ts` | 456 | 29 项单测 |
| `AgentWorkbenchPage.test.tsx` | 613 | 16 项组件测试 |

---

## 三、复用的现有接口

| 用途 | 接口 |
| --- | --- |
| 会话 / Run 生命周期 | `createAgentSession` `createAgentRun` `getAgentRun` |
| 消息与事件重放 | `listAgentSessionMessages` `listAgentRunEvents` `listAgentWorkspaceEvents` |
| 实时流 | `WS /agent/events?workspace_id=&after_sequence=` |
| 补充输入 | `submitAgentRunMessage` |
| 审批 | `getAgentAction` `decideAgentAction` |
| 控制 | `pauseAgentRun` `resumeAgentRun` `cancelAgentRun` |
| 岗位定义 | `getJob` |
| 能力图谱 / 证据 | `getJobGraph` |
| 变更记录 | `getLatestJobEvolution` |
| 逐项裁决 | `approveJobEvolution` |
| 匹配报告 | `getMatch` |
| 数据源健康度 | `listDataSources` |

前端数据层直接复用既有 `features/agent/{api,types,agentLogic,agentStream,useAgentRun}.ts`，未重写。

---

## 四、新增后端接口

**零新表、零迁移**——刻意避开被简历窗口独占的迁移 head。

### 1. `GET /api/v1/agent/sessions` → `listAgentSessions`

任务轨道的历史恢复。按 `updated_at DESC, session_id DESC` 键集游标分页（不用 offset：`updated_at` 会随 Run 追加而移动，offset 会漏行或重复）。每条附 `run_count` / `active_run_count` / `latest_run` 摘要。

- 游标不透明（base64），非法游标 → `400 AGENT_SESSION_CURSOR_INVALID`
- 作用域：workspace + 调用者本人

### 2. `GET /api/v1/agent/runs/{run_id}/artifacts` → `listAgentRunArtifacts`

解决「事件流刻意剥离实体 ID，工件面板无从换绑」这一设计与后端最深的错位（C4）。

从**已审批 R2 Tool 的持久化 Receipt** 投影可打开的实体引用：

| Tool | artifact_kind | 标识 |
| --- | --- | --- |
| `emerging_jobs.analyze@1` | `emerging_role_analysis` | `discovery_run_id` |
| `graphs.generate_job@1` | `job_graph` | `job_id` |
| `matching.create_match@1` | `match_report` | `match_id` |
| `job_postings.import@1` | `job_posting_import` | `task_id` |
| `data_sources.create@1` | `data_source` | `source_id` |

两条安全规则：**未登记的 `(tool_name, tool_version)` 不产生工件**；**只有白名单字段进入 `attributes`**，嵌套对象、数组与意外类型一律丢弃。非本人 Run 返回 `404`（不可与「空 Run」区分）；只读 Run 返回空列表（R0/R1 不写 Receipt）。

---

## 五、runtime / static OpenAPI 对比

```
runtime agent ops: 16   static agent ops: 16
runtime - static : NONE
static  - runtime: NONE
operationId mismatch: NONE
```

16 个操作逐一对齐（14 HTTP + WS 不入 OpenAPI + 2 新增）。`test_contracts.py::test_static_openapi_covers_runtime_matching_operations_and_responses` 与 `test_handled_domain_errors_are_declared_in_both_openapi_documents` 均通过。

---

## 六、修改文件清单

### Agent 独占（可直接合并）

```
新建  backend/src/artifex/agent/artifacts.py
新建  backend/tests/unit/test_agent_workbench_api.py
新建  contracts/api/examples/agent-session-page.json
新建  contracts/api/examples/agent-run-artifacts.json
新建  docs/architecture/agent-workbench-gap-analysis.md
新建  docs/architecture/agent-workbench-delivery-report.md
新建  frontend/src/features/agent-workbench/**（11 个文件）
改动  backend/src/artifex/agent/control.py
改动  backend/src/artifex/agent/action_service.py
改动  backend/src/artifex/api/routers/agent.py
改动  backend/src/artifex/api/schemas/agent.py
改动  backend/src/artifex/storage/postgres/agent.py
改动  backend/src/artifex/storage/postgres/agent_actions.py
改动  frontend/src/features/agent/api.ts
改动  frontend/src/features/agent/types.ts
改动  .claude/launch.json
```

> `frontend/src/features/agent/{agentLogic,useAgentRun,AgentRunTimeline}.ts(x)` 与
> `AgentActionDecisionCard.tsx` 的脏改动来自**上一轮 Agent 会话**，本轮未再改动。

### 共享文件（需与简历解析窗口串行合并）

| 文件 | 本轮改动 | 冲突风险 |
| --- | --- | --- |
| `contracts/api/openapi.yaml` | +2 操作、+8 schema、+2 example 引用 | **高**——简历窗口同文件 4390 行改动。本轮改动集中在 `/agent/sessions`、`/agent/runs/{run_id}/artifacts` 与 `Agent*` schema 段，与 `/resumes*` 段不重叠 |
| `frontend/src/routes/WorkbenchRoute.tsx` | 2 处：lazy import 换成 `AgentWorkbenchPage`；`case 'agent'` 换 props | **中**——简历窗口在同文件加了 4 个 `resume-parse` lazy import 与 `case 'parse'` |
| `backend/tests/unit/test_main.py` | +1 行路由清单 | 低 |
| `backend/tests/unit/test_contracts.py` | +2 行 example 登记 | 低 |
| `frontend/src/test/setup.ts` | localStorage stub 守卫修复（见下） | 低 |

**`setup.ts` 修复说明**：Node 25 下 `window.localStorage` 是一个**无任何 Storage 方法的空对象**，为真值，会绕过原来的 `if (!window.localStorage)` 守卫。结果是三个文件的 25 项组件测试全部报 `localStorage.clear is not a function`——包括简历窗口的 `ImportView.test.tsx`。守卫改为检测 `setItem` 是否可用后，全部 266 项通过。**这是本轮之前就存在的故障，与 Agent 改动无关，修复对两个窗口都有效。**

### 禁止触碰范围（本轮确实未改）

`frontend/src/features/resume-parse/**`、`routers/resumes.py`、`routers/resume_workbench*.py`、
`schemas/resume*.py`、`ingestion/resume_*.py`、`models/resume.py`、`storage/postgres/resumes.py`、
`versions/20260828_0078*`、对应测试，以及争议文件 `backend/src/artifex/agent/tools/career.py`。

---

## 七、测试命令与结果

### 后端

| 命令 | 结果 |
| --- | --- |
| `python -m ruff check src tests` | **All checks passed** |
| `pytest tests/unit/test_agent_workbench_api.py` | **27 passed** |
| `pytest tests/unit/{test_agent_workbench_api,test_agent_api,test_agent_control,test_agent_stream,test_contracts,test_main,test_migrations}.py` | **299 passed** (161.85s) |
| `pytest tests/unit`（全量） | 5 项非本轮问题，**全部与 Agent 无关**，见下 |

#### 全量回归里的 5 项失败（逐条定位，均非本轮引入）

| 失败项 | 定位 |
| --- | --- |
| `test_contracts::test_static_openapi_covers_runtime_matching_operations_and_responses` | **并发写入导致的瞬时失败**。简历窗口在本次全量跑期间（01:28:49）重写了 `contracts/api/openapi.yaml`。单独重跑**通过**；复核确认本轮新增的 2 个 operation 与 8 个 schema 在对方改写后**全部存活** |
| `test_ecosystem_topic_modeler::test_induction_parallelism_is_bounded_by_local_and_global_capacity[None-4]` | 并发上限的时序断言，隔离重跑同样失败。属 evolution 域，未 import 任何 agent 模块 |
| `test_semantic_acceptance::test_acceptance_dataset_counts_hashes_balance_and_graph_schema` | 验收数据集内容**哈希不匹配**（数据文件已变），与代码无关 |
| `test_status_refresh_worker::test_worker_renews_the_exact_claim_during_a_slow_fetch` | 租约续期时序断言，属 ingestion 域 |
| `test_extraction_revisions::test_normalization_rejects_oversized_nested_evidence_inputs[...]` (2 ERROR) | Windows 限制：`ValueError: the environment variable is longer than 32767 characters`——pytest 把超长 unicode 参数写进环境变量时超出 Windows 上限。纯环境问题 |

本轮改动的文件（`agent/*`、`storage/postgres/agent*`、`api/{routers,schemas}/agent.py`）与上述 4 个非瞬时失败的被测模块**没有任何 import 关系**。

新增 27 项覆盖：会话分页的 Run 计数与最新 Run、`limit+1` 过取、游标只在有下一页时下发、游标作为键集边界回传、四类非法游标被拒、游标往返；路由层身份传递与 `400` 映射；工件路由的链接/属性投影与 `404`；**越权 Run 返回 404 而非空列表**；只读 Run 返回空；未登记 Tool 不产生工件；白名单外字段不外泄（含手机号样本）；嵌套值丢弃而扁平数值映射保留；链接去重；五个 Tool 各自的 kind 映射。

### 前端

| 命令 | 结果 |
| --- | --- |
| `tsc -p tsconfig.app.json --noEmit` | **通过** |
| `tsc -p tsconfig.test.json --noEmit` | **通过** |
| `eslint .` | **通过**（0 error 0 warning） |
| `node --test "src/**/*.test.ts"` | **430 passed / 0 failed** |
| `vitest run` | **266 passed / 30 files**（修复前 25 failed） |
| `vite build` | **成功**，`AgentWorkbenchPage` chunk 67.54 kB / gzip 19.39 kB |

> ESLint 的 `react-hooks/set-state-in-effect` 报了 7 处。全部按「派生状态而非在 effect 里写状态」重构解决（stamp 比对推导 loading、tab 由可用集合派生、裁决选择按 job/match 作用域派生），**没有用注释屏蔽规则**。

---

## 八、真实浏览器 E2E 结果

两套栈并行，互不干扰：

- **8000 + 5173**：简历解析窗口的实例（`agent_worker_enabled=false`）
- **8010 + 5174**：本轮新起的实例（`agent_worker_enabled=true`，日志独立写 `runtime/logs/agent-e2e.log`），启动日志 `SUCCESS Agent runtime is ready`

| # | 场景 | 结果 |
| --- | --- | --- |
| 1 | 打开 Agent 工作台 | ✅ 三栏渲染，`GET /agent/sessions` → 200 |
| 2 | 创建 Session | ✅ `POST /agent/sessions` → **201** |
| 3 | 创建 Run | ✅ `POST /agent/sessions/{id}/runs` → **202** |
| 4 | 接收实时事件 | ✅ WS 已接受；工具卡实时增长（`fields.search` 27ms、`graphs.get_field` 19ms、`skills.search` 20ms、`jobs.search` 10.0s），耗时由 `tool_called`→`tool_result` 时间差算出 |
| 5 | 刷新后恢复 Run | ✅ `/app/agent/runs/{runId}` 整页刷新后完整还原（胶囊、阶段、5 张工具卡、`结束原因: failed`、任务轨道选中态） |
| 6 | 工件引用读取 | ✅ `GET /agent/runs/{id}/artifacts` → **200**（新接口线上可用） |
| 7 | 暂停 | ✅ `POST .../pause` → **202**，胶囊 `已暂停 01:32`，按钮翻转为「暂停 off / 恢复 on」 |
| 8 | 恢复 | ✅ 点击后 Run 继续执行 |
| 9 | 取消 | ✅ `POST .../cancel` → **202**，胶囊 `已取消` |
| 10 | 终态门禁 | ✅ Run 终态后暂停/恢复/取消三键全部禁用 |
| 11 | WS 断线重连 | ✅ 强制 `close(4000)` 后自动重建连接，从**同一游标** `after_sequence=82` 续传；服务端日志累计 11 次 WS accepted，游标随进度推进（16 → 82） |
| 12 | 后端/Worker 不可用 | ✅ 在无 Worker 的 8000 实例上提交，`POST .../runs` → **503**，界面显示 `! 操作失败 / Agent 暂停接收请求，请稍后重试。`，**未伪造成功** |
| 13 | 工件空态 | ✅ 只读 Run 显示「只读工具不写入任何实体…等待 Agent 完成一次需要审批的写入操作后，工件会自动出现」 |
| 14 | 窄屏 375×812 | ✅ 无横向滚动（`scrollWidth === 375`）、任务轨道 `translateX(-250px)` 收起、执行流占满、工件面板折叠、面包屑隐藏 |
| 15 | 不影响简历解析 | ✅ `/app/parse/import` 正常加载并渲染简历界面 |

未能在浏览器中跑通的两项，原因均为环境而非实现：

- **审批 approve/deny + 重复审批幂等**：本轮所有 Run 都在 `jobs.search` 超时后触发 `AGENT_REPEATED_ACTION` 预算而失败，没能走到 R2 写操作的审批闸。根因是 8010 实例的 **Qdrant 未启动**（岗位混合检索依赖向量库），启动日志已记录 `vector_store error`。审批链路由 27 项后端测试 + 16 项组件测试覆盖（含审批绑定 digest/version、无权限禁用）。
- **resync 全量恢复**：需要服务端游标落在保留窗口之外才会下发 `connection.resync_required`，本地日志尚未淘汰到该点。逻辑由既有 `agentStream` 测试覆盖。

---

## 九、尚未实现 / 部分完成 / 被后端约束拒绝

### 被后端安全语义拒绝（不做，也不伪造）

| 设计项 | 后端事实 |
| --- | --- |
| `自动执行` 模式 | DB `CheckConstraint ck_agent_runs_ask_me_mode` 硬约束 `ask_me`；契约枚举单值。按钮渲染但禁用并标注原因 |
| 工具卡展开显示原始入参与原始数据表 | 事件载荷刻意剥离原始 arguments/output。展开显示实际下发字段 + SHA-256 摘要，并写明原因 |
| 计划任一步「改参数 / 回滚重跑」 | 状态机无 rerun/fromStep，不提供入口 |
| `escalate` / `abstain` 裁决 | 公开 Human API 仅收 `approve`/`deny`，不提供 |

### 部分完成

| 设计项 | 现状 |
| --- | --- |
| 1c 力导向图谱画布 | 只做了 tab 内的技能关系列表；画布沿用仓库既有 `GraphsPage` |
| 1d 简历上传、学习路径时间轴 | 未做；上传属简历解析窗口范围 |
| 执行计划 `4/6` | 改为真实 `执行阶段 n/4` |
| 证据 chip → 两次点击回原文 | 执行流内不带 chip；证据经工件面板 `证据溯源` tab 提供 |

### 未实现

模型胶囊 `星火 X2`（无接口）、约束回显 chip（无结构化 params）、`⌘K` 全局快捷键、任务轨道虚拟化（当前分页 30 条，未达需要）。

---

## 十、剩余 blocker 与风险

1. **共享文件合并**（最高风险）。`contracts/api/openapi.yaml` 与 `frontend/src/routes/WorkbenchRoute.tsx` 是双窗口同时可见的两个文件。合并前必须重读最新内容。
2. **`backend/src/artifex/agent/tools/career.py` 是争议文件**：路径属 Agent、语义属简历（`review_status == 'removed'` 过滤、`name_override`/`level_override`）。不要在 Agent 侧重构它。
3. **`TaskWorkbenchPage` 已不再挂载**但文件与测试保留（13 项测试仍在跑）。是否删除请产品决定。
4. **8010 实例的 Qdrant / Neo4j 未启动**，导致 `jobs.search` 超时、图谱工具不可用。要跑通完整的「发现 → 审批 → 写入图谱」闭环，需要先起这两个依赖。
5. **本轮为 E2E 启了第二套栈**（backend 8010 + vite 5174）。验收结束后可停止；`.claude/launch.json` 新增的 `frontend-real` 配置指向 8000。
6. **简历窗口在本轮期间仍在持续写入**：`openapi.yaml` 01:28:49、`routers/resumes.py` 与 `schemas/resume.py` 01:19:47、`ingestion/resume_service.py` 01:18:50。合并 `openapi.yaml` 前请再次确认本轮的 `listAgentSessions` / `listAgentRunArtifacts` 与 8 个 `Agent*` schema 仍在（本报告写就时已复核存活）。

# Agent 工作台 · 设计覆盖矩阵与接口缺口分析

> 阶段一产物。数据来源：`design_handoff_agent_window/`（设计真相）、
> `backend/src/artifex/api/routers/agent.py` + 运行时 `GET /openapi.json`（数据与安全真相）、
> `contracts/api/openapi.yaml`（静态契约）、`frontend/src/features/agent/`（现有前端数据层）。
>
> 本文只陈述审计事实与判定，不代表已实现。实现状态见
> `agent-workbench-delivery-report.md`。

---

## 〇、工作区安全边界（开工前只读检查结论）

| 项 | 结论 |
| --- | --- |
| 物理工作区 | **与简历解析窗口共享同一个工作树**（`git worktree list` 仅 1 个）。分支 `main`，66 条脏路径。 |
| 简历窗口是否在写 | **是**。审计过程中 `frontend/src/features/resume-parse/ImportView.test.tsx` 的 mtime 从 19:53:41 变到 22:25:37。 |
| `frontend/src/features/agent/**` 的脏改动归属 | **归 Agent 窗口**（上一轮 Agent 会话）。证据：六个改动文件 + 未跟踪的 `AgentActionDecisionCard.tsx` 集中在 15:09–15:26 一个时间簇，与简历簇（02:55–13:44、18:06–22:25）完全不相交；diff 内容 100% 是 Action 审批面（`getAgentAction` / `decideAgentAction` / `pending_action_*` / `AgentReasoningEffort`），零简历引用。 |
| 例外：`backend/src/artifex/agent/tools/career.py` | **争议文件**。路径属 Agent，改动属简历（`ResumeProfileGetHandler` 过滤 `review_status == 'removed'`、优先 `name_override`/`level_override`，对应迁移 `20260828_0078`）。mtime 09:52:07 落在简历簇。**本轮不修改。** |
| 迁移 head | **单 head，无多 head**：`20260828_0078_add_resume_workbench_state`（未跟踪，简历所有）。`test_migrations.py` 与 `test_emerging_discovery_e2e.py` 硬编码该 head 串。 |

### 本轮的文件分区

| 分区 | 路径 | 处置 |
| --- | --- | --- |
| **Agent 独占（可自由改）** | `frontend/src/features/agent-workbench/**`（新建）、`frontend/src/features/agent/**` | 直接开发 |
| **禁止触碰** | `frontend/src/features/resume-parse/**`、`routers/resumes.py`、`routers/resume_workbench*.py`、`schemas/resume*.py`、`ingestion/resume_*.py`、`models/resume.py`、`storage/postgres/resumes.py`、`versions/20260828_0078*`、对应测试、`agent/tools/career.py` | 只读 |
| **共享串行** | `contracts/api/openapi.yaml`、`api/router.py`、`main.py`、`ioc/provider.py`、`routes/WorkbenchRoute.tsx`、`navigation/navigationConfig.ts`、`navigation/workspaceLocation.ts`、迁移 head、`test_migrations.py`、`test_emerging_discovery_e2e.py`、`test_main.py`、`test_contracts.py` | 改动前重读最新内容；单独列出待集成清单 |

> `workspaceLocation.ts`（mtime 15:17:40）与 `WorkbenchRoute.tsx`（15:27:51）是**唯二双窗口内容同时可见的文件**，最高合并风险点。

---

## 一、设计覆盖矩阵

原型 `design/Agent窗口设计.dc.html` 共 **5 张画板**（1a–1e），1440×900（1e 无固定高）。

### 1.1 画板清单

| id | 标题 | 副标题 | 性质 |
| --- | --- | --- | --- |
| 1a | 主界面 · 新岗位发现（执行中） | 任务轨道 250 / 执行流 560 / 工件面板 630 | 产品界面（默认态） |
| 1b | 既有岗位能力动态更新 · 变更 diff + 内联证据溯源 | 写入图谱前必须逐项裁决 | 产品界面 |
| 1c | 新一代信息技术岗位全景图谱 · 对话收起态 | 按技术栈 / 级别 / 技能点切换视图，画布让位给图 | 产品界面 |
| 1d | 人岗匹配诊断 · 简历解析 → 差距分析 → 学习路径 | 同一窗口内完成，工件可直接导出报告 | 产品界面 |
| 1e | 信息架构与交互流程 | 三层结构 · 五步闭环 · 五态任务机 | **规范图，非产品界面**（不落地） |

### 1.2 页面与路由（`01-信息架构.md` 第六节）

| 设计路由 | 仓库现状 | 判定 |
| --- | --- | --- |
| `/` → 重定向到最近任务 | `/app` → `section=dashboard` | 部分 |
| `/tasks/:taskId`（1a/1b/1d 共用，靠 `intentMode` + `artifact.type` 变形） | `/app/agent`、`/app/agent/runs/:runId`（`workspaceLocation.ts`） | **等价已存在**（Run 即 Task） |
| `?tab=definition\|graph\|evidence\|changes\|match` | 无 | 需补（前端） |
| `?stream=expanded\|collapsed` | 无 | 需补（前端） |
| `/graph`（1c 独立入口） | `/app?section=graphs`、`/app?section=graphrag` | 已有等价页面 |
| `/roles/:roleId`（只读分享） | `/app/jobs/:jobId` 等价 | 已有 |
| `/matches/:matchId`（只读分享） | `/app/matching/...`、`/app/talent/...` | 已有（简历窗口在改） |

> 设计要求「不为四种意图各建页面」。仓库的 `section=agent` 单页 + `runId` 参数与之一致。

### 1.3 区域 / 组件 / 状态覆盖

以 1a 为基准（1b/1d 同构，只换工件面板与裁决粒度）：

| 区域 | 组件 | 设计要求的状态 | 真实后端能否支撑 |
| --- | --- | --- | --- |
| 顶栏 46px | 品牌标记、面包屑、运行胶囊、模型胶囊、两个图标钮、头像 | 运行中（呼吸点 + `RUNNING mm:ss`）／待确认（`待确认 N 项`） | 运行胶囊 ✅（`run.status` + `created_at` 计时）；面包屑 ✅（`purpose`）；**模型胶囊 ❌**（无接口暴露模型名） |
| 任务轨道 250px | 新建任务、搜索框、分组（运行中/今天/昨天）、任务项、数据源条 | 运行中（实心呼吸点）／已完成（空心描边）／待确认（虚线描边）／选中 | **任务列表 ❌ 需补后端**；数据源条 ✅（`GET /data-sources`） |
| 执行流 560px | 流头 + 执行模式开关 | `自动执行` / `逐步确认` | **❌ 后端仅支持 `ask_me`**（DB CHECK 硬约束） |
| 执行流 | 用户指令卡 + 约束回显 chip | — | ✅（`AgentMessage` role=user）；**约束 chip ❌ 无结构化 params 字段** |
| 执行流 | 执行计划（6 步，`4 / 6`） | 已完成 ✓／进行中呼吸点／未开始虚线圈 | **❌ 后端无 plan/steps 概念**，只有 `run.progress` 的 `phase`（planning/tool/waiting/finalizing/error）与自由文本 `summary` |
| 执行流 | 工具调用卡（折叠 / 展开） | 折叠一行给 summary；展开给入参、耗时、原始数据 | 折叠 ✅；展开 **部分**——可给 `tool_name/tool_version/call_id/status/risk_level/result_keys/input_digest/output_digest` 与由 `tool_called→tool_result` 时间差算出的耗时；**原始入参与原始输出被后端安全投影刻意剥离，前端无法也不应展示** |
| 执行流 | Agent 结论 + 证据 chip | — | 结论 ✅（`assistant_message`）；**证据 chip ❌**——`run.progress` 的 `summary` 被 `_PRIVATE_REFERENCE` 正则剥离 `job_*`/`resume_*`/`candidate_*`/URL/UUID |
| 执行流 | 进度行（呼吸点 + 进度条 + `23 / 37`） | — | **部分**：有 phase/summary，无分子分母 |
| 执行流 | 指令输入：意图 pill ×4、输入框、`＋`、`简历 / JD 上传`、发送 | — | 输入 ✅；意图 pill **部分**（可作为 `workflow_name` 标签 + 提示词预设，但后端不按 workflow 分叉工具链）；**上传 ❌**（Agent 无附件接口） |
| 执行流 | 等待用户补充输入 | — | ✅ 完整（`run.input_requested` + `POST /runs/{id}/messages`，带 `pending_input_version` + `expected_checkpoint_version` 乐观锁） |
| 执行流 | 等待审批 | — | ✅ 完整（`run.action_requested` + `GET /actions/{id}` + `POST /actions/{id}/decision`，带 digest/version 绑定与幂等键） |
| 工件面板 ≥630px | 标签栏 4 tab + 导出 | 岗位定义／能力图谱／证据溯源／变更记录 | 数据源 ✅（`/jobs/{id}`、`/graphs/jobs/{id}`、`/evidence/search`、`/jobs/{id}/evolution/latest`）；**但 Run→工件的关联 ❌**（事件流剥离实体 ID） |
| 工件面板 | 裁决条：驳回／人工修改／采纳并写入图谱 | — | 对应真实动作存在（`POST /jobs/{id}/evolution/{eid}/approve`、`PATCH /emerging-jobs/candidates/{id}`），但**不由 Agent Run 驱动** |
| 全局 | 加载态骨架 `#141418`／空态／错误态（边框 `#43434B` + `!`，不用红） | — | ✅ 纯前端 |
| 全局 | WebSocket 断开／重连／补拉／resync | — | ✅ 完整（见第三节） |
| 全局 | 权限不足 | — | ✅（`agent.run` 权限；401→4401 / 403→4403） |
| 全局 | 预算 / Token / 耗时 | `RUNNING 02:14` | ✅（`budget_limits` + `budget_usage`：turns / llm_requests / input_tokens / output_tokens / tool_calls） |
| 响应式 | 桌面 1440×900；移动端 | 设计稿只给桌面 | 设计缺移动稿 → 沿用仓库既有断点 `max-width: 959px` |

### 1.4 设计稿依赖但后端不存在的数据字段（不得伪造）

`12,486 条采集`、`剔除 4,112`、`降权 1,038`、`时滞 23d`、`候选簇 37`、`23 / 37`、
`置信度 0.82`、`簇 #07`、`JD 74`、`企业 23`、`独立数据源计数（41/33/29/22/19）`、
`提及 18 次`、`模型 · 星火 X2`、`数据源 5 / 5`、`12 分钟前同步`、`采集量 10 根柱`、
`交叉验证 5 / 5 源通过`、`总匹配度 76% / 预估 88%`。

> `04-实现提示词.md` 附注已声明这些是**占位示例**。凡后端无对应字段者，一律不渲染该行，或渲染为明确的空态，**不硬编码**。

---

## 二、已有接口矩阵（`/api/v1/agent`）

运行时 `GET /openapi.json` 与 `routers/agent.py` 完全一致，共 **15 个操作**（14 HTTP + 1 WebSocket）。

| # | 方法 | 路径 | operationId | 幂等键 | 前端是否已封装 |
| --- | --- | --- | --- | --- | --- |
| 1 | POST | `/agent/sessions` | `createAgentSession` | — | ✅ `createAgentSession` |
| 2 | GET | `/agent/sessions/{session_id}/messages` | `listAgentSessionMessages` | — | ✅ `listAgentSessionMessages` |
| 3 | GET | `/agent/events` | `listAgentWorkspaceEvents` | — | ✅ `listAgentWorkspaceEvents` |
| 4 | WS | `/agent/events?workspace_id=&after_sequence=` | `streamAgentWorkspaceEvents` | — | ✅ `AgentEventStream` |
| 5 | POST | `/agent/sessions/{session_id}/runs` | `createAgentRun` | ✅ 必填 | ✅ `createAgentRun` |
| 6 | GET | `/agent/runs/{run_id}` | `getAgentRun` | — | ✅ `getAgentRun` |
| 7 | GET | `/agent/actions/{action_id}` | `getAgentAction` | — | ✅ `getAgentAction` |
| 8 | GET | `/agent/operations/observation` | `getAgentObservationSummary` | — | ❌ 未封装 |
| 9 | GET | `/agent/operations/rollout` | `getAgentRolloutState` | — | ❌ 未封装 |
| 10 | POST | `/agent/actions/{action_id}/decision` | `decideAgentAction` | ✅ 必填（唯一带 pattern） | ✅ `decideAgentAction` |
| 11 | POST | `/agent/runs/{run_id}/messages` | `submitAgentRunMessage` | ✅ 必填 | ✅ `submitAgentAnswers` |
| 12 | GET | `/agent/runs/{run_id}/events` | `listAgentRunEvents` | — | ✅ `listAgentRunEvents` |
| 13 | POST | `/agent/runs/{run_id}/pause` | `pauseAgentRun` | ✅ 必填 | ✅ `pauseAgentRun` |
| 14 | POST | `/agent/runs/{run_id}/resume` | `resumeAgentRun` | ✅ 必填 | ✅ `resumeAgentRun` |
| 15 | POST | `/agent/runs/{run_id}/cancel` | `cancelAgentRun` | ✅ 必填 | ✅ `cancelAgentRun` |

### 2.1 设计的 `02-接口与服务清单.md` 与真实后端的对照

设计文档在**不知道仓库存在**的前提下写成，其接口清单（`/tasks`、`/roles`、`/candidates`、
`/graph`、`/evidence`、`/matches`、SSE）**与本仓库的真实契约不一致**。判定：

| 设计接口 | 真实等价物 | 处置 |
| --- | --- | --- |
| `POST /tasks` | `POST /agent/sessions` + `POST /agent/sessions/{id}/runs` | **用真实接口**，不新建 `/tasks` |
| `GET /tasks` | **无** | 需补 → `GET /agent/sessions` |
| `GET /tasks/{id}` | `GET /agent/runs/{run_id}` | 已有 |
| `GET /tasks/{id}/stream`（SSE） | `WS /agent/events` | **用 WebSocket**，不新建 SSE |
| `POST /tasks/{id}/control` | `POST /agent/runs/{id}/{pause\|resume\|cancel}` | 已有（`rerun`/`fromStep` **无**，且状态机不支持） |
| `POST /tasks/{id}/messages` | `POST /agent/runs/{id}/messages` | 已有（语义不同：只答挂起点，不是自由追加） |
| `GET /datasources` | `GET /data-sources` | 已有 |
| `GET /roles`、`/roles/{id}` | `GET /jobs`、`GET /jobs/{job_id}` | 已有 |
| `GET /roles/{id}/diff` | `GET /jobs/{job_id}/evolution/latest` | 已有（形状不同） |
| `POST /roles/{id}/decisions` | `POST /jobs/{job_id}/evolution/{evolution_id}/approve` | 已有（整包，非逐项） |
| `GET /candidates` | `GET /emerging-jobs/candidates` | 已有 |
| `POST /candidates/{id}/promote` | `POST /emerging-jobs/generate` | 已有 |
| `GET /graph` | `GET /graphs/jobs/{id}`、`/graphs/fields/{field}`、`/panorama/*` | 已有 |
| `GET /evidence` | `POST /evidence/search`、`GET /evidence/{id}` | 已有 |
| `POST /resumes`、`GET /matches/{id}` | `POST /resumes/parse`、`GET /matches/{id}` | 已有（**简历窗口范围，本轮不碰**） |
| `GET /me` | `GET /auth/me` | 已有 |
| `GET /audit` | `GET /audit-logs` | 已有 |

**结论：设计文档第四节「13 项服务几乎全要新建」的判断对本仓库不成立。** 该仓库共 152 个
REST 路径，采集、清洗、词表、向量检索、图谱、LLM 网关、任务编排、实时推送、文档解析、
鉴权与审计、评测均已存在。

---

## 三、真实安全语义（不得为前端方便而破坏）

| 语义 | 事实 |
| --- | --- |
| 监督模式 | **只有 `ask_me` 可用**。DB `CheckConstraint ck_agent_runs_ask_me_mode` 硬约束 `requested_mode = 'ask_me' AND effective_mode = 'ask_me'`；`RunControlService.create_run` 直接拒绝其他值（`control.py:311`）；静态契约 `AgentSupervisionMode: enum: [ask_me]`。**不静默降级。** |
| 风险层级 | `R0/R1` 直接执行；**`R2` 必须人工审批**；`R3` 一律拒绝且不注册；运行时上限 R2。API `risk_level` 是整数 0–3。 |
| 裁决动作 | 契约枚举 `approve / deny / escalate / abstain`；**公开 Human API 只收 `approve` / `deny`**。`escalate`/`abstain` 是 AI Reviewer 内部路由，前端不得提供。 |
| Action 指纹 | 审批必须带 `expected_action_digest`（`^[0-9a-f]{64}$`）+ `expected_action_version`；服务端重校验身份、`agent.run`、Tool 业务权限。 |
| 幂等 | 6 个写接口强制 `Idempotency-Key` 头；相同键 + 相同载荷重放返回同一结果，相同键 + 不同载荷返回 409（`AGENT_*_IDEMPOTENCY_CONFLICT`）。 |
| 状态机 | `queued → running → {waiting_input, waiting_decision, paused} → {completed, failed, manual_repair, cancelling → cancelled}`。终态 `completed/failed/manual_repair/cancelled`。**无 rerun / fromStep。** |
| Workspace 隔离 | HTTP 走 `X-Workspace-ID` 头；WebSocket 走 `?workspace_id=`（浏览器无法设头）+ Origin 同源校验 + 成员校验 + `agent.run`；**WS 拒绝 API Key**；每 30s 重新鉴权。 |
| 游标 | `stream_sequence` 是 Workspace 全局游标，**唯一**可用于 WS 续传；`sequence` 是 Run 内序号，不可混用；`head_sequence` 只是日志头，不能当已处理游标。 |
| resync | 游标早于最旧保留事件或大于日志头 → 服务端下发 `connection.resync_required{reason:"cursor_gap", requested_after_sequence, available_from_sequence, head_sequence}` 后以 `1008` 关闭。客户端必须走 HTTP 补拉再重连，**不得用旧游标重连**。 |
| WS 关闭码 | `1008` 业务消息/需 resync；`1011` 流暂不可用（退避重连）；`4401` 会话失效（重新登录）；`4403` Origin/Workspace/权限失败（**停止重连**）；`4400` 其他握手参数错误。 |
| 事件载荷 | 不含隐藏思维链、原始工具参数、原始工具结果正文。`summary` 经 `_PRIVATE_REFERENCE` + `_SENSITIVE_TOPIC` 双重脱敏，剥离 URL、`job_*`/`resume_*`/`candidate_*`/`run_*` 形态 ID、UUID、手机号、邮箱、密钥。 |
| 写库 | `write_graph` 不在 Agent 工具白名单；Agent 产出永远停在草案态。前端不提供绕过路径。 |

---

## 四、缺口清单

### 4.1 backend-required（设计确实需要，后端确实没有）

| # | 能力 | 建议接口 | 理由 | 优先级 |
| --- | --- | --- | --- | --- |
| B1 | **任务轨道列表** | `GET /api/v1/agent/sessions` → `listAgentSessions` | 设计 L1 任务轨道是主界面的三分之一，按「运行中／今天／昨天」分组，显示状态点、步数、耗时。当前**没有任何接口能列出会话或 Run**，刷新后除非有 `runId` 深链否则历史全丢。这是唯一阻塞主界面的后端缺口。 | P0 |

### 4.2 frontend-only（后端已足够，纯前端工作）

| # | 项 |
| --- | --- |
| F1 | 三栏壳（46 / 250 / 560 / flex）与全部设计令牌 |
| F2 | 执行流消息组件：用户指令卡、工具调用卡（折叠↔展开）、Agent 结论、进度行 |
| F3 | 由 `run.tool_called` + `run.tool_result` 事件对合成工具卡（含耗时 = 时间差） |
| F4 | 等待补充输入卡 / 审批卡（复用 `AgentActionDecisionCard`） |
| F5 | 工件面板壳 + 标签栏 + 裁决条 + 空态 |
| F6 | 数据源条（`GET /data-sources`） |
| F7 | WS 断线、补拉、resync、刷新恢复（`useAgentRun` 已实现，接线即可） |
| F8 | 403 / 404 / 409 / 429 / 5xx / Worker 未启动的可恢复错误界面 |
| F9 | 移动端 / 窄屏（设计稿未给，沿用仓库断点） |

### 4.3 contract-drift（真实存在，需修）

| # | 漂移 | 详情 |
| --- | --- | --- |
| D1 | `getAgentAction` / `decideAgentAction` 已在前端 `api.ts` 调用，但**静态 `contracts/api/openapi.yaml` 中已存在**（审计确认 15 条路径全在）——无漂移，此项撤销。 |
| D2 | 503 描述串不一致 | 运行时 `createAgentRun` 用「Agent 暂停接收新的 Run」，静态用「Agent 当前暂停接收新的 Run」；`resumeAgentRun` 运行时复用前者，静态用「Agent 当前暂停接收或恢复 Run」。现有测试只比状态码集合，抓不到。 |
| D3 | 503 声明不对称 | `pauseAgentRun` / `cancelAgentRun` 未声明 503，但共享的 `_control_run` 确实会抛 `AGENT_RUNS_UNAVAILABLE`；`resumeAgentRun` 声明了。 |
| D4 | 400 声明缺失 | `getAgentRun` / `getAgentAction` 未声明 400。 |

### 4.4 design-conflict（设计与真实后端语义冲突，必须由产品裁决）

| # | 冲突 | 设计要求 | 后端事实 | 建议 |
| --- | --- | --- | --- | --- |
| C1 | **执行模式开关** | `自动执行` / `逐步确认` 二选一 | 只有 `ask_me`；DB CHECK 硬约束；契约枚举单值 | 渲染开关但 `自动执行` 禁用 + 说明「后端当前仅开放逐步确认」。**不伪造。** |
| C2 | **执行计划 N/M 步** | 六步计划，可暂停 / 改参 / 回滚重跑 | 无 plan 概念；只有 `phase ∈ {planning,tool,waiting,finalizing,error}` + 自由文本 summary；无 rerun/fromStep | 用真实 phase 渲染「执行阶段」区块，**不显示假的 4/6**；`改参 / 回滚重跑` 不提供。 |
| C3 | **工具卡展开显示原始数据** | 展开显示入参、原始数据表 | 事件载荷刻意剥离原始 arguments / output | 展开显示后端确实下发的字段（tool/version/call_id/status/risk/result_keys/digest/耗时）+ 一行说明为何没有原文。**这是安全边界，不是缺陷。** |
| C4 | **证据 chip → 原文两次点击** | 结论带证据 chip，点击跳证据溯源 | 事件 summary 剥离实体 ID，Run 与工件无关联字段 | 证据 tab 走真实 `POST /evidence/search`，但**入口是用户在工件面板选定的对象**，不是从 Agent 结论自动带出。差距如实记录。 |
| C5 | **意图模式改变工具链** | 四种意图 = 四条工具链 | `workflow_name` 仅格式校验，不分叉；工具由权限 + 显式意图闸控制，无枚举接口 | 四个 pill 作为 `workflow_name` 标签 + 提示词预设 + 默认工件 tab；**不宣称后端按意图切换工具链**。 |
| C6 | **上传简历 / JD** | 输入框旁 `简历 / JD 上传` | Agent 无附件接口；上传走 `POST /resumes/parse`（简历窗口范围） | 本轮不做，按钮不渲染。 |
| C7 | **模型胶囊 `星火 X2`** | 顶栏常驻 | 无接口暴露模型标识 | 不渲染。 |
| C8 | **1b 逐项裁决 / 1c 图谱 / 1d 匹配报告** | 三张完整界面 | 数据源都在，但均属其他已有页面（`jobs` / `graphs` / `matching`），且 1d 与简历窗口重叠 | 本轮先交付 1a 主界面 + 工件面板骨架；1b/1c/1d 的工件内容按现有接口逐步接入，1d 待简历窗口稳定后再并。 |

---

## 五、结论

1. 真实后端的 Agent 控制面（Session / Run / 事件 / 审批 / 输入 / 暂停恢复取消 / WS 续传）**完整且成熟**，设计中栏「执行流」的绝大部分可以真实落地。
2. **唯一阻塞主界面的后端缺口是任务列表**（B1）。
3. 设计右栏「工件面板」的数据源全部存在，但**缺少 Run → 工件的关联**，这是设计与后端最深的一处错位（C4）。
4. 设计文档 `02` 的接口清单不适用于本仓库，**一律以 `/agent/*` 与既有 152 条 REST 路径为准**，不建 twin endpoints。

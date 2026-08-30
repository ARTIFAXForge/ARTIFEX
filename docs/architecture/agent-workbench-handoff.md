# ARTIFEX Agent 工作台 · 续做交接

> **2026-08-30：三栏工作台已改版成对话式，本文件的界面部分作废。**
> 常驻工件面板（`ArtifactPanel.tsx` / `artifactApi.ts` / `jobGraphAdapter.ts`）、意图标签
> （`intents.ts`）、执行模式开关、左栏数据源页脚全部删除；`ExecutionStream.tsx` 换成
> `ChatThread.tsx`，按「用户气泡 → 折叠的执行过程 → Agent 回答」渲染一条对话。
> 数据层（`features/agent/`：Session、Run、事件恢复、WebSocket、追问、R2 审批）没有动，
> 本文第二、四节关于它们的内容仍然有效；凡是描述三栏布局或工件面板的段落只当历史读。
>
> 面向新会话的接手文档。第一轮完成设计落地、后端补齐、真实 E2E 与一次企业级评审；
> 第二轮关闭了审计留下的 7 条 major（见第三节）。本文件是继续开发所需的**全部**上下文，
> 不需要回看历史对话。
>
> 交接时间：2026-08-29（第二轮）　｜　分支：`main`（未提交）
>
> **下一轮的建议起点**：第五节的两条产品级阻塞（JD 抽取质量、Qdrant 缺失）比任何剩余
> 代码工作都更可能挡住演示；另外「能力图谱」画布还欠一次 Neo4j 起来后的真机确认。

---

## 〇、开工前必读：工作区安全边界

**另一个 Claude 窗口正在同一个物理工作树里开发「简历解析」模块**，仓库有大量未提交修改。
开工前必须只读检查：`git status --short`、`git diff --stat`。

**禁止**：`reset` / `checkout` 覆盖 / `clean` / 删除任何现有修改；未经明确要求不要 commit、push。

### 禁止触碰（简历窗口所有）

```
frontend/src/features/resume-parse/**
backend/src/artifex/api/routers/resumes.py
backend/src/artifex/api/routers/resume_workbench*.py
backend/src/artifex/api/schemas/resume*.py
backend/src/artifex/ingestion/resume_*.py          ← 含 resume_service.py
backend/src/artifex/models/resume.py
backend/src/artifex/storage/postgres/resumes.py
database/postgres/migrations/versions/20260828_0078*
对应 resume/workbench 测试
backend/src/artifex/agent/tools/career.py          ← 争议文件：路径属 Agent，改动属简历
```

> `career.py` 的说明：它在 Agent 目录下，但当前改动是简历工作流的（`ResumeProfileGetHandler`
> 过滤 `review_status == 'removed'`、优先 `name_override`）。不要重构它。

### 需串行集成的共享文件（改前重读最新内容）

```
contracts/api/openapi.yaml                          ← 最大冲突面
backend/src/artifex/api/router.py
backend/src/artifex/main.py
backend/src/artifex/ioc/provider.py
backend/tests/unit/test_main.py                     ← 硬编码路由清单
backend/tests/unit/test_contracts.py                ← 硬编码 example 清单
backend/tests/unit/test_migrations.py               ← 硬编码迁移 head
backend/tests/unit/test_emerging_discovery_e2e.py   ← 同上
frontend/src/routes/WorkbenchRoute.tsx
frontend/src/components/navigation/navigationConfig.ts
frontend/src/components/navigation/workspaceLocation.ts
```

迁移 head 目前是 `20260829_0079_index_agent_tool_receipts_by_run`（Agent 侧，已跟踪并已
应用到本地库；它挂在简历窗口未跟踪的 `20260828_0078` 后面）。任何新迁移必须挂在 0079 后面，
并同步改上面两个测试里的 head 字符串。

### 可自由修改（Agent 独占）

```
frontend/src/features/agent-workbench/**            ← 生产页面
frontend/src/features/agent/**                      ← 数据层
backend/src/artifex/agent/artifacts.py
backend/src/artifex/agent/control.py
backend/src/artifex/agent/action_service.py
backend/src/artifex/api/routers/agent.py
backend/src/artifex/api/schemas/agent.py
backend/src/artifex/models/agent_action.py
backend/src/artifex/storage/postgres/agent.py
backend/src/artifex/storage/postgres/agent_actions.py
backend/tests/unit/test_agent_workbench_api.py
docs/architecture/agent-workbench-*.md
```

**只读引用、不要改**：`frontend/src/features/graphs/**`。工件面板的「能力图谱」tab 现在
复用它的 `GraphCanvas`，但 2026-08-29 14:29 起该目录正被另一个窗口改动（`GraphsPage.tsx`
当前有一条 `react-hooks/refs` ESLint error，非本模块引入）。改 Agent 侧前先跑一次
`eslint src/features/agent-workbench src/features/agent`，把它和全量结果分开看。

---

## 一、上一轮交付了什么

### 后端：两个新接口（零新表、零迁移）

| 接口 | operationId | 作用 |
| --- | --- | --- |
| `GET /api/v1/agent/sessions` | `listAgentSessions` | 任务轨道：键集游标 + Run 计数 + 最新 Run 摘要 |
| `GET /api/v1/agent/runs/{run_id}/artifacts` | `listAgentRunArtifacts` | 工件面板换绑：从已审批 Tool 的 Receipt 投影实体引用 |

关键设计：`agent/artifacts.py` 是**白名单投影**。只有登记的 5 对 `(tool_name, tool_version)`
产出工件，只有列举字段进入 `attributes`，嵌套/列表/异常类型一律丢弃。这样绕开了
「事件流刻意剥离实体 ID」的安全边界又没有破坏它。

登记的 5 个 R2 工具 → 工件类型：

```
emerging_jobs.analyze@1  → emerging_role_analysis   (无 job 链接)
graphs.generate_job@1    → job_graph                (有 job / job_version 链接)
matching.create_match@1  → match_report             (有 job / job_version / resume 链接)
job_postings.import@1    → job_posting_import       (无 job 链接)
data_sources.create@1    → data_source              (无 job 链接)
```

### 前端：生产 Agent 工作台

`frontend/src/features/agent-workbench/`，已挂在 `/app/agent`（`WorkbenchRoute.tsx` 的
`case 'agent'`）。三栏布局按设计稿：任务轨道 250 / 执行流 560 / 工件面板 ≥630。

```
AgentWorkbenchPage.tsx    壳 + 会话列表 + 工件读取 + 深链同步
AgentWorkbenchPage.css    全部颜色走项目令牌，跟随明暗主题；断点用 @container
TaskTrack.tsx             任务轨道
ExecutionStream.tsx       执行流：指令卡 / 执行阶段 / 工具卡 / 结论 / 审批卡 / 追问表单
Composer.tsx + intents.ts 意图 pill + 输入框
ArtifactPanel.tsx         6 个 tab + 图谱画布 + 演化分析入口 + 逐项裁决 + 裁决条
workbenchLogic.ts         纯函数：工具卡合成、阶段推导、任务分组、工件路由、属性投影、演化窗口
artifactApi.ts            演化分析触发/读取 + 逐项裁决写入
jobGraphAdapter.ts        JobGraphData → GraphSnapshotExport（供 GraphCanvas）
```

### 设计与真实后端的已知冲突（**不要"修复"成设计稿的样子**）

| 设计要求 | 后端事实 | 当前处理 |
| --- | --- | --- |
| `自动执行` / `逐步确认` 开关 | DB CHECK 硬约束只允许 `ask_me` | 开关渲染但「自动执行」禁用 + 悬停说明 |
| 执行计划 6 步 `4/6` | 无 plan 概念，只有 `ProgressPhase` 五值 | 渲染真实 4 个阶段，不编步数 |
| 工具卡展开显示原始入参 | 事件载荷刻意剥离 arguments/output | 展示 digest + result_keys + 一行说明 |
| 四意图 = 四条工具链 | `workflow_name` 仅格式校验，planner 不分叉 | pill 作为标签 + 提示词预设 |
| 简历 / JD 上传按钮 | Agent 无附件接口 | 不渲染 |
| 模型胶囊「星火 X2」 | 无接口暴露模型标识 | 不渲染 |

---

## 二、当前状态

### 已修复（本轮，均带回归测试）

1. **「驳回所选」会把已勾选的采纳项写入图谱** —— 数据完整性缺陷。`commit` 已拆为
   `approve` / `reject` / `all` 三态。
2. **「变更记录」在正常路径渲染红色错误** —— 404 已折成空态。
3. **能力图谱读了不存在的 `requirement_type`** —— 改读 `relationship.type`（`REQUIRES`/`PREFERS`）。
4. **证据溯源读错正文字段** —— 改读 `text_span` / `source_text`。
5. **工件面板每个边界事件闪空** —— 改为 stale-while-revalidate。
6. **工件排序绑错对象** —— 改为从最新端扫描。

### 已修复（第二轮 2026-08-29，7 条 major 全部关闭，均带回归测试）

见第三节，逐条标注了改法与验证方式。

### 验证基线（接手后应能复现）

- 前端：TypeScript（app + test）零错误、ESLint 在 `features/agent*` 零发现、
  452 单元测试、300 组件测试（`agent-workbench` 36 项）、production build
- 后端：`test_agent_workbench_api.py`（37 项）、`test_contracts.py`（146 项）、
  runtime/static 契约零漂移、`ruff` 全绿
- 后端全量 `tests/unit`：3179 项，3 项失败 + 1 项 Windows 环境 ERROR，**均在 HEAD
  上同样失败**（`test_ecosystem_topic_modeler` / `test_semantic_acceptance` 的
  manifest sha256 因 CRLF 检出不匹配 / `test_status_refresh_worker` 计时；
  `test_extraction_revisions` 的超长 parametrize id 触发 Windows 32767 环境变量上限），
  与 Agent 工作台无关。用 `git worktree add --detach <tmp> HEAD` 可复现该结论。

---

## 三、已完成：7 条 major（2026-08-29 第二轮）

> 全部来自一次 7 维度并行审计 + 对抗性复核（35 条 blocker/major 中 22 条被证伪，13 条成立，
> 0 blocker）。以下 7 条本轮全部关闭。

### P0-1　Action 重读竞态可导致运行卡死　✅

`frontend/src/features/agent/useAgentRun.ts`

三种边界事件触发的 `getAgentAction` 重读没有顺序保证，晚到的旧 Action 会覆盖 Run 正在等待
的新 Action，审批卡停在「已批准」而 Run 停在 `waiting_decision`，只能刷新页面恢复。

**改法**：重读现在带 `AbortSignal`（由 `actionRefreshControllersRef` 集合管理，切 Run /
切 Workspace / 卸载时整体 abort），并有两道守卫：

1. `pendingActionIdRef` 记录 Run 正在等待的 Action id。若它非空且与取回的 id 不同，**整条
   丢弃**——这正是卡死的那条路径。该 ref 是 ref 而不是派生值，因为 `applyWorkspaceEvent`
   是 WebSocket effect 的依赖，直接读派生值会让每次审批边界都重建 socket。
2. 写入时只刷新「屏幕上已有的同一个 Action」，且不允许 `action_version` 倒退。

**验证**：`AgentWorkbenchPage.test.tsx`「审批竞态」两项。第一项用挂起的 Promise 精确复现
乱序，去掉守卫后该测试失败（已实测）。

### P0-2　回执查询未按 run_id 收敛，缺索引　✅

`backend/src/artifex/storage/postgres/agent_actions.py` + `models/agent_action.py`
+ 迁移 `20260829_0079_index_agent_tool_receipts_by_run`

**改法**：WHERE 增加 `AgentToolReceipt.workspace_id/run_id`（复合外键
`(workspace_id, run_id, invocation_id)` 保证不改变结果集），并新增
`ix_agent_tool_receipts_run_status (workspace_id, run_id, status, completed_at, receipt_id)`。
迁移用 `CONCURRENTLY`（Agent worker 在热路径写这张表）。

**验证**：真实 PostgreSQL 上 `EXPLAIN`（`SET enable_seqscan=off`）——

```
新：Index Scan using ix_agent_tool_receipts_run_status
      Index Cond: (workspace_id = … AND run_id = … AND status = 'succeeded')     ← 无 Sort
旧：Index Scan using uq_agent_tool_receipts_success
      Index Cond: (workspace_id = …)                                              ← 扫全工作区
    Sort  Sort Key: r.completed_at, r.receipt_id
```

即：旧写法扫全工作区的 succeeded 回执再排序；新写法在 join 前收敛到该 Run，且索引本身已是
`ORDER BY` 顺序。单测另有编译 SQL 断言与索引列序断言。

### P1-3　`list_runs_for_sessions` 无 LIMIT　✅

`backend/src/artifex/storage/postgres/agent.py` + `agent/control.py`

**改法**：删除全量水合，换成 `summarize_runs_for_sessions()` 返回
`AgentSessionRunRollup(session_id, run_count, active_run_count, latest_run)`，由两条查询产出：

- `GROUP BY session_id` + `count(*) FILTER (WHERE status NOT IN (…))` 求两个计数；
- `DISTINCT ON (session_id) … ORDER BY session_id, created_at DESC, run_id DESC` 求最新 Run。

两条都走既有的 `ix_agent_runs_session_created`，无需新索引。终态状态词表由 service 传入
（`_TERMINAL_RUN_STATUS_VALUES`），领域知识不下沉到仓储。空 `session_ids` 与空计数都短路。

**验证**：单测断言编译出的 SQL 形状（`FILTER`、`DISTINCT ON`、ORDER BY 前缀、不 SELECT
`purpose` 等非聚合列）；真实后端上把 API 结果与直连 SQL 的 ground truth 逐行比对，9 个
Session、按 3 条一页翻页，计数/最新 Run/排序全部一致。

### P1-4　运行时就绪状态不暴露给前端　✅

新增 `GET /agent/operations/readiness` → `{accepts_runs, missing_components}`。

`AgentRuntimeReadiness` 是 APP scope 的进程内活体证明，`create_run` 用的就是它，所以这个
接口与 503 同源、不会各说各话。前端在 `AgentWorkbenchPage` 读取，未就绪时禁用指令输入区、
四个意图 pill、发送与「新建任务」，并给出缺失组件名与「重新检查」。

**读取失败不冒充「未就绪」**：网络错误只渲染可重试的错误条，输入区保持可用，由服务端用
503 明确拒绝——把网络故障当成运行时已停是另一种伪造结果。任务启动被拒后会立即重读一次
就绪证明（不是轮询）。

**验证**：真实后端双实例对照——

```
8011（worker 开启）: {"accepts_runs": true,  "missing_components": []}
8012（worker 关闭）: {"accepts_runs": false, "missing_components":
                      ["agent_worker","postgres_checkpointer","run_lease"]}
8012 上 POST …/runs → 503 AGENT_RUNS_UNAVAILABLE   ← 就绪位准确预测了这次拒绝
```

浏览器实测 8012：输入框 disabled、placeholder/新建任务 title 均为
「Agent 运行时未就绪，暂不接受新任务（缺少 Agent worker / Postgres Checkpointer / Run 租约）。」

契约：静态 openapi 已同步（path + 两个 component schema），`test_main.py` 路由清单已更新，
runtime/static 零漂移。

### P1-5　3/5 种工件只渲染空态　✅

`emerging_role_analysis` / `job_posting_import` / `data_source` 三种 `link_fields` 为空，
却被路由到靠 `findLinkedJobId` 取数的 `definition` tab，于是 tab 被点亮却永远为空。

**改法**：新增第 6 个 tab `output`「运行产出」，这三种改路由到它；`describeArtifactAttributes()`
按**声明顺序**（不是对象键顺序）把服务端白名单 `attributes` 投影成标签行，服务端没下发的字段
直接跳过而不是补「—」，类型不符的值丢弃。`agentArtifactTabOrder` 把 `output` 放在末位，
所以有岗位链接的 Run 仍默认落在「岗位定义」。

**验证**：真实后端的两条真实回执——

```
data_sources.create@1  → 名称 BOSS 直聘 · AI 岗位 / 类型 job_board / 可信级别 高 / 状态 启用
job_postings.import@1  → 状态 待处理 / 提交条数 1 / 接受 1 / 拒绝 0
```

浏览器实测：「运行产出」tab 被点亮并渲染上述值，「岗位定义」正确保持禁用。

### P1-6　产品内无触发能力演化分析的入口　✅

**改法**：在「变更记录」tab（空态与有结果时都有）加 `AnalysisTrigger`，直连
`POST /jobs/{job_id}/evolution/analyze`。窗口由纯函数 `buildDefaultEvolutionWindows()`
给出两个相邻、等长、不重叠的 90 天季度（服务端会拒绝重叠窗口，且限制单窗 ≤366 天、
基准起点到当前终点 ≤1096 天）。`source_ids: []` 表示不按来源过滤。

按钮受 `catalog.edit` 门控（与该 REST 接口一致），无权限时禁用并说明原因；
`EVOLUTION_NOT_READY` / `EVOLUTION_SEMANTIC_REVIEW_UNAVAILABLE` 等有专门文案。
成功后**不假设结果**，重读 `evolution/latest` 渲染服务端真实状态（含「分析尚未就绪」）。

> 未选「给 Agent 注册 R2 的 `jobs.evolution.analyze` 工具」这条路：那要动
> 提案/执行/资源绑定/审批摘要/Action 完整性校验整条安全链路，对一条 P2 而言风险过高。
> 若后续要做，`emerging_jobs.analyze` 是最接近的模板。

**验证**：把 UI 实际构造的载荷打到真实后端——

```
POST /jobs/job_3974caf…/evolution/analyze
  {"baseline_window":{"start":"2026-03-03","end":"2026-05-31"},
   "current_window":{"start":"2026-06-01","end":"2026-08-29"},"source_ids":[]}
→ 202 {"task_id":"capsup_49e1075b…","status":"pending"}
GET  /jobs/job_3974caf…/evolution/latest
→ 200 evolution_id=evol_21d89e7a… ready=false status=blocked
```

（该库每个岗位只有 1 条 JD，`blocked` 是真实且正确的状态。改动前这两个岗位的
`evolution/latest` 是 404，且产品内无任何途径创建。）

### P1-7　1c 全景图谱未交付　✅

**改法**：新增 `jobGraphAdapter.ts` 把 `JobGraphData` 纯形状转换成
`GraphSnapshotExport`（Job/Field/Skill/Evidence/Source 五类节点 +
BELONGS_TO_FIELD/REQUIRES/PREFERS/SUPPORTED_BY/FROM_SOURCE 五类关系），`GraphTab`
直接复用 `features/graphs/GraphCanvas`——画布、筛选器、逐层展开、节点详情、关系表都是
现成的真实实现，不再是一串纯文本技能行。

适配器的两个要点：`read_job_evidences.cypher` 按 SUPPORTED_BY **关系**返回，同一条证据
支撑多个技能时会重复出现，所以节点与边都按 id 去重；缺业务标识的节点无法稳定连边，直接
丢弃并把数量报给界面（`droppedNodeCount`），而不是画一张看起来正常却缺关系的图。
未知的 requirement 取值落到 `RELATED_TO`「其他关系」，不谎报成必备技能。

同时接上收起态：`.aw-stream--collapsed` 不再是死 CSS。**收起是一个会被人工关卡覆盖的偏好**
（派生而非存储）：`waiting_decision` / `waiting_input` 时收起按钮禁用，已收起的对话会被强制
展开——ask_me 下审批卡和追问表单是运行继续的唯一入口，藏起来等于卡死。

**验证**：`jobGraphAdapter.test.ts` 6 项 + 组件测试断言画布真实渲染
（`图谱总览，4 个节点、3 条关系`、`技能：推理引擎 vLLM`、关系表里的「必备技能 / 加分技能」）。
收起态在真实后端上浏览器实测通过。

> **未能真机验证的部分**：本机 Neo4j 未启动（后端日志：`Neo4j is unavailable; graph
> features will be disabled`），库里也没有任何 `job_graph` / `match_report` 工件，因此
> 「能力图谱」tab 无法用真实数据点开。画布本身由组件测试 + 适配器单测覆盖；等 Neo4j
> 起来后应补一次真机确认。

---

## 四、本机环境（照抄可用）

### Node 不在 PATH

```bash
export PATH="/c/Users/Admin/.lmstudio/.internal/utils:$PATH"
```

`npx` 也没有，直接调本地二进制：

```bash
cd frontend
node ./node_modules/typescript/bin/tsc -p tsconfig.app.json --noEmit
node ./node_modules/typescript/bin/tsc -p tsconfig.test.json --noEmit
node ./node_modules/eslint/bin/eslint.js .
node --test --experimental-strip-types "src/**/*.test.ts"     # 452 项
node ./node_modules/vitest/vitest.mjs run                     # 300 项
node ./node_modules/vite/bin/vite.js build
```

### 后端

```bash
cd backend
./.venv/Scripts/python.exe -m pytest tests/unit/test_agent_workbench_api.py -q
./.venv/Scripts/python.exe -m pytest tests/unit/test_contracts.py -q
./.venv/Scripts/python.exe -m ruff check src/artifex/agent src/artifex/api/routers/agent.py
```

`pytest tests/unit` 全量在本机不会打印结尾计数行（某条 parametrize id 过长）。需要准确
数字时用 `--junitxml=<path>` 再读 XML 根节点的 `tests` / `failures` / `errors` 属性。

### 起真实栈

`backend/.env` **不存在**，设置从环境变量读。上一轮生成的完整 env 在：

```
C:/Users/Admin/AppData/Local/Temp/claude/.../scratchpad/agent-e2e.env
```

若已失效，从 `backend/.env.example` 重新生成，并覆盖这四项：

```
ARTIFEX_POSTGRES_USER=artifex
ARTIFEX_POSTGRES_PASSWORD=artifex
ARTIFEX_POSTGRES_DB=artifex
ARTIFEX_AGENT_WORKER_ENABLED=true
ARTIFEX_AUTH_MODE=dev_auto_login
ARTIFEX_LOG_FILE_PATH=runtime/logs/agent-e2e.log   # 避免与另一窗口抢日志
```

启动（**用独立端口，不要动另一个窗口的 8000 / 5173**）：

```bash
cd backend && set -a && . <env 文件> && set +a && ./.venv/Scripts/python.exe <启动脚本>
# uvicorn.run('artifex.main:app', host='127.0.0.1', port=8010, loop='none')

cd frontend && ARTIFEX_API_PROXY_TARGET=http://127.0.0.1:8010 \
  node ./node_modules/vite/bin/vite.js --port 5174
```

Vite 的 `/api` 代理默认指向真实后端并支持 WebSocket 升级。**不要用 `dev:mock`。**

### 依赖状态

| 依赖 | 状态 | 影响 |
| --- | --- | --- |
| PostgreSQL 5432 | 在 | —— |
| Neo4j 7687 | 在 | —— |
| **Qdrant 6333** | **未启动，且机器上没装** | `jobs.search` 语义检索失效，Agent 找不到库里已有岗位 |
| `configs/llm.json` | 存在（DeepSeek，12 个 profile 全指向 `deepseek-v4-flash`） | 已 gitignore；key 曾明文泄露，建议轮换 |

---

## 五、已知产品级问题（不是本轮代码缺陷，但会挡住演示）

1. **JD 抽取质量不合格** —— 实测导入一条 JD，抽出的 `job_name` 是 **「岗位职责:」**（取了首行标题）。
   题面要求三项准确率 ≥90%，这一项单样本就是错的。回归集应优先覆盖。
2. **Qdrant 缺失导致检索链断裂** —— 岗位在 Postgres 里存在，`jobs.search` 返回 0 条，
   Agent 随即重复检索三次撞上 `max_repeated_action` 预算，运行失败。这条失败链会让
   「发现 → 图谱 → 匹配」在第一步就断。
3. **共享数据库并发** —— 另一窗口的后端（8000）会往同一个库写数据。排查数据来源时
   **务必用时间戳核对**，不要把对方写入误判成自己的 bug（上一轮我差点误报一次幻觉）。
   共享工作树同样如此：2026-08-29 一次 `test_contracts.py` 失败，原因是另一个窗口
   在测试进行中改写了 `contracts/api/openapi.yaml`（mtime 落在那次运行区间内），
   重跑即全绿。判断「是不是我改坏的」最可靠的办法是
   `git worktree add --detach <scratch> HEAD` 起一个纯净树跑同一批测试对照——
   它不动主工作树的任何未提交修改。

4. **端口被占** —— 2026-08-29 起 8000/5173（另一窗口）与 8010/5174（更早会话的遗留
   进程）都在监听。8010 上跑的是旧代码（新接口返回 404），**不要拿它当验证目标**。
   本轮用的是 8011/8012 + 5175/5176。

5. **本轮 E2E 在共享库里留下的痕迹**（都是良性的，不要当成 bug 排查）：两个
   `agent_sessions`（标题「就绪探针」「readiness probe」，均无 Run，来自 503 拒绝路径），
   以及两个岗位各一条 `capability` 演化分析记录 + 补齐任务（`evol_*` / `capsup_*`）。
   写图谱的 approve 动作没有调用过。

---

## 六、参考文档

```
docs/architecture/agent-workbench-gap-analysis.md      设计覆盖矩阵 + 接口缺口 + 8 条 design-conflict
docs/architecture/agent-workbench-delivery-report.md   上一轮交付报告
docs/architecture/agent-runtime-spec.md                Agent 运行时权威规格
docs/architecture/agent-frontend-api.md                前端契约（WS 帧、错误码、游标语义）
```

设计稿原件：`C:/Users/Admin/Desktop/多源数据岗位能力图谱Agent设计/design_handoff_agent_window/`
（`README.md` 第六节是全部设计令牌；`design/Agent窗口设计.dc.html` 是 5 张高保真稿，
1e 是规范图不落地。）

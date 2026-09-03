# ARTIFEX Frontend

ARTIFEX 前端是岗位能力图谱工作台的 Web 界面。未认证用户先进入真实 Cookie Session
身份入口；登录后的 `/app` 进入 V2 暖中性工作区。数据源、导入、岗位、证据质量、简历、
匹配、图谱、治理、审计和 Agent 已有实际入口。Agent Session / Run / Event / Action / Decision
均已有后端契约；正式 `/app` 工作台已接入会话、Run、事件、追问和运行控制，以及 R2 Action
的脱敏摘要与批准/拒绝；开发态 `/agent-test` 只作完整协议验证。当前只启用 `ask_me`，
`review_for_me` / `full_access` 仍未开放。

> 当前事实核对：2026-09-03，`origin/main@7b03ca12`。完整业务边界见
> [`current-implementation-status.md`](../docs/evaluation/current-implementation-status.md)；界面基线见
> [`UI_MIGRATION_TRACKER.md`](../docs/rag/UI_MIGRATION_TRACKER.md)。本 README 后半部保留了旧接口接入明细和历史开发清单，
> 已明确标为历史的段落不得再当作当前完成度。

## 技术栈

- React 19
- TypeScript 6
- Vite 8
- ESLint 10
- Vitest + React Testing Library
- Playwright

## UI 设计与开发规范

ARTIFEX 以工作区概览为默认入口，导航按真实业务链路分为岗位工作流、候选人工作流、
标准与治理、协作能力和工作区设置。新增 UI、交互、组件、术语和响应式验收均须遵守
[`UI_MIGRATION_TRACKER.md`](../docs/rag/UI_MIGRATION_TRACKER.md) 的 V2 基线，并以
`frontend/src/styles/tokens.css` 和 `frontend/src/components/navigation/navigationConfig.ts` 的实际代码为准。
[`DESIGN_SYSTEM.md`](./DESIGN_SYSTEM.md) 中与 V2 冲突的 V1 内容只是历史记录。功能归属、目录边界和依赖方向继续遵守
[`ARCHITECTURE.md`](./ARCHITECTURE.md)。

规范借鉴 Claude 的项目 / 对话 / 独立成果分层与 OpenCode 的计划 / 执行 / 工具透明性，但不复制第三方品牌或模型名。AI 会话只负责组织任务；数据源、证据、岗位、技能、审核、图谱和评测仍以真实领域 API 为事实来源。

## 环境要求

本地开发需要安装以下工具：

- Node.js `^20.19.0` 或 `>=22.12.0`
- Node.js 随附的 npm

Windows PowerShell 中统一使用 `npm.cmd` 和 `npx.cmd`。除非命令块中包含 `cd frontend`，本文命令均假定当前目录已经是仓库的 `frontend` 目录；如果终端提示符已经以 `ARTIFEX\frontend>` 结尾，不要再次执行 `cd frontend`。

首次安装依赖：

```powershell
cd frontend
npm.cmd ci
```

## 连接真实后端

Vite 默认把 `/api` 请求代理到：

```text
http://127.0.0.1:8000
```

先按后端说明启动 ARTIFEX API，再在 `frontend` 目录运行：

```powershell
npm.cmd run dev
```

浏览器地址以 Vite 终端输出的 `Local` 地址为准。

如需代理到其他后端地址，在启动 Vite 的同一个 PowerShell 终端中设置：

```powershell
$env:ARTIFEX_API_PROXY_TARGET = "http://127.0.0.1:8000"
npm.cmd run dev
```

修改 `ARTIFEX_API_PROXY_TARGET` 后需要重启 Vite。

### 使用真实后端的开发免登录

后端同时配置 `ARTIFEX_ENV=development` 与
`ARTIFEX_AUTH_MODE=dev_auto_login` 时，从本机回环地址打开前端即可直接进入
`/app`。前端通过 `/auth/me` 读取 `development` 身份和固定 Workspace，业务请求
继续由后端的 Workspace 开发身份链路授权，不会创建浏览器 Session。账号安全、
成员管理和其他真实账号操作仍要求正常登录；生产及共享环境不得启用该模式。

## 使用本地预览 API

真实后端未启动时，可用一个命令同时启动 Vite 和契约形状的本地预览 API：

```powershell
cd frontend
npm.cmd run dev:mock
```

默认前端地址为 `http://127.0.0.1:5173`，预览 API 为 `http://127.0.0.1:4010`。预览服务覆盖前端当前使用的身份、工作区和业务请求形状，写入、列表、详情和子资源共用内存状态；前端测试会验证登录会话、邀请接受、无工作区账号创建首个组织、第三方身份绑定/解绑、会话与 CSRF 恢复分支、工作区隔离、数据源创建、导入任务列表/详情/条目、失败重试资格、审核迁移、健康依赖和图谱快照标签的一致性。

如需分开启动，可在两个终端分别运行 `npm.cmd run mock:api` 与设置了 `ARTIFEX_API_PROXY_TARGET` 的 `npm.cmd run dev`。端口占用时可设置 `ARTIFEX_PREVIEW_PORT` 和 `ARTIFEX_FRONTEND_PORT`。

预览数据保存在内存中，进程重启后会恢复契约示例。它只证明前端预览服务的请求形状和内存状态流转，不证明真实 FastAPI 中间件、Cookie/CSRF 安全属性、数据库事务、权限策略、Worker、LLM、图数据库或第三方 SSO 已在本地执行。第三方登录必须使用真实后端和提供方沙箱或正式环境单独联调。代理目标只填写服务根地址，不要附加 `/api/v1`。

## 环境变量

| 变量 | 用途 | 默认值 |
| --- | --- | --- |
| `ARTIFEX_API_PROXY_TARGET` | Vite 开发代理目标 | `http://127.0.0.1:8000` |
| `ARTIFEX_PREVIEW_PORT` | `dev:mock` 的预览 API 端口 | `4010` |
| `ARTIFEX_FRONTEND_PORT` | `dev:mock` 的 Vite 端口 | `5173` |
| `VITE_API_BASE_URL` | 覆盖浏览器端 API 基础地址 | `/api/v1` |

本地开发通常保留 `VITE_API_BASE_URL` 默认值，通过 `ARTIFEX_API_PROXY_TARGET` 在真实后端与 Mock Backend 之间切换。

## 常用命令与提交前检查

启动开发服务器：

```powershell
npm.cmd run dev
```

运行 ESLint：

```powershell
npm.cmd run lint
```

运行 TypeScript 类型检查：

```powershell
npx.cmd tsc --noEmit
```

运行全部 Node 纯逻辑/Mock 契约测试和 React 组件测试：

```powershell
npm.cmd test
```

按层单独运行：

```powershell
npm.cmd run test:unit
npm.cmd run test:components
npm.cmd run test:config
npm.cmd run test:e2e
```

测试分层如下，几层证据不能互相替代：

| 层级 | 命令 | 证明范围 |
| --- | --- | --- |
| 纯逻辑与契约 | `test:unit` | API 查询、表单/状态逻辑、Mock 契约，不启动浏览器 |
| React 组件 | `test:components` | jsdom 中的组件渲染和交互 |
| 部署配置 | `test:config` | Nginx 上传信封、安全头和生产产物扫描器自身 |
| Mock 浏览器闭环 | `test:e2e` | Playwright + 本地 Mock API；保留失败 trace 和截图 |
| 真实服务闭环 | 尚无单命令 | FastAPI、PostgreSQL、Neo4j、Qdrant、Worker、Cookie/CSRF，必须在部署环境另验 |

覆盖率命令使用专用的 Vitest projects，让 Node 风格的 `.test.ts` 与 jsdom 下的
`.test.tsx` 共享同一套 V8 插桩，并按全部 `src/**/*.ts(x)` 计算；不会把两份不兼容的
覆盖图硬合并。Mock 服务契约和生产模式路由守卫仍先由 Node 原生运行，部署配置测试
随后运行；行、语句、函数和分支四项都必须达到 60%：

```powershell
npm.cmd run test:coverage
```

生成生产构建：

```powershell
npm.cmd run build
```

生产构建与部署门禁：

```powershell
npm.cmd run check:deployment  # 50×10 MiB 批量契约、Nginx 信封、代理与安全头
npm.cmd run check:artifacts   # 禁止 source map、测试入口、开发运行时和高置信度密钥
npm.cmd run check:perf        # 构建后检查图谱路由 gzip 体积
npm.cmd run audit:all         # high/critical 生产依赖与构建工具链漏洞
npm.cmd run audit:production  # 仅核对会进入生产包的依赖
npm.cmd run sbom:production   # 从 lockfile 生成 CycloneDX 生产依赖清单
npm.cmd run verify:production # 构建并执行前三项静态部署门禁
```

`check:deployment` 同时核对前后端的 50 份批量上限与 10 MiB 单文件上限；Nginx 请求体
只在批量解析入口放宽到 512 MiB、单份重解析入口放宽到 11 MiB，普通请求保持 1 MiB；
后端仍逐份校验文件大小。CSP 的 `script-src` 用 SHA-256 精确
放行四段首帧脚本，修改 `index.html` 后必须同步哈希，`check:deployment` 会按浏览器的 LF
规范化规则阻止缺失或过期哈希；
`style-src` 暂时仍需要现有内联样式。HSTS 只能由真正终止 HTTPS 的入口网关发送，HTTP
Nginx 容器不声明虚假的 HSTS。

提交前至少运行 ESLint、测试、覆盖率和 `verify:production`。PR 的 `AI PR Review` 工作流还会
执行生产依赖与构建工具链审计，生成并保存 30 天的生产依赖 SBOM，并把覆盖率报告、Playwright 失败
trace 与截图保存 14 天。当前 Playwright
使用本地 Mock API，只证明浏览器界面闭环；真实部署 E2E 必须连接 FastAPI、PostgreSQL、
Neo4j、Qdrant、Worker 和第三方身份提供方后单独执行，不能以本地预览结果代替。
目前 15 条浏览器场景中 12 条稳定通过，另三条分别锁定上传成功后的路由守卫、批量
部分失败项保留与 SSO 回调单实例问题；`frontend-e2e` 暂以 `continue-on-error` 采集证据且不进入 `merge.needs`。
三处产品修复获批并达到 15/15 后，必须同时移除容错并升级为合并门禁。

## 开发与 Pull Request 规范

- 遵守仓库根目录 [`CONTRIBUTING.md`](../CONTRIBUTING.md)，禁止直接在 `main` 开发或向 `main` 直接提交业务代码。
- 前端功能在独立 `feature/*` 或 `fix/*` 分支完成；提交信息使用 `feat:`、`fix:`、`docs:`、`test:`、`chore:` 等约定类型。
- 暂存前先用 `git status --short` 和 `git diff -- <path>` 核对范围，使用明确文件路径暂存，避免用 `git add .` 带入本地资源、构建产物或无关改动。
- 不提交 `.env`、API Key、数据库密码、`node_modules/`、`dist/`、日志、临时输出或未经确认的本地素材。
- 提交前至少执行 `npm.cmd run lint`、`npx.cmd tsc --noEmit` 和 `git diff --check`；需要验证生产构建时再执行 `npm.cmd run build`。
- 当前仓库的 `AI PR Review` 工作流只在 PR 非 Draft 时执行后端 Ruff/测试、前端测试/ESLint/构建、GitHub 自动化脚本测试和 AI Review，全部通过后会自动 squash merge 并删除远端分支。PR 应保持 Draft，直到负责人明确接受该自动合并流程。

## 目录结构

```text
frontend/
├── mocks/                         # 本地 Mock Backend
├── public/                        # 公共静态资源
├── src/
│   ├── api/                       # 统一 API Client
│   ├── components/                # 工作区壳、导航与通用组件
│   ├── features/
│   │   ├── auth/                  # 登录、邀请、组织初始化、工作区与账号安全
│   │   ├── task-workbench/        # 正式 Agent 会话、Run、事件与追问工作台
│   │   ├── agent/                 # Agent API、WebSocket、状态和时间线
│   │   ├── agent-workbench/       # 正式 /app/agent 对话页：对话列表、消息流、审批与追问
│   │   ├── agent-test/            # 开发态完整协议/R2 Action 验证页
│   │   ├── data-sources/          # 数据源配置、手工导入和生命周期
│   │   ├── imports/               # 导入创建、轮询、条目明细与任务操作
│   │   ├── jobs/                  # 岗位、AI 生成/优化、版本差异与归档恢复
│   │   ├── emerging-jobs/         # 新岗位发现候选池 API 客户端（无页面，经 Agent Tool 触达）
│   │   ├── evidence-quality/      # JD 质量、原因、证据和跨源复用
│   │   ├── candidate-workflow/    # 简历解析、匹配、差距与成长建议
│   │   ├── graphs/                # 实时领域/岗位图谱浏览与快照
│   │   ├── graphrag/              # GraphRAG artifacts 与检索可视化
│   │   ├── fields/                # 领域字典
│   │   ├── skills/                # 技能治理与合并
│   │   └── audit/                 # 审计记录
│   ├── routes/                    # 登录、工作区与开发态 Agent 路由
│   ├── App.tsx                    # 应用入口与顶层路由分发
│   ├── App.css                    # 应用框架与跨页面响应式样式
│   ├── styles/                    # V2 设计令牌与资源工作区样式
│   └── main.tsx                   # React 挂载入口
├── package.json
└── vite.config.ts
```

## 当前实现状态

| 模块 | 前端状态 | 后端与契约状态 |
| --- | --- | --- |
| 工作区、身份与导航 | 已实现 V2 工作区概览、岗位/候选人/治理导航、账号与工作区管理 | Cookie/CSRF、Workspace/RBAC、邀请与 SSO 契约已接入；目标部署仍需安全 E2E |
| 数据源与导入 | 已实现查看、编辑、手工导入、归档、恢复、删除、任务/条目状态和重试 | 导入 Worker、来源发现、清洗、抽取、评分和状态观察已形成后端链路 |
| 岗位库 | 已实现列表/详情、创建/编辑、AI 新岗位、AI 能力更新、归档/恢复 | 新岗位和既有岗位均为证据门控后直接发布 `JobVersion`；当前无单岗位硬删除 API |
| JD 证据质量 | 已实现五维分数、原因、证据片段和跨源内容复用展示 | v4 只判定跨数据源关系；同源重复只做去重/版本治理，不标为抄袭 |
| 简历与人岗匹配 | 已实现文件解析、经历证据、匹配诊断、缺口、追问和成长建议 | 简历提取 Prompt `3.6.0`（v2 管线 `2.0.0`），匹配 `evidence-grounded/2.3.0`；正式 100/100 验收尚未执行 |
| 图谱、全景与 RAG | 已实现岗位/领域图谱与全景；GraphRAG 可视化与 Evidence Debug 没有浏览器入口（`/dev/graphrag/*`、`/dev/evidence/*` 在契约测试中登记为无前端消费方） | PostgreSQL 为事实源，Neo4j/Qdrant 是可重建投影；当前数据 readiness 必须按带日期运行判定 |
| 治理与记录 | 已实现领域、技能、发现记录、抽取记录、审计和工作区设置 | 生命周期、Workspace 隔离和权限仍由后端最终校验 |
| Agent | 正式工作台已实现会话、Run、事件恢复、追问、运行控制和 R2 Action 脱敏摘要与批准/拒绝 | 当前 Registry 为 25 个精确 Tool；只启用 `ask_me`，其他监督模式未开放 |
| Dashboard 与评测 | Dashboard 已读取真实聚合和 unavailable/空值；新岗位发现候选池没有页面入口（仅 API 与 Agent Tool），岗位动态整块已下线 | 评测数据集/运行 API 已实现但前端未接入；120 JD、100 简历、100 匹配对的正式推理未执行 |

上表只表示代码、契约、持久化和页面的实现状态，不代表比赛准确率、测试覆盖率或目标部署已验收。

### 历史前后端接口对齐快照

> 下表是早期接入记录，已存在多项后续变化（例如 Agent、Dashboard、岗位生成/演化、
> 数据源生命周期和评测）。它仅用于追溯历史设计，不得用于当前路由或完成度判定；
> 当前静态 OpenAPI 为 191 paths / 224 operations（2026-09-03 按 `contracts/api/openapi.yaml` 统计）。

| 接口 | 前端 | 仓库后端 | 当前结论 |
| --- | --- | --- | --- |
| `POST /auth/invitations/accept` | 已实现 `/accept-invitation` 页面 | 已实现 | HTML 启动脚本在应用请求前把一次性 token 捕获到内存并清理地址栏；支持已登录/未登录账号，校验名称、密码和确认密码并处理 400/401/403/409/410；真实 token 签发、投递、过期和事务一致性仍以后端为准 |
| `POST /organizations` | 已用于已登录但无工作区的自助初始化页 | 已实现 | 提交 `organization_name + workspace_name`，成功后重新读取当前用户与工作区；真实权限、唯一性和并发冲突由后端最终校验 |
| `GET /users/me/sso-identities` | 已实现账号安全面板 | 已实现 | 展示服务端返回的 provider 启用与绑定状态，不用本地状态推断账号事实 |
| `POST /users/me/sso-identities/{provider}/authorize` | 已实现绑定入口 | 已实现 | 仅接受 provider 对应官方 HTTPS 主机、`operation=bind` 且未过期的授权地址；真实 provider 凭据、回调和 Cookie 建立需部署联调 |
| `DELETE /users/me/sso-identities/{provider}` | 已实现解绑确认与反馈 | 已实现 | 处理最后一种登录方式不可解绑的 409；服务端仍负责身份归属、并发和最终安全校验 |
| `GET /health` | 已用于任务工作台 | 已实现 | 请求字段匹配，只显示服务可用性 |
| `GET /health/dependencies` | 已封装，当前未展示 | 已实现 | 后续运营概况可读取 `status + dependencies`，但不能在主界面堆叠服务卡片 |
| `GET /data-sources` | 已实现页面 | 已实现 | 分页和 `source_type` 筛选匹配 |
| `POST /data-sources` | 已实现表单 | 已实现 | 字段、枚举和主要长度限制匹配 |
| `GET /fields` | 已实现页面 | 已实现 | 支持分页和 `draft`、`needs_review`、`approved`、`rejected`、`published`、`archived` 六种状态筛选 |
| `POST /fields` | 已实现新建草稿抽屉 | 已实现 | 前端按正式格式校验领域代码和显示名称；后续提交由统一审核流程处理 |
| `GET /fields/{code}` | 已实现详情 | 已实现 | 展示稳定代码、名称、说明和六态状态，不提供不存在的领域专用发布/归档操作 |
| `PATCH /fields/{code}` | 已实现编辑抽屉 | 已实现 | 仅 `draft`/`rejected` 可编辑；领域代码只读，空说明提交为 `null`，被拒绝项编辑后回到 `draft` |
| `GET /jobs` | 已实现页面 | 已实现 | 支持关键词、开放领域代码、层级、状态和分页；页面按中文领域显示 `published_at`，`status` 已同步到静态契约 |
| `POST /jobs` | 已实现表单 | 已实现 | 创建人工岗位草稿，领域代码来自开放字典 |
| `GET /jobs/{job_id}` | 已实现可恢复详情 | 已实现 | 详情保留岗位编号与岗位 ID，展示发布时间、岗位版本和技能摘要；岗位技能区不展示证据 ID，不伪造当前缺失的 Evidence 正文 |
| `PATCH /jobs/{job_id}` | 已实现版本更新 | 已实现 | 必填变更原因；只提交运行时允许的定义、职责和场景字段 |
| `GET /skills` | 已实现页面 | 已实现 | 支持关键词、类别、状态和分页 |
| `POST /skills` | 已实现表单 | 已实现 | 创建技能草稿及别名 |
| `POST /skills/merge` | 已实现确认流程 | 已实现 | 二次确认后原子合并并展示迁移统计 |
| `GET /graphs/jobs/{job_id}` | 已实现页面 | 已实现 | 按运行时 `{job,field,skills,evidences}` 投影展示 |
| `GET /graphs/fields/{field}` | 已实现页面 | 已实现 | 按运行时 `{field,jobs,skill_edges,evidences_by_job}` 投影展示 |
| `POST /graphs/snapshots` | 已实现页面 | 已实现 | 发送 `{rebuild,label}`；重建需要二次确认 |
| `GET /graphs/snapshots/{snapshot_id}/export` | 已实现页面 | 已实现 | 接收内联 JSON，由浏览器生成下载文件，不假设下载 URL |
| `GET /audit-logs` | 已实现页面 | 已实现 | 按资源类型和资源 ID 筛选并展开前后数据 |
| `GET /imports` | 已实现页面 | 已实现 | 全局任务中心支持分页、状态和数据源筛选；专属导入页自动锁定 `source_id` |
| `POST /imports/job-postings` | 已实现单条与批量 JD 表单 | 已实现 | 表单从数据源列表进入并锁定 `source_id`；批量模式复用正式 `items` 数组，支持 JSON 文本或文件、提交前字段校验和预览 |
| `GET /imports/{task_id}` | 已实现页面内详情 | 已实现 | 基础字段和结构化 `result` 匹配；`result_id` 尚未由仓库后端填充 |
| `GET /imports/{task_id}/items` | 已实现详情内条目面板 | 已实现 | 支持状态筛选、分页和条目级失败原因；接口失败与基础详情隔离 |
| `POST /imports/{task_id}/rerun` | 已实现终态任务操作 | 已实现 | 提供二次确认、409 冲突反馈和新任务跳转 |
| `POST /imports/{task_id}/retry-failed` | 已实现失败条目重试 | 已实现 | 只对具有失败条目的终态任务启用，并提供二次确认和新任务跳转 |
| `POST /resumes/parse` | 已实现上传表单 | 已实现 | 使用浏览器生成 boundary 的 `multipart/form-data`；仅发送 `file` 与 `skill_review_mode`，202 后进入可恢复详情路径 |
| `GET /resumes/{resume_id}` | 已实现详情与条件轮询 | 已实现 | 展示五态、服务端原始警告、结构化经历、技能证据与映射技术详情；无百分比时不伪造进度 |
| `DELETE /resumes/{resume_id}` | 已实现不可逆删除确认 | 已实现 | 按 204 空响应处理；明确原文件与解析结果无法恢复，删除前停止轮询 |
| `GET /matches` | 已实现历史、筛选与分页 | 已实现但仍需真实数据回归 | 正常响应时完全使用服务端列表；仅遇到 5xx 时，前端可用本机记录的匹配 ID 回读真实详情，不把该容错结果冒充完整历史，也不吞掉 4xx、权限或网络错误 |
| `POST /matches` | 已实现创建表单 | 已实现 | 简历与人工技能严格二选一；匹配完成后按需生成统一成长方案，不再创建两份重复规划 |
| `GET /matches/{match_id}` | 已实现详情深链 | 已实现 | 展示服务端技能证据、岗位证据 ID、四维分数、能力缺口与优势；当前响应没有派生成果 ID 与详细失败原因时，界面诚实降级 |
| `POST /recommendations` | 已实现统一成长方案生成 | 已实现 | 只发送 `match_id + target_job_id`，由后端直接定位痛点并生成“应该学什么、实践任务、交付物、验收标准、证据” |
| `GET /recommendations/{recommendation_id}` | 已用于成长方案精确深链 | 已实现 | 按服务端返回的建议 ID 回读；界面不展示周计划、小时数或其他时间预算 |
| `POST /learning-paths` | 仅保留后端兼容 | 已废弃 | 前端不再调用；兼容请求只接受匹配与目标岗位，不接受时间字段 |
| `GET /learning-paths/{learning_path_id}` | 仅保留后端兼容 | 已废弃 | 旧深链折叠到统一成长方案入口，前端不再渲染独立学习路径 |

在该次历史快照中，前端只接入了当时 FastAPI 已注册且经过契约核对的能力，静态
OpenAPI 当时仍有尚未运行的规划操作。2026-08-28 当前 checkout 的静态与运行时 OpenAPI
已对齐为 133 paths / 152 operations，但目标部署仍必须重新验证。

### 历史待确认契约边界

- OpenAPI 定义 nullable `result_id`，但仓库后端详情路由当前未生成或填充该值；`result` 的长期稳定 Schema 仍需后端确认。
- 审核 transition 的可信身份边界已经确定：客户端不得提交或编辑 `actor_id`，后端必须从认证 `principal` 注入；前端入口同时服从服务端 `allowed_actions` 和当前工作区角色，服务端仍做最终权限校验。
- 前端 API 类型目前是手写 TypeScript 类型，API Client 只处理统一响应信封，没有运行时 Schema 校验；契约变化仍需同步类型。
- 当时静态 OpenAPI 包含尚未进入 FastAPI 的规划操作；这一差异不得外推为当前契约状态。
- 预览服务模拟接口状态和资源关系，不代表数据库、Worker、LLM、Neo4j 或 Qdrant 算法已运行；真实部署仍需验证权限、默认排序、大数据分页和异步状态推进。

## 历史前端功能清单

> 本清单保留了当时交付粒度，不再单独维护。当前页面以上方“当前实现状态”、
> `navigationConfig.ts` 和实际路由为准。

- 统一 API 响应处理和错误类型
- 任务工作台与数据源、导入运行、简历解析、人岗匹配、岗位库、领域字典、技能库、能力图谱、审核中心、审计记录之间的统一模块导航
- Cookie Session 登录、Owner 首次初始化、邀请接受、无工作区账号创建首个组织/工作区、工作区选择、退出与后端声明的 SSO 登录方式；账号安全面板支持查询、绑定和解绑第三方身份；登录页始终使用米黄浅色双栏、浅色媒体占位、绿色主按钮和中文表单校验
- 默认任务输入、最近任务诚实空态、真实资源入口和按需检查器
- 基础服务可用性显示；不在主界面聚合岗位、技能或导入质量指标
- 数据源列表、类型筛选以及每条数据源的“管理导入”入口
- 数据源创建表单
- 数据源分页与分页 Mock
- 领域字典列表、六态筛选、分页、错误重试、详情、新建草稿和 `draft`/`rejected` 编辑守卫；生命周期写操作统一进入审核中心
- 独立审核中心的资源类型/六态筛选、分页、错误重试、三类资源展示，以及受 `allowed_actions`、角色、说明必填和冲突规则约束的 transition
- 数据源专属导入页自动携带并锁定 `source_id`，顶部展示数据源名称、编号和状态
- 数据源专属的单条 JD 录入与批量 JSON 导入表单，以及自动按源过滤的任务列表
- “任务监控 → 任务中心”提供跨数据源状态/编号筛选、分页和详情，不直接创建任务
- 批量导入支持 JSON 数组或带 `items` 数组的对象、JSON 文件读取、必填/格式/批内重复编号校验和提交预览
- JD 提交状态、成功结果、错误提示以及创建后的任务列表刷新
- 导入任务详情 API 封装与页面内原生 `dialog`，桌面端呈现为右侧详情抽屉、移动端呈现为全宽详情层
- 任务详情的加载、404、接口错误、重新加载和关闭状态
- 任务编号、五种任务状态、进度、结果编号、时间、说明和结构化结果展示
- 任务条目状态筛选、分页、失败原因、终态重跑和失败条目重试；操作具有确认、冲突反馈和新任务跳转
- 列表与详情仅在存在 `pending`/`running` 时按 4 秒起步条件轮询，页面隐藏暂停，连续失败退避并可手动恢复
- 简历解析支持 PDF、DOCX、UTF-8 TXT 与 Markdown 上传、人工复核/仅解析模式、五态轮询、证据优先结果、解析编号深链和永久删除；不保存本地简历历史
- 人岗匹配支持已发布岗位、简历或人工技能、匹配历史、能力差距与优势；统一成长方案按痛点给出学习、实践、交付和验收内容，并可按服务端 ID 或匹配记录恢复
- 岗位的列表、筛选、详情深链、创建与版本更新，并支持携带真实证据 ID 的必需/优选技能关系
- 技能的列表、筛选、创建与合并；合并候选遵守后端状态前置条件
- 岗位/领域图谱查询、快照创建与浏览器 JSON 导出，以及审计日志精确筛选
- 规范 URL、旧 `?section=` 兼容、浏览器前进后退和详情关闭语义
- 使用 Node 原生测试运行器覆盖路由、API 查询、表单校验、批量解析、任务操作守卫、轮询策略和 Mock 契约；使用 Vitest + React Testing Library 覆盖认证组件，使用 Playwright 验证本地预览浏览器闭环
- 加载、空数据、错误和重新加载状态
- 桌面端与移动端响应式布局

## 当前限制

- 冻结的 120 条 JD、100 份简历和 100 个人岗对已就绪，但待测模型的正式推理、三项准确率和置信区间尚未生成。
- 前端统一 V8 覆盖率门禁的行、语句、函数和分支均已达到 60%；后端模块仍需在正式 Python 环境生成覆盖率报告，才能作全仓结论。
- PostgreSQL、Neo4j、Qdrant、Worker、Outbox、Cookie/CSRF/SSO 和所有页面尚未在最终提交环境完成一次统一部署 E2E。
- Agent 只启用 `ask_me`；R2 Action 的批准/拒绝已在正式 `/app` 页面，但 `review_for_me`、`full_access`、通用长期记忆和任意 Shell/MCP 均未完成。
- 后端 `evaluation/*`、`learning-paths/*` 进度、`job-source-bindings/*` locator 等路由仍无前端入口。
- 单岗位当前只支持归档/恢复，没有硬删除 API；数据源删除是另一个生命周期。
- JD 内容复用只比较跨数据源，同源重复不得标为“抄袭”或跨源内容复用。
- Mock 和历史运行文档只证明当时的请求形状或样本结果，不能替代当前真实服务证据。

## 比赛验收目标

仓库当前未包含官方赛事原文。以下指标是团队交接中转述的临时验收基线，不是官方完整评分细则，也不是当前版本已经达到的结果；正式材料到位后必须逐条复核：

- 形成“多源数据采集 → 新岗位发现与既有岗位更新 → 能力图谱 → 简历解析 → 人岗匹配与差距分析”的完整闭环
- 支持技能点级岗位全景图谱、岗位人工优化和动态更新
- 处理多源数据的时滞、噪声、重复或题目所称“抄袭”，并提供交叉验证和幻觉防控机制。
  产品实现使用较严谨的“跨数据源内容复用”口径，不作法律意义判定，也不将同数据源内重复计入。
- 提供至少 100 条岗位 JD 及测试用例
- JD 解析准确率、简历提取准确率和人岗匹配准确率均不低于 90%
- 软件模块单元测试覆盖率不低于 60%

## 后续开发顺序

1. 在冻结输入上完整执行 120 JD、100 简历、100 人岗对推理，保存指标、置信区间和失败样例。
2. 在正式 Python 环境生成后端覆盖率并与已通过的前端覆盖率门禁一并归档，不用测试数量替代覆盖率。
3. 在最终提交环境联调身份、数据库、Worker、Outbox、图/向量投影和前端页面，录制失败门禁。
4. 按“新岗位直接发布 → 既有岗位 Before/After → 证据 → 匹配 → 图谱 → 归档/恢复”制作 PPT 和 10 分钟内演示。

## API 契约

前端类型和请求字段应以 [`contracts/api/openapi.yaml`](../contracts/api/openapi.yaml) 为准。后端功能尚未完成时，优先使用 [`contracts/api/examples`](../contracts/api/examples) 中的响应示例构建 Mock。真实后端的安装、迁移和启动方式参见 [`backend/README.md`](../backend/README.md)。

需要后端或契约维护方确认的问题单独维护在 [`BACKEND_COORDINATION.md`](./BACKEND_COORDINATION.md)，前端实现计划与验收顺序见 [`ENGINEERING_IMPROVEMENT_PLAN.md`](./ENGINEERING_IMPROVEMENT_PLAN.md)。

不要在前端代码、环境文件或提交记录中保存 API Key、数据库密码或其他敏感信息。

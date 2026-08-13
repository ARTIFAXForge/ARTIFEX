# ARTIFEX Frontend

ARTIFEX 前端是岗位能力图谱工作台的 Web 界面。未认证用户先进入真实 Cookie Session 身份入口；登录后的 `/app` 默认进入 AI 原生任务工作台，数据源、导入运行、岗位、领域、技能、图谱、审核与审计均使用同一暖中性工作台壳，并通过可刷新、可分享的路径访问。审核迁移由服务端认证主体提供操作者身份，前端不会提交 `actor_id`。Agent Session / Run 尚无后端契约，因此输入入口保留但保持禁用。

## 技术栈

- React 19
- TypeScript 6
- Vite 8
- ESLint 10
- Vitest + React Testing Library
- Playwright

## UI 设计与开发规范

ARTIFEX 以 AI 原生任务工作台作为登录后的默认产品结构。首页遵守冻结基线；十类非首页资源页按用户任务独立设计为目录、运行流、简历证据、知识索引、治理目录、技能图册、匹配诊断、治理队列、审计时间线和图谱工作区，不继承远端旧前端的布局。新增 UI、交互、AI 编排对象、拟议接口、组件抽取、术语和响应式验收均应先阅读并遵守 [`DESIGN_SYSTEM.md`](./DESIGN_SYSTEM.md) v2.2。功能归属、目录边界、依赖方向和实现步骤统一遵守 [`ARCHITECTURE.md`](./ARCHITECTURE.md)。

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
npm.cmd run test:e2e
```

当前覆盖率命令只统计 Node 原生测试范围：

```powershell
npm.cmd run test:coverage
```

生成生产构建：

```powershell
npm.cmd run build
```

提交前至少运行 ESLint、TypeScript 类型检查和测试；需要覆盖率快照时运行 `npm.cmd run test:coverage`。PR 的 `AI PR Review` 工作流会执行 `npm ci`、测试、ESLint 和生产构建。当前测试覆盖统一 API Client、各 feature 的请求路径、参数和写入负载、核心纯逻辑、本地预览 API 的跨资源状态一致性，以及认证关键组件；Playwright 用于本地预览浏览器闭环。组件覆盖仍需继续扩展，真实部署 E2E 必须连接真实 FastAPI、PostgreSQL 与第三方身份提供方后单独执行，不能以本地预览结果代替。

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
│   ├── features/
│   │   ├── auth/                  # 登录、邀请、组织初始化、工作区与账号安全
│   │   ├── task-workbench/        # 默认任务入口、真实资源导航与检查器
│   │   ├── data-sources/          # 数据源 API、页面和创建表单
│   │   ├── fields/                # 领域字典 API、列表、表单、状态与详情操作
│   │   ├── health/                # 健康检查 API
│   │   ├── imports/               # 导入 API、创建、轮询、条目明细与任务操作
│   │   └── reviews/               # 统一审核队列、角色守卫与生命周期迁移
│   ├── App.tsx                    # 工作台入口与模块导航
│   ├── App.css                    # 应用框架与跨页面响应式样式
│   ├── index.css                  # 全局样式和主题变量
│   └── main.tsx                   # React 挂载入口
├── package.json
└── vite.config.ts
```

## 当前实现状态

| 模块 | 前端状态 | 后端与契约状态 |
| --- | --- | --- |
| 任务工作台 | 已实现十一项真实导航、服务状态和 `GET /imports` 最近导入；没有真实对象时检查器不开放，Agent 发送与上下文选择保持禁用 | `GET /health` 与 `GET /imports` 已接入；Session / Run / Artifact 等 Agent 契约尚未实现 |
| 应用路由与壳 | `/app`、资源列表、数据源导入、导入详情、岗位详情、简历解析详情、匹配诊断及建议/学习路径精确成果编号使用可恢复路径；旧 `?section=` 自动兼容到规范路径；桌面资源页使用 56px 顶栏、固定 252px 左栏和暖中性视觉 | 不依赖新增路由库；规划接口不生成空壳页面 |
| 身份与登录 | 已接入 Cookie Session 恢复、密码登录、Owner 首次初始化、邀请接受、无工作区账号自助创建首个组织/工作区、工作区选择、退出、第三方登录入口与账号 SSO 绑定/解绑；新会话签发后会单独恢复 `/auth/me`，缺失 CSRF 或恢复失败时提供重新检查与重新登录，不把会话恢复错误误报为密码错误。真实后端启用 `development + dev_auto_login` 时可恢复受限开发身份并直接进入工作台。登录页继续保持米黄浅色双栏、浅色媒体占位、绿色主按钮、中文文案和逐字段校验 | 对应 Router/Schema 已存在于仓库后端；开发身份仅适用于本机固定 Workspace，不创建 Session，也不开放账号管理；本地预览不能替代真实 Cookie/CSRF 属性、PostgreSQL 事务、邀请投递和第三方 SSO 联调 |
| 数据源 | 已实现列表、筛选、创建、分页、错误重试和“管理导入”入口；停用数据源不允许进入创建流程 | 已有真实 GET/POST API；停用状态仍需后端执行最终校验 |
| 领域字典 | 已实现列表、六态筛选、分页、详情、新建草稿，以及仅允许 `draft`/`rejected` 的编辑；生命周期动作统一从审核中心执行 | 仓库后端和 OpenAPI 仅提供 fields CRUD；提交、审核、发布和归档统一由 review 接口处理 |
| 审核中心 | 已实现独立队列、资源类型/六态筛选、分页、错误重试，以及按 `allowed_actions` 和当前工作区角色共同约束的 transition；驳回/归档说明必填，并处理权限变化、资源不存在、状态冲突和重复提交 | Cookie Session 身份已接入；后端从 `principal` 注入 `actor_id`，客户端请求只包含动作、预期状态和可选说明 |
| 健康检查 | 已封装服务健康和依赖健康两个接口；任务工作台只展示基础服务状态 | 仓库后端已有服务健康和依赖健康两个 API |
| JD 导入任务 | 已实现数据源专属的单条/批量导入、创建前校验预览、按源任务列表、条目明细、终态重跑/失败条目重试、确认与冲突反馈；列表和详情只对活动任务条件轮询 | 仓库后端已有任务创建、列表、详情、条目明细、重跑和失败条目重试 6 个操作，并在生命周期中启动 Import Worker；部署环境中的真实状态推进仍需联调确认 |
| 岗位库 | 已实现列表筛选、分页、可恢复详情、新建草稿和版本更新；技能仅显示后端返回的关系与证据 ID | 4 个岗位操作已接入；`field` 使用领域字典开放代码；运行时详情没有静态契约中的顶层 Evidence 正文 |
| 岗位证据质量 | 已实现多源佐证、时效、噪声、近重复和引用完整性工作区；Mock 提供完整交互预览，真实后端缺少审计接口时只展示岗位详情中可核实的证据 ID，并把五个质量维度明确标为“未评估” | 当前分支后端没有 `GET /jobs/{job_id}/evidence-quality`；前端不会据岗位详情自行计算质量分、来源独立性、抄袭或语义真实性 |
| 技能库 | 已实现列表筛选、分页、创建和带二次确认的技能合并，并展示全部迁移统计 | 3 个技能操作已接入，处理 400/404/409 |
| 能力图谱 | 已实现岗位/领域真实投影视图、快照创建、重建确认，以及运行时 JSON 导出与浏览器下载 | 4 个图谱操作已接入；运行时路径、参数和专用 Schema 已与静态 OpenAPI 收敛 |
| 审计记录 | 已实现按资源类型/ID 筛选、分页、请求 ID 及 before/after 数据展开 | `GET /audit-logs` 已接入 |
| 数据清洗与抽取 | 尚未实现独立交互界面 | 确定性清洗、岗位抽取、进度与失败记录已经接入 Import Worker |
| 岗位发现与演化 | 不显示为可用页面 | 相关 7 个操作仍仅存在于静态 OpenAPI，真实后端未注册 |
| 简历解析 | 已实现授权文件上传、人工复核模式选择、真实五态读取、结构化经历与技能证据展示、深链恢复和不可逆删除确认；不伪造历史列表或处理百分比 | `POST /resumes/parse`、`GET/DELETE /resumes/{resume_id}` 已按运行时契约接入；真实 Worker、文件存储和 LLM 结果仍需部署联调 |
| 人岗匹配与推荐 | 已实现岗位选择、简历/人工技能二选一、匹配历史、四维证据评分、已匹配/缺失/优势能力；独立“建议与学习路径”成果页支持建议条数、时间预算、零项空态、生成中保留上一版及精确成果编号深链 | 当前分支后端提供匹配创建/列表/详情及建议、学习路径的创建与按 ID 查询，但没有按匹配恢复最新结果、父记录或代次字段；前端只在本机记录服务端返回的 ID，不伪造服务端历史 |
| 评测 | 尚未实现 | 当前主要是 OpenAPI 和 Mock 示例 |

上表描述的是当前代码实现状态，不代表比赛完整功能已经交付。OpenAPI 中出现的接口也可能仍处于契约设计阶段。

### 前后端接口对齐快照

前端只把已实现接口接入可见页面。任务工作台当前直接使用基础健康接口；数据源、领域、审核和导入操作继续由各自 feature 封装。旧 Dashboard 删除后，不再为岗位和技能总量保留仅用于指标卡的请求封装。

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
| `GET /review-items` | 已实现页面 | 已实现 | 独立审核中心支持资源类型、六态筛选、分页和后端 `allowed_actions` 展示 |
| `POST /review-items/{resource_type}/{resource_id}/transitions` | 已实现确认与提交流程 | 已实现 | 请求只发送 `action`、`expected_status` 和可选 `note`；后端从 Cookie Session 对应的 `principal` 注入 `actor_id`。前端同时检查 `allowed_actions` 与工作区角色，驳回/归档要求说明，并覆盖 403、404、409 与提交防重 |
| `GET /jobs` | 已实现页面 | 已实现 | 支持关键词、开放领域代码、层级、状态和分页；`status` 已同步到静态契约 |
| `POST /jobs` | 已实现表单 | 已实现 | 创建人工岗位草稿，领域代码来自开放字典 |
| `GET /jobs/{job_id}` | 已实现可恢复详情 | 已实现 | 展示岗位版本、技能和证据 ID；不伪造当前缺失的 Evidence 正文 |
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
| `POST /matches` | 已实现创建表单 | 已实现 | 简历与人工技能严格二选一；匹配完成后由前端显式调用现有建议与学习路径创建接口，不依赖当前服务未执行的联动选项，失败项可在详情中单独重试 |
| `GET /matches/{match_id}` | 已实现详情深链 | 已实现 | 展示服务端技能证据、岗位证据 ID、四维分数、能力缺口与优势；当前响应没有派生成果 ID 与详细失败原因时，界面诚实降级 |
| `POST /recommendations` | 已实现带条数上限的生成 | 已实现 | 发送 `match_id + target_job_id + max_items`；生成中保留上一份前端结果。当前后端没有建议父记录，零建议项结果无法保证刷新后按 ID 回读 |
| `GET /recommendations/{recommendation_id}` | 已用于成果页精确深链 | 已实现 | 按服务端返回的建议 ID 回读；响应没有代次字段时显示“当前结果”，不推断版本号或历史 |
| `POST /learning-paths` | 已实现成果页预算表单 | 已实现 | 发送 `match_id + target_job_id + time_budget_weeks + weekly_hours`；当前后端按步骤持久化，创建响应与回读汇总可能存在差异，界面以后端实值为准 |
| `GET /learning-paths/{learning_path_id}` | 已用于成果页精确深链 | 已实现 | 按服务端返回的学习路径 ID 回读；响应没有代次、预算或每周投入字段时不补造业务事实 |

前端只把当前 FastAPI 已注册且经过契约核对的能力接入可见页面；审核读取与写入流程均已接入，依赖健康接口保留为状态能力但不单独制作运维仪表盘。静态 OpenAPI 中仍有规划能力，是否可用必须逐项以当前 Router、请求模型和测试为证据，不能依赖容易过期的操作数量或覆盖率推断。

### 仍需确认的契约边界

- OpenAPI 定义 nullable `result_id`，但仓库后端详情路由当前未生成或填充该值；`result` 的长期稳定 Schema 仍需后端确认。
- 审核 transition 的可信身份边界已经确定：客户端不得提交或编辑 `actor_id`，后端必须从认证 `principal` 注入；前端入口同时服从服务端 `allowed_actions` 和当前工作区角色，服务端仍做最终权限校验。
- 前端 API 类型目前是手写 TypeScript 类型，API Client 只处理统一响应信封，没有运行时 Schema 校验；契约变化仍需同步类型。
- 静态 OpenAPI 仍包含尚未进入真实 FastAPI 的规划操作；预览 API 只实现前端当前需要的形状，不把规划接口伪装成已实现能力。
- 预览服务模拟接口状态和资源关系，不代表数据库、Worker、LLM、Neo4j 或 Qdrant 算法已运行；真实部署仍需验证权限、默认排序、大数据分页和异步状态推进。

## 当前前端功能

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
- 人岗匹配支持已发布岗位、简历编号或人工技能、证据来源、匹配历史、能力差距、优势、改进建议和预算化学习路径；匹配详情可按服务端 ID 恢复，派生结果仅在浏览器已记录服务端返回 ID 时恢复
- 岗位的列表、筛选、详情深链、创建与版本更新，并支持携带真实证据 ID 的必需/优选技能关系
- 技能的列表、筛选、创建与合并；合并候选遵守后端状态前置条件
- 岗位/领域图谱查询、快照创建与浏览器 JSON 导出，以及审计日志精确筛选
- 规范 URL、旧 `?section=` 兼容、浏览器前进后退和详情关闭语义
- 使用 Node 原生测试运行器覆盖路由、API 查询、表单校验、批量解析、任务操作守卫、轮询策略和 Mock 契约；使用 Vitest + React Testing Library 覆盖认证组件，使用 Playwright 验证本地预览浏览器闭环
- 加载、空数据、错误和重新加载状态
- 桌面端与移动端响应式布局

## 当前限制

- 数据源页面只负责登记和管理来源元数据，尚未执行爬取、清洗、交叉验证或数据质量评估
- 当前自动化已建立 Node、Vitest/React Testing Library 与 Playwright 三层入口；认证组件和本地预览闭环已有首批覆盖，但其余 React 组件、请求竞态和真实部署端到端测试仍需继续补齐
- 邀请接受、自助创建组织和 SSO 身份管理的 Mock 结果不代表真实 FastAPI/数据库事务、邮件或其他邀请投递方式、第三方 OAuth 回调及账号合并策略已经通过部署验收
- 仓库后端已有 Import Worker，但部署环境中的 `pending → running → succeeded/failed` 实际推进仍需联调确认
- 本地预览 API 已保证新建任务的列表、详情、条目与重试资格一致；五种异步状态和 Worker 时序仍需真实后端联调
- 审核 transition 已使用 Cookie Session 身份；真实部署仍需验证各角色权限、审计操作者、会话失效和并发状态冲突，Mock 结果不能替代这些证据
- Agent Session / Run / Event / Artifact 和评测仍是未落地契约，不制作假页面
- 本地预览 API 数据仅保存在内存中，用于按契约联调和模拟状态，不代表对应业务算法已经由真实后端完整执行
- 岗位证据质量的完整报告当前仅由本地 Mock 支撑界面验收；真实后端缺少专用接口时，页面只展示岗位详情中已有的证据 ID 和“未评估”边界，不提供质量分或跨源结论
- 当前后端没有建议/学习路径父记录、代次与按匹配查询最新结果接口；浏览器轻量索引只保存匹配 ID 和派生成果 ID，不是服务端历史目录

## 比赛验收目标

仓库当前未包含官方赛事原文。以下指标是团队交接中转述的临时验收基线，不是官方完整评分细则，也不是当前版本已经达到的结果；正式材料到位后必须逐条复核：

- 形成“多源数据采集 → 新岗位发现与既有岗位更新 → 能力图谱 → 简历解析 → 人岗匹配与差距分析”的完整闭环
- 支持技能点级岗位全景图谱、岗位人工优化和动态更新
- 处理多源数据的时滞、噪声、重复或抄袭，并提供交叉验证和幻觉防控机制
- 提供至少 100 条岗位 JD 及测试用例
- JD 解析准确率、简历提取准确率和人岗匹配准确率均不低于 90%
- 软件模块单元测试覆盖率不低于 60%

## 后续开发顺序

1. 扩展 React 组件和请求竞态覆盖，并在同源 HTTPS 的真实部署完成邀请、无工作区初始化、会话/CSRF 恢复和第三方 SSO 登录/绑定/解绑 E2E；本地 Playwright 预览不能替代该证据。
2. 确认 `result`、`result_id`、部署状态流转及真实服务的列表/详情一致性；运行时路径/参数与静态 OpenAPI 由契约测试持续锁定。
3. 使用真实 Cookie Session 和多角色账号联调审核 transition，验证 `allowed_actions`、角色权限、驳回/归档说明、403、404、409、审计操作者与重复提交防护。
4. 在真实后端和稳定五状态样本上联调条件轮询、条目明细、重跑和失败条目重试。
5. 使用标注样本校准人岗匹配权重、项目/任职证据分数与推荐质量，并形成不低于 90% 指标的可复现实验报告。
6. 实现技能点级交互图谱，以及评测数据集、指标结果和失败样本页面。

## API 契约

前端类型和请求字段应以 [`contracts/api/openapi.yaml`](../contracts/api/openapi.yaml) 为准。后端功能尚未完成时，优先使用 [`contracts/api/examples`](../contracts/api/examples) 中的响应示例构建 Mock。真实后端的安装、迁移和启动方式参见 [`backend/README.md`](../backend/README.md)。

需要后端或契约维护方确认的问题单独维护在 [`BACKEND_COORDINATION.md`](./BACKEND_COORDINATION.md)，前端实现计划与验收顺序见 [`ENGINEERING_IMPROVEMENT_PLAN.md`](./ENGINEERING_IMPROVEMENT_PLAN.md)。

不要在前端代码、环境文件或提交记录中保存 API Key、数据库密码或其他敏感信息。

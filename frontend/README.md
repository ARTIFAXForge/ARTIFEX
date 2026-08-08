# ARTIFEX Frontend

ARTIFEX 前端是岗位能力图谱工作台的 Web 界面。当前工作区已经完成 Dashboard、数据源管理、领域字典管理，以及 JD 导入任务的创建、列表和详情纵向切片，为后续岗位发现、能力演化、图谱展示和人岗匹配建立统一的 API 与页面基础。

## 技术栈

- React 19
- TypeScript 6
- Vite 8
- ESLint 10

## UI 设计与开发规范

ARTIFEX 前端统一采用腾讯云控制台式的信息架构和企业管理后台视觉规范。新增页面、现有页面重构、组件抽取、术语命名和响应式验收均应先阅读并遵守 [`DESIGN_SYSTEM.md`](./DESIGN_SYSTEM.md)。功能归属、目录边界、依赖方向和实现步骤统一遵守 [`ARCHITECTURE.md`](./ARCHITECTURE.md)。

两份规范结合团队提供的腾讯云控制台参考图和 Feature-based 协作要求：借鉴腾讯云控制台与 TDesign 的层级、密度和设计令牌方法，但不复制腾讯云商标、品牌资产或与 ARTIFEX 无关的业务模块；每项功能必须有明确职责、页面位置、接口来源和实现路径，便于开发者与 AI 协作工具共同维护。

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

## 使用 Mock Backend

真实后端未启动时，可以使用仓库内的 Mock Backend 验证数据源页面。这个本地备用 Mock 目前只实现以下接口：

- `GET /api/v1/data-sources`
- `POST /api/v1/data-sources`

第一个 PowerShell 终端：

```powershell
cd frontend
node .\mocks\server.mjs
```

正常启动后会显示：

```text
ARTIFEX Mock API running at http://127.0.0.1:4010
```

第二个 PowerShell 终端：

```powershell
cd frontend
$env:ARTIFEX_API_PROXY_TARGET = "http://127.0.0.1:4010"
npm.cmd run dev
```

`http://127.0.0.1:4010/` 不是前端页面，直接访问根路径返回 `MOCK_ROUTE_NOT_FOUND` 属于正常行为。前端页面应使用 Vite 输出的 `Local` 地址。

Mock 数据保存在内存中，停止或重启 Mock 进程后，通过表单创建的数据会被清除。

Mock Backend 和 Vite 开发服务器必须在两个终端中同时保持运行。需要停止服务时，在对应终端按 `Ctrl+C`。

Dashboard、JD 导入、导入任务列表和任务详情需要连接共享 Mock 或真实后端。取得服务根地址后，可以在启动 Vite 的终端中设置：

```powershell
$env:ARTIFEX_API_PROXY_TARGET = "http://<shared-mock-host>:<port>"
npm.cmd run dev
```

代理目标填写服务根地址即可，不要在末尾添加 `/api/v1`；前端 API Client 会统一添加该前缀。共享 Mock 由团队成员维护，接口格式仍应以 `contracts/api/openapi.yaml` 为准。

## 环境变量

| 变量 | 用途 | 默认值 |
| --- | --- | --- |
| `ARTIFEX_API_PROXY_TARGET` | Vite 开发代理目标 | `http://127.0.0.1:8000` |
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

运行核心纯逻辑测试与覆盖率：

```powershell
npm.cmd test
npm.cmd run test:coverage
```

生成生产构建：

```powershell
npm.cmd run build
```

提交前至少运行 ESLint、TypeScript 类型检查和核心纯逻辑测试；需要覆盖率快照时运行 `npm.cmd run test:coverage`。PR 的 `AI PR Review` 工作流会执行 `npm ci`、测试、ESLint 和生产构建。当前测试已覆盖统一 API Client 与各 feature 的请求路径、参数和写入负载，但尚未覆盖 React 组件和端到端链路，这些部分仍需本地联调或 E2E 验证。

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
│   │   ├── dashboard/             # 岗位、技能、导入质量与依赖健康概览
│   │   ├── data-sources/          # 数据源 API、页面和创建表单
│   │   ├── fields/                # 领域字典 API、列表、表单、状态与详情操作
│   │   ├── health/                # 健康检查 API
│   │   ├── imports/               # 导入 API、创建、轮询、条目明细与任务操作
│   │   └── reviews/               # 统一审核队列 API、状态映射与只读页面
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
| Dashboard | 已实现岗位/技能总量、终态任务 JD 条目成功率、处理构成、异常任务、五种状态分布、最近任务、接口与依赖服务状态和局部失败降级 | `GET /jobs`、`GET /skills`、`GET /imports` 与 `GET /health/dependencies` 均已有仓库后端真实路由 |
| 数据源 | 已实现列表、筛选、创建、分页、错误重试和“管理导入”入口；停用数据源不允许进入创建流程 | 已有真实 GET/POST API；停用状态仍需后端执行最终校验 |
| 领域字典 | 已实现列表、六态筛选、分页、详情、新建草稿，以及仅允许 `draft`/`rejected` 的编辑；生命周期按钮暂不展示 | 仓库后端和 OpenAPI 仅提供 4 个 fields CRUD 操作；提交、审核、发布和归档统一由 review 接口处理，前端需先确认 `actor_id` 来源再接入 |
| 审核中心 | 已实现独立只读队列、资源类型/六态筛选、分页、错误重试和 `allowed_actions` 展示 | `GET /review-items` 已接入并完成真实只读联调；transition 等待 `actor_id` 来源和无污染样本 |
| 健康检查 | 已封装服务健康和依赖健康两个接口；Dashboard 展示依赖服务状态，基础健康接口保留为请求能力 | 仓库后端已有服务健康和依赖健康两个 API |
| JD 导入任务 | 已实现数据源专属的单条/批量导入、创建前校验预览、按源任务列表、条目明细、终态重跑/失败条目重试、确认与冲突反馈；列表和详情只对活动任务条件轮询 | 仓库后端已有任务创建、列表、详情、条目明细、重跑和失败条目重试 6 个操作，并在生命周期中启动 Import Worker；部署环境中的真实状态推进仍需联调确认 |
| 数据清洗与抽取 | 尚未实现独立交互界面 | 确定性清洗、岗位抽取、进度与失败记录已经接入 Import Worker |
| 岗位发现、演化与图谱 | 尚未实现 | 岗位/领域图谱查询和图谱快照构建/导出已有 4 个真实路由；岗位发现与演化仍仅有 OpenAPI 和 Mock 示例 |
| 简历、匹配与推荐 | 尚未实现 | 当前主要是 OpenAPI、JSON Schema 和 Mock 示例 |
| 评测 | 尚未实现 | 当前主要是 OpenAPI 和 Mock 示例 |

上表描述的是当前代码实现状态，不代表比赛完整功能已经交付。OpenAPI 中出现的接口也可能仍处于契约设计阶段。

### 前后端接口对齐快照

以当前仓库代码为准，FastAPI 实际注册 22 条唯一路径、28 个 HTTP 操作；前端封装 17 个有效操作，并为其中 16 个提供可见页面交互或 Dashboard 概览。

| 接口 | 前端 | 仓库后端 | 当前结论 |
| --- | --- | --- | --- |
| `GET /health` | 已封装，未展示 | 已实现 | 请求字段匹配，缺少可见健康页 |
| `GET /health/dependencies` | 已用于 Dashboard | 已实现 | 读取 `status + dependencies` 嵌套结构，展示依赖状态和延迟；允许读取后端 503 中的成功响应信封 |
| `GET /data-sources` | 已实现页面 | 已实现 | 分页和 `source_type` 筛选匹配 |
| `POST /data-sources` | 已实现表单 | 已实现 | 字段、枚举和主要长度限制匹配 |
| `GET /fields` | 已实现页面 | 已实现 | 支持分页和 `draft`、`needs_review`、`approved`、`rejected`、`published`、`archived` 六种状态筛选 |
| `POST /fields` | 已实现新建草稿抽屉 | 已实现 | 前端按正式格式校验领域代码和显示名称；后续提交由统一审核流程处理 |
| `GET /fields/{code}` | 已实现详情 | 已实现 | 展示稳定代码、名称、说明和六态状态，不提供不存在的领域专用发布/归档操作 |
| `PATCH /fields/{code}` | 已实现编辑抽屉 | 已实现 | 仅 `draft`/`rejected` 可编辑；领域代码只读，空说明提交为 `null`，被拒绝项编辑后回到 `draft` |
| `GET /review-items` | 已实现页面 | 已实现 | 独立审核中心支持资源类型、六态筛选、分页和后端 `allowed_actions` 只读展示 |
| `POST /review-items/{resource_type}/{resource_id}/transitions` | 未封装 | 已实现 | 统一生命周期迁移；请求必须携带 `action`、`expected_status`、`actor_id`，`note` 按动作可选或必填 |
| `GET /jobs` | 已用于 Dashboard | 已实现 | 分页结构和 Dashboard 读取总量的方式匹配 |
| `POST /jobs` | 未封装 | 已实现 | 创建人工岗位草稿版本 |
| `GET /jobs/{job_id}` | 未封装 | 已实现 | 返回当前岗位版本、技能和 Evidence |
| `PATCH /jobs/{job_id}` | 未封装 | 已实现 | 基于已有岗位创建新草稿版本 |
| `GET /skills` | 已用于 Dashboard | 已实现 | Dashboard 只读取分页总量，不承担技能管理 |
| `POST /skills` | 未封装 | 已实现 | 创建技能草稿及别名 |
| `POST /skills/merge` | 未封装 | 已实现 | 原子合并技能、别名、岗位关系和 Evidence |
| `GET /graphs/jobs/{job_id}` | 未封装 | 已实现 | 查询已投影岗位图谱 |
| `GET /graphs/fields/{field}` | 未封装 | 已实现 | 查询领域全景图谱 |
| `POST /graphs/snapshots` | 未封装 | 已实现 | 构建并持久化图谱快照 |
| `GET /graphs/snapshots/{snapshot_id}/export` | 未封装 | 已实现 | 导出快照节点、边与统计 |
| `GET /audit-logs` | 未封装 | 已实现 | 查询统一审核和技能合并审计 |
| `GET /imports` | 已实现页面 | 已实现 | 全局任务中心支持分页、状态和数据源筛选；专属导入页自动锁定 `source_id` |
| `POST /imports/job-postings` | 已实现单条与批量 JD 表单 | 已实现 | 表单从数据源列表进入并锁定 `source_id`；批量模式复用正式 `items` 数组，支持 JSON 文本或文件、提交前字段校验和预览 |
| `GET /imports/{task_id}` | 已实现页面内详情 | 已实现 | 基础字段和结构化 `result` 匹配；`result_id` 尚未由仓库后端填充 |
| `GET /imports/{task_id}/items` | 已实现详情内条目面板 | 已实现 | 支持状态筛选、分页和条目级失败原因；接口失败与基础详情隔离 |
| `POST /imports/{task_id}/rerun` | 已实现终态任务操作 | 已实现 | 提供二次确认、409 冲突反馈和新任务跳转 |
| `POST /imports/{task_id}/retry-failed` | 已实现失败条目重试 | 已实现 | 只对具有失败条目的终态任务启用，并提供二次确认和新任务跳转 |

仓库 OpenAPI 当前定义 46 个操作。按“已有有效请求封装”计算，前端覆盖 17/46，约 37.0%；按“已有可见页面交互或概览”计算，覆盖 16/46，约 34.8%。相对仓库真实后端操作，封装覆盖 17/28，约 60.7%，可见交互覆盖 16/28，约 57.1%。这些比例只描述接口覆盖，不代表视觉质量、算法效果或比赛验收完成度。

### 已知契约与实现差异

- `Task` 契约没有把 `created_at`、`updated_at` 列为必填，但仓库后端和前端详情目前都依赖这两个字段。
- `DataSource` 的 `base_url`、`license`、`description`，以及任务的 `message`，仓库后端可能返回 `null`；当前 OpenAPI 对这些字段的 nullable 描述不完整。
- OpenAPI 定义了可选 `result_id`，共享 Mock 已返回该字段，但仓库后端详情路由目前只返回 `result`，没有生成或填充 `result_id`。
- 仓库后端已实现数据源重复 `409`、导入任务的 `400/404/409` 等错误响应，当前规范 OpenAPI 没有完整列出所有这些响应。
- 前端 API 类型目前是手写 TypeScript 类型，API Client 只处理统一响应信封，没有运行时 schema 校验；契约变化需要人工同步。
- 共享 Mock 暴露完整 OpenAPI 路径用于契约联调，其中不少接口仍是模拟行为，不能据此认定仓库后端或业务算法已经完成。
- Dashboard 的岗位总量已对接仓库后端 `GET /jobs`；真实部署仍需确认权限、默认排序和大数据量分页表现。
- fields 生命周期不是领域专用接口：旧的 `/fields/{code}/publish` 与 `/fields/{code}/archive` 不在 OpenAPI 和运行时路由中，后端测试也明确禁止注册；生命周期统一使用 review 队列与 transition 接口。
- 2026-07-23 通过 Vite 代理只读实测 `GET /fields`、`GET /review-items` 与 `GET /audit-logs` 均成功；审核队列含 6 条 `occupation_field` 的 `published` 样本并返回 `allowed_actions=[archive]`。未向共享服务发送写请求。

## 当前前端功能

- 统一 API 响应处理和错误类型
- Dashboard、数据源、领域字典、任务中心与审核中心之间的工作台模块导航
- 岗位总量、技能总量、最近最多 100 条任务的 JD 条目成功率和异常任务统计
- Dashboard 已接收 JD 的成功/失败/待处理构成、五种任务状态分布、最近任务质量明细和三个接口的独立服务状态
- Dashboard 展示数据库、图数据库、向量存储等依赖服务的正常、降级或异常状态和延迟
- JD 条目成功率按已完成或失败任务计算：`(accepted_count - failed_count) / accepted_count`，活动和取消任务不进入分母
- 数据源列表、类型筛选以及每条数据源的“管理导入”入口
- 数据源创建表单
- 数据源分页与分页 Mock
- 领域字典列表、六态筛选、分页、错误重试、详情、新建草稿和 `draft`/`rejected` 编辑守卫；生命周期写操作等待统一审核中心接入
- 独立审核中心的资源类型/六态筛选、分页、错误重试、三类资源展示和 `allowed_actions` 只读标签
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
- 使用 Node 原生测试运行器覆盖成功率、汇总、批量解析、编号生成、任务操作守卫和轮询策略
- 加载、空数据、错误和重新加载状态
- 桌面端与移动端响应式布局

## 当前限制

- 数据源页面只负责登记和管理来源元数据，尚未执行爬取、清洗、交叉验证或数据质量评估
- 当前自动化覆盖核心纯逻辑和轮询策略，尚未补齐 React 组件、请求竞态和端到端测试
- 当前只实现页面内的轻量模块导航，尚未建立 URL 路由、深层链接和浏览器历史导航
- 当前数据源创建和 JD 导入表单仍位于主页面；后续是否迁移到抽屉应作为独立视觉步骤处理，不与接口功能混改
- 仓库后端已有 Import Worker，但部署环境中的 `pending → running → succeeded/failed` 实际推进仍需联调确认
- 共享 Mock 尚未保证条目明细、重跑、失败条目重试和五种状态样本全部可稳定复现，完整操作链仍需真实后端联调
- 尚未实现岗位、图谱、简历、匹配和评测页面
- 仓库内本地 Mock 只覆盖数据源 GET/POST，且数据仅保存在内存中；imports 功能需要共享 Mock 或真实后端
- 共享 Mock 用于按契约联调和模拟状态，不代表对应业务能力已经由真实后端完整实现

## 比赛验收目标

以下指标来自比赛要求，是项目最终验收目标，不是当前版本已经达到的结果：

- 形成“多源数据采集 → 新岗位发现与既有岗位更新 → 能力图谱 → 简历解析 → 人岗匹配与差距分析”的完整闭环
- 支持技能点级岗位全景图谱、岗位人工优化和动态更新
- 处理多源数据的时滞、噪声、重复或抄袭，并提供交叉验证和幻觉防控机制
- 提供至少 100 条岗位 JD 及测试用例
- JD 解析准确率、简历提取准确率和人岗匹配准确率均不低于 90%
- 软件模块单元测试覆盖率不低于 60%

## 后续开发顺序

1. 补齐 React 组件、请求竞态和端到端测试；纯逻辑测试、ESLint 和生产构建已经接入 PR 门禁。
2. 由后端修正规范 OpenAPI 的 nullable、必填字段和错误响应，并确认 `result`、`result_id`、部署状态流转及列表/详情一致性。
3. 确认 `actor_id` 的正式来源，并使用六态、note-required、404 与 409 的稳定无污染样本，为现有独立审核中心补齐 transitions 写操作。
4. 在真实后端和稳定五状态样本上联调条件轮询、条目明细、重跑和失败条目重试。
5. 引入正式 URL 路由和可恢复的深层链接。
6. 为现有岗位、技能、审核和图谱后端路由补齐前端管理界面，再实现新岗位发现与既有岗位演化。
7. 在现有图谱查询基础上实现技能点级可视化，再开发简历解析、人岗匹配和学习路径。
8. 实现评测数据集、指标结果和失败样本页面。

## API 契约

前端类型和请求字段应以 [`contracts/api/openapi.yaml`](../contracts/api/openapi.yaml) 为准。后端功能尚未完成时，优先使用 [`contracts/api/examples`](../contracts/api/examples) 中的响应示例构建 Mock。真实后端的安装、迁移和启动方式参见 [`backend/README.md`](../backend/README.md)。

需要后端或契约维护方确认的问题单独维护在 [`BACKEND_COORDINATION.md`](./BACKEND_COORDINATION.md)，前端实现计划与验收顺序见 [`ENGINEERING_IMPROVEMENT_PLAN.md`](./ENGINEERING_IMPROVEMENT_PLAN.md)。

不要在前端代码、环境文件或提交记录中保存 API Key、数据库密码或其他敏感信息。

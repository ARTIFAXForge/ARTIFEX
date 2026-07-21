# ARTIFEX Frontend

ARTIFEX 前端是岗位能力图谱工作台的 Web 界面。当前工作区已经完成 Dashboard、数据源管理，以及 JD 导入任务的创建、列表和详情纵向切片，为后续岗位发现、能力演化、图谱展示和人岗匹配建立统一的 API 与页面基础。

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

生成生产构建：

```powershell
npm.cmd run build
```

提交前至少运行 ESLint 和 TypeScript 类型检查。当前仓库还没有前端测试脚本，因此暂时无法执行前端单元测试或生成覆盖率报告；在自动化前端 CI 建立前，这两项检查需要由开发者在本地完成。

## 开发与 Pull Request 规范

- 遵守仓库根目录 [`CONTRIBUTING.md`](../CONTRIBUTING.md)，禁止直接在 `main` 开发或向 `main` 直接提交业务代码。
- 前端功能在独立 `feature/*` 或 `fix/*` 分支完成；提交信息使用 `feat:`、`fix:`、`docs:`、`test:`、`chore:` 等约定类型。
- 暂存前先用 `git status --short` 和 `git diff -- <path>` 核对范围，使用明确文件路径暂存，避免用 `git add .` 带入本地资源、构建产物或无关改动。
- 不提交 `.env`、API Key、数据库密码、`node_modules/`、`dist/`、日志、临时输出或未经确认的本地素材。
- 提交前至少执行 `npm.cmd run lint`、`npx.cmd tsc --noEmit` 和 `git diff --check`；需要验证生产构建时再执行 `npm.cmd run build`。
- 当前仓库的 `AI PR Review` 工作流只在 PR 非 Draft 时执行后端测试和 AI Review，全部通过后会自动 squash merge 并删除远端分支。PR 应保持 Draft，直到负责人明确接受该自动合并流程。

## 目录结构

```text
frontend/
├── mocks/                         # 本地 Mock Backend
├── public/                        # 公共静态资源
├── src/
│   ├── api/                       # 统一 API Client
│   ├── features/
│   │   ├── dashboard/             # 岗位、技能与导入质量概览
│   │   ├── data-sources/          # 数据源 API、页面和创建表单
│   │   ├── health/                # 健康检查 API
│   │   └── imports/               # 导入 API、任务列表、JD 表单和任务详情
│   ├── App.tsx                    # 工作台入口与模块导航
│   ├── App.css                    # 业务页面样式
│   ├── index.css                  # 全局样式和主题变量
│   └── main.tsx                   # React 挂载入口
├── package.json
└── vite.config.ts
```

## 当前实现状态

| 模块 | 前端状态 | 后端与契约状态 |
| --- | --- | --- |
| Dashboard | 已实现岗位/技能总量、终态任务 JD 条目成功率、处理构成、异常任务、五种状态分布、最近任务、接口状态和局部失败降级 | `GET /skills` 与 `GET /imports` 已有仓库后端；`GET /jobs` 已有正式 OpenAPI 和共享 Mock，但仓库后端尚未注册岗位列表 |
| 数据源 | 已实现列表、筛选、创建、分页、错误重试和“管理导入”入口 | 已有真实 GET/POST API |
| 健康检查 | 已封装服务健康接口，尚无独立页面；依赖健康接口尚未封装 | 仓库后端已有服务健康和依赖健康两个 API |
| JD 导入任务 | 已实现数据源专属的单条 JD 录入、批量 JSON 文件/文本导入、创建前校验预览和按源任务列表；全局入口负责跨数据源筛选、分页和详情；详情覆盖加载、404、接口错误、重试和五种状态展示 | 仓库后端已有任务创建、列表、详情和重跑 API，并在生命周期中启动 Import Worker；部署环境中的真实状态推进仍需联调确认 |
| 数据清洗与抽取 | 尚未实现独立交互界面 | 确定性清洗、岗位抽取、进度与失败记录已经接入 Import Worker |
| 岗位发现、演化与图谱 | 尚未实现 | 当前主要是 OpenAPI、JSON Schema 和 Mock 示例 |
| 简历、匹配与推荐 | 尚未实现 | 当前主要是 OpenAPI、JSON Schema 和 Mock 示例 |
| 评测 | 尚未实现 | 当前主要是 OpenAPI 和 Mock 示例 |

上表描述的是当前代码实现状态，不代表比赛完整功能已经交付。OpenAPI 中出现的接口也可能仍处于契约设计阶段。

### 前后端接口对齐快照

以当前仓库代码为准，FastAPI 实际注册 18 个操作；前端封装 8 个正式契约操作，并为其中 7 个提供可见页面交互或 Dashboard 概览。

| 接口 | 前端 | 仓库后端 | 当前结论 |
| --- | --- | --- | --- |
| `GET /health` | 已封装，未展示 | 已实现 | 请求字段匹配，缺少可见健康页 |
| `GET /health/dependencies` | 未封装 | 已实现 | 前端缺口 |
| `GET /data-sources` | 已实现页面 | 已实现 | 分页和 `source_type` 筛选匹配 |
| `POST /data-sources` | 已实现表单 | 已实现 | 字段、枚举和主要长度限制匹配 |
| `GET /jobs` | 已用于 Dashboard | 未实现 | OpenAPI 与共享 Mock 可用；仓库后端当前只注册 `POST /jobs/{job_id}/publish` |
| `GET /skills` | 已用于 Dashboard | 已实现 | Dashboard 只读取分页总量，不承担技能管理 |
| `GET /imports` | 已实现页面 | 已实现 | 全局任务中心支持分页、状态和数据源筛选；专属导入页自动锁定 `source_id` |
| `POST /imports/job-postings` | 已实现单条与批量 JD 表单 | 已实现 | 表单从数据源列表进入并锁定 `source_id`；批量模式复用正式 `items` 数组，支持 JSON 文本或文件、提交前字段校验和预览 |
| `GET /imports/{task_id}` | 已实现页面内详情 | 已实现 | 基础字段和结构化 `result` 匹配；`result_id` 尚未由仓库后端填充 |

仓库 OpenAPI 当前定义 45 个操作。按“已有请求封装”计算，前端覆盖 8/45；按“已有可见页面交互或概览”计算，覆盖 7/45。这个比例只描述接口覆盖，不代表视觉质量、算法效果或比赛验收完成度。

### 已知契约与实现差异

- `Task` 契约没有把 `created_at`、`updated_at` 列为必填，但仓库后端和前端详情目前都依赖这两个字段。
- `DataSource` 的 `base_url`、`license`、`description`，以及任务的 `message`，仓库后端可能返回 `null`；当前 OpenAPI 对这些字段的 nullable 描述不完整。
- OpenAPI 定义了可选 `result_id`，共享 Mock 已返回该字段，但仓库后端详情路由目前只返回 `result`，没有生成或填充 `result_id`。
- 仓库后端已实现数据源重复 `409`、导入任务的 `400/404/409` 等错误响应，当前规范 OpenAPI 没有完整列出所有这些响应。
- 前端 API 类型目前是手写 TypeScript 类型，API Client 只处理统一响应信封，没有运行时 schema 校验；契约变化需要人工同步。
- 共享 Mock 暴露完整 OpenAPI 路径用于契约联调，其中不少接口仍是模拟行为，不能据此认定仓库后端或业务算法已经完成。
- Dashboard 的岗位总量目前依赖 OpenAPI 与共享 Mock；仓库后端岗位列表路由补齐前，真实部署可能局部显示“数据暂不可用”。
- 截至 2026-07-20，共享 Mock 的 `/fields` 仍返回 404，领域接口尚未进入前端页面。

## 当前前端功能

- 统一 API 响应处理和错误类型
- Dashboard、数据源管理与任务中心之间的工作台模块导航
- 岗位总量、技能总量、最近最多 100 条任务的 JD 条目成功率和异常任务统计
- Dashboard 已接收 JD 的成功/失败/待处理构成、五种任务状态分布、最近任务质量明细和三个接口的独立服务状态
- JD 条目成功率按已完成或失败任务计算：`(accepted_count - failed_count) / accepted_count`，活动和取消任务不进入分母
- 数据源列表、类型筛选以及每条数据源的“管理导入”入口
- 数据源创建表单
- 数据源分页与分页 Mock
- 数据源专属导入页自动携带并锁定 `source_id`，顶部展示数据源名称、编号和状态
- 数据源专属的单条 JD 录入与批量 JSON 导入表单，以及自动按源过滤的任务列表
- “任务监控 → 任务中心”提供跨数据源状态/编号筛选、分页和详情，不直接创建任务
- 批量导入支持 JSON 数组或带 `items` 数组的对象、JSON 文件读取、必填/格式/批内重复编号校验和提交预览
- JD 提交状态、成功结果、错误提示以及创建后的任务列表刷新
- 导入任务详情 API 封装与页面内原生 `dialog`，桌面端呈现为右侧详情抽屉、移动端呈现为全宽详情层
- 任务详情的加载、404、接口错误、重新加载和关闭状态
- 任务编号、五种任务状态、进度、结果编号、时间、说明和结构化结果展示
- 加载、空数据、错误和重新加载状态
- 桌面端与移动端响应式布局

## 当前限制

- 数据源页面只负责登记和管理来源元数据，尚未执行爬取、清洗、交叉验证或数据质量评估
- 尚未建立前端自动化测试框架和覆盖率统计
- 当前只实现页面内的轻量模块导航，尚未建立 URL 路由、深层链接和浏览器历史导航
- 当前数据源创建和 JD 导入表单仍位于主页面；后续是否迁移到抽屉应作为独立视觉步骤处理，不与接口功能混改
- 导入任务详情尚未轮询状态；轮询间隔、终止条件和列表/详情一致性仍需后端确认
- 仓库后端已有 Import Worker，但部署环境中的 `pending → running → succeeded/failed` 实际推进仍需联调确认
- 任务重跑已进入契约和仓库后端；前端尚未实现，需要作为带确认、冲突反馈和新任务跳转的独立步骤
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

1. 先修正规范 OpenAPI 的 nullable、必填字段和错误响应，并由后端确认 `result`、`result_id`、部署状态流转及列表/详情一致性。
2. Worker 和轮询约定稳定后，再实现任务自动刷新；重跑入口作为独立步骤设计确认、冲突反馈和任务跳转。
3. 建立前端测试框架，为数据源和导入流程补充回归测试与覆盖率统计。
4. 实现岗位列表、新岗位发现、既有岗位演化和人工审核流程。
5. 实现技能点级岗位图谱与领域全景图谱。
6. 实现简历解析、人岗匹配、改进建议和学习路径。
7. 实现评测数据集、指标结果和失败样本页面。

## API 契约

前端类型和请求字段应以 [`contracts/api/openapi.yaml`](../contracts/api/openapi.yaml) 为准。后端功能尚未完成时，优先使用 [`contracts/api/examples`](../contracts/api/examples) 中的响应示例构建 Mock。真实后端的安装、迁移和启动方式参见 [`backend/README.md`](../backend/README.md)。

不要在前端代码、环境文件或提交记录中保存 API Key、数据库密码或其他敏感信息。

# ARTIFEX 前端架构与功能实现约定

> 文档状态：`v1.0`。
>
> 适用范围：`frontend/` 下的页面、业务功能、API 封装、样式与测试。
>
> 配套规范：视觉、交互和术语以 [`DESIGN_SYSTEM.md`](./DESIGN_SYSTEM.md) 为准；接口以 [`../contracts/api/openapi.yaml`](../contracts/api/openapi.yaml) 为准。

## 1. 目的

本文件把团队参考图中的两项要求固化为可执行规则：

1. 界面采用腾讯云控制台式的应用框架、信息密度和数据管理交互；
2. 代码采用 Feature-based 架构，每项功能都能回答“出现在哪里、负责什么、依赖什么、怎样实现和验收”。

它用于减少页面堆叠、跨功能耦合和隐含约定，使开发者、评审者与 AI 协作工具能够从文件位置直接理解业务边界。它不是比赛需求、OpenAPI 或后端实现的替代品。

## 2. 架构原则

### 2.1 按业务功能组织

- 页面、表单、状态映射和对应 API 优先放在 `src/features/<feature>/`。
- 一个功能目录必须围绕一个可描述的业务能力，例如 `data-sources`、`imports`，不能使用 `misc`、`common-pages` 等模糊名称。
- 只有被两个及以上功能稳定复用的内容，才上移到 `src/components/`、`src/layouts/` 或 `src/styles/`。
- 不因单个页面追求“整洁”而过早抽象通用组件。

### 2.2 契约驱动

真实实现前依次核对：

1. `contracts/api/openapi.yaml`；
2. 仓库后端路由、请求模型和响应模型；
3. 共享 Mock；
4. 本地 Mock；
5. 现有前端类型和页面。

共享 Mock 独有的接口或字段不能被当成正式能力。`cancel` 等功能只有进入正式契约并确认真实后端行为后才能实现。批量 JD 已由正式契约的 `items` 数组和仓库后端支持，前端只负责解析、校验和提交用户明确提供的岗位数据，不从非结构化文件推断字段。`rerun`、`retry-failed` 和条目明细已经进入正式契约、仓库后端与前端；前端必须保留终态守卫、确认提示、冲突反馈和新任务跳转。

### 2.3 视觉层与业务层分离

- `App`/layout 负责顶栏、侧栏、面包屑和主工作区，不负责业务请求。
- feature 页面负责请求编排、筛选、分页和业务反馈，不拥有全局应用框架。
- API 文件负责 HTTP 和 TypeScript 数据结构，不生成 UI 文案或页面状态。
- 视觉迁移不应修改请求方法、请求体、响应解释或业务状态流转。

### 2.4 单向依赖

允许的主要依赖方向：

```text
main.tsx
  └─ App / layouts
      ├─ shared components / styles
      └─ features/<feature>/page
          ├─ features/<feature>/components
          ├─ features/<feature>/api
          └─ api/client
```

禁止：

- `api/client` 反向依赖 feature；
- 一个 feature 直接读取另一个 feature 的内部组件或私有状态；
- feature API 文件依赖 React 组件；
- 在 `App.tsx` 中拼装某个业务接口的请求体；
- 为绕开类型错误复制一份不一致的接口类型。

跨功能共享数据时，优先通过正式共享类型、明确的 props/callback 或路由参数传递；如果共享规则尚未稳定，先记录依赖，不建立隐藏耦合。

## 3. 当前目录与职责

```text
frontend/src/
├─ api/
│  └─ client.ts
├─ components/
│  └─ navigation/
│     ├─ GlobalNavigationPanel.tsx
│     ├─ NavigationIcon.tsx
│     ├─ RecentNavigationPanel.tsx
│     ├─ navigationConfig.ts
│     ├─ recentNavigation.ts
│     └─ useNavigationDialog.ts
├─ features/
│  ├─ dashboard/
│  │  ├─ api.ts
│  │  ├─ DashboardMetricCard.tsx
│  │  ├─ DashboardPage.css
│  │  ├─ DashboardPage.tsx
│  │  ├─ DashboardServiceState.tsx
│  │  ├─ DashboardIcon.tsx
│  │  ├─ importSummary.ts
│  │  ├─ successRate.ts
│  │  ├─ SuccessRateGauge.tsx
│  │  └─ types.ts
│  ├─ data-sources/
│  │  ├─ api.ts
│  │  ├─ CreateDataSourceForm.tsx
│  │  └─ DataSourcesPage.tsx
│  ├─ fields/
│  │  ├─ api.ts
│  │  ├─ fieldActions.ts
│  │  ├─ fieldForm.ts
│  │  ├─ fieldStatus.ts
│  │  ├─ OccupationFieldDetail.tsx
│  │  ├─ OccupationFieldFormDrawer.tsx
│  │  ├─ OccupationFieldsPage.css
│  │  └─ OccupationFieldsPage.tsx
│  ├─ health/
│  │  └─ api.ts
│  ├─ imports/
│  │  ├─ api.ts
│  │  ├─ batchImport.ts
│  │  ├─ externalId.ts
│  │  ├─ ImportJobPostingsForm.tsx
│  │  ├─ ImportTaskDetail.css
│  │  ├─ ImportTaskDetail.tsx
│  │  ├─ ImportTaskItemsPanel.tsx
│  │  ├─ ImportsPage.tsx
│  │  ├─ polling.ts
│  │  └─ taskActions.ts
│  └─ reviews/
│     ├─ api.ts
│     ├─ reviewPresentation.ts
│     ├─ ReviewCenterPage.css
│     └─ ReviewCenterPage.tsx
├─ App.tsx
├─ App.css
├─ index.css
└─ main.tsx
```

| 文件或目录 | 当前职责 | 不应承担 |
| --- | --- | --- |
| `api/client.ts` | 统一基础 URL、请求、响应信封和 API 错误 | 业务字段翻译、页面提示、组件状态 |
| `components/navigation/navigationConfig.ts` | 统一维护模块分组、可用状态、标签和当前页面映射 | 页面渲染、业务 API、访问历史存储 |
| `components/navigation/recentNavigation.ts` | 在当前浏览器本地保存带时间戳的有限条最近访问记录、隐藏偏好，并负责旧版本迁移和清空 | 跨设备同步、用户鉴权、页面跳转 |
| `components/navigation/NavigationIcon.tsx` | 为应用框架和导航窗格提供 ARTIFEX 原创线性图标 | 复制第三方品牌资产、承载导航状态 |
| `components/navigation/GlobalNavigationPanel.tsx` | 全局模块搜索、完整分组和可用状态展示 | 最近访问记录、功能页面内容、业务 API、伪造未实现页面 |
| `components/navigation/RecentNavigationPanel.tsx` | 按日期展示最近访问、访问跳转、隐私隐藏/显示和清空操作 | 生成业务记录、同步用户账号、充当审计日志 |
| `components/navigation/useNavigationDialog.ts` | 统一导航弹窗的滚动锁定、`Escape`、焦点圈定和焦点回收 | 具体导航内容和业务状态 |
| `features/*/api.ts` | 单一业务域的请求函数和接口类型 | 布局、表单渲染、跨域流程编排 |
| `DashboardPage.tsx` | 编排岗位、技能、导入任务和依赖健康请求，组合指标卡、质量区与服务状态，并隔离局部请求失败 | 伪造聚合接口、轮询任务状态、替代各业务详情页 |
| `dashboard/DashboardMetricCard.tsx` | 统一单项指标的图标、数值、说明和服务状态呈现 | 发起请求、计算跨指标汇总 |
| `dashboard/DashboardServiceState.tsx` | 展示业务接口与依赖服务的正常、降级、异常和延迟 | 推断后端依赖状态、修改健康数据 |
| `dashboard/DashboardIcon.tsx` | Dashboard 指标、任务状态与数据服务使用的原创线性图标 | 复制第三方品牌资产、承载业务状态或交互逻辑 |
| `dashboard/importSummary.ts` | 基于任务条目计数派生 Dashboard 汇总、状态分布和最近任务排序 | 网络请求、页面状态、展示文案 |
| `dashboard/successRate.ts` | 统一成功率阈值与质量分档，供顶部指标和仪表盘复用 | 网络请求、成功率计数、页面布局 |
| `dashboard/SuccessRateGauge.tsx` | 按统一阈值展示 JD 条目成功率的分段仪表盘、指针和无数据状态 | 修改成功率计算、推断后端质量标准、承载网络请求 |
| `DataSourcesPage.tsx` | 数据源列表、筛选、分页、加载与错误编排，并通过回调提供“管理导入”入口 | 导入表单、任务请求、全局导航 |
| `CreateDataSourceForm.tsx` | 数据源创建字段、提交状态和结果反馈 | 列表分页、其他功能 API |
| `fields/api.ts` | 封装领域列表、新建、详情和编辑四个 CRUD 请求及六态类型 | 审核 transition、表单渲染或页面状态 |
| `OccupationFieldsPage.tsx` | 编排领域列表、六态筛选、分页、详情、CRUD 入口和变更后刷新 | Dashboard 聚合、审核动作或直接拼装请求体 |
| `OccupationFieldDetail.tsx` | 独立加载领域详情、展示稳定代码和生效范围，并按真实状态提供编辑入口 | 直接发起写请求、实现提交/发布/归档 |
| `OccupationFieldFormDrawer.tsx` | 新建草稿与编辑显示信息，保留输入并映射字段级错误 | 修改领域状态、允许编辑稳定代码 |
| `fields/fieldActions.ts` | 集中维护 `draft`/`rejected` 编辑守卫 | 发起网络请求、审核状态迁移或替代后端最终校验 |
| `fields/fieldForm.ts` | 对齐 OpenAPI 约束，规范化创建与编辑请求体 | 保存 React 状态或发起网络请求 |
| `fields/fieldStatus.ts` | 集中维护领域六态标签、生效范围和未知值降级 | 网络请求、页面状态或后端状态修改 |
| `ImportsPage.tsx` | 编排全局跨数据源任务中心与数据源专属导入视图；负责任务筛选、分页、详情、创建后刷新和活动任务条件轮询 | 自由切换专属视图的数据源、伪造 Worker 状态、实现契约外 cancel |
| `ImportJobPostingsForm.tsx` | 在父页面锁定的数据源下完成单条 JD 录入、批量 JSON 读取/预览、提交和接受结果 | 加载或切换数据源、CSV/Excel 字段推断、任务状态推进 |
| `batchImport.ts` | 批量 JSON 的字段校验、标准化、缺省外部编号生成和批内编号去重 | 文件读取、页面状态、网络请求 |
| `externalId.ts` | 生成带 `jd_` 前缀、由时间戳与随机尾码组成的前端外部编号，并避免同一页面会话内重复 | 查询后端已有编号、替代后端唯一约束 |
| `ImportTaskDetail.tsx` | 任务详情加载与条件轮询、终态操作确认、冲突反馈、新任务跳转和条目面板编排 | 修改列表数据、前端合成结果、绕过终态守卫 |
| `ImportTaskItemsPanel.tsx` | 独立加载任务条目，负责状态筛选、分页和失败原因展示 | 让条目接口失败覆盖基础任务详情 |
| `polling.ts` | 定义活动状态、4 秒起步退避和连续失败暂停规则 | 发起网络请求、持有 React 状态 |
| `taskActions.ts` | 定义 rerun 与 retry-failed 的终态和失败条目守卫 | 发起网络请求、显示确认界面 |
| `health/api.ts` | 封装基础健康与依赖健康接口 | 推断未返回的服务状态 |
| `reviews/api.ts` | 封装统一审核队列 GET 请求及六态、资源类型、动作类型 | transition 请求、身份推断或页面状态 |
| `reviews/reviewPresentation.ts` | 集中维护审核状态、资源类型和动作中文映射及未知值降级 | 网络请求、权限判断或状态迁移 |
| `ReviewCenterPage.tsx` | 编排审核队列的资源类型/六态筛选、分页、加载、空态、错误和只读动作展示 | 在身份来源未确认时发送 transition、伪造动作或充当资源详情页 |
| `App.tsx` | 应用框架、当前模块选择、数据源专属导入子视图，以及移动/全局导航的开关和跳转编排 | 导航目录配置、访问历史存储规则、业务 API、导入表单状态 |
| `index.css` | 令牌、reset、全局排版 | 某个 feature 的特殊布局 |
| `App.css` | 应用框架、导航、数据源/任务列表和跨页面响应式样式 | 再次集中 Dashboard 或详情抽屉的 feature 专属样式 |
| `dashboard/DashboardPage.css` | Dashboard 指标、质量、服务状态与局部响应式样式 | 导入详情或应用框架样式 |
| `imports/ImportTaskDetail.css` | 任务详情抽屉、条目明细和操作确认样式 | 全局导航或 Dashboard 样式 |

Dashboard 与任务详情样式已经拆入 feature 局部样式文件；后续新增业务样式优先继续就近放置，应用框架和跨页面响应式规则保留在 `App.css`。拆分应是独立步骤，不能与业务接口改动混在一起。

## 4. 功能在界面中的位置

| 功能 | 导航位置 | 主页面职责 | 详情/编辑方式 | 当前状态 |
| --- | --- | --- | --- | --- |
| Dashboard | 工作台根入口 | 岗位/技能总量、JD 条目成功率、处理构成、异常任务、状态分布、最近任务和接口状态 | 通过明确回调跳转任务中心；不承担资源编辑 | 已实现 |
| 数据源 | 数据管理 → 数据源 | 类型筛选、创建、列表、分页，以及进入单个数据源的导入管理 | 数据源 → 管理导入为页面内子视图；详情/编辑待正式接口 | 已实现 |
| 领域字典 | 数据管理 → 领域字典 | 六态筛选、列表、分页、详情、新建草稿和 `draft`/`rejected` 编辑 | 详情/表单使用原生 `dialog` + 右侧抽屉；生命周期动作转到审核中心 | 四个 CRUD 已对齐 |
| 任务中心 | 任务监控 → 任务中心 | 全局入口只负责跨数据源状态/数据源筛选、列表、分页和详情；单条/批量创建位于数据源专属导入页 | 任务详情使用原生 `dialog` + 右侧抽屉视觉 | 已实现 |
| 审核中心 | 任务监控 → 审核中心 | 岗位版本、技能、领域的资源类型/六态筛选、分页和 `allowed_actions` 展示 | 当前为独立只读页面；身份来源确认后再接入 transition | GET 纵向切片已实现 |
| 健康检查 | 暂无可见入口 | 仅保留请求封装 | 待产品确认 | 部分实现 |
| 数据清洗与质量 | 规划：数据管理 | 清洗结果、重复与质量证据 | 待真实接口 | 未实现 |
| 岗位发现与演化 | 规划：岗位洞察 | 岗位库、新岗位、版本变化 | 待真实接口 | 未实现 |
| 能力图谱 | 规划：能力图谱 | 技能节点、关系、证据 | 独立路由优先 | 未实现 |
| 简历与匹配 | 规划：人岗服务 | 解析、匹配、差距、学习路径 | 独立路由优先 | 未实现 |
| 评测 | 规划：质量评估 | 指标、测试集、失败样本 | 独立路由优先 | 未实现 |

未实现功能不显示成可用导航，不创建只有标题和静态卡片的空壳。全局导航窗格可以展示其信息架构位置，但必须使用不可点击的“规划中”状态。

### 4.1 全局导航窗格扩展约定

- 左侧业务导航保留当前高频模块，并提供相互独立的“全部功能”和“最近访问”入口；“全部功能”只承担搜索与完整分组，不混入访问记录。
- `navigationConfig.ts` 是模块名称、分组、图标和可用状态的单一事实来源。新功能具备真实页面后，先补页面和数据链路，再把对应配置从 `planned` 改为 `available`。
- 最近访问只记录已实现模块的最近进入时间，当前使用带版本号的浏览器本地存储；“隐藏”是可恢复的本地隐私显示偏好，“清空”才删除记录。以后接入账号同步时替换存储适配层，不修改窗格展示组件。
- 当前页面切换仍由 `App.tsx` 的页面内状态完成。正式路由落地后，只替换可用模块的跳转处理，搜索、分组、禁用状态和访问历史架构可以继续复用。
- “岗位能力工作台”是应用容器，不属于导航分组；Dashboard 是根概览入口，“数据管理”“任务监控”等才是功能分组。面包屑只保留真实页面节点，并通过现有页面状态回调支持祖先节点返回。
- 两类窗格关闭都必须支持关闭按钮、遮罩和 `Escape`，关闭后焦点返回各自触发按钮；全部功能打开后焦点进入搜索框，移动端两类窗格都使用内部滚动的全宽布局。
- 桌面端细指针设备允许通过侧栏触发项悬停打开两类窗格，并分别使用悬停意图延迟和离开延迟协调“触发项 → 窗格 → 页面”的进入和离开；快速掠过触发项必须取消待打开计时。悬停打开不移动焦点，点击或键盘打开继续立即执行焦点初始化与焦点围栏，粗指针和触屏设备不启用悬停路径。

### 4.2 数据源与导入任务父子关系

- 数据源是一方，导入任务是多方。创建任务必须从数据源列表的“管理导入”进入，父页面把数据源名称、编号和状态作为明确 props 传给导入视图。
- 数据源专属导入视图固定 `source_id`，页面顶部和表单内都显示当前数据源，不提供自由选择器；创建请求和任务列表过滤使用同一个 `source_id`。
- 全局“任务中心”归入“任务监控”，只提供跨数据源状态/数据源筛选、分页和详情，不直接承载创建表单；需要创建时返回数据源列表选择父项。
- 当前无正式路由，`App.tsx` 使用页面内子视图和面包屑表达父子层级。引入路由后应映射为可深链的资源路径，但不能改变上述职责边界。

## 5. 当前腾讯云控制台式界面基线

团队提供的腾讯云控制台参考图被转化为以下工程约束：

- 深色全局顶栏承载 ARTIFEX 产品身份，不复制腾讯云商标、账号或费用入口；
- 桌面使用与顶栏统一的黑色左侧分组导航，移动端使用可关闭的同色抽屉导航；
- 主工作区使用浅灰背景、白色内容面板、细边框和低圆角；
- 面包屑、页头、筛选、表格/卡片、分页按稳定顺序排列；
- 桌面以表格保持信息密度，移动端把同一表格语义转换为键值卡片；
- 主要操作使用企业蓝，状态使用固定语义色，不使用紫色渐变、展示型大标题、AI 插画或大面积阴影；
- 复杂详情使用右侧抽屉或独立路由，短确认使用对话框；
- “像腾讯云”只表示信息架构和管理效率相似，不表示像素复制。

当前 Dashboard、数据源和导入任务页面是此基线的第一版实现。以后新增页面应复用该框架，不再恢复原先的落地页式视觉。

## 6. 每项功能的实现路径

一次只推进一个可独立验收的前端步骤：

### 步骤 1：定义目的与边界

- 用户是谁，要完成什么操作；
- 页面位于哪个导航和 URL；
- 本轮新增什么，不新增什么；
- 是否会影响既有 API、状态或交互。

### 步骤 2：制作接口对齐表

至少记录：

| 项目 | 内容 |
| --- | --- |
| OpenAPI 路径和方法 | 正式契约位置 |
| 请求字段 | required、nullable、格式、枚举 |
| 成功响应 | 信封、字段、分页、时间和编号 |
| 错误响应 | 400、404、409、5xx 与错误码 |
| 仓库后端 | 路由和实际行为是否存在 |
| 共享 Mock | 可用样本及与真实后端的差异 |
| 未决问题 | 负责人、确认条件、前端临时策略 |

### 步骤 3：确定 feature 归属

- 现有功能优先在原 feature 内扩展；
- 新业务域建立 `src/features/<feature>/`；
- API、页面、局部组件和状态映射放入对应功能；
- 只有稳定复用后才抽到 shared 层。

### 步骤 4：先实现数据和状态，再套用视觉

- 封装 API 和类型；
- 实现加载、空、成功、错误和重试；
- 验证真实后端或稳定 Mock；
- 使用既定应用框架、面板、表格/卡片、状态和弹层样式；
- 禁止用静态假数据冒充真实处理结果。

### 步骤 5：响应式与可访问性

- 桌面检查信息密度、表格列和操作位置；
- 移动端检查导航、卡片、表单、弹层和内部滚动；
- 核对键盘操作、焦点、标签、状态文本和进度语义；
- 浏览器控制台不得出现新增 warn/error。

### 步骤 6：质量门禁与 Git 范围

```powershell
npm.cmd run lint
npx.cmd tsc --noEmit
git diff --check
```

只有明确授权后才执行生产 build。暂存必须列出准确文件路径，不使用 `git add .`，并排除本地素材、构建产物和无关文件。

## 7. 功能说明模板

每个较大的 feature 可以在目录内增加 `README.md`，或在 PR 说明中使用以下模板：

```markdown
# 功能名称

## 职责
- 这个功能负责：
- 这个功能不负责：

## 界面位置
- 导航：
- 路由：
- 页面/抽屉/对话框：

## 数据与接口
- OpenAPI：
- 仓库后端：
- 共享 Mock：
- 已知差异：

## 文件与数据流
- 入口文件：
- API 文件：
- 子组件：
- 输入 → 请求 → 响应 → 展示：

## 状态覆盖
- 加载：
- 空数据：
- 成功：
- 400/404/409：
- 网络/服务错误：

## 验收
- 桌面：
- 移动：
- 可访问性：
- lint / TypeScript / diff：
```

说明必须描述真实职责和实现路径，不能只写“负责相关功能”。

## 8. 当前前后端协同基线

截至 2026-07-23 当前工作区：

- 仓库后端真实注册健康、数据源、领域、导入任务、岗位、技能、统一审核和审计共 18 条唯一路径、24 个 HTTP 操作；
- 前端封装 17 个有效操作，为其中 16 个提供可见交互或概览；
- Dashboard 通过真实后端已有的 `GET /jobs`、`GET /skills` 和 `GET /imports` 分别加载指标；
- 数据源创建/列表、领域四个 CRUD、审核队列 GET、导入任务创建/列表/详情/条目/重跑/失败重试、岗位和技能概览及依赖健康已具备正式请求链路；
- 仓库后端已经在应用生命周期中启动 Import Worker，并实现清洗、抽取、任务进度与失败记录；部署环境中的实际状态推进仍需联调确认；
- 确定性清洗、岗位抽取和技能关系写入已经接入 Import Worker；
- `result` 字段在仓库后端与共享 Mock 之间结构不同；
- `result_id` 由共享 Mock 返回，仓库后端尚未生成；
- 导入任务条目明细、`rerun` 和 `retry-failed` 已进入正式契约、仓库后端和前端；共享 Mock 与真实部署仍需稳定样本联调；
- 共享服务已提供岗位、技能、导入任务、领域和审核数据；2026-07-23 通过 Vite 代理只读实测审核队列含 21 条记录、三种资源类型和六态样本，未发送 transition 请求；
- 图谱、匹配、推荐和评测仍以契约/模型/Mock 为主，不能视为完整后端能力。

当上述状态变化时，先更新 OpenAPI和本节，再实现依赖该变化的页面。

## 9. 当前技术债与处理顺序

1. 联调确认部署环境中的 Worker、状态流转、进度、轮询间隔和终止条件；
2. 统一 `result`、`result_id`、时间、message、required/nullable 和错误响应；
3. 明确统一审核 `actor_id` 的正式来源，并准备 note-required、404、409 的稳定无污染 transition 样本；
4. 将现有核心纯逻辑测试扩展到 React 组件、请求竞态和端到端链路，并接入覆盖率门禁；
5. 模块增加后引入正式路由、深层链接和浏览器历史；
6. 再按真实后端能力扩展清洗质量、岗位洞察、图谱、匹配和评测页面。

前端只允许对 `pending`/`running` 条件轮询，不得改写后端状态或终态进度；`rerun` 与 `retry-failed` 必须提供确认、冲突反馈和新任务跳转，`cancel` 在正式契约出现前不得实现。

## 10. 文档治理

- `DESIGN_SYSTEM.md` 管“长什么样、怎样交互、使用什么术语”；
- `ARCHITECTURE.md` 管“放在哪里、负责什么、如何依赖和实现”；
- `README.md` 管“如何运行、如何连接服务、当前完成度”；
- OpenAPI 管“请求和响应是什么”；
- feature 内说明管“某项功能的局部上下文”。

新增通用模式时先更新相应规范，再扩散到多个页面。接口状态改变时必须同时修正文档中的“当前状态”，避免文档把 Mock 行为误写成真实后端能力。

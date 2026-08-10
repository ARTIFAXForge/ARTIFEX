# ARTIFEX 前端架构与功能实现约定

> 文档状态：`v1.3`，已对齐 AI 原生工作台规范 v2.2、Cookie Session 身份闭环与统一审核写流程。
>
> 适用范围：`frontend/` 下的页面、业务功能、API 封装、样式与测试。
>
> 配套规范：视觉、交互和术语以 [`DESIGN_SYSTEM.md`](./DESIGN_SYSTEM.md) 为准；接口以 [`../contracts/api/openapi.yaml`](../contracts/api/openapi.yaml) 为准。

## 1. 目的

本文件把团队参考图中的两项要求固化为可执行规则：

1. 产品采用 AI 原生任务工作台作为默认入口，并保留企业级资源管理页面；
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

共享 Mock 独有的接口或字段不能被当成正式能力。Mock 只证明预览适配器的请求形状和内存状态流转，不证明真实 FastAPI 中间件、Cookie/CSRF 属性、数据库事务、权限策略或第三方 SSO。`cancel` 等功能只有进入正式契约并确认真实后端行为后才能实现。批量 JD 已由正式契约的 `items` 数组和仓库后端支持，前端只负责解析、校验和提交用户明确提供的岗位数据，不从非结构化文件推断字段。`rerun`、`retry-failed` 和条目明细已经进入正式契约、仓库后端与前端；前端必须保留终态守卫、确认提示、冲突反馈和新任务跳转。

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
│  ├─ auth/
│  │  ├─ api.ts
│  │  ├─ accountApi.ts
│  │  ├─ authContext.ts
│  │  ├─ authState.ts
│  │  ├─ authValidation.ts
│  │  ├─ invitationValidation.ts
│  │  ├─ AuthProvider.tsx
│  │  ├─ AccountSecurityPanel.tsx
│  │  ├─ CreateOrganizationForm.tsx
│  │  ├─ InvitationAcceptPage.tsx
│  │  ├─ LoginPage.tsx
│  │  └─ UserMenu.tsx
│  ├─ task-workbench/
│  │  ├─ TaskWorkbenchPage.css
│  │  └─ TaskWorkbenchPage.tsx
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
│     ├─ reviewActions.ts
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
| `features/auth/` | 恢复 Cookie Session、维护 CSRF/工作区请求上下文、密码与 SSO 登录、Owner 初始化、邀请接受、无工作区账号创建首个组织、工作区切换、账号 SSO 身份管理、退出和认证表单校验 | 保存服务端会话凭据、伪造用户/工作区、在客户端生成审核操作者身份，或把本地回调状态当成第三方身份事实 |
| `auth/AuthProvider.tsx` | 将登录、Owner 初始化与邀请接受返回的新会话统一接入 `/auth/me` 恢复；将认证方式发现与有效会话恢复解耦；在 CSRF 缺失或会话恢复失败时阻止业务写入并提供重新检查/重新登录 | 将新会话恢复失败误报为凭据错误、在缺失 CSRF 时保留可写的伪认证状态 |
| `auth/InvitationAcceptPage.tsx` | 使用 HTML 启动脚本在应用请求前捕获并清理 `/accept-invitation` 一次性 token，支持已登录/未登录账号，完成显示名称、密码和确认密码校验、错误映射与提交防重 | 持久化或回显 token、负责邀请签发/投递、替代后端的一次性与过期校验 |
| `auth/CreateOrganizationForm.tsx` | 为已认证但没有工作区的账号创建首个组织与工作区，成功后触发当前用户恢复 | 代替后端决定创建资格、唯一性、角色或事务边界 |
| `auth/AccountSecurityPanel.tsx` | 读取服务端 SSO 身份状态，发起受校验的绑定跳转，确认解绑；成功回调还需再次读取身份列表确认 `bound=true` 后才反馈成功 | 持有 provider 凭据、在本地决定身份归属、绕过“最后一种登录方式”后端守卫 |
| `auth/accountApi.ts` | 封装组织创建和 SSO 身份查询/绑定/解绑，校验 provider 官方 HTTPS 授权地址、操作类型与过期时间，并将短期绑定回调路由提示保存在 `sessionStorage` | 把 `sessionStorage` 当作认证凭据、接受任意授权主机或替代后端 state/nonce 校验 |
| `components/navigation/navigationConfig.ts` | 统一维护模块分组、可用状态、标签和当前页面映射 | 页面渲染、业务 API、访问历史存储 |
| `components/navigation/recentNavigation.ts` | 在当前浏览器本地保存带时间戳的有限条最近访问记录、隐藏偏好，并负责旧版本迁移和清空 | 跨设备同步、用户鉴权、页面跳转 |
| `components/navigation/NavigationIcon.tsx` | 为应用框架和导航窗格提供 ARTIFEX 原创线性图标 | 复制第三方品牌资产、承载导航状态 |
| `components/navigation/GlobalNavigationPanel.tsx` | 全局模块搜索、完整分组和可用状态展示 | 最近访问记录、功能页面内容、业务 API、伪造未实现页面 |
| `components/navigation/RecentNavigationPanel.tsx` | 按日期展示最近访问、访问跳转、隐私隐藏/显示和清空操作 | 生成业务记录、同步用户账号、充当审计日志 |
| `components/navigation/useNavigationDialog.ts` | 统一导航弹窗的滚动锁定、`Escape`、焦点圈定和焦点回收 | 具体导航内容和业务状态 |
| `components/navigation/workspaceLocation.ts` | 解析规范资源路径、兼容旧 `?section=` 并生成安全的列表/详情 URL | 页面请求、组件状态、第三方路由运行时 |
| `features/*/api.ts` | 单一业务域的请求函数和接口类型 | 布局、表单渲染、跨域流程编排 |
| `task-workbench/TaskWorkbenchPage.tsx` | 提供默认任务入口、完整九项资源导航、真实最近导入和服务状态；对未实现的 Agent/检查器能力保持诚实禁用 | 伪造会话、运行、工具调用、模型选择或业务事实 |
| `task-workbench/TaskWorkbenchPage.css` | 维护已冻结任务工作台的暖中性色、桌面/手机布局和一次性悬停动效 | 承载资源页面样式或重新引入传统 Dashboard 卡片 |
| `DataSourcesPage.tsx` | 数据源列表、筛选、分页、加载与错误编排，并通过回调提供“管理导入”入口 | 导入表单、任务请求、全局导航 |
| `CreateDataSourceForm.tsx` | 数据源创建字段、提交状态和结果反馈 | 列表分页、其他功能 API |
| `fields/api.ts` | 封装领域列表、新建、详情和编辑四个 CRUD 请求及六态类型 | 审核 transition、表单渲染或页面状态 |
| `OccupationFieldsPage.tsx` | 编排领域列表、六态筛选、分页、详情、CRUD 入口和变更后刷新 | 运营聚合、审核动作或直接拼装请求体 |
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
| `reviews/api.ts` | 封装统一审核队列查询与 transition 请求，以及六态、资源类型、动作和结果类型 | 身份推断、角色策略或页面状态；请求体不得出现 `actor_id` |
| `reviews/reviewActions.ts` | 取服务端 `allowed_actions` 与当前工作区角色的交集，校验说明必填，构造不含操作者身份的 transition 请求，并应用服务端返回的新状态 | 代替服务端最终权限校验、生成 `actor_id` 或发起网络请求 |
| `reviews/reviewPresentation.ts` | 集中维护审核状态、资源类型和动作中文映射及未知值降级 | 网络请求、权限判断或状态迁移 |
| `ReviewCenterPage.tsx` | 编排审核队列筛选、分页、详情和受约束的 transition；提供二次确认、驳回/归档说明、403/404/409 反馈、状态刷新与提交防重 | 提交 `actor_id`、绕过 `allowed_actions`/角色守卫、代替服务端权限校验或充当资源详情页 |
| `jobs/` | 岗位列表、开放领域筛选、可恢复详情、草稿创建与版本更新 | 伪造 Evidence 正文、实现静态契约中的规划操作 |
| `skills/` | 技能列表、创建、合并确认及迁移统计 | 技能详情/编辑接口、绕过合并冲突 |
| `graphs/` | 适配运行时岗位/领域投影、快照构建与内联 JSON 导出 | 假设静态通用 nodes/edges 或下载 URL 契约 |
| `audit/` | 审计列表、资源过滤与前后 JSON 展开 | 修改审计记录或代替业务详情 |
| `App.tsx` | 统一工作台壳、规范路径状态、旧链接兼容、资源父子路由，以及移动/全局导航编排 | 导航目录配置、访问历史存储规则、业务 API、领域表单状态 |
| `index.css` | 令牌、reset、全局排版 | 某个 feature 的特殊布局 |
| `App.css` | 应用框架、导航、数据源/任务列表和跨页面响应式样式 | 再次集中任务工作台或详情抽屉的 feature 专属样式 |
| `imports/ImportTaskDetail.css` | 任务详情抽屉、条目明细和操作确认样式 | 全局导航或任务工作台样式 |

任务工作台与任务详情样式已经拆入 feature 局部样式文件；后续新增业务样式优先继续就近放置，不再把新规则继续堆入 `App.css` 与 `motion-theme.css` 的覆盖链。拆分应是独立步骤，不能与业务接口改动混在一起。

## 4. 功能在界面中的位置

| 功能 | 导航位置 | 主页面职责 | 详情/编辑方式 | 当前状态 |
| --- | --- | --- | --- | --- |
| 身份入口 | `/login`、`/accept-invitation`；登录后无工作区时进入初始化页 | 登录/恢复、Owner 初始化、邀请接受、首个组织创建、工作区选择和退出 | 用户菜单打开“账号与登录方式”面板，管理 SSO 绑定/解绑 | 前端闭环已实现；真实部署 Cookie、邀请投递与第三方 SSO E2E 待验证 |
| AI 工作台 | `/app` 根入口 | 新建任务、选择真实上下文、进入真实资源与按需检查器 | Session 契约上线前不开放假发送、假会话或假运行 | 页面结构已实现，编排后端未实现 |
| 数据源 | 数据与导入 → 数据源 | 类型筛选、创建、列表、分页，以及进入单个数据源的导入管理 | `/app/resources/data-sources/:sourceId/imports` 可刷新恢复 | 已实现 |
| 领域字典 | 数据管理 → 领域字典 | 六态筛选、列表、分页、详情、新建草稿和 `draft`/`rejected` 编辑 | 详情/表单使用原生 `dialog` + 右侧抽屉；生命周期动作转到审核中心 | 四个 CRUD 已对齐 |
| 导入运行 | 数据与导入 → 导入运行 | 跨数据源筛选、列表、分页和详情；单条/批量创建位于数据源专属导入页 | `/app/runs/imports/:taskId` 可刷新恢复 | 已实现 |
| 岗位库 | 岗位知识 → 岗位库 | 列表筛选、草稿创建、版本更新、技能/证据 ID 查看 | `/app/resources/jobs/:jobId` 可刷新恢复 | 4 个真实操作已接入 |
| 技能库 | 岗位知识 → 技能库 | 筛选、创建、合并及迁移统计 | 合并使用二阶段确认 | 3 个真实操作已接入 |
| 能力图谱 | 岗位知识 → 能力图谱 | 岗位/领域投影、快照构建与 JSON 导出 | 页面按真实运行时形状，不伪造静态 Graph | 4 个真实操作已接入 |
| 审核队列 | 治理 → 审核队列 | 岗位版本、技能、领域的资源类型/六态筛选、分页和 `allowed_actions` 展示 | Cookie Session 下按 `allowed_actions` 与角色开放 transition；驳回/归档说明必填，动作使用确认对话框 | 读取与写入纵向切片已实现 |
| 审计记录 | 治理 → 审计记录 | 按资源定位请求、操作者和前后数据 | 只读展开 | GET 已接入 |
| 健康检查 | 暂无可见入口 | 仅保留请求封装 | 待产品确认 | 部分实现 |
| 数据清洗与质量 | 规划：数据管理 | 清洗结果、重复与质量证据 | 待真实接口 | 未实现 |
| 岗位发现与演化 | 不进入可用导航 | 新岗位与版本变化分析 | 待真实接口 | 仅静态契约，未实现 |
| 简历与匹配 | 规划：人岗服务 | 解析、匹配、差距、学习路径 | 独立路由优先 | 未实现 |
| 评测 | 规划：质量评估 | 指标、测试集、失败样本 | 独立路由优先 | 未实现 |

未实现功能不显示成可用导航，不创建只有标题和静态卡片的空壳。全局导航窗格可以展示其信息架构位置，但必须使用不可点击的“规划中”状态。

### 4.1 导航迁移约定

- 目标左栏优先承载新建任务、真实会话和资源入口；当前“全部功能”迁移为命令面板，“最近访问”在 Session 上线前仍保留原名，不能改名冒充会话历史。
- `navigationConfig.ts` 是模块名称、分组、图标和可用状态的单一事实来源。新功能具备真实页面后，先补页面和数据链路，再把对应配置从 `planned` 改为 `available`。
- 最近访问只记录已实现模块的最近进入时间，当前使用带版本号的浏览器本地存储；“隐藏”是可恢复的本地隐私显示偏好，“清空”才删除记录。以后接入账号同步时替换存储适配层，不修改窗格展示组件。
- 当前由 `workspaceLocation.ts` 将路径解析为显式资源状态，`App.tsx` 负责 History API 编排；旧 `/app?section=` 会替换为规范路径，列表/导入详情/岗位详情支持刷新、前进后退和分享。未引入存在生产安全告警的第三方路由依赖。
- “岗位能力工作台”是应用容器，不属于导航分组；根入口是任务工作台，运营概览后续使用独立路由。“资源”“运行与治理”“洞察与成果”是功能分组。
- 两类窗格关闭都必须支持关闭按钮、遮罩和 `Escape`，关闭后焦点返回各自触发按钮；全部功能打开后焦点进入搜索框，移动端两类窗格都使用内部滚动的全宽布局。
- 桌面端细指针设备允许通过侧栏触发项悬停打开两类窗格，并分别使用悬停意图延迟和离开延迟协调“触发项 → 窗格 → 页面”的进入和离开；快速掠过触发项必须取消待打开计时。悬停打开不移动焦点，点击或键盘打开继续立即执行焦点初始化与焦点围栏，粗指针和触屏设备不启用悬停路径。

### 4.2 数据源与导入任务父子关系

- 数据源是一方，导入任务是多方。创建任务必须从数据源列表的“管理导入”进入，父页面把数据源名称、编号和状态作为明确 props 传给导入视图。
- 数据源专属导入视图固定 `source_id`，页面顶部和表单内都显示当前数据源，不提供自由选择器；创建请求和任务列表过滤使用同一个 `source_id`。
- 全局“任务中心”归入“任务监控”，只提供跨数据源状态/数据源筛选、分页和详情，不直接承载创建表单；需要创建时返回数据源列表选择父项。
- 当前数据源父子关系映射为 `/app/resources/data-sources/:sourceId/imports`；刷新后通过真实数据源目录恢复父项，不使用伪造名称或状态。

## 5. 当前实现与目标工作台基线

当前 `/app` 已由 `TaskWorkbenchPage` 承载，旧 Dashboard 页面及其样式已移除。数据源、导入、岗位、领域、技能、图谱、审核和审计共享同一工作台壳；任务工作台是全部页面的产品结构基线：

- 工作台当前包含完整九项资源导航、真实最近导入和中央禁用任务输入；没有选中真实对象时不渲染空检查器，正式 Session 上线后再增加真实时间线；
- 数据源、领域、导入、审核、岗位、图谱和评测继续按 feature-based 资源页面组织；
- `Session`、`Run`、`Event`、运行时 `Approval` 与 `Artifact` 使用独立模型和 API，不改写现有 ImportTask 与 ReviewItem 语义；
- 工作台组件优先放入 `src/components/workbench/`，编排适配放入独立 feature，不把新逻辑继续堆入 `App.tsx`；
- 迁移期间保留旧 `/app?section=` 兼容跳转，新增会话、运行和资源详情必须使用可恢复 URL；
- `workbench-theme.css` 是迁移期最后一层暖中性兼容主题；feature 专属规则继续就近维护，旧 `App.css`/`motion-theme.css` 后续再做无行为重构。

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
npm.cmd test
npm.cmd run lint
npx.cmd tsc --noEmit
git diff --check
```

认证浏览器闭环在本地预览环境使用 `npm.cmd run test:e2e`；这类 Playwright 结果只证明前端与 Mock 适配，不属于真实 FastAPI、PostgreSQL 或第三方 SSO 的部署证据。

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

截至 2026-08-10 当前工作区：

- 仓库后端已经注册身份与工作区、健康、数据源、领域、导入任务、岗位、技能、图谱、统一审核和审计等当前前端所需能力；是否可用按具体 Router、请求模型和测试逐项确认，不在文档中固化易过期的路径或操作总数；
- 正式 OpenAPI 同时包含已实现与规划能力；前端只为当前 FastAPI 已注册且经过核对的能力提供入口，不以静态契约中的总量推断运行时完成度；
- Cookie Session、CSRF 和工作区请求上下文已经接入；审核 transition 请求不含 `actor_id`，后端从认证 `principal` 注入身份，前端按 `allowed_actions` 与角色开放动作；
- 邀请接受、无工作区账号创建首个组织、当前账号 SSO 身份查询/绑定/解绑已接入仓库现有 Router；前端对一次性 token、授权地址、回调清理、会话恢复和缺失 CSRF 提供客户端守卫，但真实事务和身份安全仍以后端为准；
- 任务工作台只通过 `GET /health` 显示服务可用性，不在首页聚合业务指标；
- 数据源创建/列表、领域 CRUD、审核队列读取/迁移、导入任务创建/列表/详情/条目/重跑/失败重试及依赖健康已具备正式请求链路；
- 仓库后端已经在应用生命周期中启动 Import Worker，并实现清洗、抽取、任务进度与失败记录；部署环境中的实际状态推进仍需联调确认；
- 确定性清洗、岗位抽取和技能关系写入已经接入 Import Worker；
- `result` 字段在仓库后端与共享 Mock 之间结构不同；
- `result_id` 由共享 Mock 返回，仓库后端尚未生成；
- 导入任务条目明细、`rerun` 和 `retry-failed` 已进入正式契约、仓库后端和前端；共享 Mock 与真实部署仍需稳定样本联调；
- 本地预览服务提供岗位、技能、导入任务、领域、审核和身份数据，并覆盖邀请、组织初始化与 SSO 身份管理分支；它只证明预览流程，不证明真实 FastAPI 权限、事务、第三方 SSO 或部署行为；
- 岗位、技能、图谱和审计的当前后端能力均已有前端页面；新岗位发现、演化、简历、匹配、推荐、学习路径和评测仍需逐项核对运行时实现，不以固定数量描述；
- 后端已有 Workspace 和身份权限 API，但尚无 Agent Session、Message、通用 Run/Event、Artifact、运行时 Approval 或附件契约；不能把 Cookie Session、ImportTask 和业务审核包装成完整 AI 助手。

当上述状态变化时，先更新 OpenAPI和本节，再实现依赖该变化的页面。

## 9. 当前技术债与处理顺序

1. 联调确认部署环境中的 Worker、状态流转、进度、轮询间隔和终止条件；
2. 统一 `result`、`result_id`、时间、message、required/nullable 和错误响应；
3. 在同源 HTTPS 真实部署验证登录、邀请接受、无工作区组织初始化、会话/CSRF 恢复及账号 SSO 登录/绑定/解绑；确认 provider 凭据、回调目标、错误回退、邀请投递、SSO-only 邀请与账号合并策略；
4. 使用真实 Cookie Session 和多角色账号验证审核 transition 的 `allowed_actions`、服务端 `actor_id` 注入、驳回/归档说明、403、404、409、审计记录和重复提交防护；
5. 在现有 Node、Vitest/React Testing Library 和 Playwright 测试入口上继续补齐组件、请求竞态和真实部署端到端链路，并接入一致的覆盖率门禁；
6. 将当前 History API 路由补充 React 组件/E2E 回归，确认真实部署的 404 fallback；
7. 收敛静态 OpenAPI 与生成 OpenAPI/运行时 Router 的身份字段和 Graph 请求响应形状；
8. 评审 Session / Run / Event / Artifact / Approval 契约，按 OpenAPI → 后端 → 前端顺序落地；仅在真实后端注册后扩展岗位发现、演化、匹配和评测页面。

前端只允许对 `pending`/`running` 条件轮询，不得改写后端状态或终态进度；`rerun` 与 `retry-failed` 必须提供确认、冲突反馈和新任务跳转，`cancel` 在正式契约出现前不得实现。

## 10. 文档治理

- `DESIGN_SYSTEM.md` 管“长什么样、怎样交互、使用什么术语”；
- `ARCHITECTURE.md` 管“放在哪里、负责什么、如何依赖和实现”；
- `README.md` 管“如何运行、如何连接服务、当前完成度”；
- OpenAPI 管“请求和响应是什么”；
- feature 内说明管“某项功能的局部上下文”。

新增通用模式时先更新相应规范，再扩散到多个页面。接口状态改变时必须同时修正文档中的“当前状态”，避免文档把 Mock 行为误写成真实后端能力。

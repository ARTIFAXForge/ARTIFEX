# Dashboard 正式开发：接口与文件白名单

> **2026-09-04 更新：Dashboard 已移除独立的「交叉验证」面板。**
> `/dashboard/cleaning-validation` 接口与后端字段保留；Dashboard 的「数据处理质量」只展示清洗覆盖、
> 抽取成功、重复记录和重复片段，不再渲染三项交叉验证指标。
>
> **2026-08-30 更新：「岗位动态」整块已下线。** `/app/insights/job-dynamics`、
> `features/job-dynamics/` 与 `getDashboardPostingTrend` / `getDashboardRoleGrowthBySource`
> 都已删除；下文凡是要求新建或维护这一页的段落（尤其第 6 至第 9 节与
> `docs/research/job-dynamics-delivery-plan.md`）均已作废，只当历史记录读。运维口径仍在
> `discovery-records`，市场口径只剩 Dashboard 上的 `/dashboard/role-growth` 摘要行。
>
> 状态：当前唯一有效清单；已纳入 2026-08-25 新增的评测、增长、清洗验证和图谱接口。
> 基线：从 `origin/main` 提交 `2c87037` 集成的 Dashboard API 实现；本轮扩展基线为 `main` @ `f2bb596`。
> 核对日期：2026-08-25 首次；2026-08-29 扩展核对（Asia/Shanghai）。
> 目标页面：`/app` 路由当前挂载的是 `DashboardPanoramaPage`（`frontend/src/routes/WorkbenchRoute.tsx`），
> 不再是 `WorkspaceOverviewPage`——后者已下线，仅 `api.ts` 仍被引用。本轮新增 `/app/insights/job-dynamics`
> 对应 `JobDynamicsPage`，并把运维口径下沉到 `discovery-records`。
> 写入边界：前端（含全局导航与 /app 路由）、`backend` 的 dashboard 子系统、`contracts/api` 与本文档均在写入范围；
> 其余 backend 模块保持只读。
> 权威计划：`docs/research/job-dynamics-delivery-plan.md`（四期方案）。本文件与该计划冲突时以该计划为准，
> 并须同步回写本文件。

## 1. 后续任务的读取协议

后续 Dashboard 开发必须先读本文件；执行「岗位动态独立成页」四期方案时，还必须先完整读
`docs/research/job-dynamics-delivery-plan.md`，再读取第 7 节列出的文件。

1. 禁止先做无目的的全仓扫描，包括无路径限制的 rg、rg --files、git grep、Get-ChildItem -Recurse。
   例外：为新增 `WorkspaceSection` 做穷尽性改点排查、以及确认某文件是否已无引用（删除前的死引用检查），
   允许对 `frontend/src` 与 `backend/src` 做限定路径的符号级检索。
2. 默认只读“核心白名单”；只有满足明确触发条件时，才读“条件白名单”中的对应文件。
3. 若白名单不足，先把“新增文件、原因、影响”补到本文件，再读取该单个文件；不得顺手扩展到整个目录。
4. frontend/.env.local 只由 Vite 在运行时加载，不读取、不打印、不复制。接口地址继续由现有 api/client.ts 使用 VITE_API_BASE_URL；响应契约以 OpenAPI 和示例为准，不以 env 为准。
5. frontend/mocks 不作为真实联调依据，也不在默认读取范围。
6. 未获得当前任务的明确授权，不修改 backend、database、contracts/api/openapi.yaml 或 contracts/api/examples。

## 2. 当前结论

当前 checkout 的后端代码和契约已经足够完成正式 Dashboard；新接口部署前必须应用
`20260825_0069_dashboard` PostgreSQL 迁移，不能把“代码已实现”写成“目标数据库已升级”。

- 六个 Dashboard 聚合接口负责动态采集、JD 综合质量、待关注事项、人工真值评测、岗位增长和清洗验证。
- Dashboard 图谱接口负责返回有界的岗位—领域—技能节点与关系。
- 现有三个 Panorama 接口继续负责岗位全景、领域/级别/技能分布和代表岗位。
- Discovery Run、Discovery Record 只用于列表下钻，不应用分页结果反推全量统计。
- Data Source 列表只在需要“来源名称下拉框”时调用；主统计不依赖它。
- 当前没有 Dashboard WebSocket 或 SSE。首版采用手动刷新；如后续加入轮询，必须有界、可取消，并在页面隐藏时暂停。
- 2026-08-25 已对原有三个 Dashboard 接口、运行列表和发现记录列表做只读烟测并返回 200。
  新增接口已通过静态/运行时 OpenAPI、单元和契约测试；迁移未应用到共享数据库，因此本文不宣称
  新增持久化接口已在共享环境返回 200。

## 3. 主 Dashboard 应使用的接口

### 3.1 主接口

| 接口 | 权限 | Dashboard 用途 | 关键输入 | 关键输出 |
|---|---|---|---|---|
| GET /api/v1/panorama/overview | 现有 Panorama 读权限 | 岗位总量、技能点、领域、级别、热门技能、技术栈覆盖 | field、level、category、top_n | total_jobs、total_skills、total_fields、total_levels、by_field、by_level、by_category、top_skills |
| GET /api/v1/panorama/jobs | 现有 Panorama 读权限 | 代表岗位表格 | field、level、category、page、page_size | 岗位列表、核心技能、分页 |
| GET /api/v1/dashboard/dynamics | data.read | 来源就绪度、采集运行、发现结果、积压快照、时间趋势 | 必填 from、to；bucket；timezone；可选 source_id、include_maintenance | source_snapshot、runs、records、backlog、buckets |
| GET /api/v1/dashboard/quality-summary | catalog.read | 当前岗位版本的 JD 综合质量 | field、level、job_status、rubric_version | population、evaluation_coverage、overall_score、dimensions |
| GET /api/v1/dashboard/attention-items | data.read 与 catalog.read | 当前待关注事项及严重度概览 | kind、min_severity、source_id、field、level、page、page_size | summary、items、分页 |
| GET /api/v1/dashboard/evaluation-summary | catalog.read | JD、简历、人岗匹配人工真值评测 | 无 | 指标状态、分子/分母、样本量、数据集/运行/模型版本与时间 |
| GET /api/v1/dashboard/role-growth | catalog.read | 标准岗位在等长窗口内的招聘份额变化 | 必填 from、to；可选 field、level；分页 | 基准/当前计数与份额、增长、显著性、来源/公司支持 |
| GET /api/v1/dashboard/cleaning-validation | data.read 与 catalog.read | 清洗、去重、Schema/证据与交叉验证 | 必填 from、to；可选 source_id | 每项 value、分子、分母、状态和定义版本 |
| GET /api/v1/graphs/dashboard | catalog.read | 岗位—领域—技能关系图 | field、level、category、job_limit、edge_limit | nodes、edges、stats、truncated |

GET /api/v1/panorama/skills 保留为技能详情或后续下钻接口。当前首屏已有 overview.top_skills 和技术栈覆盖时，不应再为同一信息重复请求它。

### 3.2 只用于筛选或下钻

| 接口 | 使用条件 | 用途 | 不得误用 |
|---|---|---|---|
| GET /api/v1/data-sources | 需要显示来源名称、来源状态或来源选择器 | source_id 到 name 的映射；来源详情 | 不再用分页列表自己计算全局来源就绪度；全局口径使用 dynamics.source_snapshot |
| GET /api/v1/discovery-runs | 用户打开“最近采集运行” | 运行历史、失败摘要、来源/状态/类型/时间筛选 | 不再由前端聚合分页结果生成趋势 |
| GET /api/v1/discovery-records | 用户打开“最新发现岗位” | 发现记录、来源、运行、状态、关键词和时间筛选 | keyword 只筛选历史发现结果，不是采集配置 |
| GET /api/v1/discovery-runs/{run_id} | 用户打开单次运行详情 | 单次运行的真实落库计数和错误摘要 | 不用于主屏批量请求 |

## 4. 值得展示的内容与推荐图表

### 4.1 首屏保留

现有 WorkspaceOverviewPage 的以下内容继续由 Panorama 接口提供：

- 岗位总量、技能点、覆盖领域、岗位级别；
- 岗位领域分布；
- 岗位级别分布；
- 热门技能点；
- 技术栈覆盖；
- 代表岗位。

### 4.2 “岗位动态监测”区域正式补充

| 优先级 | 展示块 | 推荐表现 | 真实字段 | 说明 |
|---|---|---|---|---|
| P0 | 数据源就绪度 | 指标卡加细进度条 | source_snapshot.collection_ready_count / registered_count、crawl_enabled_count、latest_discovery_at | 显示“可采集来源”，不要写成“接入成功率” |
| P0 | 采集运行概览 | 指标卡 | runs.total、runs.by_status、runs.success_rate、runs.failed_items | success_rate 是 0 到 1，前端格式化为百分比 |
| P0 | 发现与入库产出 | 指标卡 | records.first_discovered_count、records.linked_job_count、records.link_rate、runs.new_jobs_created | 区分“首次发现”“已关联岗位”“运行创建岗位” |
| P0 | 动态趋势 | 共享时间轴的上下双轨图 | buckets.run_count、succeeded、failed、first_discovered_count、new_jobs_created、failed_items | 上轨显示发现/入库，下轨显示运行成功/失败，避免不同量纲共用一个纵轴 |
| P0 | 当前积压 | 堆叠横条或环形图 | backlog.total、backlog.status_counts | backlog 是截至 as_of 的当前快照，不受时间窗限制 |
| P0 | JD 综合质量 | 覆盖率指标加维度横条 | evaluation_coverage、overall_score、dimensions.mean、dimensions.by_severity | 标题必须是“JD 综合质量”，不能写“准确率”“召回率”或“幻觉率” |
| P0 | 待关注事项 | 严重度分段条加 Top 列表 | summary.by_severity、summary.by_kind、items | 它是当前派生事项，不是工单；不能提供确认、忽略、解决按钮 |
| P1 | 最近采集运行 | 紧凑表格或抽屉 | discovery-runs.items | 主屏只给入口，默认不抢占首屏空间 |
| P1 | 最新发现岗位 | 紧凑表格或现有发现记录页跳转 | discovery-records.items | 作为明细，不替代聚合统计 |
| P1 | 来源筛选 | 单选下拉 | data-sources.items 中的 source_id、name | 只有用户确认需要按来源筛选时再加载 |
| P0 | 岗位能力图谱 | 力导向/分群关系图 | graphs/dashboard 的 nodes、edges、stats、truncated | 只画真实投影；截断或投影为空必须提示 |
| P0 | 评测可信度 | 三项指标卡 | evaluation-summary.items | 必须同时展示样本量、分子/分母、模型版本和时间；unavailable 不补数 |
| P1 | 岗位增长 | 排名横条/变化点图 | role-growth.items | 以招聘份额变化为准；样本不足和零基期必须保留语义 |
| P1 | 数据处理质量 | 比率卡 | cleaning-validation 的清洗、抽取和去重指标 | 不展示交叉验证指标；每项独立处理 unavailable；不能统称“清洗准确率” |

建议默认查询 90 天、bucket=week、timezone=Asia/Shanghai。时间范围、时间桶和来源筛选只作用于 dynamics；quality-summary 和 attention-items 是当前快照，界面必须明确标记“截至当前”，不要伪装成同一时间序列。

## 5. 必须遵守的接口口径

### 5.1 Dynamics

- from 为包含边界，to 为不包含边界，即 [from, to)。
- 时间窗最长 366 天，最多 366 个补零时间桶。
- timezone 必须是 IANA 时区；bucket.start 和 bucket.end 返回 UTC，但分桶按请求时区完成。
- 默认排除 probe 和 reprofile；只有明确展示维护运行时才设置 include_maintenance=true。
- Run 按 created_at 进入窗口；Record 按 first_discovered_at 进入窗口。
- backlog 与 source_snapshot 是截至 as_of 的快照，不受 from/to 限制。
- bucket.complete=false 时，图表应将该桶标为“进行中”或使用弱化样式。

### 5.2 Quality

- population_definition 是当前已发布 Panorama 岗位版本。
- overall_score 只包含 scored；维度均值按各自非空且未过期分数计算，分母可能不同。
- missing_evaluation、partial、not_assessed、expired 必须独立展示或在说明中保留，不能都折算为 0 分。
- 这是质量规则评分，不是带人工真值集的模型准确性评测。

### 5.3 Attention

- 同时需要 data.read 和 catalog.read。
- 固定按 severity 降序、observed_at 降序、item_id 升序。
- item_id 是派生稳定 ID，但接口没有工单状态、确认、忽略或解决动作。
- summary 是当前筛选条件下的全量汇总；items 是当前页，不要从当前页重新计算 summary。

### 5.4 Run 与 Record 下钻

- discovery-runs 按 created_at 降序、run_id 降序稳定分页。
- discovery-records 按 first_discovered_at 降序、candidate_id 降序稳定分页。
- 两类时间筛选均采用 [from, to)，RFC 3339 时间必须带时区偏移。
- 当前 discovery-records 前端适配器落后于最新契约：缺少 source_id、discovery_run_id、import_task_id 字段，以及 discovery_run_id、first_discovered_from、first_discovered_to 参数。只有实现下钻时才更新该文件。

### 5.5 Evaluation、Growth、Cleaning 与 Graph

- Evaluation 只读取已注册人工期望和既有实际输出的确定性评测；`certified` 仅表示运行通过其版本化阈值。
- Role Growth 的 `delta_pp` 是 0..1 份额差；基准份额为 0 时 `growth_rate=null`，不能显示无穷大。
- 两个增长窗口总体样本都至少为 30 才计算显著性；不显著的变化归为 stable。
- Cleaning 每个指标都返回分子/分母；分母为 0 时 `value=null/status=unavailable`。
- 指定单来源时跨来源指标通常不可用，不应回退到全局值。
- Graph 受 job_limit/edge_limit 约束；`truncated=true` 时必须提示，且 Neo4j 投影可能短暂落后于 PostgreSQL。
- 完整定义以 `docs/api/dashboard-backend-support.md` 为准。

## 6. 前端实现边界

- 所有请求继续经过 frontend/src/api/client.ts；不要新建第二套 fetch、Cookie、Workspace Header 或错误 envelope 处理。
- 图表首选现有 CSS 与原生 SVG，不新增图表依赖，因此不修改 package.json、锁文件。
- 每个聚合接口必须有独立 loading、error、empty 状态；任一接口无权限或报错时，不得让其它面板一起失败。
- Dashboard 与岗位动态页只读。不得触发采集、探测、重跑、导入审核或任何远程写入。
- **允许改动全局导航、`/app` 路由与 `WorkspaceRoute`**：本轮任务明确要求「岗位动态」独立成页。
  这条取代了旧版“不改变全局 Shell、左侧导航和 /app 路由”的限制。
- 新增 `WorkspaceSection` 必须在同一个 PR 内改完全部改点，不得分两步：
  `navigationConfig.ts` 的联合类型 / labels / groups / 导航条目 status 与 badge、
  `workspaceLocation.ts` 的 `legacyWorkspaceSections` / `getWorkspaceRoute` 分支 / `getWorkspaceHref` / `getWorkspaceRouteHref`、
  `recentNavigation.ts` 的 `workspaceSections` Set、`WorkbenchRoute.tsx` 的 lazy import 与 switch 分支。
  原因：`RecentNavigationPanel.tsx` 读 `navigationItemBySection[entry.section]` 时不判空，
  而该面板渲染在 `AppErrorBoundary` 之外，半成品状态会让整个 Shell 在“最近访问”里崩溃。
- `renderWorkspaceContent()` 的 switch 必须补穷尽检查（`assertNever`）：
  `frontend/tsconfig.app.json` 未开启 `strict` 与 `noImplicitReturns`，漏一个 case 的表现是
  “路由能进、导航高亮正确、主内容区空白、构建通过、测试全绿”。
- 页面级筛选状态一律进 `WorkspaceRoute`，**不使用 `useSearchParams`**：
  `WorkbenchRoute.tsx` 每次路由变化都会 `replaceState` 重写地址栏，
  未被 `getWorkspaceRouteHref` 复现的查询参数会被静默抹掉。
- 新增路由参数必须按白名单校验，未知值走 `notFound()`，与 `getDevelopmentPlanView` 的既有做法一致。
- 概览页 → 深度页的筛选状态单向传递；深度页不回写概览（概览的 `category` 在动态页没有对应物，双向同步会引入一致性问题）。
- 跨页跳转统一走 `onNavigate`，其签名从 `(section: WorkspaceSection)` 扩为 `(route: WorkspaceRoute)`，
  以便携带 `resource_id`、`sourceId`、时间窗等下钻参数。

## 7. 唯一文件白名单

### 7.1 核心白名单：正式开发默认只读这些

仓库规则与任务约束：

- AGENTS.md
- CONTRIBUTING.md
- .agents/skills/develop-artifex/SKILL.md
- .agents/skills/develop-artifex/references/contracts.md
- docs/research/dashboard-dynamic-collection-scope.md

设计与现有页面：

- frontend/DESIGN_SYSTEM.md
- docs/UI_MIGRATION_TRACKER.md，仅以第 0 节 V2 当前基线为视觉依据，不读取历史 V1 截图作为实现输入
- frontend/src/features/workspace-overview/WorkspaceOverviewPage.tsx
- frontend/src/features/workspace-overview/WorkspaceOverviewPage.css
- frontend/src/features/workspace-overview/WorkspaceOverviewPage.test.tsx
- frontend/src/features/workspace-overview/api.ts
- frontend/src/api/client.ts
- frontend/src/api/featureApis.test.ts

正式契约与确定性示例：

- contracts/api/openapi.yaml，仅读取以下 paths 与其引用的 components：
  - /panorama/overview
  - /panorama/jobs
  - /panorama/skills
  - /dashboard/dynamics
  - /dashboard/quality-summary
  - /dashboard/attention-items
  - /dashboard/evaluation-summary
  - /dashboard/role-growth
  - /dashboard/cleaning-validation
  - /graphs/dashboard
  - DashboardDynamicsResponse
  - DashboardQualitySummaryResponse
  - DashboardAttentionItemListResponse
  - DashboardEvaluationSummaryResponse
  - DashboardRoleGrowthResponse
  - DashboardCleaningValidationResponse
  - DashboardGraphResponse
  - PanoramaOverviewResponse
  - PanoramaJobListResponse
  - PanoramaSkillListResponse
- contracts/api/examples/dashboard-dynamics.json
- contracts/api/examples/dashboard-quality-summary.json
- contracts/api/examples/dashboard-attention-items.json
- contracts/api/examples/dashboard-evaluation-summary.json
- contracts/api/examples/dashboard-role-growth.json
- contracts/api/examples/dashboard-cleaning-validation.json
- contracts/api/examples/dashboard-graph.json
- docs/api/dashboard-backend-support.md

本轮（岗位动态独立成页）额外纳入核心白名单，可读可改：

- docs/research/job-dynamics-delivery-plan.md（权威计划）
- frontend/src/features/dashboard-panorama/ 全部文件
- frontend/src/features/discovery-records/ 全部文件
- frontend/src/components/navigation/ 全部文件
- frontend/src/routes/WorkbenchRoute.tsx
- frontend/src/components/shell/AppErrorBoundary.tsx（只读，用于确认边界范围）
- frontend/tsconfig.app.json（只读，用于确认 strict 未开启）

计划新增后即进入核心白名单：

- frontend/src/components/data-display/*（从 DashboardPanoramaPage 抽出的公共展示组件与新增 TimeSeriesChart）
- frontend/src/features/job-dynamics/*（新页：Page、api、types、css、测试）

### 7.2 条件白名单：只有对应功能启用时才读

新增文件或结束验证：

- .agents/skills/develop-artifex/references/project-structure.md，仅在新增上述前端文件前读取
- .agents/skills/develop-artifex/references/verification-and-git.md，仅在最终验证或 Git 操作前读取

来源名称与来源筛选：

- frontend/src/features/data-sources/api.ts
- contracts/api/examples/data-source-list.json
- contracts/api/openapi.yaml 中 /data-sources、DataSource、DataSourceListResponse

运行与发现记录下钻：

- frontend/src/features/discovery-records/api.ts
- contracts/api/examples/discovery-run-list.json
- contracts/api/examples/discovery-record-list.json
- contracts/api/openapi.yaml 中 /discovery-runs、/discovery-runs/{run_id}、/discovery-records、DiscoveryRunRecordRead、DiscoveryRunRecordPage、DiscoveryRecord、DiscoveryRecordPage

只有正式契约与真实响应不一致时，才允许只读以下后端运行事实：

- backend/src/artifex/api/routers/dashboard.py
- backend/src/artifex/api/schemas/dashboard.py
- backend/src/artifex/dashboard/schema.py
- backend/src/artifex/api/routers/graphs.py
- backend/src/artifex/api/schemas/graph.py
- backend/src/artifex/api/routers/source_discovery.py
- backend/src/artifex/api/schemas/source_discovery.py
- backend/src/artifex/api/routers/data_sources.py
- backend/src/artifex/api/schemas/data_source.py
- backend/tests/unit/test_dashboard.py
- backend/tests/unit/test_discovery_records.py
- backend/tests/unit/test_contracts.py

运行配置：

- frontend/.env.example，仅检查变量名称；不得读取、打印或复制 frontend/.env.local
- backend/.env.example，仅在需要自造本地 .env 起真实后端时读取

只有执行第 4 期（后端补齐）时才读写以下后端文件：

- backend/src/artifex/api/routers/dashboard.py
- backend/src/artifex/api/schemas/dashboard.py
- backend/src/artifex/dashboard/schema.py
- backend/src/artifex/dashboard/service.py
- backend/src/artifex/dashboard/cache.py
- backend/src/artifex/storage/postgres/dashboard.py
- backend/src/artifex/models/raw_job_posting.py、job_candidate.py（只读，确认列与索引）
- backend/tests/unit/test_dashboard.py、test_contracts.py
- contracts/api/openapi.yaml、contracts/api/examples/dashboard-*.json
- database 迁移目录，仅为新增索引追加迁移

### 7.3 允许修改或创建的文件

按四期分别授权。每期只在本期范围内写入。

**第 0 期（本节所在文档）**

- docs/research/dashboard-dynamic-collection-scope.md
- docs/research/job-dynamics-delivery-plan.md

**第 1 期 · 修口径（零后端）**

- frontend/src/features/dashboard-panorama/types.ts
- frontend/src/features/dashboard-panorama/DashboardPanoramaPage.tsx
- frontend/src/features/dashboard-panorama/DashboardPanoramaPage.css
- frontend/src/features/dashboard-panorama/DashboardPanoramaPage.test.tsx

**第 2 期 · 建页（零后端）**

- 允许创建：frontend/src/components/data-display/*
- 允许创建：frontend/src/features/job-dynamics/*
- 允许修改：frontend/src/components/navigation/navigationConfig.ts
- 允许修改：frontend/src/components/navigation/workspaceLocation.ts
- 允许修改：frontend/src/components/navigation/workspaceLocation.test.ts
- 允许修改：frontend/src/components/navigation/recentNavigation.ts
- 允许修改：frontend/src/components/navigation/navigationPermissions.test.ts
- 允许修改：frontend/src/components/navigation/RecentNavigationPanel.tsx（补判空）
- 允许修改：frontend/src/routes/WorkbenchRoute.tsx
- 允许修改：frontend/src/features/dashboard-panorama/*（移出区块、换入口卡）
- 允许修改：所有实现 `onNavigate` 的调用方（签名扩展的连带改动）

**第 3 期 · 运维口径归位（零后端）**

- 允许修改：frontend/src/features/discovery-records/*
- 允许修改：frontend/src/features/dashboard-panorama/*
- 允许删除：frontend/src/features/workspace-overview/WorkspaceOverviewPage.tsx / .css / .test.tsx
- **必须保留或迁移**：frontend/src/features/workspace-overview/api.ts
  （被 dashboard-panorama/api.ts 与 api/featureApis.test.ts 引用；删除前须改完全部 import）
- 允许修改：frontend/src/api/featureApis.test.ts

**第 4 期 · 后端补齐（需后端）**

- backend/src/artifex/api/routers/dashboard.py
- backend/src/artifex/api/schemas/dashboard.py
- backend/src/artifex/dashboard/schema.py、service.py、cache.py
- backend/src/artifex/storage/postgres/dashboard.py
- database 迁移目录（仅新增索引 / 表达式索引）
- contracts/api/openapi.yaml、contracts/api/examples/dashboard-*.json
- backend/tests/unit/test_dashboard.py、test_contracts.py
- 对应的前端跟进文件（job-dynamics 页）

其余文件只读。任何超出上述范围的写入，必须先回来更新本节。

## 8. 明确排除

即使在四期扩展后，以下仍然不读取、不修改：

- backend 的 agent、matching、resume、extraction、cleaning、ingestion 子系统；
- workers、outbox、Neo4j、Qdrant、LLM、Label Studio 的运行时行为改造；
- frontend/mocks（不作为真实联调依据；`npm run dev:mock` 无法验证字段名，禁止用它做第 1 期验收）；
- package.json、锁文件、node_modules、构建产物、output；
- frontend/.env.local、backend/.env 及任何密钥文件；
- 与岗位动态无关的 feature 目录（agent、resume、matching、skills、fields 等）；
- 历史设计截图与已下线的 V1 源码。

不得使用以下写接口来“丰富”页面数据：创建/更新/归档数据源、probe、start discovery、reprofile、导入审核、重跑或其他 POST/PUT/PATCH/DELETE。

第 4 期新增后端接口时的硬约束：

- 不新增薪资相关列或抽取逻辑（模型层根本没有该列，属独立工程，不在本次范围）；
- 不对自由文本 `company` 直接做分组统计（未规范化、无索引）；
- 新增按时间过滤的接口必须同时提供可用索引（表达式索引或物化列），不得留下确定的全表扫描。

## 9. 允许扩展白名单的触发条件

只有以下情况可以扩展，并且必须先更新本文件：

1. OpenAPI 示例与真实 GET 响应发生可复现的不一致；
2. 用户明确要求新增路由、图表依赖或新的 Dashboard 功能；
3. 现有 TypeScript 编译错误明确指向白名单外的直接依赖；
4. 用户明确授权补充后端接口或字段；
5. 当前接口返回 404、403 或契约错误，且已排除查询参数与权限问题。

已触发并已记录的扩展：

| 日期 | 触发条件 | 扩展内容 | 是否只读 | 能否移回排除范围 |
|---|---|---|---|---|
| 2026-08-29 | 条件 2：用户要求「岗位动态」独立成页并完成四期 | 全局导航、/app 路由、WorkspaceRoute、features/job-dynamics、features/discovery-records、features/dashboard-panorama、components/data-display | 否，可写 | 否，成为长期范围 |
| 2026-08-29 | 条件 4：用户要求完成第 4 期后端补齐 | backend dashboard 子系统、contracts/api、database 索引迁移 | 否，可写 | 第 4 期结束后可移回只读 |
| 2026-08-29 | 条件 1：`DashboardRoleGrowthItem` 前端类型与后端实际键名不一致（契约示例含真实条目，前端却按猜测键名渲染，7 列中 4 列恒为 `—`） | 允许改 dashboard-panorama/types.ts 与渲染层 | 否，可写 | 是 |

扩展记录至少写明：文件路径、为什么必须读、是否只读、读完是否可移回排除范围。

## 10. 完成标准

- 主屏只使用真实 GET 接口，不使用静态业务数据冒充后端结果；
- Panorama、Dynamics、Quality、Attention 独立加载和独立失败；
- 时间范围、时区、来源筛选与接口参数一致；
- 快照与时间窗指标的文案不混淆；
- JD 综合质量不被命名为模型准确率；
- 待关注事项不被伪装成可处理工单；
- 页面、API 适配器和关键交互测试通过；
- 浏览器只读联调通过，不触发远程写入；
- 本轮结束时核对 backend、database、contracts 没有因 Dashboard 前端开发产生新增差异；
- 若读取范围曾扩展，先更新本清单再交付。

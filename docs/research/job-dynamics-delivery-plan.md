# 「岗位动态」独立成页：四期交付方案

> **状态：已作废（2026-08-30）。** 产品决定把「岗位动态」整块下线：页面、导航、路由、
> `features/job-dynamics/` 与它独占的 `/dashboard/posting-trend`、`/dashboard/role-growth-by-source`
> 前端消费方全部删除，后端路由保留但在 `frontend/src/api/openapiContract.test.ts` 的
> `unwiredEndpoints` 里签了字。本文件只作为当初为什么这么做的历史记录保留，**不要照着它施工**。
> 下面的原文按交付当时的状态保留，未逐句回改。
>
> 原状态：**四期已交付**（2026-08-29）。本文件是该任务的唯一权威计划；交付结果与计划的
> 出入见文末「交付记录」，那一节里的事实以代码为准，与上文冲突时以交付记录为准。
> 生成日期：2026-08-29（Asia/Shanghai）。
> 决策基线：`main` @ `f2bb596`，工作树含大量未提交改动（见「环境与基线」）。
> 关联文件：`docs/research/dashboard-dynamic-collection-scope.md`（现行范围文档，第 0 期必须先改它）。

---

## 0. 原始诉求（上游窗口的提示词，原文保留）

> 我想把岗位动态集成在 dashboard 里面就是工作区概览里面，或者是说把岗位动态完全丰富一下足以独立支撑整个界面，好好思考一下与其他板块界面的交互关系，独立出去也行。你觉得哪个好，拟定一个方案

> 把四期所有工作做完，按照拆分开的方式

「拆分开的方式」= 本文第 3 节的目标形态：市场口径独立成页，运维口径下沉到发现记录页，概览只留摘要与入口。

---

## 1. 结论

**独立成页，但执行顺序是「先修口径 → 再拆页面 → 后建新页 → 最后补后端」。**

不能直接建页。理由见第 2 节的三个已核实事实：新页最该接手的那块面板今天是坏的，而「跨招聘网站」这个承诺在后端补齐之前根本兑现不了。先把坏的搬到新页，等于换个地方继续坏。

---

## 2. 已核实的事实（全部经过代码验证，不是推测）

### 2.1 `岗位增长排行` 面板对着真实后端会渲染出 4 列空值

后端 `DashboardRoleGrowthItem` 是 `_StrictDashboardModel`（禁止额外字段），实际字段名：

```
job_id, job_name, field, level,
baseline_count, current_count, baseline_share, current_share,
delta_pp, growth_rate, trend,
change_p_value, change_significant,
support_source_count, support_company_count
```
出处：`backend/src/artifex/api/schemas/dashboard.py:278-292`
契约示例（含一条真实数据，非空）：`contracts/api/examples/dashboard-role-growth.json`

前端类型声明的却是另一套猜出来的键名：

```
role_key, name, field_name, share_delta,
source_count, company_count, significant
```
出处：`frontend/src/features/dashboard-panorama/types.ts:250-266`

渲染层照猜的键名读：`frontend/src/features/dashboard-panorama/DashboardPanoramaPage.tsx:1908-1946`

**后果**（7 列表格）：

| 列 | 前端读的键 | 后端实际键 | 结果 |
|---|---|---|---|
| 岗位 | `name ?? role_key` | `job_name` | **`—`** |
| 副标题领域 | `field_name ?? field` | `field` | 正常（fallback 命中） |
| 状态 | `trend` | `trend` | 正常 |
| 本期/基期 | `current_count`/`baseline_count` | 同名 | 正常 |
| 增长率 | `growth_rate` | 同名 | 正常 |
| 份额变化 | `share_delta` | `delta_pp` | **`—`** |
| 来源/公司 | `source_count`/`company_count` | `support_source_count`/`support_company_count` | **`— / —`** |
| 显著性 | `significant` | `change_significant` | **`—`** |

`types.ts:243-249` 那段注释「契约示例与本地真实服务当前都返回 `items: []`，无法从证据判断具体键名」是**错的**——契约示例里有完整的一条。修的时候连注释一起删掉。

同时前端还漏用了 `job_id`（可用于跳岗位库深链）和 `change_p_value`。

### 2.2 后端不支撑「跨招聘网站的市场需求」，只支撑「采集流水线运维」

- 全仓 `date_trunc` 只出现两处：`backend/src/artifex/storage/postgres/dashboard.py:155` 与 `:233`，分别打在 `crawl_runs` 和 `job_candidates` 两张**运维表**上。除 dynamics 外后端没有任何时间序列查询。
- `/dashboard/dynamics` 的 8 个桶字段里 6 个是纯调度密度（`run_count`/`succeeded`/`failed`/`failed_items`/`new_jobs_created`/`items_discovered`）；只有 `new_candidates` 与 `first_discovered_count` 勉强算市场代理，且时间轴锚点是 `CrawlRun.created_at` 与 `JobCandidate.first_discovered_at`——都是「我们何时抓到」。
- `/dashboard/role-growth` 是唯一带市场语义的接口，但：
  - 算的是**份额漂移**（`current_share` 分母是同筛选下全体去重帖数），不是绝对量；抓取覆盖翻倍时 share 不变（这是刻意设计，避免流水线吞吐伪装成需求增长）。
  - **没有 source 分组**，只有 `support_source_count` 一个计数器。
  - `event_time = coalesce(published_at, collected_at)`（`storage/postgres/dashboard.py:961-964`），站点不给发布时间就退化成我们的调度表，且没有任何接口暴露 `published_at` 覆盖率。
  - 显著性是标准双比例 z 检验 + `p<0.05`（`dashboard/schema.py:1354-1376`），**无多重比较校正**；一次返回上百个岗位时假阳性是结构性的。
  - 分页在 Python 里对全量结果切片（`schema.py:1232-1235`），DB 侧没有 LIMIT。
- 模型层：`published_at`/`source_id`/`company`/`location` 都有列，**薪资完全不存在**（全 `backend/src` 无薪资列）。`company` 是无索引无规范化的自由文本（`models/raw_job_posting.py:43`）。
- 按来源分组**技术上可算**：`_role_growth_base_query` 的 SELECT 里已带 `source_id` 和 `company`（`storage/postgres/dashboard.py:971-972`），只是 GROUP BY 没用（`:1102-1107`）；`raw_job_postings` 上甚至已有复合索引 `ix_raw_job_postings_workspace_published_source`。但去重键是 `canonical_raw_posting_id`，直接按 source 分组会系统性偏向被选作 canonical 的站点——**必须先重定口径**。
- 一个零新增字段的高价值闲置项：`JobSourceBinding.last_observed_in_listing_at`（`models/source_discovery.py:484-486`）和 `JobDiscoveryOccurrence.observed_at`（`:605`，已有索引）在持续写入「岗位仍在架」的观测时间，**没有任何接口读它们**。

### 2.3 概览页已到极限，且口径披露机制是死代码

- `frontend/src/features/dashboard-panorama/DashboardPanoramaPage.tsx` 共 2208 行，CSS 1239 行 / 110 个 BEM 类。
- 首屏无交互即发起 **10 个并发 GET**（9 个端点，`/panorama/overview` 打两次：一次不带 scope 取 facets，一次带 scope）。编排在 `:1020-1101`，零懒加载、零 tab、零 IntersectionObserver。
- 唯一的 `<details>`（`:1790`）只是视觉折叠，90 天窗口时 90 行 × 7 列的表已渲染进 DOM。
- **`Panel.source` 是死代码**：`PanelProps` 把 `source` 声明成必填并注释「数据来源与口径，图表和指标都必须标出来」（`:476-479`），9 个调用点全传了，但函数体 `:493-501` 根本没解构它，`panel-head` 里只渲染 `h2` + `meta`。全页唯一的口径披露通道输出为零。
- masthead 无条件打印全局「统计窗口 最近 N 天」+「时区 Asia/Shanghai」（`:1246-1253`），但 10 个数据源里 6 个（overview / graph / jobs / quality / attention / evaluation）根本不带 `from`/`to`；时区文案是前端常量，服务端 `dynamics.scope.timezone` 从未被读回来对账。
- **筛选影响面矩阵**（`:1020-1090`）：
  | 数据源 | field | level | category | 时间窗 |
  |---|---|---|---|---|
  | facets | — | — | — | — |
  | overview / graph / jobs | ✓ | ✓ | ✓ | — |
  | dynamics / cleaning | — | — | — | ✓ |
  | quality / attention | ✓ | ✓ | — | — |
  | role-growth | ✓ | ✓ | — | ✓ |
  | evaluation | — | — | — | — |
- **静默丢数据**：只要 `scope.field` 或 `scope.level` 非空，前端就把它们传给 attention-items（`:1053-1064`），而后端 `backend/src/artifex/dashboard/service.py:180-216` 明确对 `source_health`/`discovery_run_failure`/`import_review`/`candidate_failure` 四类做 `and not has_job_dimension_filter` 跳过——7 类只剩 3 类，页面零提示，用户会误以为「筛了个领域，运维告警就少了」。
- `dynamics.scope` 的 7 个字段（`from`/`to`/`bucket`/`timezone`/`source_id`/`include_maintenance`/`included_run_types`）**整块从未被读过**。`include_maintenance` 在 `api.ts` 里写死 `false`，界面从不说明「已排除维护类运行」。

### 2.4 新增 section 的真实代价：4 处编译器强制 + 6 处静默 + 1 个崩溃地雷

**编译器强制**（`Record<WorkspaceSection, …>`，缺 key 则 `tsc -b` 报错）：
1. `frontend/src/components/navigation/navigationConfig.ts:9-25` — `WorkspaceSection` 联合类型
2. `navigationConfig.ts:57-74` — `workspaceSectionLabels`
3. `navigationConfig.ts:76-93` — `workspaceSectionGroups`
4. `frontend/src/components/navigation/workspaceLocation.ts:275-292` — `getWorkspaceHref` 的 `hrefs`

**编译器不管（漏了静默出错）**：
5. `navigationConfig.ts:158-165` — 现有 `job-dynamics` 条目从 `status:'planned'` 改 `'available'`、补 `section:'job-dynamics'`、去掉 `badge:'待接入'`
6. `workspaceLocation.ts:30-47` — `legacyWorkspaceSections` Set（漏了则 `/app?section=job-dynamics` 静默回落 dashboard）
7. `workspaceLocation.ts:70-269` — `getWorkspaceRoute` 加 segments 分支（漏了则 `/app/insights/job-dynamics` 落到 `:269` 的 `notFound()`，刷新即丢页面）
8. `workspaceLocation.ts:297-354` — `getWorkspaceRouteHref` + 导出一个 `getJobDynamicsHref()`
9. `frontend/src/components/navigation/recentNavigation.ts:34-51` — `workspaceSections` Set（漏了则最近访问记录被静默过滤）
10. `frontend/src/routes/WorkbenchRoute.tsx:38-59` 加 lazy import + `:284-581` 的 `switch (route.section)` 加 case

**崩溃地雷（必须同一个 PR 改完，不能拆）**：
`frontend/src/components/navigation/RecentNavigationPanel.tsx:250-274` 读 `navigationItemBySection[entry.section]` 后**没有任何判空**就访问 `item.icon`/`item.label`/`item.description`；而 `navigationItemBySection`（`navigationConfig.ts:299-308`）只收 `status === 'available' && section !== undefined` 的条目，外层是 `as Record<…>` 断言。
该面板挂在 `WorkbenchRoute.tsx:666-677`，**位于 `AppErrorBoundary` 之外**（边界只包 `:701-704` 的主内容区）——所以如果分两步走（先加联合类型与 Set、条目仍留 `planned`），任何访问过该页的浏览器一打开「最近访问」就崩掉整个 shell。

**另一个静默坑**：`WorkbenchRoute.tsx:284-581` 的 `renderWorkspaceContent()` 没有 `default:` 分支、没有 `assertNever`，而 `frontend/tsconfig.app.json` **没开 `strict` 也没开 `noImplicitReturns`**。漏一个 case 的表现是「路由能进、导航高亮正确、主内容区完全空白、构建通过、测试全绿」。开工时顺手在 switch 末尾加穷尽检查。

### 2.5 相邻页面的边界与跳转机制

| 页面 | 展示对象 | 接口 | 有无时间趋势 |
|---|---|---|---|
| discovery-records | 采集**运行**（卡片平铺） | `GET /discovery-runs` | 无 |
| data-sources | 来源**配置与健康度** | `GET /data-sources` | 无（只有 `last_discovery_at` 一行文案） |
| imports | 导入**批次** | `GET /imports` | 无 |
| jobs | 岗位**实体** | `GET /jobs` | 无 |
| graphs | 结构**投影** | `GET /graphs/*` | 无 |
| extraction-runs | 单岗位 **LLM 抽取运行** | `GET /extraction-runs` | 无 |

- 跳转主干：`onNavigate(section)` → `WorkbenchRoute.selectSection` → `commitRoute(WorkspaceRoute)`（`WorkbenchRoute.tsx:218-256`）。**`onNavigate` 签名只收 `section`，带不了任何参数**——这是当前跳转体系最大的限制。
- `ATTENTION_SECTIONS`（`DashboardPanoramaPage.tsx:136-143`）是 7 条 `kind → section` 硬映射。消费点 `attentionAction`（`:1205-1236`）里**只有 `import_review` 一支用了 `item.resource_id`**，其余六类的 ID 全部丢弃，用户落到列表页首屏还得自己再搜一遍。
- `discovery-records` 是全站唯一既无入参也无出参的孤岛页（`WorkbenchRoute` 渲染它时不传任何 props）。
- `GET /discovery-records`（候选记录级）在 `frontend/src/features/discovery-records/api.ts` 里已导出 `getDiscoveryRecords`，但**除测试外全前端无人调用**——这一层目前没有 UI 落点。
- 旧页 `WorkspaceOverviewPage.tsx` 的「岗位动态监测」区块曾是纯占位：`<fieldset disabled>` 里三个写死 `value='待配置'` 的控件（招聘网站 / 岗位关键词 / 采集周期），一次请求都不发。**它承诺的三个筛选就是新页真正该实现的产品意图**。该占位已删除，概览页现在只保留指向 `/app/insights/job-dynamics` 的真实入口。
- `workspace-overview` 目录：`WorkspaceOverviewPage.tsx`（631 行）/ `.css`（21KB）/ `.test.tsx` 三件可删（全仓零引用）；**`api.ts` 必须保留**——被 `dashboard-panorama/api.ts:16` re-export，还有 `featureApis.test.ts:49` 依赖。

### 2.6 缓存与查询代价

- `DashboardCache`：APP scope 单例、纯进程内、TTL 300s、上限 512 条 LRU、**无任何 env 配置项**，多 worker 各自一份（`backend/src/artifex/dashboard/cache.py:19-20,74-88`）。
- 失效按表名映射：role-growth 三个块挂在 `jobs`/`job_versions`/`raw_job_postings`/`cleaned_job_postings`/`job_version_sources` **五张会被采集 worker 频繁写入的表**上（`cache.py:221-238,295-306`）——活跃采集时 TTL 形同虚设。
- 条目占用：一次 dynamics 请求占 5 条，role-growth 占 3 条且 key 含 `page`/`page_size`。512 条上限下做「N 来源 × 多窗口 × 多分页」必然 LRU 抖动。
- 已知全表扫/不可索引点：`backlog_status_counts` 无时间过滤走全表 GROUP BY（`storage/postgres/dashboard.py:290-301`）；`job_candidates` 缺 `(workspace_id, first_discovered_at)` 索引；role-growth 的时间过滤用表达式 `coalesce(...)` 完全不可索引；`role_growth_totals` 与 `role_growth_population_rows` 各自重建同一个五表 DISTINCT 子查询并各跑一遍（`service.py:335-356`）。
- 窗口上限：dynamics ≤366 天且 ≤366 桶（双限）；role-growth ≤366 天，但因 baseline 是等长前置窗口，SQL 实际跨度 2×，最长 732 天。

---

## 3. 目标形态

按**口径**切三层，不是按「集成还是独立」二选一。

### 3.1 口径定义（这是全案的地基）

| 口径 | 回答什么问题 | 归属 |
|---|---|---|
| **市场 M** | 外部招聘市场在发生什么：哪些岗位在涨、哪些在退、哪些站在发 | 新页「岗位动态」 |
| **运维 O** | 我们的采集管线自己好不好：成功率、去重命中、失败条目、积压 | 「发现岗位记录」页（改名「采集运行状况」） |
| **质量 Q** | 我们产出的数据可不可信：JD 质量、清洗验证、真实评测 | 概览保留（本次不动） |

### 3.2 最终归属表

| 归属 | 区块 | 接口与字段 |
|---|---|---|
| **岗位动态**<br>`/app/insights/job-dynamics` | 口径披露条 | `dynamics.scope` 全 7 字段（今天一个都没读） |
| | 筛选：窗口 / 来源 / 领域 / 级别 | `GET /data-sources`（来源名）；facets 来自 `/panorama/overview?top_n=1` |
| | 岗位到达量趋势（上下双轨） | `dynamics.buckets[]`：上轨 `first_discovered_count`/`new_candidates`/`new_jobs_created`，下轨 `run_count`/`succeeded`/`failed`；`start`/`end`/`complete` |
| | 岗位增长排行（全表分页） | `GET /dashboard/role-growth`，**用 2.1 的真实字段名**，放开写死的 `page_size=6` |
| | 本期新出现 / 退潮 | 同上，按 `trend` 切面（零额外请求） |
| | 跨站岗位明细流 | `GET /discovery-records?source_id=&first_discovered_from=&first_discovered_to=&keyword=` |
| | 按来源对比 **【需后端】** | 第 4 期 `role-growth?group_by=source` |
| **发现岗位记录**<br>改名「采集运行状况」 | 采集与去重漏斗 | `dynamics.runs.{items_discovered,known_items,new_candidates,new_jobs_created,failed_items}` |
| | 采集运行状态 | `dynamics.runs.by_status` |
| | 首次发现记录去向 | `dynamics.records.{status_counts,link_rate}` |
| | 数据源采集覆盖 | `dynamics.source_snapshot.*` |
| | 候选记录积压 | `dynamics.backlog.{total,status_counts}` |
| | 运行列表（原有） | `GET /discovery-runs` |
| **工作区概览** | 三行口径摘要 + 入口 | 各接口 `page_size=1` / 只取汇总字段 |
| | 待关注事项、图谱、评测、质量、清洗、代表岗位 | 保留不动 |

### 3.3 交互关系（跳转矩阵）

| 从 | 触发 | 到 | 携带 |
|---|---|---|---|
| 概览 | 摘要行「市场」 | 岗位动态 | 窗口 + field/level |
| 概览 | 摘要行「运维」 | 发现岗位记录 | 窗口 |
| 概览 | 待关注事项 ×7 | 各列表页 | **`resource_id`（第 2 期修）** |
| 岗位动态 | 点时间桶 / 运行 | 发现岗位记录 | `sourceId` + `from`/`to` |
| 岗位动态 | 点排行榜岗位名 | 岗位库 | `job_id`（后端已返回，前端今天没用） |
| 岗位动态 | 点来源健康度 | 数据源 | `sourceId` |
| 发现岗位记录 | 待人工确认 / 导入失败 | 导入运行 | `importTaskId`（深链已存在） |

**筛选状态单向传递**：概览 → 深度页带过去；深度页改了**不回写**概览。双向同步会引入更难的一致性问题（概览的 `category` 在动态页没有对应物）。

---

## 4. 四期任务清单

### 第 0 期 · 解锁范围（非编码，需负责人确认）

现行 `docs/research/dashboard-dynamic-collection-scope.md` 挡路：
- §6（第 147 行）写死「不改变全局 Shell、左侧导航和 /app 路由」
- §7.3（第 250-268 行）可写白名单只含已下线的 `workspace-overview/` 目录 + `api/featureApis.test.ts`
- §8（第 271-282 行）明确排除「其他 feature 目录」
- §9 触发条件 2：「用户明确要求新增路由」——**必须先更新该文档再动手**

**动作**：改写 §6/§7.3/§8/§9，把本文件列为新的权威计划，把导航、路由、`features/job-dynamics/`、`features/discovery-records/`、`features/dashboard-panorama/` 纳入可写范围。同时修正 §6 第 6 行那句已失效的表述——「目标页面：现有 /app 对应的 WorkspaceOverviewPage」早已不成立，路由挂的是 `DashboardPanoramaPage`。

**验收**：文档第 1 节的读取协议与第 7 节白名单与本文件一致，无矛盾。

---

### 第 1 期 · 修口径（零后端，不动导航，可独立上线）

**这一期最重要的产出是「知道 role-growth 在真实环境到底有没有数据」——后面三期全部依赖这个答案。**

1. **修 role-growth 字段错配**
   - `frontend/src/features/dashboard-panorama/types.ts:243-266`：按 `backend/src/artifex/api/schemas/dashboard.py:278-292` 重写 `DashboardRoleGrowthItem`，全部改成必填（后端是 `_StrictDashboardModel`，字段一定在），删掉那段说「无法判断键名」的错误注释，补上 `job_id`、`change_p_value`。
   - `DashboardPanoramaPage.tsx:1908-1946`：`name→job_name`、`share_delta→delta_pp`、`source_count→support_source_count`、`company_count→support_company_count`、`significant→change_significant`；`shareDeltaLabel`（`:988-997`）与 key（`:1907`）同步改。
   - 顺手把岗位名做成跳岗位库的按钮（`job_id` 已有）。
2. **复活 `Panel.source`**：`DashboardPanoramaPage.tsx:493-501` 解构并渲染 `source`，放在 `panel-head` 里作为次级说明。CSS 加一个 `insight-board__panel-source` 类。
3. **修 attention 静默丢数据**：`DashboardPanoramaPage.tsx:1053-1064` 传了 `field`/`level` 时，在 Panel 里显示提示——「已按领域/级别筛选，数据源健康、采集运行失败、导入待审核、候选失败四类不参与筛选统计」。对照 `backend/src/artifex/dashboard/service.py:180-216`。
4. **修 masthead 口径误导**：`:1246-1253` 的全局「统计窗口」改成只标注受窗口影响的面板，或改写文案明确「时间窗仅作用于采集动态、岗位增长、清洗验证」。时区从 `dynamics.scope.timezone` 读回来对账，不再用前端常量。
5. **KPI 行逐块补口径注记**：`:1367-1427` 六块分属四种口径，目前只有「领域数」那块有 caption。

**文件**：`types.ts`、`DashboardPanoramaPage.tsx`、`DashboardPanoramaPage.css`、`DashboardPanoramaPage.test.tsx`

**验收**：对真实后端（非 mock）打开概览，岗位增长排行 7 列全部有值或有合理的空态；每个 Panel 显示自己的接口与口径；选一个领域后待关注事项出现提示条。截图存证。

---

### 第 2 期 · 建页（零后端）

1. **抽公共图表组件**（无行为重构）：`FunnelRow`、`StackedBar`、`DiscoveryBarChart`、`Panel`、`StatusPill` 从 `DashboardPanoramaPage.tsx` 抽到 `frontend/src/components/data-display/`。**不新增图表依赖**是硬约束（`package.json` 里确实无任何图表库）。
2. **新写 `TimeSeriesChart`**（原生 SVG，上下双轨共享时间轴）。不同量纲不共用纵轴——这是范围文档 §4.2 的明文要求。`complete=false` 的桶必须弱化样式并标「进行中」。
3. **导航接线**：第 2.4 节的 10 处**一次改完**，加 switch 穷尽检查。
4. **URL 化筛选**：`WorkspaceRoute`（`workspaceLocation.ts:7-28`）是扁平大对象，直接追加 `dynamicsWindowDays?: number`、`dynamicsSource?: string`。解析处按白名单校验（仿 `getDevelopmentPlanView` `:391-395`，未知值 `notFound`），生成处 `encodeURIComponent` 拼回。**注意 `WorkbenchRoute.tsx:196-211` 每次 route 变化都 `replaceState` 重写地址栏，任何没被 `getWorkspaceRouteHref` 复现的参数会被抹掉**，所以必须走 `WorkspaceRoute` 三件套，加 `useSearchParams` 没用。
5. **扩 `onNavigate` 签名**：`(section: WorkspaceSection)` → `(route: WorkspaceRoute)`。`commitRoute` 本来就收完整 route。改完顺手让 `attentionAction`（`:1205-1236`）七类全部携带 `resource_id`。这是公共类型改动，review 面积比新页本身还大，但第 3 期依赖它。
6. **新建 `frontend/src/features/job-dynamics/`**：`JobDynamicsPage.tsx` / `api.ts`（从 `dashboard-panorama/api.ts` 复用已导出的 `getDashboardDynamics`、`getDashboardRoleGrowth`）/ `types.ts` / `.css` / `.test.tsx`。交付 3.2 表里除「按来源对比」外的全部区块。
7. **概览原位换入口卡**：`DashboardPanoramaPage.tsx:1608-1662`（按日趋势）、`:1790-1825`（按日数据表）、`:1861-1955`（增长排行）移出，换成一张摘要卡 + 「查看岗位动态」。

**验收**：新页可分享、可刷新、可后退；概览首屏并发从 10 降到 8；`npm run build` 通过；导航三个测试通过。

---

### 第 3 期 · 运维口径归位（零后端）

1. `DashboardPanoramaPage.tsx:1544-1717` 的四个子面板（漏斗 / 运行状态 / 首次发现去向 / 数据源覆盖）+ `:1721-1788`（facts + 积压 chips）迁到 `frontend/src/features/discovery-records/`，Panel 改名「采集运行状况」。该页要新增第二套数据层（现在只调 `/discovery-runs`），工作量别低估。
2. 给 discovery-records 加 `sourceId`/`status`/`from`/`to` 深链参数——它现在是全站唯一零参数零 props 的孤岛页。
3. 概览瘦成三行 `LensSummaryRow`（市场 / 运维 / 质量），每行 3 个数字 + 1 个状态 + 1 个入口。
4. 回收 `workspace-overview/`：删 `WorkspaceOverviewPage.tsx` / `.css` / `.test.tsx`，**保留 `api.ts`**（或迁进 `dashboard-panorama/` 并改掉 `api.ts:16`、`DashboardPanoramaPage.test.tsx:8`、`featureApis.test.ts:49` 三处 import）。

**验收**：概览首屏并发降到 7 以下；运维指标在发现记录页可完整查看；旧页彻底下线无死引用。

---

### 第 4 期 · 后端补齐（需后端）

按必要性排序，**做完这期「跨招聘网站」才算兑现**：

- **P0-1 `role-growth` 加 source 维度**（`group_by=source` 参数或新接口）。SQL 骨架已在 `storage/postgres/dashboard.py:946-1026`，`source_id` 已在 SELECT 里。**核心工作是重定去重口径**：现在的 `canonical_raw_posting_id` 会把跨站重复帖折叠到 canonical 所属来源，直接分组有系统性偏差；改成按 `(source_id, canonical_id)` 计数或在去重前统计。另注意 `CleanedJobPosting` 是 INNER JOIN（`:996-1002`），各来源清洗完成率不同会造成偏差。
- **P0-2 招聘帖时间序列接口**：按 `event_time` 分桶 × 按 `source_id` 分组的 posting 计数。**必须同时建表达式索引或物化 `event_time` 列**，否则从「不可索引的范围过滤」变成确定的全表扫。
- **P0-3 `published_at` 覆盖率（按来源）**：最便宜，`ix_raw_job_postings_workspace_published_source` 现成可用。没有它，前两个接口的时间轴可信度无法他证。加到 `cleaning-validation` 或独立返回。
- **配套（必做，不是可选）**：合并 `role_growth_totals` 与 `role_growth_population_rows` 的重复五表连接；补 `job_candidates` 的 `(workspace_id, first_discovered_at)` 索引；为新分组接口另建缓存块并让 TTL/容量可配置。
- **前端跟进**：Block「按来源对比」从 N+1 循环换成服务端分组；趋势图加「按发布时间 / 按采集时间」切换；口径披露条从免责声明升级为覆盖率披露。

**P1/P2 不在本次范围，记录备查**：技能需求时间序列（可复用现成的双比例检验，外键链 `JobVersionSkill → JobVersion → JobVersionSource → RawJobPosting.published_at` 完整，只是没有聚合读）；岗位在架时长（零新增字段，见 2.2 末段）；公司/地域维度（需先规范化自由文本）；薪资（模型里根本没有这个列，属 schema+抽取+迁移工程，**不要放进「缺哪些接口」里承诺**）。

**验收**：契约测试通过；新接口有 OpenAPI 定义与确定性示例；对真实数据验证时间轴可信度。

---

## 5. 红线

1. **文案口径**：JD 综合质量**不能**叫准确率/召回率/幻觉率；待关注事项**不是**工单，不能提供确认/忽略/解决按钮；`source_snapshot` 显示「可采集来源」**不能**写成「接入成功率」；「清洗与交叉验证」每项独立处理 `unavailable`，**不能**统称「清洗准确率」。
2. **第 4 期之前，页面上必须明写**：「暂不支持多来源对比」「时间轴为采集时间而非站点发布时间」。别让标题骗人。
3. **不做 N+1**：别循环调 `dynamics?source_id=`。要做单源切换就一次一个，且明说是单源。
4. **`page_size` 别乱放开**：role-growth 无多重比较校正，从 6 放到 50 会把假阳性从不显眼变成用户当真。放开的同时必须显示 `change_p_value` 与 `minimum_window_sample`。
5. **新页只读**：一条写操作都不做。probe / discovery / reprofile 只留在数据源页。
6. **不新增依赖**：图表用现有 CSS + 原生 SVG。不引 UI 组件库。所有请求走 `frontend/src/api/client.ts`。
7. **`page` 分页结果不得反推全量统计**（范围文档 §3.2）。明细流看得见 20 条，就不要在旁边算「这 20 条里哪个站最多」。
8. **`RecentNavigationPanel` 崩溃地雷**：`status` 与联合类型必须同一个 PR，PR 拆不小，别试。
9. **`snapshot` 与时间窗指标不混排**：`backlog` 与 `source_snapshot` 是截至 `as_of` 的快照，不受 `from`/`to` 限制，必须标「截至当前」。

---

## 6. 环境与基线

- **Node 不在 PATH**。用 `C:\Users\Admin\.lmstudio\.internal\utils\node.exe`（v25.5.0），cwd 设为 `frontend/`：
  - 构建：`<node> node_modules/typescript/bin/tsc -b`
  - 单测：`<node> --test --experimental-strip-types "src/**/*.test.ts"`
  - 组件测试：`<node> node_modules/vitest/vitest.mjs run`
  - lint：`<node> node_modules/eslint/bin/eslint.js <paths>`
- **真实后端**：仓库不提交 `.env`，需从 `backend/.env.example` 自造（本地库 用户名/库名/密码 都是 `artifex`，PostgreSQL 在 127.0.0.1:5432，无 Docker）。**另开实例时必须另起端口 + 改 `ARTIFEX_LOG_FILE_PATH`**，先 `netstat -ano | grep LISTENING` 查一遍，别重启别人的实例。**不要用 `npm run dev:mock`**（那是 mock API，验证不了字段名）。
- **Neo4j(7687) 与 Qdrant(6333) 通常没起**，后果是 `/graphs/dashboard` 返回 500——这不是本次改动引入的 bug。
- **工作树有大量未提交改动**（约 60+ 文件）。开工前先 `git status` 确认，改动要能和既有 diff 区分开。必要时用 HEAD 的纯净 worktree 做失败归因。
- **迁移**：`20260825_0069_dashboard` 必须已应用，否则 dashboard 接口不可用。

---

## 7. 被否掉的两条路（记录理由，避免反复）

- **纯融入 Dashboard**：省掉导航接线，但把一个已经 10 并发、2208 行、混三种口径的页面继续加载。解决不了根本问题——「岗位动态」和「采集动态」共用四个字，同页放着只会让混淆更近。
- **直接独立成页（不先修）**：把 4/7 列渲染为 `—` 的排行榜搬到新页，开局就是一张岗位名全空的表；且在不知道 role-growth 真实数据量的前提下，无法判断这页到底有 1.5 屏还是 3 屏。

---

## 8. 交付记录（2026-08-29）

四期全部完成。下面只记两类东西：**做出来和计划不一样的地方**，以及**验证结果**。

### 8.1 计划里说错的事实

开工前逐条核对了第 2 节的论断，其中五条与代码不符：

| 计划的说法 | 实际情况 |
|---|---|
| 「KPI 行六块只有一块有 caption」 | 六块**都**有 caption，且 `caption` 在 `KpiTile` 里是必填。改动仍然做了（把口径注记补进 caption），但动机不是「补上缺失的」而是「说清哪块受筛选、哪块受时间窗影响」。 |
| 「`recentNavigation.ts:34-51` 有 workspaceSections Set」 | Set 在 `:13-30`。行号错，结论对：漏改会让最近访问记录被静默过滤。 |
| 「采集动态里有四个运维子面板」 | 有**五个**——计划漏数了「按日发现条目」，而第 8 条又把它单独列了一次，等于重复计算。按 `:1544-1717` 整段搬会连趋势图一起搬走。 |
| 「`getDiscoveryRecords` 支持 `first_discovered_from/to`」 | 前端适配器**没有**这两个参数，但**后端一直支持**（`source_discovery.py:296-309`）。所以明细流的时间过滤不需要后端改动，只要把参数透出来。 |
| 「dashboard 契约示例有测试覆盖」（隐含） | `dashboard-role-growth.json` 等四个示例**没有任何测试**引用。补上覆盖后，第一次运行就查出 `dashboard-role-growth.json` 里的 `"level": "mid"` 不是合法的 `JobLevel`——正是缺覆盖才让这类漂移活了下来。 |

### 8.2 与计划不同的做法

- **第 4 期没有用 `role-growth?group_by=source`，而是新开了 `/dashboard/role-growth-by-source`。**
  原因是它必须换一套去重口径：主接口按 canonical 帖跨来源去重，canonical 只落在一个来源上，
  直接分组会把跨站重复的计数全记给那个站。新接口按 `(source_id, raw_posting_id)` 计数、
  各来源用自己的分母，响应里用 `dedupe_basis` 声明差异。同一个接口塞两种口径会让读者以为
  两组数字可以相加。
- **`/dashboard/posting-trend` 用 `time_basis=published|collected` 两条真实时间列，
  而不是给 `COALESCE` 建索引后继续用合成轴。** 合成轴在覆盖率变化时会自己移动，读者无法
  分辨是市场变了还是抓取变了。role-growth 保留 COALESCE（口径不能动），迁移
  `20260830_0080` 为它建了表达式索引。
- **岗位名深链在第 2 期做，不是第 1 期。** 第 1 期时 `onNavigate` 还只收 `section`，
  跳过去也带不上 `job_id`，等于把用户丢到列表页首屏。等签名扩成 `WorkspaceRoute` 后一起做。
- **概览首屏并发没有降到 8，仍然是 10。** 计划第 2 期的验收写「降到 8」，但同一份计划第 3.2 节
  又要求概览保留三行口径摘要，每行都要各自接口的汇总字段——两条要求互斥。选择保住摘要：
  真正被移走的是渲染量（90 行的按日表、按日柱状图、漏斗栅格、分页排行榜全部离开概览），
  不是请求数。唯一能再减一个请求的办法是砍掉那次不带筛选的 `/panorama/overview`，
  但它正是筛选下拉项保持稳定的原因。
- **`insight-board__` 这个 BEM 块名没有改名。** 组件抽到 `components/data-display/` 后，
  块名读起来像页面名而不像组件库名。改名要动 113 个类，纯 churn，且每改一个都要重新验一遍
  明暗两套主题。CSS 是**搬**不是**抄**：两个样式表没有任何重复选择器，加载顺序不影响结果。

### 8.3 验证

- 前端：`tsc -b` 干净；`node --test` 593 通过 / 0 失败；`vitest` 我改动的四个目录 72 通过 / 0 失败；
  ESLint 干净。
- 后端：`pytest tests/unit` 除三个**改动前就失败**的用例外全绿
  （`test_ecosystem_topic_modeler`、`test_semantic_acceptance`、`test_status_refresh_worker`；
  已在 `HEAD` 的纯净 worktree 上复现同样的三个失败）。
- 契约：两个新接口的静态 OpenAPI、确定性示例与运行时模型三方对齐，并全部纳入
  `OPENAPI_EXAMPLE_CASES` 与运行时模型校验。

### 8.4 已知未做

- `frontend/tests/e2e/workspace-overview.spec.ts` 仍然指向已删除的 `WorkspaceOverviewPage`，
  且它的 `.workspace-overview__workflow` 选择器在全仓匹配不到任何东西。这个 spec 在本次改动
  **之前就已失效**；重写它需要先给 `frontend/mocks/server.mjs` 补 dashboard/panorama 的
  mock 数据（那份 mock 目前一个 dashboard 端点都不提供），超出本次范围。
- P1/P2（技能需求时间序列、岗位在架时长、公司/地域维度、薪资）按计划不在本次范围。
  薪资在模型层根本没有对应列，仍然不应写进「缺哪些接口」里承诺。

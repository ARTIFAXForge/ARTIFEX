# ARTIFEX UI 迁移追踪

更新时间：2026-08-28

当前状态：**`ARTIFEX-WORKBENCH-BASELINE-V2` 生效，V1 已被取代。** 当前视觉采用无框线、
暖中性和留白分层；导航按真实对象工作流组织为工作区概览、岗位工作流、候选人工作流、
标准与治理、协作能力和工作区设置。V1 的米黄/绿色主操作、旧五组抽象分区，以及 V2
早期“研究 / 治理”双标签方案都不再是当前代码事实。该基线已进入
`origin/main@6ae554d`，实现以 `tokens.css` 和 `navigationConfig.ts` 为准。

## 0. 当前基线：ARTIFEX-WORKBENCH-BASELINE-V2

生效日期：2026-08-15 · 授权：用户在本轮明确要求「完全不用参考以前任何的既有设计」，满足 V1 §0 要求的「更换基线」条件。

### 0.1 视觉语言（唯一事实来源在 `frontend/src/styles/tokens.css`）

全站 19.6k 行 CSS 几乎全部走 `var()`，改令牌即全站生效。**令牌名不可改**，改名会断掉所有消费端。四条规则：

1. **中性阶梯是暖调**（R > G > B，色度极低）。面、线、字都取自这一条阶梯，不允许再出现冷灰。
2. **主界面基本无彩色。** 强调色只用于链接和聚焦环；按钮一律中性（亮色深面浅字、暗色浅面深字）；选中态不着色。全站仅剩的彩色是状态药丸（已发布 / 等待处理 / 失败）——那是信息不是装饰。
3. **明度关系两套主题相反**：亮色下侧边栏与主内容**同为纯白**，边界只由一条比常规分割线更深的发丝线（`--sidebar-line`）承担；暗色下侧边栏明显更深、主内容更亮。因此侧边栏不挂中性阶梯，另有 `--sidebar-*` 一组。
4. **描边是最后手段。** 优先用间距，其次用底色差。卡片、集合容器、空态、图谱画布、审计条目、匹配面板一律无描边无底色，hover 才浮出浅底。侧边栏内**不允许任何持久底色**：当前项靠字重与墨色提亮表达。

排版：字阶与间距全部走 `--text-*` / `--space-*`。中文界面**字号下限 11px**，正文 13–14px——早期大量 10px 中文是可度量的可读性缺陷，不是风格选择。

### 0.2 信息架构：对象工作流分组

左栏结构（`frontend/src/components/navigation/navigationConfig.ts` 是唯一定义处，侧边栏与全局抽屉共用）：

```
工作区概览
岗位工作流：数据源 → 导入运行 → 岗位库 → 能力图谱 → GraphRAG
候选人工作流：简历解析 → 人岗匹配
标准与治理：领域字典 → 技能库 → 发现岗位记录 → 抽取记录 → 审计 → Evidence Debug
协作能力：Agent 工作台（预览）
工作区：工作区设置
```

分组按用户操作对象而不是系统技术层组织。`navigationPermissions.test.ts` 负责锁定角色可见性，
深链仍由服务端权限最终校验。`navigationConfig.ts` 当前**没有** `planned` 条目：
“新岗位发现”已独立成页并接真实接口；“岗位动态”整块已于 2026-08-30 下线，导航里不再有这一条。
新增条目前先确认后端路由已在 `contracts/api/openapi.yaml` 落地，不做可点击空壳。

### 0.3 已重排版式的页面

工作区概览、数据源、导入运行、岗位库与版本、JD 证据质量、技能库、能力图谱、GraphRAG、
简历解析、人岗匹配、发现/抽取记录、审计、Evidence Debug 和 Agent 均已进入 V2 工作区壳。
具体功能是否完成仍按真实 API 和页面行为判断，不能以“已重排版式”替代业务验收。

### 0.4 待办

- 对数据源删除级联、岗位归档/恢复、AI 生成/优化失败门禁和候选人工作流补真实部署浏览器 E2E。
- 重新冻结桌面、平板、手机截图；历史截图只证明当时视觉，不代表当前完成度。

> **历史正文边界**：下面从 “0-A” 到第 8 节均是 2026-08-07 至 2026-08-15 的
> 设计决策和交付日志。旧导航、审核队列、禁用 Agent 输入、接口缺口、测试数和“下一阶段”
> 只能按当时快照解释；当前事实只读本节、`navigationConfig.ts`、`tokens.css` 和
> [`current-implementation-status.md`](../evaluation/current-implementation-status.md)。

### 0.4-A 已完成（2026-08-15）

- **本地 Mock 的 Agent 契约**已补齐：session messages、workspace events（含 `stream_sequence` 与 `head_sequence`）、只下行 WebSocket（手写 RFC 6455 帧，不引入 `ws` 依赖）、Run 的 `pending_input_id` / `pending_input_version` / `checkpoint_version` 三字段，以及控制接口与追问回答的 `Idempotency-Key` 校验。`npm run dev:mock` 下 Agent 控制台可以连上并走通「排队 → 运行 → 结构化追问 → 回答 → 完成」。
  预览用的运行自动推进由 `ARTIFEX_PREVIEW_AGENT_AUTOPLAY=1` 控制，`dev:mock` 默认打开，契约测试默认关闭以保持断言确定性。
- **图谱快照导出**：mock 过去把 `nodes` / `edges` 硬编码成空数组，`stats` 却按其他集合长度拼出数字，两者互相矛盾；现在按 `replace_job_projection.cypher` 的真实投影生成 Job / Field / Skill / Evidence / Source 节点与 `BELONGS_TO_FIELD` / `REQUIRES` / `PREFERS` / `SUPPORTED_BY` / `FROM_SOURCE` 关系，`stats` 由实际内容统计得出。
- **能力图谱可视化**：新增 `GraphCanvas`，接快照导出，提供力导向关系图、节点/关系类型筛选、**技术栈与岗位级别切换视图**、搜索、节点详情侧栏和表格替代视图。布局逻辑在 `graphModel.ts`，由 10 条 Node 原生测试覆盖。
- **岗位详情**：必备技能与加分技能改为分区呈现并显示服务端返回的权重与置信度；此前两个数组被 spread 合并，丢失了岗位定义中「必备 vs 加分」的区分。
- 侧边栏两个纯图标按钮补上 `aria-label`（此前只有 `title`，无障碍名称计算里是最后兜底）；过期的「服务端 Session / Run 尚未提供」注释一并更正。

### 0.5 本地预览

`.claude/launch.json` 已配好 `frontend-mock`（vite 5193 / mock 4030，避开常被占用的 5173/4010）。Mock 登录：`owner@example.com` / `preview-owner-password`。

## 0-A. 历史基线：ARTIFEX-WORKBENCH-BASELINE-V1（已被 V2 取代，仅存档）

冻结日期：2026-08-07 · 取代日期：2026-08-15

> 以下内容不再是实现依据。其中的米黄浅色、绿色主操作、克制边框和五组左栏分组与当前代码相反，仅保留用于理解历史取舍。

### 0-A.1 冻结范围（存档）

- **产品主线固定**：AI 任务输入始终是默认首页的第一入口；数据源、JD 原文、导入运行、岗位、证据、图谱、审核与审计仍是业务事实来源。
- **桌面结构固定**：顶栏保留品牌、当前工作区、API 服务状态和单一检查器开关；左栏完整展示真实资源导航；中央承载 AI 输入、真实执行时间线和最终结果；右侧检查器按选中对象出现。
- **左栏信息架构固定**：工作区包含任务工作台；数据与导入包含数据源、导入运行、简历解析；岗位知识包含岗位库、领域字典、技能库、能力图谱；分析与提升包含人岗匹配；治理包含审核队列、审计记录。尚未接入的前端能力只能禁用并标注“待接入”。
- **空闲态固定**：中央只保留当前标题与 AI 输入框，不增加流程步骤卡、运营指标卡、假会话、假进度或静态功能说明。
- **执行态固定**：Agent 接入后，中央只按真实数据展开“用户意图 → 方案 → API 步骤 → 错误与重试 → 结果链接”；完成步骤收紧，当前步骤展开，失败步骤就地显示原因与重试。
- **检查器规则固定**：Context、Evidence、Runs、Artifacts 不固定展示空标签；只有选中真实资源后才呈现相关内容，没有选中对象时保持关闭。
- **流程归属固定**：两张后端流程图用于约束 Agent 背后的真实业务链路，不直接转换为首页向导。数据源创建、导入详情、失败重试、岗位详情、证据核验、图谱快照和审核流分别归入对应资源页面。
- **手机端原则固定**：中央 AI 输入与时间线保持单列主视图，左栏变抽屉，检查器变全屏临时层。
- **实现边界固定**：Session、Run、Event、Approval、Artifact 等正式 Agent 契约落地前，AI 输入保留但发送不可伪造；不得制作假模型选择器、假工具调用或假运行数据。

### 0-A.2 视觉与验收锚点（存档）

- 当前生产视觉锚点：`docs/ui-migration/current/TaskWorkbenchPage-current-1440x900.png`。
- 响应式验收锚点：同一任务工作台的 `1280x720`、`768x1024`、`390x844` 截图；资源页继续以 `JobsPage-current-1440x900.png` 校验统一视觉语言。
- 2026-09-04 身份入口更新为浅色品牌语言与绿色主按钮：登录页移除右侧媒体区并采用单栏居中布局，`/accept-invitation` 保留米黄浅色双栏和浅色媒体占位；中文文案、Cookie Session 请求、客户端校验和错误反馈完整，无注册、找回密码等死入口；第三方 SSO 只在后端返回可用方式时展示。已认证但无 Workspace 的组织初始化页和账号安全面板继续使用浅暖中性层级。
- 任务工作台和资源页继续采用当前浅暖中性色、克制边框、紧凑导航与大面积中央留白；登录页同样保持浅色主题，不使用深色媒体区、棕色主按钮，也不重新引入传统 Dashboard、深色顶栏或高饱和冷色装饰。
- 首轮实现必须保留这些令牌与结构；资源页可提高信息密度，但不得重新引入冷色 Dashboard 或宣传型视觉。
- 后续实现若与本节、后端真实接口或“尚未实现、不能伪造”清单冲突，应先停止并在本文件记录待确认项，不能静默偏离。

## 1. 生产入口

> 截图锚点 `docs/ui-migration/current/` 拍摄于 V1，呈现的是已作废的米黄浅色方案，不要用它校验当前视觉。

- 生产组件：`frontend/src/features/task-workbench/TaskWorkbenchPage.tsx`
- 生产样式：`frontend/src/features/task-workbench/TaskWorkbenchPage.css`
- 品牌标识：`frontend/public/artifex-hammer-mark-transparent.png`
- 验证截图目录：`docs/ui-migration/current/`（任务工作台四视口、岗位页桌面视口）
- 默认入口：`/app`
- 兼容说明：代码中的 `dashboard` section 暂时只作为旧 URL 的内部兼容键，用户可见名称统一为“任务工作台”，不再代表传统 Dashboard。

仓库内不再保留其他 ARTIFEX 页面方案图、旧版线框、错误的流程型首页或未确认的运营概况设计。远端前端和第三方产品截图不参与本基线后的设计决策；两张黑色后端流程图仅用于校验真实业务链路。

## 2. 历史研究记录（已退出设计输入）

下表只解释本基线形成前的历史取舍，不再是实现参考。自 2026-08-07 起，设计只读取本文件冻结规则、仓库现有主界面和两张黑色后端流程图，不再读取远端前端或第三方页面样式。

| 维度 | 当前 ARTIFEX | Claude 借鉴点 | OpenCode 借鉴点 | 本阶段结论 |
| --- | --- | --- | --- | --- |
| 首屏主线 | 中央岗位任务输入，但真实流程入口尚未接回首屏 | 安静留白、输入为主入口 | 新建任务与最近任务靠近左栏 | 保留 AI 输入为第一入口，用真实资源导航和最近导入运行承接后端流程，不在首页铺步骤卡或运营卡 |
| 导航 | 紧凑左栏，资源就地进入 | 项目作为上下文容器 | 紧凑项目/会话导航 | 保留工作区、最近任务、真实资源三级结构 |
| 执行透明度 | 尚无 Agent Run 契约 | 结果优先、过程降噪 | 步骤、工具、失败与重试透明 | 契约未实现前不制作假时间线或假进度 |
| 成果与证据 | 检查器空态已存在 | 重要成果与聊天分离 | 状态就地出现，可按需展开 | Context / Evidence / Runs / Artifacts 保留，但只展示真实数据 |
| 运营管理 | 独立页面尚未重建 | 不让指标卡压过任务入口 | 运行历史独立追踪 | 运营概况继续独立，不嵌入默认首页 |

## 3. 设计决定台账

> 本表的**理由、组件绑定和接口边界仍然有效**，是理解每个页面为什么长这样的依据。但其中的视觉形容词（米黄浅色、绿色主按钮、弱框线等）写于 V1，已被 §0 的 V2 取代——按 §0 实现，不按这里的措辞实现。

| ID | 参考来源 | 为什么适合 ARTIFEX | 对应组件 | 对应接口或数据 | 桌面端行为 | 手机端行为 | 验证截图 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| UI-001 | Claude 的安静阅读区；OpenCode 的紧凑工作区导航 | 让用户先表达岗位任务，同时保留真实资源入口 | `TaskWorkbenchPage`、`TaskComposer`、左侧 Rail | `GET /health` 只用于服务状态；输入内容当前仅为本地草稿 | 左栏 252px，中央 800px 阅读列，检查器按需覆盖右侧 | 左栏抽屉化，主输入占满可用宽度 | `docs/ui-migration/current/TaskWorkbenchPage-current-1440x900.png` |
| UI-002 | Claude 的输入优先；OpenCode 的诚实运行状态 | Agent 尚未有正式 Session / Run API，入口必须保留但不能伪造执行 | `TaskComposer`、发送按钮、真实上下文按钮 | Agent 接口未实现；按钮保持不可执行状态 | 空闲时只显示标题和任务输入，不显示假步骤 | 同样保持简洁输入与明确禁用态 | 同上 |
| UI-003 | 冻结主界面；ARTIFEX 真实业务资源 | 数据源、导入、简历、领域、岗位、技能、图谱、匹配、审核和审计才是业务事实来源 | `navigationConfig`、统一资源 Rail | 10 类资源页面均已接真实运行时接口 | 全部真实模块正常跳转 | 从抽屉进入，遵循相同可用状态 | `JobsPage-current-1440x900.png`；简历解析与匹配 Playwright 闭环 |
| UI-004 | 冻结检查器规则；ARTIFEX 证据链要求 | 将上下文、证据、运行和成果从任务输入中分离 | 后续 `TaskInspector` | 当前无选中真实对象 | 检查器按钮禁用且不渲染空标签；选中真实对象后才实现 | 后续检查器占满屏幕 | 待真实对象检查器接入 |
| UI-005 | ARTIFEX 后端任务流 | 导入失败、重试、岗位发现人工选择和条目核验不应挤占 AI 首屏 | `ImportsPage`、`ImportTaskDetailPanel` | `GET /imports`、`GET /imports/{task_id}`、条目、`POST /imports/{task_id}/review`、单个/批量取消、重跑与失败重试 | `/app/runs/imports` 独立列表；待人工确认任务始终置顶，同一数据源尚未审批的结果跨发现运行汇总为一条且默认导入 0 条；详情支持跨页分批导入已选、全部导入、全部不导入及二次确认；分批导入后未选条目继续待确认，界面立即打开自动执行的新任务，准备中和运行中的任务均可取消 | 单列列表与详情层，逐条选择保持原生复选框；全部导入不在浏览器加载全部条目，只有全部导入或全部不导入结束当前待确认任务；列表可批量取消活动运行 | 聚焦组件、契约、构建与本地浏览器验证 |
| UI-006 | 两张黑色后端流程图 | 这是客户完成岗位研究的真实顺序，AI 应编排这条链路而不是替代它 | `TaskComposer`、资源页、后续 `TaskTimeline` | 数据源、导入、岗位、图谱均已前端接入；通用 Agent Run 未实现 | 输入保持首位，真实操作留在资源页 | 单列时间线，检查器改为全屏临时层 | 空闲态本轮重截；执行态待 Agent 契约 |
| UI-007 | ARTIFEX 运行时路由命名 | `/fields` 是领域字典，`/jobs` 才是岗位库 | `navigationConfig` | 两类页面均已接入 | 使用“岗位库”“领域字典”准确术语 | 同桌面语义 | 本轮重截 |
| UI-008 | 冻结基线；ARTIFEX ImportTask | Session 未实现时不能显示假会话，但可展示真实导入运行 | 主界面 Recent imports | `GET /imports?page=1&page_size=3` | 左栏显示最多 3 条真实导入；失败时诚实降级 | 同左栏抽屉 | 本轮重截 |
| UI-009 | Claude 的独立成果；后端图谱与审计链路 | 检查器应随选中对象显示事实，不应固定展示四个空标签 | `TaskInspector` | Context 对应数据源/JD/岗位/领域；Evidence 对应岗位 evidence；Runs 过渡映射 ImportTask；Artifacts 对应 GraphSnapshot；审计对应 AuditLog | 没有数据的标签隐藏；选中真实资源后按需打开 | 全屏检查器，错误和成果优先 | 待真实数据接入后补图 |
| UI-010 | 冻结资源导航；ARTIFEX 真实接口边界 | 岗位研究人员需要直接看见可用事实资源 | 左侧 Rail、`navigationConfig` | 数据源、导入运行、简历解析、岗位、领域、技能、图谱、人岗匹配、审核、审计均已接入 | 左栏完整平铺任务工作台与 10 个真实资源入口 | `<960px` 左栏整体进入抽屉 | 本轮四视口验证；简历解析与匹配桌面/390px 验收 |
| UI-012 | 竞赛简历解析缺口；运行时 Resume Router | 让数据管理员从授权文件进入可追溯候选人技能证据，而不是看到假简历库或假匹配分 | `ResumesPage`、`workspaceLocation` | `POST /resumes/parse`、`GET/DELETE /resumes/{resume_id}` | 阶段 A 使用无卡片全宽上传构图、紧凑标题、整区拖放、文本复核切换与顶部按编号打开；阶段 B 保留 288px 紧凑上传栏和真实结果区 | 阶段 A 动作纵向排列且触控目标不低于 44px；阶段 B 单列堆叠，无横向溢出 | 四档视口、状态/焦点/拖放组件测试与 Playwright 闭环；Mock 契约测试 |
| UI-013 | 竞赛人岗匹配、能力差距与成长方案缺口；运行时 Matching/Recommendation Router | 让分析人员从真实岗位与候选证据得到可恢复、可解释的差距、改进建议和学习路径，而不是一次性假分数 | `MatchingPage`、`DevelopmentPlanPage`、`workspaceLocation` | `GET/POST /matches`、匹配详情、建议与学习路径创建及按派生 ID 精确恢复；当前无按匹配读取最新结果接口 | 匹配页保留诊断摘要；二级成果页用连续弱框线工作区展示建议优先级、岗位证据、时间预算与纵向学习步骤；服务端缺少代次时显示“当前结果”，不伪造版本目录 | 900px 以下单列，关键操作与学习资源 disclosure 44px，无横向溢出；生成新结果时上一份保持可读 | Node/Vitest/Mock 契约；Playwright 桌面、1280px 与 390px 深链闭环 |
| UI-014 | 竞赛多源交叉验证、噪声/时效/近重复及幻觉控制缺口 | 让分析人员沿岗位技能声明追到来源和证据，而不是把启发式质量分当成事实 | `EvidenceQualityPage`、岗位详情入口、`workspaceLocation` | `GET /jobs/{job_id}/quality-reasons` 返回五维评分与分维原因；“内容独立性”详情返回跨源候选、匹配片段、来源和时间 | V2 中性留白工作区；关系只表达“跨源内容复用证据”，不作法律意义的抄袭结论；同源重复、转载或版本更新仅进入去重/版本治理 | 900px 以下单列，问题、关系与匹配片段可展开，390px 无横向溢出 | 后端单元测试、静态/运行时 OpenAPI 契约、Vitest 组件验证；部署 E2E 单独记录 |
| UI-011 | 冻结登录基线；仓库身份 Router/Schema | 让受邀成员、无 Workspace 用户和需要管理 SSO 的账号完成前端闭环，同时不改变主工作台视觉 | `LoginPage`、`InvitationAcceptPage`、`CreateOrganizationForm`、`AccountSecurityPanel` | `/auth/invitations/accept`、`/organizations`、`/users/me/sso-identities*`、`/auth/me` | 登录使用无媒体区的单栏居中布局；邀请页保留米黄浅色双栏与绿色主按钮；组织初始化和账号安全使用浅暖面板；错误和恢复动作就地反馈 | 登录页不渲染媒体区；邀请页隐藏非关键媒体占位；表单与面板保持单列、可滚动和完整触控目标 | Vitest/RTL 组件验证；Playwright 本地预览与真实部署 E2E 分开记录 |
| UI-015 | 领域字典视觉审计；`GET /fields` 四字段契约 | 领域对象字段少且同构，治理目录比两栏分类图卡更适合扫描并避免稀疏空槽 | `OccupationFieldsPage`、共享资源目录原语 | `GET /fields?page&page_size&status` 只返回当前页；不提供聚合数量、更新时间或后端排序 | 目录行呈现名称、稳定代码、定义边界与生命周期；排序仅作用于已加载当前页 | 同一信息顺序堆叠为单列对象，筛选与打开动作保持键盘可达 | 待补领域页四视口截图与状态验收 |

## 4. 后端流程图驱动的主界面结论

两张黑色流程图表达的是两种不同层级：

- 接口地图说明系统有哪些真实资源能力，不等于这些能力都要出现在首页。
- 业务流程说明客户完成一次岗位研究的顺序：选择数据源 → 提交 JD → 查看导入状态与条目 → 处理失败 → 查看岗位 → 核验证据 → 查看图谱 → 创建或导出快照；领域、技能、审核与审计是横向治理能力。

因此主界面采用“AI 入口 + 真实资源承接”的结构，而不是传统 Dashboard，也不是导入向导。后端流程只决定 Agent 接入后的真实执行顺序，不直接画成首页步骤：

```text
顶栏：ARTIFEX / 当前工作区 / API 服务状态 / 检查器
左栏常驻入口：
  任务工作台
  数据源
  导入运行
  简历解析
  岗位库
  领域字典
  技能库
  人岗匹配
  审核队列
  能力图谱
  审计记录

不作为一级页面：
  健康检查            收进顶栏服务状态
  错误与重试          只在对应运行内就地出现
  创建/导出快照       作为图谱视图内操作
  运营概览            独立实现前不显示

中央：
  空闲态：任务标题 + AI 任务输入框
  运行态：用户意图 + 方案 + 真实 API 步骤 + 错误/重试 + 结果链接
  输入框始终保留在底部或空闲态中央

检查器：
  Context   数据源、JD、岗位、领域等真实引用
  Evidence  岗位详情中的 evidence 与原文片段
  Runs      Agent 上线前只映射并明确标注“导入运行”
  Artifacts 图谱快照等可独立成果
```

AI 入口的实现边界：前端不应从输入框直接串联所有领域 API。Agent 后端应接收任务意图、创建可审计 Run，并在服务端调用固定工具；现阶段没有 Session / Run / Event 接口，所以输入框必须保留但发送继续禁用。资源页仍可直接使用现有领域 API，作为客户完成真实流程的确定性路径。

## 5. 本阶段真实接口边界

身份入口和账号管理当前调用：

- `GET /auth/methods`、`GET /auth/me`、`POST /auth/login`、`POST /auth/logout` 与 Owner 初始化接口；认证方式发现与有效会话恢复在前端独立处理。
- `POST /auth/invitations/accept`：`/accept-invitation` 在应用启动前把一次性 token 捕获到内存并清理地址栏，支持已登录/未登录账号，成功后恢复 Session/CSRF 与工作区。
- `POST /organizations`：已登录但无 Workspace 的账号创建首个组织/工作区，成功后重新读取 `/auth/me`。
- `GET /users/me/sso-identities`、`POST /users/me/sso-identities/{provider}/authorize`、`DELETE /users/me/sso-identities/{provider}`：账号安全面板查询、绑定和解绑第三方身份。

这些接口已在仓库 Router/Schema 与前端请求层中出现，但“仓库已实现”不等于“部署已通过”。同源 HTTPS、Cookie/CSRF 属性、邀请 token 的数据库事务与投递、provider 凭据/回调、SSO-only 邀请和账号合并策略仍需真实环境证据。

主界面当前只直接读取：

- `GET /health`：显示服务是否可用。
- `GET /imports?page=1&page_size=3`：显示最多三条真实最近导入；无数据或请求失败时保持简洁诚实状态。

左侧真实资源入口连接现有独立页面，这些页面继续使用已经封装的接口：

- `GET/POST /data-sources`
- `POST /imports/job-postings`
- `GET /imports`
- `GET /imports/{task_id}`
- `GET /imports/{task_id}/items`
- `POST /imports/{task_id}/rerun`
- `POST /imports/{task_id}/retry-failed`
- `GET /fields` 及已实现的领域 CRUD
- `GET /review-items`
- `POST /review-items/{resource_type}/{resource_id}/transitions`
- `GET/POST /jobs`、`GET/PATCH /jobs/{job_id}`
- `GET/POST /skills`、`POST /skills/merge`
- `GET /graphs/jobs/{job_id}`、`GET /graphs/fields/{field}`
- `POST /graphs/snapshots`、`GET /graphs/snapshots/{snapshot_id}/export`
- `GET /audit-logs`
- `POST /resumes/parse`、`GET/DELETE /resumes/{resume_id}`
- `GET/POST /matches`、`GET /matches/{match_id}`
- `POST /recommendations`、`GET /recommendations/{recommendation_id}`
- `POST /learning-paths`、`GET /learning-paths/{learning_path_id}`
- `GET /resume-skill-candidates`、`POST /resume-skill-candidates/{id}/approve`、`POST /resume-skill-candidates/{id}/reject`
- `GET/PATCH/DELETE /workspaces/{id}`、`POST /workspaces/{id}/transfer`
- `GET /workspaces/{id}/members`、`POST /workspaces/{id}/invitations`、`PATCH/DELETE /workspaces/{id}/members/{user_id}`
- `POST/GET /workspaces/{id}/api-keys`、`DELETE /workspaces/{id}/api-keys/{api_key_id}`
- `POST /agent/sessions`、`POST /agent/sessions/{id}/runs`、`GET /agent/runs/{id}`、`GET /agent/runs/{id}/events`、`POST /agent/runs/{id}/{pause,resume,cancel}`

至此后端 72 条运行时路由中，除 `GET /auth/sso/{provider}/callback`（浏览器重定向目标，不由前端 fetch）外全部已封装。

以上接口均复用单一 `apiRequest` 和各 feature 的手写运行时类型。Graph 页面按真实 Router/Service 形状适配；静态 OpenAPI 漂移已记录在 `frontend/BACKEND_COORDINATION.md`。

审核 transition 已开放真实交互：前端按服务端 `allowed_actions` 与当前角色共同决定动作可见性，请求体只发送 `action`、`expected_status` 和可选 `note`；`actor_id` 由后端从 Cookie Session 的可信 principal 注入。`reject`、`archive` 必填 `note`，界面处理 `403`、`404`、`409`、刷新和防重复提交。客户端不得提交或伪造 `actor_id`。

权限收敛规则：服务端始终是唯一权威，每条路由都由 `@require_workspace(Permission.X)` 强制。前端在 `src/features/auth/permissions.ts` 镜像后端 `PERMISSION_ROLES`（16 权限 × 6 角色），由 `permissions.test.ts` 直接解析后端 Python 源码比对，任一侧改动都会让测试失败。界面只用它决定「是否呈现入口」，不用它替代服务端校验：

- 无读权限的区域从导航中移除，直达 URL 显示无权提示而不是渲染必然 403 的页面；
- 无写权限时隐藏或禁用写操作控件，并说明哪些角色可执行；
- `GET /resumes/{id}` 要求 `data.manage` 而非 `data.read`，因此匹配详情页只对具备该权限的角色渲染「打开简历」。

本地 Mock 只能证明请求形状、界面校验和内存状态预览，不能证明真实 FastAPI 中间件、Cookie/CSRF 属性、数据库事务、权限策略或第三方 SSO 已部署可用。

## 6. 尚未实现、不能伪造

> 2026-08-14 修订：Agent Session / Run / Event 契约已由后端交付（`139cdd3`、`dcf8859`），前端已接入，本节相应条目移出。

已接入并可用：

- `POST /agent/sessions`、`POST /agent/sessions/{id}/runs`（含 `Idempotency-Key`）、`GET /agent/runs/{id}`、`GET /agent/runs/{id}/events`（`after_sequence` 游标）、`pause` / `resume` / `cancel`。
- 任务工作台输入框与发送按钮按 `agent.run` 权限开放；运行时间线只渲染服务端真实下发的 `run.*` 事件。

仍未实现、不能伪造：

- **运行时 Approval**：`CreateAgentRunRequest.mode` 固定为 `ask_me`，但服务端没有提交决策的接口（`agent/decisions.py` 明确“deliberately enables no decision source at runtime”）。因此 `waiting_decision` / `waiting_input` 状态只能展示说明并提供暂停/取消，不得制作审批表单。
- **Workflow 目录**：`workflow_name` / `workflow_version` 只有格式校验，没有枚举接口。前端当前固定使用 `job_research` v1，不得伪造工作流选择器。
- **工具调用与思考过程**：服务端只下发 `run.created` / `run.pause_requested` / `run.paused` / `run.pause_cancelled` / `run.resumed` / `run.cancel_requested` / `run.cancelled` 七类生命周期事件，没有 step/tool 事件契约，时间线不得虚构工具步骤。
- 模型选择器、模型名称、运行百分比和会话历史。
- 主界面的真实上下文选择器；「添加真实上下文」保持禁用，等待资源引用契约。
- 独立运营概况的新页面结构；旧方案已清理，等待按真实接口重新设计。
- 稳定的 `task_id -> job_id[]` 关联；完成导入后不能声称某个岗位列表就是“本次任务成果”。
- **派生结果索引**：`MatchDetail` 不返回 `recommendation_id` / `learning_path_id`，建议与学习路径仍依赖浏览器本地记录，换设备即失联。
- **简历列表**：已提供 `GET /resumes`，支持分页、简历 ID/文件名关键词和解析状态筛选；详情仍通过 `GET /resumes/{id}` 打开。

## 7. 清理与远端覆盖说明

- 已从 `App.tsx` 移除旧 `DashboardPage` 与旧 Dashboard CSS 的构建依赖。
- 已移除旧 `frontend/src/features/dashboard/` 源码；本交付分支以删除记录覆盖远端仓库中的旧控制台实现。
- 已清理 Codex 可视化目录、历史 UI 迁移截图、运营概况 v1-v7、旧线框、旧研究截图、旧自动截图缓存和未使用的前端示例素材。
- 上述历史草案和本机清理目录均未纳入交付分支。
- 交付分支 `codex/frontend-workbench-v1` 从最新 `origin/main` 建立，只覆盖本地前端、冻结基线文档与验收截图；不创建 PR，不修改远端后端实现。

## 8. 本轮初始交付结果与下一阶段

已完成：

1. 左栏完整展示任务工作台和十类真实资源，删除伪“运营概览”。
2. 接入真实最近导入；岗位、技能、图谱和审计由待接入变为可用真实页面。
3. 统一资源页壳、暖中性令牌和 `<960px` 导航抽屉；登录页采用无媒体区的单栏居中布局与绿色主操作，不依赖运行时远端媒体，工作台暖中性基线保持不变。
4. 落地规范资源路径与旧 `?section=` 兼容；数据源导入、导入详情、岗位详情可刷新恢复。
5. 岗位领域改为开放代码并通过后端测试；Graph、岗位筛选与 nullable 字段的静态 OpenAPI 已和运行时契约收敛，并由自动化测试锁定。
6. 十类非首页资源页已从用户任务重新规划为目录、运行流、简历证据、知识索引、治理目录、技能图册、匹配诊断、治理队列、审计时间线与图谱工作区，不复用远端旧页面布局。
7. 完成规范工作台路径、旧 `?section=` 兼容路径和未知路径回退的浏览器烟测；390px 资源页与表单抽屉无横向溢出，导航抽屉支持焦点进入、Escape 关闭与焦点归还。
8. 补齐邀请接受、无 Workspace 组织初始化、认证会话/CSRF 恢复和账号 SSO 身份查询/绑定/解绑前端；接入 Node Mock 契约、Vitest/React Testing Library 与 Playwright 分层测试入口；登录页后续已收敛为单栏居中并移除媒体区，绿色主操作保持不变。

下一阶段只处理真实缺口：继续扩展组件与请求竞态覆盖，在同源 HTTPS 真实部署验证邀请、组织初始化、Cookie/CSRF、provider 凭据与回调、三家 SSO 登录/绑定/解绑、SSO-only 邀请和账号合并，并核对静态/生成 OpenAPI 漂移；同时验证多角色审核、principal 注入、`403/404/409` 与并发冲突。第三方 SSO 完成真实提供方端到端验证后再宣称可用；Agent 正式契约落地后再开放发送、会话、运行时间线和真实检查器。

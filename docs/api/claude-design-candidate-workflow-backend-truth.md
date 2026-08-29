# Claude Design：候选人工作流 Backend Truth Pack

> **⚠️ 已作废（SUPERSEDED）——不要再当作后端事实。**
>
> 本文描述的是简历解析工作台落地**之前**的后端：那时没有解析进度与阶段、没有
> retry / reparse / cancel / ignore / manual-entry 工作流、没有人工校对状态机，
> 也没有 `/resume-workbench/*` 聚合接口。照它开发会得到与真实运行时不符的结论。
>
> 当前权威事实来源，按优先级：
>
> 1. 运行时 `app.openapi()`（`artifex.main.create_app().openapi()`）。
> 2. `contracts/api/openapi.yaml`——已与运行时逐字段对齐，包含
>    `/resumes/*` 校对契约与 8 个 `/resume-workbench/*` 聚合接口。
> 3. `backend/tests/unit/test_contracts.py` 等契约测试。
>
> 保留本文仅为审计留痕（它记录了 2026-08-21 那次审计的结论），不再维护。


> 初始审计基线：`367f40c`；Dashboard 后端能力于 2026-08-25 更新，详细口径见
> `docs/api/dashboard-backend-support.md`。
>
> 审计日期：2026-08-21
>
> API Base：`/api/v1`
>
> 用途：向 Claude Design 提供不可改变的业务与接口事实；不提供界面方案。

## 0. 给 Claude Design 的使用说明

这不是 PRD，也不是页面结构建议。

- 请把本文中的业务对象、数据关系、权限、状态、接口能力和缺口视为事实边界。
- 信息架构、页面数量、布局、导航、抽屉、面包屑、层级、字号、字体、动效和交互节奏全部由你决定。
- 不要模仿 ARTIFEX 当前或历史界面；本材料没有使用任何现有页面作为参考。
- 可以提出超出现有后端的体验，但必须清楚标记为 `Proposed / backend missing`，不能伪装成已实现能力。
- 优先设计一个完整、连贯的“候选人能力分析”体验，而不是逐个接口制作管理后台页面。

## 1. 事实来源与排除项

事实优先级：

1. 当前 FastAPI 实际生成的 OpenAPI 与已注册 Router。
2. Pydantic Schema、Service、Repository、Worker 和持久化模型。
3. 后端单元测试与契约测试。
4. `contracts/api/openapi.yaml` 的静态外部契约与示例。

特意排除：

- `frontend/**` 的全部文件，包括已提交和未提交实现。
- 当前或历史页面、截图、路由、组件、布局、交互和样式。
- 前端 Mock。
- 仅存在于设计文档、但当前运行时没有注册的能力。

静态 OpenAPI 与当前 FastAPI 运行时均有 115 条 path、133 个 HTTP 操作；路由与方法集合已对齐，见第 13 节。

## 2. 产品能力边界

当前后端支持的是：

> Workspace 内部成员上传和解析简历，选择一个目标岗位，生成一次人岗匹配分析，再按需生成一份针对岗位痛点的成长方案。

当前后端不是完整 ATS，也不是公开候选人门户：

- 没有独立的 `Candidate` 实体或候选人账号。
- 没有职位申请、投递、招聘阶段、面试、评价、Offer 或入职实体。
- 没有公开匿名上传接口；业务接口要求登录并进入 Workspace。
- 没有“根据简历自动推荐/排序全部岗位”的接口。
- 没有候选人收藏岗位、申请岗位或追踪申请进度的接口。

因此，“候选人全流程”在当前真实能力中应理解为：

```text
候选材料
  -> 能力解析
  -> 目标岗位选择
  -> 人岗匹配
  -> 差距解释
  -> 成长方案（痛点、学习、实践、交付、验收）
```

如果设计延伸到招聘管线或候选人自助门户，需要标记后端缺失。

## 3. 核心对象关系

```text
Workspace
├─ Job
│  └─ JobVersion（版本化；包含 required/preferred skills 与 evidence IDs）
├─ Resume
│  └─ ResumeParseRun（一次解析运行）
│     └─ ResumeRunSkill（本次解析出的技能）
│        └─ ResumeSkill
│           └─ ResumeJobSkillMapping -> Job Skill Catalog
└─ MatchResult
   ├─ target_job_id + job_version_id
   ├─ resume_id + resume_parse_run_id（简历来源时）
   ├─ matched_skills / missing_skills / advantage_skills
   ├─ Recommendation* -> RecommendationItem*
   └─ LearningPath* -> LearningPathStep* -> LearningPathProgressEvent*
```

关键语义：

- 所有业务资源都受 Workspace 隔离；API 响应通常不重复返回 `workspace_id`。
- 一个 `Resume` 可以有多个 `ResumeParseRun`，但当前公开 API 没有“重新解析”端点，只读取最新运行。
- 一个 `Job` 有版本；普通 REST 匹配会绑定请求时的当前版本。
- 一个成功匹配绑定精确的岗位版本；简历来源匹配还绑定精确的成功解析运行。
- 一个匹配可以生成多份 Recommendation 和多份 LearningPath；当前没有唯一性约束。
- Recommendation 与 LearningPath 互不依赖，二者都只依赖成功的 MatchResult。

## 4. 真实主流程

### 4.1 简历来源

```text
POST /resumes/parse  --multipart file--> 202 pending + resume_id
        |
        v
后台 ResumeWorker：pending -> running -> succeeded | failed
        |
        v
GET /resumes/{resume_id}  --轮询--> candidate_profile | failure
```

只有 `succeeded` 的简历才能创建匹配。

### 4.2 人工技能来源

也可以完全跳过简历，向 `POST /matches` 提交人工候选技能。人工技能必须能解析到当前 Workspace 的岗位技能目录。

### 4.3 匹配与后续产物

```text
GET /jobs?status=published
        +
succeeded resume_id 或人工 candidate_skills（二选一）
        |
        v
POST /matches  -> 201，当前实现同步返回完整匹配结果
        |
        ├─ POST /recommendations -> 201 recommendation_id
        |
        └─ POST /learning-paths  -> 201 learning_path_id
```

Recommendation 和 LearningPath 不会由 `POST /matches` 自动生成。`MatchOptions` 中两个开关当前只能是 `false`。

## 5. 认证、Workspace 与权限

所有下述业务接口都要求 `X-Workspace-ID`，并接受以下一种身份：

- 浏览器 Session Cookie：`artifex_session`。
- Bearer API Key。

浏览器会话执行非安全方法时还要求 `X-CSRF-Token`。同时携带 Cookie 和 Bearer 会返回 400。

| 能力 | 权限 | 可用角色 |
| --- | --- | --- |
| 读取领域、技能、岗位 | `catalog.read` | owner、admin、data_manager、reviewer、analyst、viewer |
| 上传、归档、删除简历 | `data.manage` | owner、admin、data_manager |
| 创建/查看匹配与成长方案 | `analysis.run` | owner、admin、data_manager、reviewer、analyst |

`viewer` 可以读取岗位目录，但不能运行候选人分析。权限不足是正常产品状态，设计需要能表达 401 与 403。

所有 JSON 成功与失败响应使用统一信封：

```json
{
  "success": true,
  "data": {},
  "error": null,
  "meta": {
    "request_id": "req_...",
    "timestamp": "UTC ISO datetime"
  }
}
```

失败时 `success=false`、`data=null`，并返回 `error.code`、`error.message` 和可选 `error.details`。请求校验统一使用 HTTP 400 + `VALIDATION_ERROR`，未处理错误使用 HTTP 500 + `INTERNAL_ERROR`。

## 6. 支撑候选人流程的目录读取接口

### `GET /fields`

- 权限：`catalog.read`
- 参数：`page>=1`、`page_size=1..100`、可选 `status`
- 返回：`code`、`display_name`、`description`、`status`
- 用途：把岗位列表中的领域代码转换为可读名称，或建立领域筛选。

### `GET /skills`

- 权限：`catalog.read`
- 参数：分页、`keyword`、`category`、`status`
- 返回：`skill_id`、名称、规范名称、分类、描述、别名、状态、合并目标
- 用途：人工候选技能输入的选择器或搜索源。
- 注意：默认不排除非 published 状态；匹配服务只明确拒绝 archived 技能。

### `GET /jobs`

- 权限：`catalog.read`
- 参数：分页、`keyword`、`field`、`level`、`status`
- `level`：`intern | junior | intermediate | senior | expert`
- `status`：`draft | needs_review | published | archived | approved | rejected`
- 返回摘要：岗位 ID/编号/名称、规范名、领域代码、级别、状态、置信度、备注、更新时间。
- 默认查询不会自动限制为 published；候选人产品如果只展示可用岗位，需要显式传 `status=published`。
- 当前没有按候选人相关性排序或批量匹配的参数。

### `GET /jobs/{job_id}`

- 权限：`catalog.read`
- 返回完整当前版本：定义、领域名称、级别、版本、置信度、职责、应用场景、required/preferred skills、权重、置信度与岗位证据 ID。
- 不返回候选人相关内容。

## 7. 简历接口与状态

### `GET /resumes`

- 权限：`data.manage`
- 参数：分页、`keyword`（匹配 ID 或文件名）、`status`
- 只返回未归档简历，并使用最新解析运行的状态。
- 摘要只有：`resume_id`、`file_name`、`parse_status`、创建/更新时间。
- 不返回候选人姓名、置信度或技能摘要。

### `POST /resumes/parse`

- 权限：`data.manage`
- 请求：`multipart/form-data`，字段 `file`
- 成功：HTTP 202，返回 `resume_id`、`file_name`、`parse_status=pending`
- 默认最大文件：10 MiB，可由部署配置改变。
- 支持：PDF、DOCX、UTF-8 TXT、Markdown、JPEG、PNG、TIFF、WebP。
- 会检查文件扩展名与内容签名，不只相信浏览器 MIME。
- 业务错误：
  - `INVALID_RESUME_FILE` / 400
  - `RESUME_CONFLICT` / 409
  - `FILE_TOO_LARGE` / 413
  - `UNSUPPORTED_FILE_TYPE` / 415

### `GET /resumes/{resume_id}`

- 权限：`data.manage`
- 返回：状态、可空 `candidate_profile`、warnings、可空 failure。
- `candidate_profile`：
  - `schema_version`
  - `education[]`
  - `work_experience_years`
  - `work_experiences[]`
  - `project_experiences[]`
  - `skills[]`
  - `overall_confidence`
  - `warnings[]`
- 教育、工作、项目数组中的对象允许动态字段；不要假设每项永远具有同一组键。
- 每个技能可包含：名称、分类、等级、经验月数、置信度、证据片段 ID/文本、解析状态/方法，以及映射到岗位技能目录的结果。
- 解析状态：`pending | running | succeeded | failed | cancelled`。
- 技能解析状态：`resolved | needs_review | unresolved | ambiguous`。
- 当前 Worker 会把待审核的新技能自动创建进简历技能目录并转为 `resolved/auto_created`；没有公开的人工审核流程接口。

### 归档与删除

- `POST /resumes/{resume_id}/archive`
  - pending/running 的解析会被改为 cancelled。
  - 归档后不会出现在列表中，普通详情查询也不可见。
- `POST /resumes/{resume_id}/unarchive`
  - 如果最新运行是 cancelled，会清空旧结果并重新排为 pending。
- `DELETE /resumes/{resume_id}`
  - HTTP 204；硬删除数据库记录，并在事务提交后删除源文件。

当前限制：

- 没有 archived 简历列表，所以无法仅靠 API 发现待恢复的简历。
- 没有针对 failed 运行的 retry/reparse 接口。
- 没有解析百分比、当前阶段或预计完成时间。
- 没有下载或预览已保存原始简历文件的公开接口。
- 没有编辑解析后候选人资料的接口。

## 8. 匹配接口与算法语义

### `GET /matches`

- 权限：`analysis.run`
- 参数：分页、`job_id`、`resume_id`、`status`
- 返回摘要：匹配 ID、目标岗位 ID/标题、简历 ID、可空候选人名、总分、等级、状态、创建时间。

### `POST /matches`

- 权限：`analysis.run`
- 成功：HTTP 201；当前普通 REST 实现同步计算并返回完整结果。
- 必须提供 `target_job_id`。
- 候选来源必须且只能选一个：
  1. `resume_id`，且最新解析必须 succeeded；或
  2. 非空 `candidate_skills[]`。
- `candidate_name` 可选；简历解析结果本身没有候选人姓名字段，后端不会自动补齐。
- 人工技能每项支持：`skill_id` 或 `skill_name`、熟练度、经验年数、证据来源、证据文本。
- 人工技能名称会解析到技能目录；未知/归档技能或规范化后重复技能会被拒绝。
- `options.include_recommendations` 与 `options.include_learning_path` 当前只能是 `false`。

主要业务错误：

- `JOB_NOT_FOUND` / 404
- `RESUME_NOT_FOUND` / 404（也用于未完成解析）
- `INVALID_CANDIDATE_SOURCE` / 400
- `CANDIDATE_SKILL_NOT_FOUND` / 400
- `DUPLICATE_CANDIDATE_SKILL` / 400

### `GET /matches/{match_id}`

返回：

- `overall_score`，范围 0..1
- `match_level`：`excellent | good | fair | poor`
- 四个维度分数
- `matched_skills[]`
- `missing_skills[]`
- `advantage_skills[]`
- `status`：`pending | running | succeeded | failed`
- 可空 `error_message`

### 分数真实含义

维度权重：

| 维度 | 权重 |
| --- | ---: |
| required skills | 45% |
| preferred skills | 25% |
| project experience | 15% |
| domain experience | 15% |

当前 `project_experience` 与 `domain_experience` 不是独立读取项目/工作经历后评分，而是由 required/preferred skill 分数派生：

```text
project = required * 0.8 + preferred * 0.2
domain  = required * 0.7 + preferred * 0.3
```

因此不要把四个维度描述成四套相互独立的深度评估。

技能映射基础分：

```text
exact 1.0
equivalent 0.9
narrower 0.8
broader 0.6
related 0.4
```

岗位技能权重与岗位技能置信度还会参与计算。等级阈值：

```text
excellent >= 0.80
good      >= 0.60
fair      >= 0.40
poor       < 0.40
```

其他解释边界：

- `matched_skills.candidate_evidence` 在简历来源流程中通常只是解析技能名，不等于完整原文证据。
- `job_evidence_ids` 只有 ID，不包含岗位证据正文。
- `advantage_skills` 只来自已经映射到岗位技能目录、但不在目标岗位 required/preferred 集合中的技能；未映射技能不会自动成为优势项。
- 普通 REST 匹配使用岗位当前版本，并不强制岗位状态为 published；Agent 匹配路径则强制精确 published 版本。

当前限制：

- 没有一对多岗位推荐、批量匹配或候选人排名接口。
- 没有取消、重试或重新运行既有匹配的接口；可新建另一条匹配。
- 详情没有岗位标题和简历文件名；显示这些名称需要另外读取 Job/Resume。
- 没有匹配报告导出接口。

## 9. 合并式成长方案

### `POST /recommendations`

- 权限：`analysis.run`
- 成功：HTTP 201
- 请求：
  - `match_id` 必填
  - `target_job_id` 可选，用于一致性校验
  - `max_items`：1..20，默认 5
- 只接受 succeeded 匹配。
- 每次 POST 都会创建新 Recommendation，没有幂等键或唯一约束。
- 后端基于结构化岗位要求、候选经历证据与缺口生成一份统一成长方案，不再另行生成重复的学习路径。
- 每个痛点项包含当前状态、目标状态、具体学习主题、岗位实践任务、可检查交付物、验收标准和需要留存的证据。
- 规划提示词明确禁止周数、日期、阶段周期、小时数和其他时间安排，也禁止模板化课程表。
- 如果没有缺失技能，仍创建 Recommendation，但 `items=[]`。

### `GET /recommendations/{recommendation_id}`

- 可通过已知 ID 获取，也可通过 `GET /matches/{match_id}/recommendation` 获取该匹配的最新成长方案。

## 10. 兼容学习路径接口（已废弃）

### `POST /learning-paths`

- 权限：`analysis.run`
- 成功：HTTP 201
- 请求：
  - `match_id` 必填
  - `target_job_id` 可选，用于一致性校验
- 只接受 succeeded 匹配。
- 不再接受任何学习时间、周期或投入字段。
- 该接口仅用于旧客户端兼容，内部复用同一份成长方案生成逻辑并投影为有序步骤；新客户端应调用 `/recommendations`。

### `GET /learning-paths/{learning_path_id}`

- 可通过已知 ID 获取，也可通过 `GET /matches/{match_id}/learning-path` 获取兼容结果。
- 没有编辑、重新排序、提醒或删除接口；步骤进度通过追加事件记录，不覆盖路径本身。

### 学习进度与复评

- `POST /learning-paths/{learning_path_id}/progress-events` 追加不可变步骤事件，可记录状态、证据引用、备注和可选复评 Match。
- `GET /learning-paths/{learning_path_id}/progress` 返回每步最新状态、完成率及实际复评分数时间线。
- 复评必须是同一 Workspace、同一目标岗位、在路径创建后且事件观察时间前完成的另一条 succeeded Match。
- 当前不生成模拟分；`simulated_score=null` 且状态为 `unavailable`。

## 11. 设计时必须诚实处理的导航与恢复问题

这些不是页面建议，而是当前接口可恢复性的事实：

1. Recommendation 创建后可按 ID 精确回读，也可按 Match 获取最新成长方案；若要展示历史代次，客户端仍需保留历史 ID。
2. Match 详情只有 `target_job_id` 与可空 `resume_id`；可读名称需要额外请求。
3. 归档简历没有列表入口；如果没有保存 `resume_id`，当前 API 无法发现并恢复。
4. 简历 pending/running 需要轮询；没有进度事件或百分比。
5. 兼容学习路径仍支持事件式进度和实际复评，但新成长方案界面暂未接入提醒、编辑、重排或删除能力。
6. 当前没有 Candidate/Application 实体，因此不能真实保存招聘阶段时间线。

如果设计通过前端本地状态临时补足，需标记为 `client-only`；如果要求跨设备、刷新后持久恢复，则应标记为 `backend missing`。

## 12. 可选 Agent 能力

ARTIFEX 有 Agent 控制面，可创建 Session/Run、发送消息、读取事件、暂停/恢复/取消 Run，并对高风险 Action 做决策；还有 Workspace 事件 WebSocket。

与候选人主流程直接相关的 Agent Tool 只有：

- `jobs.get@1`：读取岗位。
- `matching.create_match@1`：为一个精确 published JobVersion 与一个精确 succeeded ResumeParseRun 创建匹配。

`matching.create_match@1` 的真实边界：

- 权限：`analysis.run`
- 仅 `ASK_ME` 监督模式。
- 执行前必须经过正式 Action 决策。
- 审批摘要绑定岗位版本、简历解析运行和算法版本，资源变化后不能静默执行旧审批。
- 输出是安全投影，刻意不暴露原始简历证据。

当前 Agent Tool 没有上传/解析简历、生成 Recommendation 或生成 LearningPath 的工具。因此 Agent 可以辅助已准备资源之间的匹配，但不能单独完成整个候选人流程。

## 13. 静态契约与运行时状态

截至 2026-08-25，静态 OpenAPI 与 FastAPI 运行时的 path、HTTP 方法和 operationId 已对齐：
115 条 path、133 个 HTTP operation。原先仅规划的 Emerging Job、岗位演化及 Evaluation 操作均已在运行时注册。

Evaluation 现在支持不可变人工真值数据集、确定性运行、结果和失败 Case；它不在请求内调用模型，
因此不能把任意生产输出自动视为已认证准确率。Dashboard 评测汇总、增长、清洗验证和有界图谱接口
的完整口径见 `docs/api/dashboard-backend-support.md`。

## 14. Claude Design 首轮任务

请基于以上事实，自主设计 ARTIFEX 的候选人能力分析完整体验。

目标：

- 让用户清楚知道自己当前处于材料准备、解析、目标选择、匹配解释还是成长规划阶段。
- 让复杂数据易读，但不要把所有字段平铺成传统管理后台。
- 对异步解析、无数据、失败、权限不足、数据不完整、动态字段和无法恢复的产物 ID 做诚实处理。
- 对匹配结论建立清楚的解释层级，不夸大四个维度的独立性，也不把 ID 当作证据正文。
- 可以自由设计页面、流程、导航、抽屉、详情层级、动效和响应式行为。

交付时请把每个关键交互标记为以下一种：

- `Implemented API`：当前接口直接支持。
- `Frontend orchestration`：通过多个现有接口组合支持。
- `Client-only`：仅能在本地会话暂存，刷新或跨设备不保证。
- `Proposed / backend missing`：需要新增后端能力。

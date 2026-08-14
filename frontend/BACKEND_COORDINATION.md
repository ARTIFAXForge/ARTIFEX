# 前后端待确认清单

> 更新时间：2026-08-14
> 用途：仅记录前端无法单方面决定、必须由后端或契约维护方确认的问题。已在仓库代码中确定的接口不再重复提问。

## P0：Agent 运行阻断项

前端已按仓库 Router 接入全部 7 条 `/agent/*` 路由，以下两项决定 Agent 能否走完一次真实任务：

### A. ASK_ME 没有决策出口

- `CreateAgentRunRequest.mode` 是 `Literal[SupervisionMode.ASK_ME]`，即每个 Run 都是「问我」模式。
- 但 Router 只有 sessions / runs / events / pause / resume / cancel 六类操作，没有提交审批决策的接口；`agent/decisions.py` 注释写明 F0 “deliberately enables no decision source at runtime”。
- 因此 Run 进入 `waiting_decision` 后无法被回答，只能暂停或取消。请确认：是新增 `POST /agent/runs/{run_id}/decisions`，还是先开放 `full_access` / `review_for_me` 模式？在此之前前端不会制作审批表单。

### B. workflow 无法发现

- `workflow_name` 是 `Identifier`（`^[A-Za-z0-9][A-Za-z0-9_.:-]*$`），`workflow_version` 是 `^[1-9][0-9]*(?:\.[0-9]+){0,2}$`，都只有格式校验，没有枚举来源。
- 前端目前固定发送 `job_research` / `1`，无法校验它是否是服务端可执行的工作流。请提供工作流清单接口或稳定约定；在此之前不会制作工作流选择器。

### C. 事件类型清单

- 当前仅观察到 `run.created`、`run.pause_requested`、`run.paused`、`run.pause_cancelled`、`run.resumed`、`run.cancel_requested`、`run.cancelled`。
- 请确认 Run 真正执行后会追加哪些事件类型及其 `payload` 形状。前端对未知类型按原始标识展示而不丢弃，但需要契约才能做有意义的渲染。
- 事件只能轮询（`after_sequence` + `limit`），是否计划提供 SSE 或 WebSocket？

## P0：权限下发

- `GET /auth/me` 的 `WorkspaceAccessItem` 只返回 `role`，不返回权限集合。前端只能在 `src/features/auth/permissions.ts` 复刻后端 `PERMISSION_ROLES`（16 权限 × 6 角色），并用测试解析后端源码比对以防漂移。
- 请确认能否在 `WorkspaceAccessItem` 增加 `permissions: string[]`，由服务端下发。这样前端不再维护第二份矩阵，`reviewer_can_run_agent` 这类工作区级开关也能自动反映在界面上。
- 另请确认 `GET /resumes/{resume_id}` 使用 `data.manage` 而非 `data.read` 是否有意：`analysis.run` 包含 analyst 与 reviewer，这两个角色能创建简历匹配却读不到简历本身。

## P0：契约一致性

### 1. required 与 nullable

- `Task.created_at`、`Task.updated_at` 在后端响应模型中必填，但 OpenAPI `Task.required` 未包含。
- `Task.message`、`Task.result`，以及 `DataSource.base_url`、`license`、`description` 在后端允许 `null`，OpenAPI nullable 描述不完整。
- `JobSummary.updated_at` 在后端允许 `null`，需要同步 OpenAPI。
- 请以仓库 OpenAPI 作为唯一事实来源，并在后端模型变化时同步更新。

### 2. result 与 result_id

- OpenAPI 和前端详情保留 `result_id`，共享 Mock 返回该字段，但仓库详情路由当前没有赋值。
- 请确认 `result_id` 的生成时机、引用资源、nullable 规则和旧任务兼容方式。
- 请给出 `result` 的稳定 Schema，并说明它与 `accepted_count`、`rejected_count`、`processed_count`、`failed_count` 的关系。

### 3. 错误响应

- 请统一 `400`、`404`、`409`、`422`、`429`、`500/503` 的使用边界和错误码。
- `rerun`、`retry-failed` 需要稳定的“任务未终止”“没有可处理条目”“重复提交/冲突”样本。
- 条目明细需要稳定的 `error_code` 与用户可理解说明的映射规则。

### 4. 统一审核身份与联调样本

- fields 只有 GET/POST `/fields`、GET/PATCH `/fields/{code}` 四个领域专用操作；提交、审核、发布和归档统一使用 `GET /review-items` 与 `POST /review-items/{resource_type}/{resource_id}/transitions`。
- 后端已确认审核应作为独立页面，不作为 fields 子页面；前端会按 review item 的 `allowed_actions` 展示动作。
- transition 请求要求 `action`、`expected_status`、`actor_id` 和可选 `note`，其中 reject/archive 必须提供 note。请确认 `actor_id` 来自认证用户、服务端注入还是临时演示身份；确认前前端不发送生命周期写请求。
- 请提供覆盖六态、note-required、404、409 的稳定无污染样本，并说明审核动作对岗位版本、技能和领域是否使用同一权限规则。
- 前端独立审核中心已接入 `GET /review-items` 并完成只读联调；当前只展示 `allowed_actions`，上述身份与样本确认完成前不会开放动作按钮。

## P1：异步任务与部署

### 5. Worker 与轮询 SLA

- Worker 是否在所有 API 部署环境中随应用启动；多实例如何避免重复处理。
- `pending → running` 的目标时间、进度更新频率和 stale running 恢复规则。
- 前端对 `pending`/`running` 每 3–5 秒轮询是否可接受。
- 是否计划提供活动任务摘要、`updated_since`、SSE 或 WebSocket。

### 6. 列表排序与分页稳定性

- `/imports` 默认排序字段和稳定次级排序。
- 轮询或新增任务期间，页码分页是否可能重复或遗漏记录。
- Dashboard“最近任务”的正式排序定义。

### 7. inactive 数据源

- 当前仓库 `source_exists` 只检查记录存在，不检查 `status`。
- 请确认 inactive 数据源创建导入任务时应返回的错误和错误码。
- 数据源在任务创建后、Worker 处理前失效时的处理规则。
- 前端当前可以禁用入口并提示，但服务端仍需做最终校验。

## P0：契约与实现的双向差集

以 `contracts/api/openapi.yaml`（80 个操作）与 `backend/src/artifex/api/routers/`（72 条路由）对比：

### 契约声明但后端没有实现（11 个操作）

- 新兴岗位：`POST /emerging-jobs/discover`、`GET /emerging-jobs/candidates`、`GET /emerging-jobs/candidates/{id}`、`POST /emerging-jobs/candidates/{id}/promote`
- 岗位演化：`POST /jobs/{job_id}/evolution/analyze`、`GET /jobs/{job_id}/evolution/latest`、`POST /jobs/{job_id}/evolution/{id}/approve`（`artifex/evolution/__init__.py` 是空文件）
- 评测：`GET /evaluation/datasets`、`POST /evaluation/runs`、`GET /evaluation/runs/{id}`、`GET /evaluation/runs/{id}/failures`

请确认这三块是排期中还是应从契约撤下。未定档前前端不投入实现。

### 后端实现但契约没有声明（3 个操作）

- `GET /matches`、`GET /recommendations/{recommendation_id}`、`GET /learning-paths/{learning_path_id}`

这三条都是前端匹配功能的依赖项，缺失导致无法用契约验证该功能，请补进 OpenAPI。

### 已修正的前端漂移

- 前端 `SkillCategory` 曾是 10 值旧分类法（`programming_language` / `framework` / …），与后端和契约的 22 值分类法（`software_development` / `data_ai` / …）零重叠，`POST /skills` 必然被拒。已于 2026-08-14 对齐，并由 `src/features/skills/skillCategory.test.ts` 同时比对后端枚举与 OpenAPI 锁定。

## P1：Mock 与联调样本

### 8. 共享 Mock 同步

- 仓库 OpenAPI 当前 80 个操作；共享 Mock 当前未通过 Vite 代理暴露可读取的 OpenAPI 路径，请提供最新操作清单或同步方式。
- 本地 Mock 已补齐 `/agent/*`、`/resume-skill-candidates`、`/workspaces/{id}` 治理三组路由，覆盖 403 / 400 / 404 / 409 分支，仅用于证明请求形状与界面分支。
- 本地 Mock 实现了 `GET /jobs/{job_id}/evidence-quality`，但真实后端没有该路由，前端会捕获 404 后走客户端回退。请勿据此认为该能力已可用。
- 请避免共享 Mock 独有字段被误认为真实后端能力。

### 9. 稳定任务样本

需要可重复的：

- `pending`、`running`、`succeeded`、部分失败、全部失败、`cancelled`；
- 无 `result`、有 `result`、有/无 `result_id`；
- `rerun` 成功/冲突、`retry-failed` 成功/无可重试条目；
- 列表、详情和条目明细对同一 `task_id` 的状态、进度、统计和时间保持一致。

## 已解决，不再重复询问

- `GET /jobs` 已进入真实后端、正式 OpenAPI 和共享 Mock。
- 导入 Worker 已在应用生命周期中启动。
- `/imports/{task_id}/items`、`rerun`、`retry-failed` 已进入真实后端和正式 OpenAPI。
- fields 四个 CRUD 操作以及 review 两个统一审核操作已进入真实后端和正式 OpenAPI；旧的 fields/jobs/skills 专用 publish 路由及 fields archive 路由明确不再注册。

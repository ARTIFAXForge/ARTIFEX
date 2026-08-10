# 前后端待确认清单

> 更新时间：2026-07-23
> 用途：仅记录前端无法单方面决定、必须由后端或契约维护方确认的问题。已在仓库代码中确定的接口不再重复提问。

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

## P1：Mock 与联调样本

### 8. 共享 Mock 同步

- 仓库 OpenAPI 当前 46 个操作；共享 Mock 当前未通过 Vite 代理暴露可读取的 OpenAPI 路径，请提供最新操作清单或同步方式。
- fields 四个 CRUD、review 两个统一审核操作，以及任务条目明细、rerun、retry-failed 已进入正式契约；审核写操作仍需要明确身份来源和稳定无污染样本。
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

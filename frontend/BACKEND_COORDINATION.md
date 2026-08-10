# 前后端待确认清单

> 更新时间：2026-08-07
> 用途：仅记录前端无法单方面决定、必须由后端或契约维护方确认的问题。已在仓库代码中确定的接口不再重复提问。
>
> AI 原生工作台说明：拟议 Session / Run / Event / Runtime Approval / Artifact 契约统一见 [`DESIGN_SYSTEM.md`](./DESIGN_SYSTEM.md) 第 9.7-9.9 节；在 OpenAPI 和真实后端落地前，前端不得把这些对象表现为可用能力。

## 本轮契约同步结果

- 运行时 FastAPI 当前暴露 22 个路径、28 个操作；静态 OpenAPI 包含 39 个路径、46 个操作，其中多出的 18 个操作仍属于规划能力，前端没有把它们伪装成可用入口。
- `GET /jobs` 的 `status` 查询参数已同步到静态 OpenAPI；岗位筛选、详情字段和 `PATCH core_responsibilities` 已与运行时一致。
- `DataSource.base_url/license/description` 与 `Skill.description` 的 nullable 语义已同步；创建请求同时补齐运行时的长度和 URI 约束。
- 导入任务的 required / nullable 字段已一致，`created_at`、`updated_at`、`message`、`result_id`、`result` 不再存在结构漂移。
- 图谱查询、`{rebuild,label}` 快照创建、完整 JSON 快照导出已改用运行时专用 Schema；前端与静态契约均不再传递旧的 `view/level/format` 参数。
- 前端当前封装运行时全部 28 个操作，并为其中 26 个提供可见交互；审核 transition 因可信 `actor_id` 尚未接入而保持只读边界。

## P0：仍需后端或认证体系确认

### 1. result 与 result_id

- OpenAPI 和前端详情保留 nullable `result_id`，共享 Mock 返回该字段，但仓库详情路由当前没有赋值。
- 请确认 `result_id` 的生成时机、引用资源和旧任务兼容方式。
- 请给出 `result` 的稳定 Schema，并说明它与 `accepted_count`、`rejected_count`、`processed_count`、`failed_count` 的关系。

### 2. 错误响应

- 请统一 `400`、`404`、`409`、`422`、`429`、`500/503` 的使用边界和错误码。
- `rerun`、`retry-failed` 需要稳定的“任务未终止”“没有可处理条目”“重复提交/冲突”样本。
- 条目明细需要稳定的 `error_code` 与用户可理解说明的映射规则。

### 3. 统一审核身份与联调样本

- fields 只有 GET/POST `/fields`、GET/PATCH `/fields/{code}` 四个领域专用操作；提交、审核、发布和归档统一使用 `GET /review-items` 与 `POST /review-items/{resource_type}/{resource_id}/transitions`。
- transition 请求要求 `action`、`expected_status`、`actor_id` 和可选 `note`，其中 reject/archive 必须提供 note。可信身份来源明确前，前端不发送生命周期写请求。
- 独立审核中心已完成只读联调并严格展示服务端 `allowed_actions`；访问函数保留，但动作按钮不会制造临时演示身份。
- 请提供覆盖六态、note-required、404、409 的稳定无污染样本，并说明岗位版本、技能和领域是否使用同一权限规则。

## P1：异步任务与部署

### 4. Worker 与轮询 SLA

- Worker 是否在所有 API 部署环境中随应用启动；多实例如何避免重复处理。
- `pending → running` 的目标时间、进度更新频率和 stale running 恢复规则。
- 前端对 `pending`/`running` 每 3–5 秒轮询是否可接受。
- 是否计划提供活动任务摘要、`updated_since`、SSE 或 WebSocket。

### 5. 列表排序与分页稳定性

- `/imports` 默认排序字段和稳定次级排序。
- 轮询或新增任务期间，页码分页是否可能重复或遗漏记录。
- 任务工作台“最近导入”的正式排序定义。

### 6. inactive 数据源

- 当前仓库 `source_exists` 只检查记录存在，不检查 `status`。
- 请确认 inactive 数据源创建导入任务时应返回的错误和错误码。
- 数据源在任务创建后、Worker 处理前失效时的处理规则。
- 前端当前可以禁用入口并提示，但服务端仍需做最终校验。

## P1：Mock 与联调样本

### 7. 共享 Mock 同步

- 仓库 OpenAPI 当前 46 个操作；共享 Mock 覆盖前端本轮使用的运行时能力，但仍不把规划操作作为可用功能。
- fields 四个 CRUD、review 两个统一审核操作，以及任务条目明细、rerun、retry-failed 已进入正式契约；审核写操作仍需要明确身份来源和稳定无污染样本。
- 请避免共享 Mock 独有字段被误认为真实后端能力。

### 8. 稳定任务样本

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
- `GET /jobs` 的 `status`、岗位详情 / 更新字段、图谱运行时 Schema 已与静态 OpenAPI 收敛。
- 数据源和技能描述类字段的 nullable 语义已通过契约回归测试锁定。

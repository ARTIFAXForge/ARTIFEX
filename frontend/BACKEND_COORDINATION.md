# 前后端待确认清单

> 更新时间：2026-08-10
> 用途：只记录前端无法单方面决定、必须由后端或契约维护方确认的问题。仓库代码与正式契约已经确定的能力列入“已解决”，不再以旧操作数或旧覆盖率描述现状。
>
> AI 原生工作台说明：拟议 Session / Run / Event / Runtime Approval / Artifact 契约统一见 [`DESIGN_SYSTEM.md`](./DESIGN_SYSTEM.md) 第 9.7—9.9 节；在 OpenAPI 和真实后端落地前，前端不得把这些对象表现为可用能力。

## 当前契约同步结果

- 岗位、数据源、导入、领域、技能、图谱、审核与审计等当前前端使用的能力，均以仓库 OpenAPI、真实 Router/Schema 和页面实际调用共同核对；不再用易漂移的路径数、操作数或百分比代表完成度。
- Cookie Session 身份链路已接入：前端通过真实登录、`/auth/me` 与登出接口维护会话；工作区切换只更新后续请求携带的 `X-Workspace-ID`，不调用不存在的切换接口。
- 审核 transition 请求只包含 `action`、`expected_status` 和可选 `note`；`actor_id` 由后端从可信 `principal` 注入。客户端不得提交、覆盖或伪造 `actor_id`。
- 前端同时检查服务端 `allowed_actions` 与当前角色后开放动作；`reject`、`archive` 必须填写 `note`，并处理 `403`、`404`、`409` 与重复提交。
- `GET /jobs` 的 `status` 查询、岗位详情/更新字段、数据源与技能 nullable 语义、导入任务字段及图谱运行时 Schema 已与当前契约收敛。
- Mock 只用于本地预览请求形状、状态切换和界面分支；它不能证明真实 FastAPI 中间件、Cookie/CSRF 属性、数据库事务、权限策略、后台 Worker 或第三方 SSO 已部署可用。

## P0：仍需真实部署确认

### 1. `result` 与 `result_id`

- OpenAPI 和前端详情保留 nullable `result_id`，Mock 返回该字段，但真实生成和赋值时机仍需部署样本确认。
- 请确认 `result_id` 引用资源、生成时机和旧任务兼容方式。
- 请给出 `result` 的稳定 Schema，并说明它与 `accepted_count`、`rejected_count`、`processed_count`、`failed_count` 的关系。

### 2. 错误响应

- 请统一 `400`、`403`、`404`、`409`、`422`、`429`、`500/503` 的使用边界和稳定错误码。
- `rerun`、`retry-failed` 需要稳定的“任务未终止”“没有可处理条目”“重复提交/状态冲突”样本。
- 条目明细需要稳定的 `error_code` 与用户可理解说明的映射规则。

### 3. Cookie Session 与统一审核的真实联调样本

- fields 的领域专用接口负责读取、创建和编辑；提交、审核、发布和归档统一使用 `GET /review-items` 与 `POST /review-items/{resource_type}/{resource_id}/transitions`。
- 服务端已经从认证 `principal` 注入审核 `actor_id`，该安全边界不得退回到前端表单或请求体。
- 前端已按 `allowed_actions + 角色` 开放 transition；`reject`、`archive` 的 `note` 必填，并覆盖 `403`、`404`、`409`、刷新与防重复提交。
- 仍需真实部署提供覆盖多角色、六态、note-required、失效 Cookie、权限拒绝、资源不存在与并发冲突的稳定无污染样本，并验证审计记录中的 actor 来自当前 principal。
- 第三方 SSO 只有在真实提供方回调、Cookie 建立和错误回退均完成端到端验证后，才能宣称已接入；Mock 或仅展示入口不能作为证据。

## P1：异步任务与部署

### 4. Worker 与轮询 SLA

- Worker 是否在所有 API 部署环境中随应用启动；多实例如何避免重复处理。
- `pending -> running` 的目标时间、进度更新频率和 stale running 恢复规则。
- 前端对 `pending`/`running` 的退避轮询频率是否满足部署容量要求。
- 是否计划提供活动任务摘要、`updated_since`、SSE 或 WebSocket。

### 5. 列表排序与分页稳定性

- `/imports` 默认排序字段和稳定次级排序。
- 轮询或新增任务期间，页码分页是否可能重复或遗漏记录。
- 任务工作台“最近导入”的正式排序定义。

### 6. inactive 数据源

- 当前仓库 `source_exists` 只检查记录存在，不检查 `status`。
- 请确认 inactive 数据源创建导入任务时应返回的错误和错误码。
- 数据源在任务创建后、Worker 处理前失效时的处理规则。
- 前端可以禁用入口并提示，但服务端仍需做最终校验。

## P1：Mock 与联调样本

### 7. Mock 同步边界

- Mock 应覆盖前端当前使用的成功、权限拒绝、缺失、冲突和校验分支，但不得把规划能力或 Mock 独有字段表现为真实后端能力。
- transition Mock 可证明页面发出的请求体不含 `actor_id`、note 校验和本地状态切换；不能证明 FastAPI 从 principal 注入身份、真实权限策略、事务并发、Cookie 安全或第三方 SSO。
- 契约变更后应以正式 OpenAPI、后端 Schema/Router 和集成测试阻止 Mock 漂移，而不是比较容易过期的操作总数。

### 8. 稳定任务样本

需要可重复的：

- `pending`、`running`、`succeeded`、部分失败、全部失败、`cancelled`；
- 无 `result`、有 `result`、有/无 `result_id`；
- `rerun` 成功/冲突、`retry-failed` 成功/无可重试条目；
- 列表、详情和条目明细对同一 `task_id` 的状态、进度、统计和时间保持一致。

## 已解决，不再重复询问

- Cookie Session 当前用户、工作区选择与登出链路已进入前后端实现。
- 审核 `actor_id` 已明确由后端认证 principal 注入；前端请求体不得包含该字段。
- review 列表与 transition 已进入真实后端和正式 OpenAPI；前端不再保持“只读审核中心”。
- `GET /jobs` 已进入真实后端、正式 OpenAPI 和 Mock。
- 导入 Worker 已在应用生命周期中启动；`items`、`rerun`、`retry-failed` 已进入真实后端和正式 OpenAPI。
- fields 领域接口与统一 review 生命周期接口已明确分工；旧的 fields/jobs/skills 专用 publish 路由及 fields archive 路由不再注册。
- 岗位筛选/详情字段、图谱运行时 Schema、数据源和技能描述类字段的 nullable 语义已有契约与回归证据。

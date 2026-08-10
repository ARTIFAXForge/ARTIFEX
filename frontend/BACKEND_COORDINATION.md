# 前后端待确认清单

> 更新时间：2026-08-10
> 用途：只记录前端无法单方面决定、必须由后端或契约维护方确认的问题。仓库代码与正式契约已经确定的能力列入“已解决”，不再以旧操作数或旧覆盖率描述现状。
>
> AI 原生工作台说明：拟议 Session / Run / Event / Runtime Approval / Artifact 契约统一见 [`DESIGN_SYSTEM.md`](./DESIGN_SYSTEM.md) 第 9.7—9.9 节；在 OpenAPI 和真实后端落地前，前端不得把这些对象表现为可用能力。

## 当前契约同步结果

- 岗位、数据源、导入、领域、技能、图谱、审核与审计等当前前端使用的能力，均以仓库 OpenAPI、真实 Router/Schema 和页面实际调用共同核对；不再用易漂移的路径数、操作数或百分比代表完成度。
- Cookie Session 身份链路已接入：前端通过真实登录、`/auth/me` 与登出接口维护会话；工作区切换只更新后续请求携带的 `X-Workspace-ID`，不调用不存在的切换接口。
- 本轮前端已补齐 `/accept-invitation` 邀请接受、无工作区账号通过 `POST /organizations` 创建首个组织/工作区，以及当前账号 SSO 身份查询、绑定与解绑 UI；这些结论只描述前端分支和仓库接口存在，不代表真实部署已经验收。
- 登录、Owner 初始化或邀请接受签发会话后，前端会单独恢复 `/auth/me`；认证方式发现失败不再阻断有效会话恢复，缺失 CSRF 或新会话恢复失败会进入可重新检查/重新登录的受限状态，不继续开放业务写入。
- 审核 transition 请求只包含 `action`、`expected_status` 和可选 `note`；`actor_id` 由后端从可信 `principal` 注入。客户端不得提交、覆盖或伪造 `actor_id`。
- 前端同时检查服务端 `allowed_actions` 与当前角色后开放动作；`reject`、`archive` 必须填写 `note`，并处理 `403`、`404`、`409` 与重复提交。
- `GET /jobs` 的 `status` 查询、岗位详情/更新字段、数据源与技能 nullable 语义、导入任务字段及图谱运行时 Schema 已与当前契约收敛。
- Mock 只用于本地预览请求形状、状态切换和界面分支；它不能证明真实 FastAPI 中间件、Cookie/CSRF 属性、数据库事务、权限策略、后台 Worker 或第三方 SSO 已部署可用。

## P0：仍需真实部署确认

### 身份闭环交接（本轮前端已落地）

前端已完成以下可交付面，不需要后端再补页面或本地交互：

- `/accept-invitation` 接受邀请：HTML 首个脚本会在应用模块、favicon 和认证请求启动前把一次性 token 捕获到内存并从地址栏移除，同时使用 `Referrer-Policy: no-referrer`；显示名称、密码和确认密码按契约校验；覆盖已登录/未登录账号、`400/401/403/409/410`、网络错误、服务错误和提交防重。
- 已登录但没有工作区时可提交 `organization_name + workspace_name` 创建首个组织与工作区，成功后重新读取 `/auth/me` 进入工作台。
- 用户菜单中的“账号与登录方式”面板会读取 `GET /users/me/sso-identities`，调用绑定 authorize 和解绑接口；授权地址必须匹配 provider 官方 HTTPS 主机、`operation=bind` 且未过期。
- SSO 登录/绑定回调会给出中文反馈并清理回调参数；绑定成功查询参数必须匹配短期 pending 元数据，并在 `GET /users/me/sso-identities` 确认 provider 已绑定后才显示成功。绑定错误回调缺少 provider/operation 时，前端仅用短期 `sessionStorage` 元数据做面板路由提示，它不是认证依据。
- Node 纯逻辑/Mock 契约、Vitest + React Testing Library 组件测试与 Playwright 本地预览入口已经分层；Mock 和本地浏览器通过只能作为前端证据。

后端与部署仍必须完成并给出证据：

- **同源 HTTPS 与 Cookie/CSRF**：确认生产前端/API 同源或明确可信代理边界，验证 `Secure`、`HttpOnly`、`SameSite`、CSRF Cookie/响应字段、过期、撤销、跨标签页和反向代理头行为；前端不能修复错误的部署 Cookie 属性。
- **三家 provider 配置**：为飞书、钉钉、微信配置真实凭据、provider 回调 URI、登录成功目标、绑定成功目标和错误目标；目标必须是允许的 HTTPS 前端地址，并分别验证开发、测试和生产环境。
- **真实 SSO E2E**：逐 provider 覆盖登录、首次建号、已有账号登录、绑定、重复绑定、身份冲突、取消授权、过期/复用 state、解绑、最后一种登录方式保护、登出与 Cookie 恢复；不得用 Mock authorize URL 或 Router 单测代替。
- **邀请投递与 SSO-only 策略**：明确一次性 token 如何生成可用前端链接并安全投递；当前前端已阻止 token 进入后续 Referer，但最初的含 token 文档请求仍可能进入代理访问日志，建议后端改为 fragment 交付或一次性短链交换。对禁用密码的组织，定义受邀用户如何通过 SSO 接受邀请；明确“同邮箱密码账号 + 第三方身份”、已有 SSO 用户和邀请成员之间的账号合并/冲突/恢复规则。
- **回调错误上下文**：当前错误重定向只有 `sso_result=error&error=...`。请确认是否稳定补充 `operation` 和 `provider`，避免无 `sessionStorage`、跨标签页或存储被禁用时无法把绑定错误准确送回账号面板。
- **OpenAPI 漂移**：对静态 OpenAPI、FastAPI 生成 OpenAPI、Pydantic Schema 与错误映射执行逐字段 diff；优先统一邮箱长度（静态契约当前为 `maxLength: 320`，前端按 254 校验）、邀请/组织/SSO 的所有响应码，以及成功/错误回调查询参数。

以上项目完成前，前端只能表述为“身份闭环 UI 与请求已就绪”，不能表述为“生产登录闭环或第三方 SSO 已完成”。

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
- 认证 Mock 可证明邀请接受、首个组织创建、SSO 身份列表/绑定/解绑的请求形状、前端恢复分支和界面反馈；不能证明邀请 token 的数据库一次性事务、组织创建并发、账号合并、真实 provider 回调或生产 Cookie/CSRF。
- 契约变更后应以正式 OpenAPI、后端 Schema/Router 和集成测试阻止 Mock 漂移，而不是比较容易过期的操作总数。

### 8. 稳定任务样本

需要可重复的：

- `pending`、`running`、`succeeded`、部分失败、全部失败、`cancelled`；
- 无 `result`、有 `result`、有/无 `result_id`；
- `rerun` 成功/冲突、`retry-failed` 成功/无可重试条目；
- 列表、详情和条目明细对同一 `task_id` 的状态、进度、统计和时间保持一致。

## 已解决，不再重复询问

- Cookie Session 当前用户、工作区选择与登出链路已进入前后端实现。
- 邀请接受、组织创建和 SSO 身份管理 Router/Schema 已存在，前端页面与请求入口也已接入；后续问题归为真实部署、策略和契约一致性验证，不再要求前端制作页面占位。
- 审核 `actor_id` 已明确由后端认证 principal 注入；前端请求体不得包含该字段。
- review 列表与 transition 已进入真实后端和正式 OpenAPI；前端不再保持“只读审核中心”。
- `GET /jobs` 已进入真实后端、正式 OpenAPI 和 Mock。
- 导入 Worker 已在应用生命周期中启动；`items`、`rerun`、`retry-failed` 已进入真实后端和正式 OpenAPI。
- fields 领域接口与统一 review 生命周期接口已明确分工；旧的 fields/jobs/skills 专用 publish 路由及 fields archive 路由不再注册。
- 岗位筛选/详情字段、图谱运行时 Schema、数据源和技能描述类字段的 nullable 语义已有契约与回归证据。

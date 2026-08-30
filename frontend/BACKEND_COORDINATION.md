# 前后端协同状态与待验证清单

> 核对日期：2026-08-28
> 代码基线：`origin/main@6ae554d`
> 用途：只保留当前仍需联调、取证或产品决策的问题。2026-08-14 的路由差集和 Agent
> 阻断项已解决，不再作为开发结论。

## 1. 当前结论

- 静态 OpenAPI 与当前 FastAPI 运行时均为 **133 paths / 152 operations**，双向差集为 0。
  这证明当前 checkout 的路由契约一致，不代表目标服务器已部署同一版本。
- Agent 已具备 Session、Message、Run、Run Event、Workspace WebSocket、暂停/恢复/取消、
  结构化追问，以及 `GET /agent/actions/{action_id}` 和
  `POST /agent/actions/{action_id}/decision`。开发态 `/agent-test` 已接入 Action 脱敏摘要、
  版本/摘要绑定和批准/拒绝，旧“后端没有决策出口”结论作废；正式 `/app` Agent 页面仍缺
  这组 R2 交互。
- 新岗位生成和既有岗位能力优化已进入岗位库页面，分别调用直接生成发布和直接优化发布
  接口；它们不走岗位业务审核队列。Agent 对 R2 Tool 的动作审批是另一条安全边界。
- 数据源编辑、手工导入、归档、恢复和删除已有页面与后端事务；岗位自身只有归档/恢复，
  没有单岗位硬删除接口。
- JD 内容复用 v4 只比较不同数据源。同一数据源内重复不生成跨源关系，也不能在界面写成
  “抄袭”。

当前业务完成度和禁止外推的口径统一见
[`current-implementation-status.md`](../docs/evaluation/current-implementation-status.md)。

## 2. 已解决的旧问题

| 旧问题 | 当前状态 |
| --- | --- |
| Agent 只有 7 条路由、后端无法提交决定 | 已新增 Action 查询/决定、事件恢复和观测/放量接口；开发态验证页已接入 |
| Agent 只能轮询事件 | 已有只下行 Workspace WebSocket；GET 只用于首次加载、断线恢复和校准 |
| 新兴岗位、岗位演化、评测只存在静态契约 | Router、Schema 和前端业务入口均已实现；新岗位生成与岗位优化走直接发布主流程 |
| `GET /matches`、推荐/学习路径详情未进 OpenAPI | 当前静态/运行时 OpenAPI 已无双向差集 |
| JD 质量页依赖 Mock 独有回退 | 真实质量、原因和证据接口已接入；Mock 仍只证明本地预览 |
| 数据源只有创建/列表 | 已实现编辑、爬取配置、手工导入、归档、恢复和删除 |
| Agent Tool Registry 为空或只有匹配写入 | 当前 Registry 为 25 个精确 Tool：20 个 R1 读 Tool、5 个 R2 写 Tool |

## 3. 当前仍需后端或部署证据确认

### P0：真实部署闭环

1. 在目标同源 HTTPS 环境验证 Cookie Session、CSRF、邀请、Workspace 切换和三家 SSO
   登录/绑定/解绑；本地 Mock 与开发免登录不能替代该证据。
2. 使用真实 PostgreSQL、Worker、Outbox、Neo4j、Qdrant 和外部 LLM 跑通导入、抽取、
   图投影、Agent R2 Action 和失败恢复；HTTP `200/202` 不能代替最终业务行与 Receipt。
3. 在冻结数据集执行 120 条 JD、100 份简历和 100 个人岗对的正式推理。当前只能说
   验收语料已准备，不能提前写三项准确率 `>=90%`。
4. 生成全仓覆盖率报告后再判断是否达到 60%；测试数量或定向测试通过不能代替覆盖率。

### P1：契约和产品硬化

1. `/auth/me` 当前返回角色和 `reviewer_can_run_agent`，不返回展开后的权限集合；前端仍按
   `PERMISSION_ROLES` 镜像做导航预判，并用测试与后端源码比对。服务端权限校验始终是最终
   权威；若要消除双份矩阵，应另行扩展响应契约。
2. `workflow_name` / `workflow_version` 仍是格式受限的运行元数据，没有可发现的 Workflow
   Catalog。当前工作台固定使用 `job_research / 1.0.0`，不影响现有闭环，但在新增多工作流
   选择器前需要正式目录契约。
3. Import `Task.result_id` 仍是 nullable，当前真实组装链路未生成稳定业务结果引用。前端必须
   以任务状态、条目和 `result` 为事实，不能依赖 Mock 的 `result_id`。
4. 继续用真实数据量验证异步任务的启动延迟、退避轮询、稳定排序、分页并发、stale
   `running` 恢复和重跑/失败重试冲突语义；这些属于部署 SLA，不应由前端猜测。
5. “新岗位发现”已独立成页并接真实接口，导航中不再有 `planned` 条目。“岗位动态”整块已下线，
   `/dashboard/posting-trend` 与 `/dashboard/role-growth-by-source` 因此没有前端消费方（已在
   `openapiContract.test.ts` 的 unwiredEndpoints 里签字）。截图和演示脚本按现状同步。
6. 正式 `/app` Agent 页面已改为对话式，仍具备 R2 Action 脱敏摘要与批准/拒绝；常驻工件面板
   已下线，`/agent/runs/{run_id}/artifacts` 与 `/jobs/{job_id}/evolution/*` 随之没有前端消费方。
   仍需在真实部署验证 Receipt 与领域资源终态，HTTP 成功不等于业务完成。

## 4. 联调证据规则

- OpenAPI 只证明请求/响应契约；运行时 Router diff 证明当前源码注册情况；两者都不证明
  目标环境版本或外部依赖健康。
- Mock 只证明本地前端分支和内存状态流转，不证明 Cookie 属性、数据库事务、权限、Worker、
  LLM、图数据库或 SSO。
- `queued`、`waiting_decision`、Outbox 已写入和 HTTP 成功都不是业务完成。必须继续回读 Run
  终态、Tool Receipt 和领域资源。
- Dashboard 遇到无证据或分母为 0 时保留 unavailable/空值，不把未知渲染为 `0%`。
- 当前岗位发布链路、历史实验与未验证指标必须分开书写；正式报告统一引用
  [`xh-202621-acceptance-test-plan.md`](../docs/evaluation/xh-202621-acceptance-test-plan.md)。

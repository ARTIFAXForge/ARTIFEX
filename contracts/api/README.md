# API Contracts

本目录保存前后端共同遵守的 API 契约。

## 文件说明

```text
contracts/api/
├── openapi.yaml
└── examples/
```

- `openapi.yaml`：接口路径、请求参数、响应结构、错误响应和 schema 定义。
- `examples/`：前端可直接使用的 mock JSON，所有文件都使用统一响应格式。
- `/jobs/{job_id}/extraction`：AI 抽取当前完整快照、人工修订、历史 Revision 和恢复；
  使用 `If-Match` 做 CAS、`Idempotency-Key` 做幂等，响应的 `ETag` 是当前 revision_no。
- `PATCH /jobs/{job_id}` 仅更新岗位人工备注 `note`；岗位结构化内容统一通过
  `/jobs/{job_id}/extraction` 的抽取 Revision 接口修改。
- 岗位有两条创建入口：`POST /imports/job-postings` 接收 `raw_jd` 并异步执行
  AI 抽取，`POST /jobs` 接收人工录入的结构化岗位数据。两条路径最终写入同一张
  `jobs` 表和同一个 Job 创建服务。
- `job_number` 是后端生成的只读业务字段，只出现在岗位响应中，不出现在任何 Create
  或 Update Request；导入请求中的 `external_id` 仅用于来源去重，不是岗位编号。
- 岗位响应包含可空的人工备注 `note`；备注不参与岗位身份、去重或 AI 抽取。
- `/review-items` 和简历技能候选审核接口已移除。AI 抽取、简历目录外技能和全局 canonical Skill 直接生效；历史数据库中的状态字段仅为兼容旧数据保留，不再代表可调用的审批流程。
- 可归档资源：`POST /jobs/{job_id}/archive`、`POST /skills/{skill_id}/archive`、`POST /fields/{code}/archive`、`POST /resumes/{resume_id}/archive`、`POST /resume-skills/{resume_skill_id}/archive`。
- 可取消归档资源：`POST /jobs/{job_id}/unarchive`、`POST /skills/{skill_id}/unarchive`、`POST /fields/{code}/unarchive`、`POST /resumes/{resume_id}/unarchive`、`POST /resume-skills/{resume_skill_id}/unarchive`。
- 岗位、领域和全局 canonical Skill 恢复为 `published`；简历和简历技能恢复为有效状态；已合并的来源技能不允许恢复。
- 抽取 Revision 的数据快照 schema 见 [extraction-revision.schema.json](../data/extraction-revision.schema.json)。
- Agent 前端联调总指南见 [Agent 前端接入 API 文档](../../docs/architecture/agent-frontend-api.md)，包括 HTTP/WS、消息 content、状态机、幂等和断线恢复。
- `/agent/events` 的 `x-websocket`：描述只下行的 Workspace Agent 事件流、
  鉴权、查询参数、服务端消息和关闭码；WebSocket 不属于 OpenAPI 原生能力，
  因此使用扩展字段记录契约。

## 前端开发方式

前端后端未完成时，优先使用 `examples/` 中的数据完成页面和交互。

建议流程：

1. API client 的类型和字段以 `openapi.yaml` 为准。
2. 页面开发时使用 `examples/*.json` 作为 mock 响应。
3. 后端接口完成后，将 mock base URL 切换为真实 API base URL。
4. 如果真实响应和 `openapi.yaml` 不一致，以契约为准修正后端或提交契约变更。

## Mock 覆盖范围

当前示例覆盖：

- 服务健康检查。
- 数据源列表、导入任务和逐条失败明细。
- 岗位列表和岗位详情。
- 岗位抽取当前 Revision 和人工修改请求。
- 新岗位发现候选。
- 既有岗位能力演化。
- 技能列表。
- 岗位图谱和领域全景图谱。
- 简历解析。
- 人岗匹配。
- 改进建议和学习路径。
- 评测集、评测结果和失败样本。
- 审计日志。
- 资源归档结果。
- Agent 会话、Run、消息、Run 事件和 Workspace 事件恢复。
- Agent WebSocket ready、event 和 resync-required 服务端帧。
- 参数校验错误。

# AI 抽取 Revision 与 Neo4j Desired-State 投影

> 文档版本：2026-08-16
> 适用范围：source-posting 岗位的 AI 抽取、人工完整快照修订、历史恢复和图谱投影。

## 目标与边界

AI 抽取结果在以下确定性检查全部通过后直接生效：结构化 JSON/Pydantic 校验、字段
规范化、Evidence 引用校验、技能去重和 payload digest 计算。AI 抽取不再创建
`ReviewItem`，也不再经历 `pending → approve/reject → publish`。

本流程不改变：

- Agent 的 `ActionRequest`、`ActionDecision`、`waiting_decision`、`data_sources.create@1`
  及其独立权限、幂等和审计边界；
- 概念岗位、全局 Skill、Occupation Field 的通用审核工作流；
- Qdrant、Embedding 和前端页面实现。

## 数据流

```mermaid
flowchart LR
    A[ExtractionRun / LLM] --> B[Schema + Evidence + Normalization]
    B --> C[Immutable ExtractionRevision]
    C --> D[PostgreSQL Current pointer]
    D --> E[Relational current projection]
    C --> F[graph_projection_states Desired]
    F --> G[Batch GraphProjectionWorker]
    G --> H[Neo4j Job projection]
    C --> I[Audit + extraction.revision.changed]
```

PostgreSQL 是唯一事实源。Neo4j 只保存可丢弃、可重建的查询投影，Qdrant 不在本次
Revision 边界内。

## Revision 聚合

`extraction_revisions` 的一行代表一条 JD 的完整快照，而不是一个字段、技能或
Evidence。payload 至少包括岗位名称、领域、等级、定义、职责、场景、完整技能关系、
技能属性、Evidence ID、总体置信度和警告。

Revision 具备以下不可变元数据：

- `revision_no`：同一 Workspace/JD 单调递增；
- `parent_revision_id`：直接父版本；
- `restored_from_revision_id`：恢复操作的目标版本；
- `source`：`ai`、`human`、`import` 或 `restore`，表示来源而不是状态；
- `schema_version`、`normalizer_version`、`diff_version`；
- `payload_digest`、`diff_from_parent`、`diff_summary`；
- `source_revision_id` / `source_content_digest`，用于恢复兼容性检查。

`jobs.current_extraction_revision_id` 是显式 Current 指针。任何读路径都读取该指针，
不能通过最新创建时间猜测当前版本。

## 人工修订与恢复

```text
PUT /api/v1/jobs/{job_id}/extraction
If-Match: "7"
Idempotency-Key: <key>
```

请求提交完整 payload 和 `reason`。服务端锁定 Current，校验 If-Match，规范化并计算
确定性 diff；没有实际变化时返回 `changed=false` 且不创建空版本。存在变化时在一个
PostgreSQL 事务内创建 `source=human` Revision、切换 Current、更新关系投影、写审计、
写 Desired State 和 Outbox。

恢复使用：

```text
POST /api/v1/jobs/{job_id}/extraction/revisions/{revision_no}/restore
If-Match: "<current_revision_no>"
Idempotency-Key: <key>
```

恢复始终创建新的 `source=restore` Revision，不直接把指针改回历史行。旧 Revision 的
schema 会先升级到当前版本；若目标与当前的 `source_content_digest` 不兼容，返回
`EXTRACTION_SOURCE_CHANGED`，避免旧 Evidence 静默覆盖新 JD。

所有写入都使用 Workspace + actor 范围内的幂等键。同一 key 与不同规范化请求冲突；
相同请求重放第一次结果，不重复创建 Revision、审计、Desired State 或 Outbox。

## AI 慢运行保护

Import Worker 在领取岗位时捕获 `base_revision_id`。LLM 返回后，Revision Service 在
锁定 Job 后再次比较 Current：如果人工或另一条 AI 结果已经把 Current 前进，旧结果
返回 revision conflict，不得覆盖新版本。该检查与 Revision、岗位关系、Outbox 和
Desired State 更新在同一 PostgreSQL 事务中完成。

## Neo4j Desired-State Worker

`graph_projection_states` 记录每个岗位的：

- `desired_revision_no` / `desired_revision_id`；
- `synced_revision_no`；
- `status`（`pending`、`synced`、`failed`）；
- `retry_count`、`next_retry_at`、`last_error`；
- `locked_by`、`locked_until`、`attempt_count`。

Revision 事务只推进 Desired 水位，不等待 Neo4j。Worker 的阶段是：

1. 用 `FOR UPDATE SKIP LOCKED` 批量领取并提交租约；
2. 关闭 PostgreSQL 租约事务，读取当前岗位关系投影；
3. 用一个 Neo4j 事务执行 `replace_job_projections_batch.cypher`；
4. 成功后以 fencing 条件更新同步水位；失败写入错误并指数退避，达到
   `graph_sync_max_retries` 后转为 `failed` 并停止自动领取；
5. 新 Revision 在处理期间到达时保留更高 Desired 水位，并将旧失败状态重置为
   `pending`；同版本故障修复后可用
   `backend/tools/requeue_failed_graph_projections.py` 显式重新入队。

Neo4j Job 节点的 `projection_revision` 是防乱序水位。Cypher 只有在 incoming revision
不低于节点水位时才删除旧关系和重建当前关系；批量替换不删除共享 Skill 节点。

## 运维与验证

- 当前延迟：查询 `graph_projection_states.desired_revision_no - synced_revision_no`；
- 失败诊断：查看 `status`、`retry_count`、`next_retry_at` 和 `last_error`；
- 已达上限的同版本失败：先修复根因，再用
  `uv run python tools/requeue_failed_graph_projections.py --job-id <job_id>`
  重新入队；先加 `--dry-run` 预览，批量操作使用 `--all-failed`；
- 重建：从 PostgreSQL 当前 Revision/关系投影重新填充 Neo4j，不回放 Revision diff；
- 投影成功不改变 AI/人工 Revision 的成功事实，Neo4j 故障只影响最终一致性；
- Agent runtime 的 Action/Decision 回归必须单独验证，不能用抽取或图投影测试替代。

前端以 [contracts/api/openapi.yaml](../../contracts/api/openapi.yaml) 为权威契约；
当前 Revision API 的 mock 示例位于 `contracts/api/examples/extraction-current.json` 和
`contracts/api/examples/extraction-update-request.json`。

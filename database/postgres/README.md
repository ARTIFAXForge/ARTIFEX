# PostgreSQL 数据设计（历史归档）

> **架构迁移说明**：自 MySQL 8.4 + Canal + Kafka 增量聚合迁移后，系统事实数据库已全面迁移至 **MySQL 8.4**（见 [`database/mysql/README.md`](../mysql/README.md) 与 [`database/mysql/schema.sql`](../mysql/schema.sql)），`outbox_events` / `outbox_dlq_events` 已下线。本目录中的历史 PostgreSQL Alembic 迁移链仅作归档参考。

PostgreSQL 是 ARTIFEX 迁移前的历史事实数据库，用于保存可追溯的业务数据和处理状态，包括数据源、导入任务、原始岗位、LLM 抽取记录、证据、岗位版本、技能词典、历史状态和审计日志。

Neo4j 只保存由 PostgreSQL 派生出的岗位能力图谱。AI 输出先经过 JSON/Pydantic、Evidence、规范化和技能去重等确定性校验，校验成功后直接写入当前抽取 Revision；概念岗位和全局 Skill 的人工审核仍是独立工作流。

## 目录结构

```text
database/postgres/
├── migrations/  # 按顺序执行的结构变更
└── seed/        # 小规模、确定性的开发种子数据
```

## 设计原则

- 表名和字段名使用 `snake_case`。
- 主业务实体使用带前缀的稳定文本 ID，例如 `src_*`、`task_*`、`job_*`、`jobv_*`、`skill_*` 和 `ev_*`。
- 时间字段统一使用 `timestamptz`，应用和数据库内部以 UTC 保存，对外按调用方时区展示。
- 所有外键列都建立索引；高频筛选字段根据查询计划补充组合索引。
- 置信度和权重使用 `numeric(5,4)`，并限制在 `0` 到 `1` 之间。
- 固定状态值使用字符串加 `CHECK` 约束，取值必须与 `contracts/api/openapi.yaml` 保持一致。
- 大型原始文件不直接存入 PostgreSQL，只保存对象存储地址、校验和、来源引用和解析摘要。
- LLM 的原始响应和中间结构可以使用 `jsonb`；需要查询、关联和审核的正式业务数据应使用普通字段和关系表。
- 岗位采用版本管理。已发布版本不可直接覆盖，修改时创建新版本。
- PostgreSQL 是权威数据源，Neo4j 数据必须能够从 PostgreSQL 重新构建。
- 每次结构变更新增 migration；已经共享的 migration 不要回头修改。

## 数据分层

| 层级 | 内容 | 主要表 |
|---|---|---|
| 来源层 | 数据来自哪里 | `data_sources` |
| 原始层 | 原始和确定性清洗后的数据 | `raw_job_postings`、`cleaned_job_postings` |
| 任务层 | 导入和处理状态 | `import_tasks`、`import_task_items` |
| 抽取层 | LLM 运行记录、原文证据和完整快照 | `extraction_runs`、`evidences`、`extraction_revisions` |
| 业务层 | 审核后的岗位和技能 | `jobs`、`job_versions`、`skills` |
| 关系层 | 岗位、技能、来源和证据关系 | `job_version_sources`、`job_version_skills`、`job_skill_evidences` |
| 全局生态趋势层 | 公开技术证据、开放世界主题与跨轮次新颖候选 | `ecosystem_trend_evidence`、`ecosystem_trend_topics`、`ecosystem_trend_evidence_semantics`、`ecosystem_trend_novelty_candidates` |
| 支撑层 | 审计、幂等与可靠同步 | `audit_logs`、`organization_audit_logs`、`outbox_events`、`extraction_revision_idempotency`、`organization_creation_idempotency`、`workspace_creation_idempotency`、`graph_projection_states` |

## 账号与 Workspace 隔离

`users`、`auth_identities`、`local_password_credentials` 和 `auth_sessions`
保存全局账号与会话；飞书、钉钉和微信身份直接扩展 `auth_identities`，没有创建平行
用户表。外部身份以 `(provider, provider_app_id, provider_user_id)` 唯一，同一用户对
同一 provider 只允许一个绑定，数据库唯一约束是并发绑定的最终防线。微信
`provider_user_id` 使用当前开放平台网站应用下的 `openid`，可选 `unionid` 另存，不能
用昵称、邮箱或手机号替代。当前部署配置对每个 provider 只允许一个应用，因此用户侧
采用 `(user_id, provider)` 唯一约束；身份侧仍保留 `provider_app_id`，以后支持多应用时
可以在不混淆应用作用域的前提下把用户侧约束扩展为 `(user_id, provider, provider_app_id)`。

`sso_oauth_states` 保存短期 OAuth 上下文。表中只有 state 和授权码的 SHA-256 摘要、
provider、`login`/`bind` 操作、可信绑定用户、服务端配置的跳转目标和消费时间；不保存
access token、refresh token 或明文授权码。`organizations`、`workspaces`、成员表、邀请
和 API Key 保存租户成员关系。一个 Organization 可以包含多个 Workspace；
`organization_memberships.role` 使用 `owner`、`admin`、`member` 三级组织角色，只有
Organization owner/admin 可以在已有 Organization 下创建 Workspace。Workspace 角色仍
独立保存于 `workspace_memberships`，创建者成为新 Workspace 的 owner，不把组织角色
隐式扩散为所有 Workspace 的数据权限。`auth_login_throttles` 只保存账号/IP 的 SHA-256
bucket key、尝试窗口和锁定时间，使所有后端实例共享登录限流状态，不保存原始邮箱或 IP。

业务表统一带非空 `workspace_id` 并引用 `workspaces`。请求在授权完成后把 Workspace
写入 SQLAlchemy Session；任何未设置 scope 的业务 ORM 读写都会 fail-closed。只有
Worker 跨 Workspace 领取任务和新 Workspace 克隆默认领域目录等受控操作可以使用
显式特权旁路。运维 CLI 必须指定或明确采用 `ws_default`，不能依赖无 scope 查询。

Workspace 邀请以 `(workspace_id, email_normalized)` 为唯一槽位，重新邀请会原子替换
token、角色和过期时间；接受邀请前按规范化邮箱获取事务级 advisory lock，避免并发
邀请在不同 Workspace 中重复创建 User。`POST /organizations` 默认只创建 Organization
和 owner 成员关系，允许 Organization 暂时没有 Workspace；旧客户端仍可提交已弃用的
`workspace_name`，后端会兼容地在同一事务中创建首个 Workspace。只有实际创建 Workspace
时才把 `ws_default` 的已发布 `occupation_fields` 克隆到新 Workspace，因此独立创建组织
不依赖默认领域目录。组织创建的可选 `Idempotency-Key` 按创建账号持久化到
`organization_creation_idempotency`；Workspace 创建的必填 key 按 Organization、创建账号
和操作作用域持久化到 `workspace_creation_idempotency`。相同 key 与相同规范化请求返回
原资源，不同请求返回 409；原资源已软删除时也不会暗中创建替代资源。

Organization owner/admin 可以修改组织并创建 Workspace，只有 owner 可以删除组织。
删除请求必须提交精确组织名称，且需先清空所有活跃 Workspace；删除采用
`organizations.deleted_at` 软删除。软删除组织不会再出现在列表、Workspace 会话授权或
API Key 授权中。组织生命周期和其下 Workspace 的创建/删除另写入
`organization_audit_logs`，不借用要求非空 `workspace_id` 的业务审计表。

## 实体关系

```mermaid
erDiagram
    DATA_SOURCES ||--o{ RAW_JOB_POSTINGS : provides
    DATA_SOURCES ||--o{ IMPORT_TASKS : starts
    IMPORT_TASKS ||--o{ IMPORT_TASK_ITEMS : contains
    RAW_JOB_POSTINGS ||--o{ IMPORT_TASK_ITEMS : imported_as

    RAW_JOB_POSTINGS ||--|| CLEANED_JOB_POSTINGS : cleaned_as
    RAW_JOB_POSTINGS ||--o{ EXTRACTION_RUNS : processed_by
    CLEANED_JOB_POSTINGS ||--o{ EXTRACTION_RUNS : input_to
    RAW_JOB_POSTINGS ||--o{ EVIDENCES : contains
    CLEANED_JOB_POSTINGS ||--o{ EVIDENCES : segments
    EXTRACTION_RUNS ||--o{ EVIDENCES : emits

    JOBS ||--o{ JOB_VERSIONS : has
    JOB_VERSIONS ||--o{ JOB_VERSION_SOURCES : supported_by
    RAW_JOB_POSTINGS ||--o{ JOB_VERSION_SOURCES : supports

    JOB_VERSIONS ||--o{ JOB_RESPONSIBILITIES : contains
    JOB_VERSIONS ||--o{ JOB_SCENARIOS : contains
    JOB_VERSIONS ||--o{ JOB_VERSION_SKILLS : requires
    SKILLS ||--o{ JOB_VERSION_SKILLS : referenced_by
    SKILLS ||--o{ SKILL_ALIASES : has

    JOB_VERSION_SKILLS ||--o{ JOB_SKILL_EVIDENCES : supported_by
    EVIDENCES ||--o{ JOB_SKILL_EVIDENCES : proves

    JOBS ||--o{ MATCH_RESULTS : targeted_by
    MATCH_RESULTS ||--o{ RECOMMENDATIONS : produces
    RECOMMENDATIONS ||--o{ RECOMMENDATION_ITEMS : contains
    MATCH_RESULTS ||--o{ LEARNING_PATHS : produces
    LEARNING_PATHS ||--o{ LEARNING_PATH_STEPS : contains
```

## 来源和原始数据

### `data_sources`

登记外部站点、数据集、行业报告或人工输入源。本表保存来源元数据，不保存大量岗位正文或文件内容。

| 字段 | 类型 | 说明 |
|---|---|---|
| `source_id` | `text` PK | 稳定 ID，例如 `src_job_board_001` |
| `name` | `varchar(200)` | 来源名称 |
| `source_type` | `varchar(50)` | 来源类型 |
| `base_url` | `text` | 来源根地址，可空 |
| `license` | `varchar(100)` | 数据授权信息，可空 |
| `trust_level` | `varchar(20)` | `low`、`medium` 或 `high` |
| `description` | `text` | 来源说明，可空 |
| `status` | `varchar(20)` | `active` 或 `inactive` |
| `created_at` | `timestamptz` | 创建时间 |
| `updated_at` | `timestamptz` | 更新时间 |

`source_type` 的允许值为：

```text
job_board
company_site
public_dataset
industry_report
technical_community
manual
resume_sample
```

建议约束：

```sql
UNIQUE (name, source_type)
CHECK (trust_level IN ('low', 'medium', 'high'))
CHECK (status IN ('active', 'inactive'))
```

### `raw_job_postings`

保存从来源导入的原始 JD。它是清洗、抽取、审计和重复处理的依据。

| 字段 | 类型 | 说明 |
|---|---|---|
| `raw_posting_id` | `text` PK | 稳定 ID，例如 `raw_job_*` |
| `source_id` | `text` FK | 关联 `data_sources.source_id` |
| `external_id` | `text` | 来源系统中的岗位 ID |
| `title` | `varchar(300)` | 原始岗位名称 |
| `company` | `varchar(300)` | 公司名称，可空 |
| `location` | `varchar(200)` | 地点，可空 |
| `raw_text` | `text` | 原始 JD 正文 |
| `source_url` | `text` | 原始页面地址，可空 |
| `content_hash` | `char(64)` | 正文 SHA-256，用于去重 |
| `published_at` | `timestamptz` | 来源发布时间，可空 |
| `collected_at` | `timestamptz` | 采集时间 |
| `processing_status` | `varchar(30)` | 当前处理状态 |
| `created_at` | `timestamptz` | 入库时间 |
| `updated_at` | `timestamptz` | 更新时间 |

同一来源中的外部岗位不能重复：

```sql
UNIQUE (source_id, external_id)
```

MVP 阶段可以直接保存 `raw_text`。当原始文档体积变大时，增加 `object_key`、`content_type` 和 `file_size`，正文文件转入对象存储。

### `cleaned_job_postings`

保存当前 Cleaner 的确定性输出。该表已经由 migration `20260717_0003` 创建，
每条原始 JD 当前只保留一份清洗结果。

| 字段 | 类型 | 说明 |
|---|---|---|
| `cleaned_posting_id` | `text` PK | 例如 `cleaned_job_*` |
| `raw_posting_id` | `text` FK, UNIQUE | 关联 `raw_job_postings.raw_posting_id` |
| `content_hash` | `varchar(64)` | `normalized_title + normalized_text` 的 SHA-256 |
| `canonical_raw_posting_id` | `text` FK，可空 | 相同清洗内容的 canonical 原始 JD；canonical 行为空 |
| `dedup_status` | `varchar(30)` | `canonical` 或 `duplicate_content`，并与 canonical 引用保持一致 |
| `cleaning_result` | `json` | 完整 `JobCleaningResult`，含 `segments[].segment_id` |
| `created_at` | `timestamptz` | 创建时间 |
| `updated_at` | `timestamptz` | 更新时间 |

`cleaning_result` 必须先通过 `contracts/data/job-cleaning.schema.json` 校验。抽取器
只能引用其中实际存在的 `segment_id`，不得生成新的 segment ID。

`content_hash` 相同的 canonical 行在同一 Workspace 只能有一条：数据库通过部分唯一索引限制
`canonical_raw_posting_id IS NULL` 的记录。重复内容保留自己的原始来源与清洗结果，
将 `canonical_raw_posting_id` 指向 canonical 行，并在后续处理时复用其已成功的抽取结果。

## 导入任务

### `import_tasks`

记录一次批量导入的整体进度。

| 字段 | 类型 | 说明 |
|---|---|---|
| `task_id` | `text` PK | 例如 `task_import_*` |
| `source_id` | `text` FK | 本次导入的数据源 |
| `status` | `varchar(20)` | 任务状态 |
| `origin` | `varchar(20)` | `manual` 或 `discovery` |
| `review_status` | `varchar(20)` | `not_required/pending/preparing/approved/rejected` |
| `discovery_run_id` | `text` FK | 仅汇总一次运行时记录该运行；跨运行汇总时为空 |
| `discovery_run_count` | `integer` | 当前任务汇总的发现运行数；人工导入为 0 |
| `reviewed_by_actor_id` | `varchar(200)` | 提交人工决定的 Actor，可空 |
| `reviewed_at` | `timestamptz` | 提交人工决定的时间，可空 |
| `accepted_count` | `integer` | 已接收数量 |
| `rejected_count` | `integer` | 请求校验时拒绝的数量 |
| `processed_count` | `integer` | 已处理数量 |
| `failed_count` | `integer` | 处理失败数量 |
| `progress` | `numeric(5,4)` | 进度，范围 `0` 到 `1` |
| `message` | `text` | 当前状态说明，可空 |
| `locked_by` | `varchar(200)` | 当前 Worker 标识，可空 |
| `locked_until` | `timestamptz` | 任务租约到期时间，可空 |
| `attempt_count` | `integer` | 任务被领取次数，从 0 开始 |
| `started_at` | `timestamptz` | 开始时间，可空 |
| `finished_at` | `timestamptz` | 结束时间，可空 |
| `deleted_at` | `timestamptz` | 运行记录被清空的时间，可空；非空时从用户查询中隐藏 |
| `created_at` | `timestamptz` | 创建时间 |
| `updated_at` | `timestamptz` | 更新时间 |

任务状态遵循：

```text
pending → running → succeeded
                  ↘ failed
pending/running → cancelled
```

岗位发现完成后，`SourceDiscoveryWorker` 不再为每个候选自动创建并启动导入。同一
Workspace、同一数据源只保留一条可见的 `origin=discovery, review_status=pending`
待确认任务，后续已结束运行发现的新岗位继续追加到该任务，不设置条数硬上限。部分
唯一索引 `uq_import_tasks_pending_discovery_source` 防止并发 Worker 拆出重复审批任务，
数据源行锁负责串行聚合；候选挂载使用 `INSERT ... SELECT` 与批量 `UPDATE`，不把整个
结果集加载到 Worker 内存。此时 `accepted_count=0`，
`ImportWorker` 直接领取 `origin = 'manual' AND review_status = 'not_required'` 的人工
导入；岗位发现任务只有在 `origin = 'discovery' AND review_status = 'approved'` 后才会
被领取。人工可以分批导入勾选条目、全部导入当前待确认条目，或明确全部不导入；“全部
导入”请求不传输全部条目 ID，也不逐条加载候选。部分导入会在同一事务中把已选条目
移动到新的 `preparing` 导入任务，原待确认任务继续保留未选条目并接收后续发现结果；
只有全部导入或全部不导入才结束原待确认任务。进入 `preparing` 的任务在详情抓取和
清洗全部完成后才进入 `approved` 并交给正常导入 Worker。列表把 `review_status=pending`
作为人工待办始终放在最前面，各优先级内继续按创建时间 FIFO；候选准备 Worker 和导入
Worker 分别优先领取 `preparing` 候选及已经人工批准的导入任务。`preparing` 和
`approved` 的实际导入任务都可以单个或批量取消，取消会封禁条目和候选的后续写入；
尚未提交人工决定的聚合任务不能按“取消运行”处理，只能通过“全部不导入”结束。
清空运行记录只写入 `deleted_at`，不会删除任务、明细、原始岗位或抽取结果，也不会
取消已经开始的后台处理；列表、详情、重跑和人工确认入口只读取 `deleted_at IS NULL`
的记录。

重新运行只接受 `succeeded`、`failed` 或 `cancelled` 终态任务。系统生成新的
`task_import_*`，并为原任务中具有完整原始与清洗数据的岗位创建新的
`import_task_items`；原任务、原任务明细和既有 `extraction_runs` 均保持不变。

### `import_task_items`

记录批量导入中每条 JD 的处理结果，支持部分成功和失败定位。

| 字段 | 类型 | 说明 |
|---|---|---|
| `item_id` | `bigserial` PK | 内部 ID |
| `task_id` | `text` FK | 关联导入任务 |
| `raw_posting_id` | `text` FK | 成功入库的原始岗位，可空 |
| `candidate_id` | `text` FK | 岗位发现候选，可空；发现批次内唯一 |
| `external_id` | `text` | 来源系统中的岗位 ID |
| `status` | `varchar(20)` | 单条处理状态 |
| `error_code` | `varchar(100)` | 错误代码，可空 |
| `error_message` | `text` | 错误详情，可空 |
| `locked_by` | `varchar(200)` | 当前处理该明细的 Worker，可空 |
| `locked_until` | `timestamptz` | 明细租约到期时间，可空 |
| `attempt_count` | `integer` | 明细被领取次数，从 0 开始 |
| `started_at` | `timestamptz` | 当前处理尝试开始时间，可空 |
| `finished_at` | `timestamptz` | 最近一次终态完成时间，可空 |
| `created_at` | `timestamptz` | 创建时间 |
| `updated_at` | `timestamptz` | 更新时间 |

约束与索引：

```sql
UNIQUE (task_id, external_id)
UNIQUE (candidate_id)
CREATE INDEX ix_import_task_items_task_status_locked_until
    ON import_task_items (task_id, status, locked_until, item_id);
CREATE INDEX ix_job_candidates_unassigned_review_source
    ON job_candidates (workspace_id, source_id, crawl_run_id)
    WHERE import_task_id IS NULL
      AND candidate_status IN ('discovered', 'retryable_failed');
```

Worker 使用 `FOR UPDATE SKIP LOCKED` 在短事务内领取父任务和明细，写入
`locked_by`、`locked_until`、`attempt_count` 后立即提交。清洗结果会复制到独立 DTO，
事务结束后才等待 LLM。长调用由独立短事务定期延长 `locked_until`；Worker 异常退出
后，其他实例只能重新领取租约已过期的 `processing` 明细，未过期租约不会被接管。
保存成功或失败时必须同时匹配 `locked_by` 和 `attempt_count`，避免旧 Worker 覆盖
新租约的结果。`updated_at` 只保留一般更新时间语义，不再充当隐式租约。
发现批次的条目初始为 `pending_review`；人工未选择的条目变为 `rejected`，只有被选择
且成功准备出 `raw_posting_id` 的条目才变为 `accepted`。

## LLM 抽取和证据

### `extraction_runs`

记录每一次模型抽取，支持重试、模型对比、提示词回归和评测。
该表已经由 migration `20260718_0004` 创建，并由岗位导入 Worker 写入。

| 字段 | 类型 | 说明 |
|---|---|---|
| `extraction_id` | `text` PK | 例如 `ext_*` |
| `raw_posting_id` | `text` FK | 被处理的原始 JD |
| `cleaned_posting_id` | `text` FK | 本次抽取使用的确定性清洗结果 |
| `model_name` | `varchar(200)` | 模型名称 |
| `prompt_version` | `varchar(50)` | 提示词版本 |
| `schema_version` | `varchar(50)` | 结构化输出版本 |
| `extraction_fingerprint` | `char(64)` | 清洗内容、模型、Prompt、Schema、抽取器版本的稳定 SHA-256 |
| `job_version_id` | `text` FK，可空 | 成功抽取产出的岗位版本，用于重复内容复用 |
| `status` | `varchar(20)` | 执行状态 |
| `parsed_result` | `jsonb` | Schema 校验后的中间结果 |
| `raw_response` | `jsonb` | 模型原始响应，可空 |
| `input_tokens` | `integer` | 输入 Token 数，可空 |
| `output_tokens` | `integer` | 输出 Token 数，可空 |
| `latency_ms` | `integer` | 调用耗时，可空 |
| `error_message` | `text` | 失败原因，可空 |
| `created_at` | `timestamptz` | 创建时间 |
| `finished_at` | `timestamptz` | 完成时间，可空 |
| `deleted_at` | `timestamptz` | 抽取记录被清空的时间，可空；非空时只从记录页隐藏 |

相同 `extraction_fingerprint` 的成功运行在同一 Workspace 只能有一条。Worker 在领取阶段先查询
可复用的成功运行，但不会持锁调用 LLM。LLM 返回后，新的短保存事务才获取 fingerprint
的事务级 advisory lock，并再次查询成功运行：命中时复用已有岗位版本并仅追加来源
关联，未命中时在同一短事务内写入抽取结果。部分唯一索引继续防止异常恢复或其他写入
路径创建第二条成功运行；迁移前遗留的 `legacy` 行不参与这一去重约束。
抽取记录页执行清空时只写入 `deleted_at`；Worker 的复用、落库和证据链查询仍保留并
继续使用原运行数据。

### `evidences`

保存结构化结论所引用的原文片段。任何模型派生的岗位职责和技能都应能追溯到这里。
该表已经由 migration `20260718_0004` 创建。
本表只保存可复用的“证据事实”，不直接表达它证明了哪个技能。岗位技能语义由
`job_version_skills` 与 `job_skill_evidences` 共同表达。

| 字段 | 类型 | 说明 |
|---|---|---|
| `evidence_id` | `text` PK | 例如 `ev_*` |
| `extraction_id` | `text` FK | 产生证据的 `extraction_runs.extraction_id` |
| `raw_posting_id` | `text` FK | 原始 JD |
| `cleaned_posting_id` | `text` FK | 证据所在的清洗结果 |
| `segment_id` | `varchar(100)` | `JobCleaningResult.segments[].segment_id` |
| `start_offset` | `integer` | 能映射回 `raw_text` 时的起始字符位置，可空 |
| `end_offset` | `integer` | 能映射回 `raw_text` 时的结束字符位置，可空 |
| `text_span` | `text` | 清洗 segment 的 `text` |
| `source_text` | `text` | 清洗 segment 的 `source_text` |
| `source_order` | `integer` | 清洗 segment 的 `source_order` |
| `confidence` | `numeric(5,4)` | 抽取置信度 |
| `extractor_version` | `varchar(50)` | 抽取器版本 |
| `created_at` | `timestamptz` | 创建时间 |

建议约束：

```sql
CHECK (
    (start_offset IS NULL AND end_offset IS NULL)
    OR (start_offset >= 0 AND end_offset > start_offset)
)
CHECK (source_order >= 0)
CHECK (confidence BETWEEN 0 AND 1)
UNIQUE (extraction_id, segment_id)
```

`segment_id` 是当前清洗和抽取契约之间的权威引用。HTML 转 Markdown 或文本
归一化后不一定能可靠恢复 raw text offset，因此 offsets 必须成对出现且允许为空，
不能为了满足非空约束伪造位置。`extraction_id` 负责把证据追溯到具体模型、Prompt、
Schema 和原始响应。

持久化时为本次抽取引用到的每个唯一 segment 创建一条 evidence；同一 segment
支持多个结论时只创建一次。`evidences.confidence` 取所有引用该 segment 的结论
置信度最大值，具体岗位技能结论的置信度仍保存在
`job_version_skills.confidence`，两者不得混用。

岗位抽取 Schema `1.2.0` 要求每个 `skills[]` 项同时输出规范名称、类别、
`requirement_type`、权重、置信度和非空的 `evidence_segment_ids`。Worker 先把唯一
segment 写入 `evidences`，再把每个技能引用的 segment 映射为本次生成的
`evidence_id`，最终写入 `job_version_skills` 和 `job_skill_evidences`。整个成功结果
与任务明细终态在同一个 PostgreSQL 事务中提交，任一关联失败时不会留下半成品。

### `extraction_revisions`

`extraction_revisions` 是一条 JD 的完整抽取快照，也是 AI 抽取和人工修订的唯一
版本事实源。migration `20260816_0036` 为历史 `source_posting` 岗位从现有
PostgreSQL 关系投影创建 `import` 基线，并把它们标记为当前生效。每次实际修改只追加
一行 Revision；历史 payload、结构化 diff 和摘要不可原地修改。

| 字段 | 类型 | 说明 |
|---|---|---|
| `revision_id` | `text` PK | Revision 稳定 ID |
| `workspace_id` | `text` FK | Workspace 隔离边界 |
| `job_id` | `text` FK | 所属 source-posting 岗位 |
| `resource_type` / `resource_id` | `text` | 当前固定为 `job` 和 `job_id` |
| `revision_no` | `integer` | 单调递增版本号；与资源唯一 |
| `parent_revision_id` | `text` | 直接父版本 |
| `restored_from_revision_id` | `text` | 恢复操作的目标版本，可空 |
| `source` | `varchar(20)` | `ai`、`human`、`import` 或 `restore` |
| `run_id` | `text` FK，可空 | 产生该版本的 ExtractionRun |
| `created_by` / `created_at` | `text` / `timestamptz` | 创建主体与时间 |
| `change_reason` | `text` | 人工修改原因或系统原因 |
| `payload` | `jsonb` | 完整 JD 快照，含技能关系与 Evidence ID |
| `payload_digest` | `char(64)` | 规范化 payload 的 SHA-256 |
| `schema_version` | `varchar(50)` | 快照 schema 版本 |
| `normalizer_version` / `diff_version` | `varchar(50)` | 规范化与 diff 算法版本 |
| `source_revision_id` / `source_content_digest` | `text` / `char(64)` | 原始清洗输入版本/摘要 |
| `diff_from_parent` / `diff_summary` | `jsonb` / `text` | 确定性结构化差异与可读摘要 |

`jobs.current_extraction_revision_id` 和 `jobs.extraction_revision_no` 是显式 Current
指针，禁止通过“最新 created_at”推断当前版本。人工 PUT 和历史 restore 使用
`If-Match` + `Idempotency-Key`；并发失败返回 409，重复请求重放第一次结果，无实际变化
时返回 `changed=false` 且不创建空 Revision。所有 PostgreSQL Current、岗位关系、审计、
Outbox 和图 Desired State 更新在一个事务内完成。

AI 的慢运行在领取时记录 `base_revision_id`，写入时必须匹配当前指针；人工修订或另一条
AI 结果已经前进 Current 时，旧 AI 结果不能覆盖新版本。恢复旧版本会创建新的
`source=restore` Revision，不会把 Current 指针直接改回历史行；若源内容摘要已变化，
恢复返回冲突。

### `graph_projection_states`

该表记录每个岗位的 Neo4j Desired/同步水位：`desired_revision_no` 只前进，
`synced_revision_no` 在批量投影成功后前进。`status` 为 `pending`、`synced` 或
`failed`：Worker 只领取 `pending` 且 Desired 尚未追上的状态；失败按退避重试，达到
`ARTIFEX_GRAPH_SYNC_MAX_RETRIES` 后转为 `failed`，不会无限重试。更高的 Revision 会把
旧失败状态重置为 `pending`；同版本根因修复后用
`backend/tools/requeue_failed_graph_projections.py --job-id <job_id>` 显式重入队。
租约、重试次数、下一次重试时间和错误摘要用于 Worker 故障恢复。它不是业务事实源，Neo4j
也不得反向修改 Revision。

## JD 质量快照与动态状态

### `job_quality_evaluations`

该表保存岗位抽取完成后的不可变 v3 质量快照。A/B/C 静态评分、初始 D/E、两个总分、LLM 审计信息和完整评测 JSON 都保存在同一行。状态刷新不得覆盖或按周期复制该表；当前 D 和 `jd_overall_score` 由查询服务结合最新状态观察重新计算。

### `generated_job_quality_evaluations`

该表保存定向生成职业概念的不可变质量快照，并通过 `job_version_id` 与
`revision_id` 绑定本次直接发布结果。它只评估内容细节、技能画像和用户方向一致性；
生成职业不是招聘快照，也没有原始 JD 抽取过程，因此招聘时效和抽取证据两个维度固定
标记为不适用，不能用零分或猜测值参与总分。评分由生成服务在发布前确定性计算、通过门槛
后与岗位写入同一事务持久化。Migration `20260826_0073` 创建该表。

### `job_status_observations`

该表是岗位招聘状态事件历史的 PostgreSQL 权威。每次成功刷新追加一行，`workspace_id + refresh_attempt_id` 保证同一刷新尝试幂等；相同页面内容在新的刷新周期可以形成新的 `observed_at`。`evidence_payload` 只保存清理后的 URL、摘要、匹配标记和短摘录，并由数据库限制为最多 8192 字节，不保存完整 HTML。

### `job_status_refresh_states`

每个原始 JD 至多有一个刷新调度状态。所有通过公网 URL 安全校验的来源都登记为 `eligible`，不再保存或匹配来源专用处理器；无 URL、暂停或安全校验失败的记录不会被 Worker 领取。Worker 使用 `FOR UPDATE SKIP LOCKED`、`worker_id + attempt_count + refresh_attempt_id + locked_until` fencing、短事务续租和失败退避。网络访问期间不得持有数据库会话。

权威边界如下：

- `job_quality_evaluations`：不可变评分快照；
- `generated_job_quality_evaluations`：生成职业概念的三维不可变评分快照；
- `job_status_observations`：追加式状态证据；
- `job_status_refresh_states`：可变调度与租约状态；
- API `quality_scores`：查询时组合视图，不是新的持久化评分行；
- API `generated_quality`：生成职业评分视图，与 JD `quality_scores` 明确分离；
- Neo4j/Qdrant：可重建投影，不是状态或评分权威。

## 岗位及版本

### `occupation_fields`

`occupation_fields` 是岗位领域的动态字典，由 migration `20260720_0008` 创建。
领域 `code` 是不可变的稳定标识；创建后直接为 `published`，归档后不再参与新的
LLM 岗位抽取任务但仍允许历史岗位引用。`jobs.field` 通过外键
引用该表，新增领域不再需要修改数据库 `CHECK` 约束或重新发布枚举代码。

Label Studio 使用的 31 个岗位职能领域由
`backend/tools/seed_occupation_fields.py` 幂等同步。该脚本把 31 组
`code`、展示名称和说明直接硬编码在 Python 中，运行时不读取 YAML；同步会创建缺失
记录、修正已有记录并统一发布为 `published`，但不会删除目录之外通过 API 创建的领域。
执行前可在 `backend/` 目录运行
`uv run python tools/seed_occupation_fields.py --dry-run` 预演。

| 字段 | 类型 | 说明 |
|---|---|---|
| `code` | `varchar(64)` PK | 小写字母、数字和下划线组成的稳定领域代码 |
| `display_name` | `varchar(100)` | 领域展示名称 |
| `description` | `text` | 提供给管理端和 LLM 的领域说明，可为空 |
| `status` | `varchar(30)` | 复用 ReviewStatus；按统一六状态审核工作流迁移 |
| `created_at` | `timestamptz` | 创建时间 |
| `updated_at` | `timestamptz` | 更新时间 |

`jobs`、`job_versions`、`skills`、`job_version_skills` 和
`job_skill_evidences` 已由 migration `20260719_0006` 创建，并由岗位导入 Worker
在抽取成功后写入。LLM 生成的岗位版本和新技能均以 `draft` 状态进入审核流程。
导入岗位 ID 由 `(source_id, external_id)` 稳定生成；因此不同来源记录即使规范岗位名
完全相同，也会保留为独立岗位。同一来源记录重新抽取时在行锁保护下递增版本号；
清洗后内容完全相同的记录仍复用同一抽取结果和岗位版本。技能 ID 由规范化技能名
稳定生成，同名技能复用已有词典项。

### `jobs`

表示岗位概念或由来源记录标识的招聘岗位。手工创建的 `concept` 仍按规范名称唯一；
导入的 `source_posting` 按来源身份唯一，不再因为展示名称相同而互相覆盖。

| 字段 | 类型 | 说明 |
|---|---|---|
| `job_id` | `text` PK | 例如 `job_*` |
| `job_number` | `varchar(32)` UK | 后端生成的只读业务编号，例如 `JOB-000123`；不接受外部写入 |
| `note` | `text` | 人工补充备注，可空；不参与岗位身份、去重或抽取 |
| `identity_type` | `varchar(30)` | `concept` 或 `source_posting` |
| `normalized_name` | `varchar(300)` | 归一化岗位名称 |
| `field` | `varchar(64)` FK | 所属领域，引用 `occupation_fields.code` |
| `level` | `varchar(30)` | 岗位级别 |
| `status` | `varchar(30)` | 岗位当前状态 |
| `current_version` | `integer` | 当前版本号 |
| `published_version` | `integer` | 当前对外生效的发布版本号，可空 |
| `current_extraction_revision_id` | `text` FK，可空 | source-posting 岗位当前抽取 Revision 的显式指针 |
| `extraction_revision_no` | `integer`，可空 | 当前抽取 Revision 编号 |
| `created_at` | `timestamptz` | 创建时间 |
| `updated_at` | `timestamptz` | 更新时间 |

关键约束：

```sql
CHECK (identity_type IN ('concept', 'source_posting'))
UNIQUE (job_number)
CREATE UNIQUE INDEX uq_jobs_concept_normalized_name
    ON jobs (normalized_name)
    WHERE identity_type = 'concept';
```

`job_id` 仍是数据库和 Domain 主键；`job_number` 是面向业务展示的独立编号。
`20260818_0040` 为历史岗位一次性回填 `JOB-000001` 起的编号，并把
`job_number_seq` 推进到回填最大值。之后由应用从 PostgreSQL sequence 原子领取编号，
因此多进程、多 Worker 和多实例不会依赖进程内计数或 `COUNT(*) + 1`。

### `job_versions`

保存岗位的每个版本。发布后的版本只读，修改岗位时创建新版本。

| 字段 | 类型 | 说明 |
|---|---|---|
| `job_version_id` | `text` PK | 例如 `jobv_*` |
| `job_id` | `text` FK | 所属岗位 |
| `version` | `integer` | 版本号，从 `1` 开始 |
| `job_name` | `varchar(300)` | 当前版本的展示名称 |
| `definition` | `text` | 岗位定义 |
| `confidence` | `numeric(5,4)` | 综合置信度 |
| `review_status` | `varchar(30)` | 审核状态 |
| `change_reason` | `text` | 修改原因，可空 |
| `reviewer` | `varchar(200)` | 审核人，可空 |
| `review_note` | `text` | 审核备注，可空 |
| `published_at` | `timestamptz` | 发布时间，可空 |
| `created_at` | `timestamptz` | 创建时间 |

建议约束：

```sql
UNIQUE (job_id, version)
CHECK (version > 0)
CHECK (confidence BETWEEN 0 AND 1)
```

历史岗位版本仍保留以下状态值以兼容既有数据；AI 抽取成功后直接写入 `published`，
人工修改通过新 Revision 生效，业务对象的停用通过归档接口完成：

```text
draft → needs_review → approved → published → archived
            ├→ rejected → needs_review（再次 submit）
            └→ draft（withdraw）
approved ─────→ draft（withdraw）
```

`identity_type = 'source_posting'` 且存在 `current_extraction_revision_id` 的岗位不进入
任何 AI 审核队列。其 `job_versions.review_status = 'published'` 表示当前快照可供查询
和图构建使用。全局 `skills` 和 `occupation_fields` 创建后直接为 `published`；归档时
写入 `archived`。Agent 的人类行动审批是独立的控制面，不属于本数据状态机。

### `job_version_sources`

建立岗位版本和原始 JD 的多对多关系，记录某个版本由哪些原始数据支持。

| 字段 | 类型 | 说明 |
|---|---|---|
| `job_version_id` | `text` FK | 岗位版本 |
| `raw_posting_id` | `text` FK | 原始 JD |
| `contribution_weight` | `numeric(5,4)` | 对该版本的贡献权重 |
| `created_at` | `timestamptz` | 创建时间 |

联合主键与约束：

```sql
PRIMARY KEY (job_version_id, raw_posting_id)
CHECK (contribution_weight IS NULL OR contribution_weight BETWEEN 0 AND 1)
```

创建岗位版本时，Service 应根据所有 `JobSkillInput.evidence_ids` 查询
`evidences.raw_posting_id`，去重后写入 `job_version_sources`，保证岗位版本可以
回溯到原始 JD。`contribution_weight` 的计算口径目前没有 API 或评测依据，因此可为空；
填入时必须是 `0` 到 `1` 的确定性值，不能自行填入随机权重。

### `job_responsibilities`

保存岗位版本的核心职责。

| 字段 | 类型 |
|---|---|
| `responsibility_id` | `text` PK |
| `job_version_id` | `text` FK |
| `content` | `text` |
| `sort_order` | `integer` |
| `confidence` | `numeric(5,4)` |
| `created_at` | `timestamptz` |

`confidence` 使用 `numeric(5,4)`，并受 `CHECK (confidence BETWEEN 0 AND 1)` 保护。

### `job_scenarios`

保存岗位版本的应用场景。

| 字段 | 类型 |
|---|---|
| `scenario_id` | `text` PK |
| `job_version_id` | `text` FK |
| `content` | `text` |
| `sort_order` | `integer` |
| `created_at` | `timestamptz` |

职责和应用场景单独建表，便于排序、审核、证据关联和后续统计。

## 技能词典及岗位技能

### `skills`

保存规范化技能词典。

| 字段 | 类型 | 说明 |
|---|---|---|
| `skill_id` | `text` PK | 例如 `skill_*` |
| `name` | `varchar(200)` | 规范技能名称 |
| `normalized_name` | `varchar(200)` | 用于去重和查找的名称 |
| `category` | `varchar(50)` | 技能类别 |
| `description` | `text` | 技能说明，可空 |
| `status` | `varchar(20)` | 审核状态，取值与 OpenAPI `ReviewStatus` 完全一致 |
| `merged_into_skill_id` | `text` FK | 因合并而归档时指向保留的规范技能，可空 |
| `created_at` | `timestamptz` | 创建时间 |
| `updated_at` | `timestamptz` | 更新时间 |

建议约束：

```sql
UNIQUE (normalized_name)
CHECK (
    status IN (
        'draft',
        'needs_review',
        'published',
        'archived',
        'approved',
        'rejected'
    )
)
CHECK (
    merged_into_skill_id IS NULL
    OR status = 'archived'
)
CHECK (merged_into_skill_id IS NULL OR merged_into_skill_id <> skill_id)
```

`contracts/api/openapi.yaml` 是技能状态的唯一规范源。普通归档使用
`status = 'archived'` 且 `merged_into_skill_id IS NULL`；技能合并使用
`status = 'archived'` 且 `merged_into_skill_id` 指向目标技能。禁止在数据库中
另行引入 `active`、`merged` 或 `deprecated` 状态。

`POST /api/v1/skills` 只负责创建规范技能词典项，不携带岗位证据。
岗位 JD 中“某岗位要求某技能”的证据应在建立 `job_version_skills` 关系时写入，
再通过 `job_skill_evidences` 关联，不能把关系证据直接挂到 `skills`。
新建技能的初始状态固定为 `published`。技能归档通过
`POST /api/v1/skills/{skill_id}/archive` 完成；技能合并仍是独立的目录维护操作。

### `skill_aliases`

保存技能别名，例如“Python 开发”“Python 编程”都可以映射到规范技能“Python”。
该表已经由 migration `20260720_0009` 创建。

| 字段 | 类型 |
|---|---|
| `alias_id` | `bigserial` PK |
| `skill_id` | `text` FK |
| `alias` | `varchar(200)` |
| `normalized_alias` | `varchar(200)` |
| `source` | `varchar(50)` |
| `created_at` | `timestamptz` |

建议增加：

```sql
UNIQUE (normalized_alias)
```

### `job_version_skills`

保存岗位版本与技能的多对多关系。
该表已经由 migration `20260719_0006` 创建。

接口层的每个岗位技能项必须同时携带 `skill_id`、`weight`、`confidence` 和
非空且不重复的 `evidence_ids`。`required_skills` 和 `preferred_skills` 分别映射
为 `requirement_type = 'required'` 和 `requirement_type = 'preferred'`。岗位请求
不再接受顶层 `evidence_ids`；岗位详情中的顶层 `evidence` 是所有岗位技能关系
证据的去重展开结果，不对应额外的证据内容表。

| 字段 | 类型 | 说明 |
|---|---|---|
| `job_version_skill_id` | `text` PK | 关系的稳定 ID |
| `job_version_id` | `text` FK | 岗位版本 |
| `skill_id` | `text` FK | 规范技能 |
| `requirement_type` | `varchar(20)` | `required` 或 `preferred` |
| `weight` | `numeric(5,4)` | 技能权重 |
| `confidence` | `numeric(5,4)` | 抽取置信度 |
| `created_at` | `timestamptz` | 创建时间 |

建议约束：

```sql
UNIQUE (job_version_id, skill_id)
CHECK (requirement_type IN ('required', 'preferred'))
CHECK (weight BETWEEN 0 AND 1)
CHECK (confidence BETWEEN 0 AND 1)
```

同一 `skill_id` 不得同时出现在请求的 `required_skills` 和 `preferred_skills` 中；
新建或更新岗位时遇到该冲突返回 `400`，不做静默覆盖。

### `job_skill_evidences`

保存岗位技能关系由哪些原文证据支持。
该表已经由 migration `20260719_0006` 创建，并由岗位导入 Worker 根据
`skills[].evidence_segment_ids` 写入。

| 字段 | 类型 |
|---|---|
| `job_version_skill_id` | `text` FK |
| `evidence_id` | `text` FK |
| `created_at` | `timestamptz` |

联合主键：

```sql
PRIMARY KEY (job_version_skill_id, evidence_id)
```

`evidences` 是全项目共用的证据内容表，不为技能另建重复的证据内容表。
`job_skill_evidences` 只是多对多关联表：一条原文证据可以支持多条岗位技能
关系，一条岗位技能关系也可以由多条原文证据共同支持。

写入关系前必须 `SELECT` 校验全部 `skill_id` 和 `evidence_id` 存在，技能未归档，
且 evidence 关联的 `raw_posting_id` 有效；任一 ID 无效时整个岗位版本事务回滚。
`job_skill_evidences.job_version_skill_id` 删除时级联清理关联行，
`evidence_id` 默认使用 `ON DELETE RESTRICT`，避免仍被业务关系引用的证据被删除。

### 技能合并事务

`POST /api/v1/skills/merge` 必须在一个 PostgreSQL 事务中完成全部迁移：

1. 使用 `SELECT ... FOR UPDATE` 锁定目标技能和所有来源技能。
2. 目标和来源状态只允许未归档状态；拒绝目标技能出现在来源列表、来源 ID 重复、
   状态为 `archived/rejected`、
   `merged_into_skill_id` 非空，或任一技能不存在。这些冲突返回 `400`、`404`
   或 `409`，事务不产生任何写入。
3. 把每个来源技能的规范名称转成目标技能别名，并把来源技能已有别名迁移到
   目标技能；目标已有同一 `normalized_alias` 时去重，别名属于第三个技能时
   返回 `409`。
4. 把来源 `job_version_skills` 迁移到目标技能。
5. 同一岗位版本出现重复关系时，已有目标关系优先保留；没有已有目标关系时，
   按 `created_at`、`job_version_skill_id` 升序保留第一条，保证结果可重复。
   `required` 优先于 `preferred`，`weight` 和 `confidence` 分别取所有候选关系的
   最大值。
6. 把来源关系的 `job_skill_evidences` 全部迁移到保留关系，并按联合主键去重。
7. 将所有来源技能更新为 `status = 'archived'`，并设置
   `merged_into_skill_id = target_skill_id`。
8. 写入 `audit_logs` 和 `outbox_events`，随后一次提交；任一步骤失败全部回滚。

合并成功响应中的 `status` 固定为 `succeeded`，并返回实际迁移的别名数、
实际改写 `skill_id` 的关系数、迁移后新增的证据关联数和被折叠的关系数。
目标侧已经存在的别名或证据关联不计入迁移数。Outbox Worker 根据事件更新
Neo4j 中的 `Skill` 节点和岗位技能关系。

## 人岗匹配与发展建议

`match_results` 保存一次匹配计算及其技能差距。新的成长方案统一持久化在
`recommendations` 聚合根中，每个子项同时描述痛点、应学内容、岗位化实践、交付物、
验收标准和应留存证据。`learning_paths` 只保留为历史记录和进度事件的兼容聚合根，
不再承担独立的时间化课程计划。

匹配归档使用可空的 `match_results.archived_at`，与计算状态 `pending`、`running`、
`succeeded`、`failed` 相互独立：归档不会覆盖诊断结果、证据、失败原因、建议或学习
路径。默认列表只返回未归档记录，`archived=true` 只返回已归档记录；两类查询均按
Workspace 隔离，并由 `(workspace_id, archived_at, created_at)` 索引支持。运行中记录
不能归档，已归档记录可恢复，详情接口始终允许读取当前 Workspace 内的归档记录。

### `recommendations` 与 `recommendation_items`

| 字段 | 类型 | 说明 |
|---|---|---|
| `recommendation_id` | `varchar(64)` PK | 建议版本 ID，例如 `rec_*` |
| `workspace_id` | `text` FK | Workspace 隔离边界 |
| `match_id` | `varchar(64)` FK | 来源匹配记录 |
| `planning_metadata` | `jsonb` | 发展定位、真实优势、关键风险、面试重点及模型生成信息 |
| `created_at` | `timestamptz` | 聚合创建时间 |

`recommendation_items` 通过 `(workspace_id, recommendation_id)` 外键关联父记录，
父记录删除时级联删除子项。查询建议必须先按 Workspace 定位父记录，再加载按
`sort_order` 排序的子项；不能通过“是否至少有一条子项”判断建议是否存在。
子项 `planning_details` 保存建议维度、当前状态、目标状态、具体学习主题、实践任务、
交付物、验收标准、应留存证据和关联岗位要求。数组顺序表示痛点优先级，不保存或推导
周数、小时数、日期等学习时间安排。历史记录以空 JSON 对象兼容，不得虚构不存在的
经历证据。

### `learning_paths` 与 `learning_path_steps`

| 字段 | 类型 | 说明 |
|---|---|---|
| `learning_path_id` | `varchar(64)` PK | 学习路径版本 ID，例如 `path_*` |
| `workspace_id` | `text` FK | Workspace 隔离边界 |
| `match_id` | `varchar(64)` FK | 来源匹配记录 |
| `planning_metadata` | `jsonb` | 路线摘要、当前起点、预期成果、可复用经历及模型信息 |
| `created_at` | `timestamptz` | 聚合创建时间 |

`learning_path_steps` 通过 `(workspace_id, learning_path_id)` 外键关联父记录。
步骤 `planning_details` 保存阶段类型、学习任务、动手实践、验收检查项、应保留的
证据及关联岗位要求；`step_order` 只表达优先顺序，不映射到日历或学习时长。

`20260825_0071` 为两类聚合根及子项增加非空 JSONB 规划字段，默认值为 `{}`，
支持已存在记录无损升级和回滚。按匹配读取最近一版发展规划时，仍必须同时校验
Workspace 与来源匹配记录，不能依赖浏览器本地缓存或暴露其他 Workspace 数据。
`20260827_0076` 删除学习路径父项和步骤中的周数、每周工时字段及对应约束；升级会
丢弃旧的时间预算值，降级只能恢复为兼容占位值，不能还原已删除的历史安排。

以上父表和历史子项回填由 migration `20260819_0041` 完成。目标岗位若与匹配记录
中的 `target_job_id` 不一致，生成成长方案或兼容学习步骤必须返回 409
`TARGET_JOB_MISMATCH`，且不产生任何聚合或子项写入。

## 审计和 Neo4j 同步

### `audit_logs`

记录用户或系统对重要资源的修改。
该表已经由 migration `20260720_0009` 创建。

| 字段 | 类型 |
|---|---|
| `audit_id` | `text` PK |
| `actor_type` | `varchar(30)` |
| `actor_id` | `text` |
| `action` | `varchar(100)` |
| `resource_type` | `varchar(50)` |
| `resource_id` | `text` |
| `before_data` | `jsonb` |
| `after_data` | `jsonb` |
| `request_id` | `text` |
| `created_at` | `timestamptz` |

### `outbox_events`

通过事务型 Outbox 可靠地把岗位和技能的发布/归档以及技能合并结果同步到 Neo4j，
避免同一个请求同时写两个数据库造成不一致。

| 字段 | 类型 |
|---|---|
| `event_id` | `text` PK |
| `event_type` | `varchar(100)` |
| `aggregate_type` | `varchar(50)` |
| `aggregate_id` | `text` |
| `payload` | `jsonb` |
| `status` | `varchar(20)` |
| `retry_count` | `integer` |
| `locked_by` | `varchar(200)` |
| `locked_until` | `timestamptz` |
| `attempt_count` | `integer` |
| `available_at` | `timestamptz` |
| `processed_at` | `timestamptz` |
| `last_error` | `text` |
| `created_at` | `timestamptz` |

该表由 `20260719_0007` 创建，并由 `20260809_0026` 增加图同步 lease。
`status` 只允许 `pending`、`processed` 和 `failed`，`retry_count`、`attempt_count`
不能为负数，`locked_by` 与 `locked_until` 必须同时为空或同时有值。pending 部分
索引按 `status + locked_until + available_at + created_at` 支撑到期重领；aggregate
索引按 `workspace_id + aggregate_type + aggregate_id + status + created_at + event_id`
支撑同一业务对象的稳定顺序检查。
升级 migration 时，会为数据库中每个岗位最新的已发布版本补一条
`job.published` 事件，防止启用同步后遗漏历史数据。

推荐同步流程：

```text
发布/归档岗位版本、发布/归档技能或合并技能
    ↓ 同一个 PostgreSQL 事务
更新 PostgreSQL 业务表 + 写入 outbox_events
    ↓ 后台任务
写入 Neo4j
    ↓
标记 outbox event 已处理
```

GraphSyncWorker 使用 `FOR UPDATE SKIP LOCKED` 在短事务中领取事件、写入
`locked_by`、`locked_until` 和递增的 `attempt_count`，提交后才读取 PostgreSQL
权威快照并调用 Neo4j。读取投影也是独立短 Session，Neo4j 网络等待期间不保留
PostgreSQL 事务或行锁。完成、失败、续租和取消清理都必须重新锁定事件，并同时
匹配 `locked_by + attempt_count`；租约丢失的旧 Worker 没有落账权限。

领取查询不会越过同一 Workspace、同一 `aggregate_type + aggregate_id` 下更早的
`pending` 事件；稳定顺序为 `created_at + event_id`。`job.published` 与
`job.archived` 都使用 `job` aggregate，技能事件使用 `skill` aggregate。不同
aggregate 仍可由多个进程并行。若进程死在 Neo4j 提交后、PostgreSQL 落账前，租约
到期后事件会被安全重放；可重试错误使用指数退避，达到上限后进入 `failed` 并保留
`last_error`。

### `graph_snapshots`

保存 `/api/v1/graphs/snapshots` 从 Neo4j 当前投影生成的不可变领域图快照。Neo4j
仍是可重建的查询投影，PostgreSQL 保存完整节点、边和统计快照，避免后续导出受实时
图变化影响。当前 API 创建的是 Workspace 全量快照，不接受领域、来源或审核状态筛选。

| 字段 | 类型 | 说明 |
|---|---|---|
| `snapshot_id` | `text` PK | `snapshot_*` |
| `workspace_id` | `text` FK | Workspace 隔离边界 |
| `label` | `varchar(200)` | 可选人工标签 |
| `job_count` | `integer` | 岗位节点数 |
| `skill_count` | `integer` | 技能节点数 |
| `field_count` | `integer` | 领域节点数 |
| `evidence_count` | `integer` | 证据节点数 |
| `source_count` | `integer` | 来源节点数 |
| `edge_count` | `integer` | 关系数 |
| `payload` | `jsonb` | Neo4j 完整节点、边和统计信息 |
| `rebuild_started_at` | `timestamptz` | 请求重建时的开始时间，可空 |
| `rebuild_completed_at` | `timestamptz` | 请求重建时的完成时间，可空 |
| `status` | `varchar(20)` | `ready`、`building` 或 `failed` |
| `created_at` | `timestamptz` | 创建时间 |

该表由 `20260727_0014` 创建。`POST /graphs/snapshots` 接受 `rebuild` 与 `label`；
`rebuild=true` 时先从 PostgreSQL 权威数据重建当前 Workspace 的 Neo4j 投影，再保存
完整快照。`GET /graphs/snapshots/{snapshot_id}/export` 直接返回持久化的 JSON 节点、
边与统计信息，不提供未实现的 GraphML/CSV 下载链接。`created_at` 索引用于按时间定位
快照，所有计数字段均不得为负数。

岗位和领域查询 API 分别返回 `JobGraphData` 与 `FieldGraphData` 的投影读取结构；快照
导出返回带 Neo4j `element_id` 端点的 `SnapshotExportData`。它们是外部 HTTP 契约，
不等同于 `contracts/data/graph.schema.json` 定义的标准化交换图格式，二者不得再共用
同一组 API 示例或在不做显式转换时互相替代。

## 全局开放世界技术趋势

公开互联网技术证据按安装实例全局采集，不属于某个 Workspace；Workspace 只拥有后续岗位画像、能力建议和发布结果。数据库不允许使用“没有命中已知主题”作为丢弃证据的依据。

`ecosystem_trend_scan_runs` 记录扫描来源、状态、各阶段耗时、网络请求、缓存命中、LLM 请求/token，以及 `evidence_count`、`matched_evidence_count`、`novel_evidence_count`、`ambiguous_evidence_count`、`noise_evidence_count`、`discovered_topic_count`。`ecosystem_trend_evidence` 保留完整来源证据；`ecosystem_trend_scan_evidence` 记录每次扫描实际新收集的记录，跨轮次重新调用的旧候选不重复算作新抓取。

`ecosystem_trend_topics` 是稳定、可增量扩展的主题注册表，包含规范名称、显示名称、类型、`parent_topic_id`、Embedding、生态、概念、场景、生命周期、置信度和发现来源。`parent_topic_id` 引用同一表，因此领域根主题、种子技术方向和动态实体可以构成 `domain → technology → entity` 层级。`ecosystem_trend_topic_aliases` 独立保存种子或学习别名，并按 `(topic_id, normalized_alias)` 去重。

`ecosystem_trend_evidence_semantics` 为每条 Evidence 保存实体、概念、生态、使用场景、Embedding 和 `existing_topic` / `ambiguous` / `novel_candidate` / `noise` 归类。`ecosystem_trend_novelty_candidates` 关联扫描与证据，保存 `pending` / `promoted` / `noise` / `ambiguous` 状态、聚类 ID 和提议主题；同一证据跨轮次保留状态变化记录，用于审计 `pending → promoted` 的完整过程。

`ecosystem_trend_topic_snapshots.topic_id` 引用稳定注册表；`ecosystem_trend_topic_evidence` 保存每个快照所依据的全部新旧证据。新版生命周期支持 `discovered`、`emerging`、`rising`、`established`、`stable`、`declining`、`dormant` 及兼容旧历史的 `obsolete`。原始向量保存在 PostgreSQL，不直接通过证据详情 API 回传。

Migration `20260825_0072` 会先把旧快照回填为注册表主题，再添加外键、新增表和扫描计数。完整架构与岗位影响边界见 `docs/architecture/open-world-technology-trend-discovery.md`。

## 索引建议

除主键、唯一约束和外键索引外，MVP 阶段建议增加：

```sql
CREATE INDEX idx_raw_job_postings_content_hash
    ON raw_job_postings (content_hash);

CREATE INDEX idx_import_tasks_status_created_at
    ON import_tasks (status, created_at);

CREATE INDEX idx_extraction_runs_posting_created_at
    ON extraction_runs (raw_posting_id, created_at DESC);

CREATE INDEX idx_jobs_field_level_status
    ON jobs (field, level, status);

CREATE INDEX idx_job_versions_job_review_status
    ON job_versions (job_id, review_status);

CREATE INDEX idx_skills_category_status
    ON skills (category, status);

CREATE INDEX idx_outbox_events_pending
    ON outbox_events (status, locked_until, available_at, created_at)
    WHERE status = 'pending';

CREATE INDEX ix_graph_snapshots_created_at
    ON graph_snapshots (created_at);
```

不要提前为所有字段创建索引。新索引应由实际查询和 `EXPLAIN ANALYZE` 结果驱动。

## Migration 实施顺序

建议按依赖关系创建表：

1. `data_sources`
2. `import_tasks`
3. `raw_job_postings`
4. `import_task_items`
5. `cleaned_job_postings`（已由 `20260717_0003` 创建）
6. `extraction_runs`（已由 `20260718_0004` 创建）
7. `evidences`（已由 `20260718_0004` 创建）
8. `occupation_fields`（已由 `20260720_0008` 创建，并回填既有领域）
9. `jobs`（已由 `20260719_0006` 创建，`20260720_0008` 增加领域外键）
10. `job_versions`（已由 `20260719_0006` 创建）
11. `job_version_sources`
12. `job_responsibilities`、`job_scenarios`
13. `skills`（已由 `20260719_0006` 创建）、`skill_aliases`（已由
    `20260720_0009` 创建）
14. `job_version_skills`、`job_skill_evidences`（已由 `20260719_0006` 创建）
15. `audit_logs`（已由 `20260720_0009` 创建）
16. `outbox_events`（由 `20260719_0007` 创建，`20260809_0026` 增加图同步 lease
    与 aggregate 顺序索引）
17. `graph_snapshots`（已由 `20260727_0014` 创建）
18. 简历域表（由 `20260803_0019` 创建基础表，`20260804_0020` 增强技能关系，
    后续 migration 将历史审核字段迁移为自动生效兼容状态）：
    `resumes`、`resume_parse_runs`、`resume_skills`、
    `resume_skill_aliases`、`resume_skill_relations`、
    `resume_skill_review_candidates`、`resume_run_skills`、`resume_job_skill_mappings`
19. JD v3 评分、内容关系、状态观察和刷新调度（由 `20260821_0049` 创建评分表；
    JD 分支的 `20260822_0053` 从共同祖先 `20260822_0051` 破坏性升级为五维 v3，
    并直接以无来源适配器注册表的最终结构增加 `job_status_observations`、
    `job_status_refresh_states`、语料快照和内容关系表；`20260822_0055`
    将评分唯一性扩展为岗位快照、抽取、Rubric、模型、Prompt、评测器和综合分
    策略的完整版本身份，使算法升级可以追加新评测而不覆盖历史结果；
    `20260822_0056` 合并该分支与 main 的岗位演化分支；`20260828_0078`
    增加有界增量 JD 文本索引，`20260828_0079` 将内容关系收窄为纯自动判定、
    删除人工复核字段，并让 policy-v3 的独立抄袭信号不再阻塞综合分）。
20. 2026-08-28 之后的后续 migration（链末端 `20260904_0096`；`5cc2f6fc2da3` 为合并
    岗位演化分支与来源岗位分支的 merge 修订）：`20260828_0080`—`0082` 把 JD 内容关系
    收窄为跨来源、版本化跨源分数快照并校正质量有效期窗口；`20260829_0079` 按 Run
    索引 Agent Tool 回执；`20260830_0080` 增加 Dashboard 来源维度索引；`20260830_0081`
    按数据源分组待复核发现；`20260830_0083` 增加简历工作台状态（`resume_reviews`、
    技能覆盖）；`20260830_0084` 邀请生命周期与多次使用邀请链接；`20260901_0085` Agent
    消息增量事件；`20260901_0086` 证据门控的生态技能候选与 JobVersion 血缘
    （`ecosystem_skill_candidates` 等）；`20260901_0087` 组织级成员角色；`20260901_0088`
    工作区创建幂等回执；`20260901_0089` 简历解析成功即直接可用并为编辑建版本；
    `20260901_0090` 组织生命周期与审计；`20260901_0091` Agent 工作台偏好与通知收件箱；
    `20260902_0092` 移除用户可配置的 Agent 运行预算；`20260902_0093` 用户头像；
    `20260902_0094` Agent 会话置顶与可逆归档；`20260904_0095` 把全局认证事件从
    工作区级 audit_logs 搬到无工作区的 auth_audit_logs（含历史行迁移）；
    `20260904_0096` 新兴岗位候选补齐岗位五要素中的核心职责 / 典型行业应用场景
    （`emerging_role_candidates.core_responsibilities` / `application_scenarios`，
    JSONB 字符串数组），并为 Agent 监督会话增加独立的 `decision_sequence`：R2 Action
    的决策契约改绑它，pause / resume 只前移 `command_sequence`，不再让已批准未执行的
    Action 失效（回填为当时的 command_sequence，迁移前的批准继续有效）。

简历技能使用独立的 `rskill_*` ID 体系。系统先通过标准名、别名、规范化名称和
模糊匹配从词典召回候选，再由模型结合候选证据逐一确认；模型不能生成技能 ID。
目录内技能直接关联，目录外技能按规范化名称创建或复用 `resume_skills`，并将
`resume_run_skills` 写为 `resolved`；全局 canonical Skill 和简历技能都不再进入
人工审批队列。`resume_skill_relations` 保存上下位、相关和禁止等价关系，
`resume_run_skills` 保存规则融合后的置信度以及 resolved、unresolved 或 ambiguous 状态。

历史的 `resume_skill_review_candidates`、`resume_parse_runs.skill_review_mode` 和
相关状态字段仍保留用于旧数据迁移与读取兼容，但新 API、Worker 和契约不再产生或消费
审批任务。简历及简历技能分别通过
`POST /api/v1/resumes/{resume_id}/archive` 和
`POST /api/v1/resume-skills/{resume_skill_id}/archive` 软归档。
未来人岗匹配通过
`resume_job_skill_mappings` 显式映射到岗位 `skills`。

匹配、推荐和兼容学习路径表由 `20260809_0028` 创建基础子项结构，并由
`20260819_0041` 增加可持久化的聚合根，`20260827_0076` 删除时间预算字段。其余岗位演化表在相关功能
进入开发时再单独设计和迁移。

## 附录：当前 head 的完整表清单

上文各小节只详细展开了核心表。下表由 `backend/src/artifex/models/` 的 SQLAlchemy 元数据生成（2026-09-04，迁移链末端 `20260904_0099`，共 135 张表）；字段、约束和索引以 ORM 模型与 `database/postgres/migrations/versions/` 为准。重新生成：

```bash
cd backend && uv run python -c "import artifex.models; from artifex.models.base import Base; print('\n'.join(sorted(Base.metadata.tables)))"
```

| 表 | ORM 模型 | 模块（`artifex/models/`） | 列数 | 模型说明 |
| --- | --- | --- | ---: | --- |
| `agent_action_decisions` | `AgentActionDecision` | `agent_action` | 19 |  |
| `agent_action_requests` | `AgentActionRequest` | `agent_action` | 14 |  |
| `agent_messages` | `AgentMessage` | `agent` | 16 |  |
| `agent_notifications` | `AgentNotification` | `agent` | 20 | Durable cross-device inbox entry for a Run attention boundary. |
| `agent_push_subscriptions` | `AgentPushSubscription` | `agent` | 14 | One browser Web Push subscription owned by an Agent user. |
| `agent_run_control_receipts` | `AgentRunControlReceipt` | `agent` | 11 |  |
| `agent_run_events` | `AgentRunEvent` | `agent` | 17 |  |
| `agent_run_leases` | `AgentRunLease` | `agent` | 7 |  |
| `agent_runs` | `AgentRun` | `agent` | 34 |  |
| `agent_sessions` | `AgentSession` | `agent` | 10 |  |
| `agent_supervision_sessions` | `AgentSupervisionSession` | `agent` | 15 |  |
| `agent_tool_invocations` | `AgentToolInvocation` | `agent_action` | 14 |  |
| `agent_tool_receipts` | `AgentToolReceipt` | `agent_action` | 16 |  |
| `agent_workbench_preferences` | `AgentWorkbenchPreference` | `agent` | 10 | Server-owned Agent defaults for one actor inside one Workspace. |
| `agent_workspace_event_streams` | `AgentWorkspaceEventStream` | `agent` | 4 |  |
| `audit_logs` | `AuditLog` | `audit` | 11 |  |
| `auth_audit_logs` | `AuthAuditLog` | `audit` | 11 | 全局认证事件（登录、登出、SSO、邀请）。 |
| `auth_identities` | `AuthIdentity` | `identity` | 18 |  |
| `auth_login_throttles` | `AuthLoginThrottle` | `identity` | 5 |  |
| `auth_sessions` | `AuthSession` | `identity` | 9 |  |
| `candidate_capability_claims` | `CandidateCapabilityClaim` | `matching_evidence` | 11 |  |
| `candidate_evidence_build_runs` | `CandidateEvidenceBuildRun` | `matching_evidence` | 13 |  |
| `candidate_experience_episodes` | `CandidateExperienceEpisode` | `matching_evidence` | 11 |  |
| `cleaned_job_postings` | `CleanedJobPosting` | `import_task` | 9 |  |
| `crawl_profiles` | `CrawlProfile` | `source_discovery` | 11 |  |
| `crawl_runs` | `CrawlRun` | `source_discovery` | 27 |  |
| `data_source_endpoints` | `DataSourceEndpoint` | `source_discovery` | 13 |  |
| `data_source_job_archive_states` | `DataSourceJobArchiveState` | `data_source` | 8 | Original job state captured by a data-source archive operation. |
| `data_sources` | `DataSource` | `data_source` | 23 |  |
| `discovery_checkpoints` | `DiscoveryCheckpoint` | `source_discovery` | 9 |  |
| `dynamic_knowledge_documents` | `KnowledgeDocument` | `knowledge_store` | 14 |  |
| `dynamic_knowledge_entities` | `KnowledgeEntity` | `knowledge_store` | 15 |  |
| `dynamic_knowledge_entity_evidence` | `EntityEvidence` | `knowledge_store` | 15 |  |
| `dynamic_knowledge_extraction_cache` | `ExtractionCache` | `knowledge_store` | 8 |  |
| `dynamic_knowledge_ingestion_jobs` | `IngestionJob` | `knowledge_store` | 14 |  |
| `dynamic_knowledge_relations` | `KnowledgeRelation` | `knowledge_store` | 11 |  |
| `dynamic_knowledge_versions` | `KnowledgeVersion` | `knowledge_store` | 13 |  |
| `ecosystem_semantic_cache` | `EcosystemSemanticCache` | `ecosystem_trend` | 10 | Optional bounded LLM adjudication cache; deterministic paths use none. |
| `ecosystem_skill_candidate_evidence` | `EcosystemSkillCandidateEvidence` | `ecosystem_skill_candidate` | 3 | Exact ecosystem evidence supporting one candidate. |
| `ecosystem_skill_candidate_topics` | `EcosystemSkillCandidateTopic` | `ecosystem_skill_candidate` | 3 | Topic lineage used to explain how a candidate was discovered. |
| `ecosystem_skill_candidates` | `EcosystemSkillCandidate` | `ecosystem_skill_candidate` | 22 | A durable capability candidate promoted from ecosystem observations. |
| `ecosystem_source_response_cache` | `EcosystemSourceResponseCache` | `ecosystem_trend` | 12 | Bounded HTTP response cache shared by repeated global scans. |
| `ecosystem_trend_evidence` | `EcosystemTrendEvidence` | `ecosystem_trend` | 21 | Content-addressed raw evidence retained independently of topic labels. |
| `ecosystem_trend_evidence_semantics` | `EcosystemTrendEvidenceSemantic` | `ecosystem_trend` | 17 | Grounded semantic interpretation for every collected evidence item. |
| `ecosystem_trend_novelty_candidates` | `EcosystemTrendNoveltyCandidate` | `ecosystem_trend` | 10 | Durable unknown evidence queue; promotion never deletes its lineage. |
| `ecosystem_trend_scan_evidence` | `EcosystemTrendScanEvidence` | `ecosystem_trend` | 2 | Audit link preserving every evidence item seen by a scan. |
| `ecosystem_trend_scan_runs` | `EcosystemTrendScanRun` | `ecosystem_trend` | 26 | One bounded, auditable global source collection and clustering run. |
| `ecosystem_trend_topic_aliases` | `EcosystemTrendTopicAlias` | `ecosystem_trend` | 8 | Seeded and evidence-learned names for durable topic identities. |
| `ecosystem_trend_topic_evidence` | `EcosystemTrendTopicEvidence` | `ecosystem_trend` | 2 | Exact evidence lineage for a versioned topic snapshot. |
| `ecosystem_trend_topic_snapshots` | `EcosystemTrendTopicSnapshot` | `ecosystem_trend` | 7 | Versioned lifecycle score for one stable capability topic. |
| `ecosystem_trend_topics` | `EcosystemTrendTopic` | `ecosystem_trend` | 20 | Durable open-world topic identity shared by every scan snapshot. |
| `emerging_role_candidates` | `EmergingRoleCandidate` | `emerging_role` | 17 | 一个新兴岗位候选定义（由同类新颖岗位聚类而来）。 |
| `emerging_role_discovery_runs` | `EmergingRoleDiscoveryRun` | `emerging_role` | 10 | 一次新兴岗位发现分析的运行记录（版本化，供稳定性复算）。 |
| `emerging_role_members` | `EmergingRoleMember` | `emerging_role` | 10 | 某个新兴岗位候选聚合到的成员岗位概念。 |
| `emerging_role_skills` | `EmergingRoleSkill` | `emerging_role` | 8 | 新兴岗位候选聚合出的核心技能画像。 |
| `evaluation_acceptance_runs` | `EvaluationAcceptanceRun` | `evaluation` | 35 | 真实验收评测运行；记录 1–40 的单次并发，并以部分唯一索引限制每个 Workspace 同时仅一项排队或运行。 |
| `evaluation_cases` | `EvaluationCase` | `evaluation` | 9 |  |
| `evaluation_datasets` | `EvaluationDataset` | `evaluation` | 11 |  |
| `evaluation_failures` | `EvaluationFailure` | `evaluation` | 10 |  |
| `evaluation_runs` | `EvaluationRun` | `evaluation` | 17 |  |
| `evidences` | `Evidence` | `extraction` | 14 |  |
| `extraction_revision_idempotency` | `ExtractionRevisionIdempotency` | `extraction` | 9 |  |
| `extraction_revisions` | `ExtractionRevision` | `extraction` | 22 |  |
| `extraction_runs` | `ExtractionRun` | `extraction` | 23 |  |
| `generated_job_quality_evaluations` | `GeneratedJobQualityEvaluation` | `job_quality` | 15 | Quality snapshot for an occupation concept created by the generator. |
| `graph_projection_states` | `GraphProjectionState` | `graph_projection` | 17 | Desired/current revision for one rebuildable graph resource. |
| `graph_snapshots` | `GraphSnapshot` | `graph_snapshot` | 14 |  |
| `import_task_items` | `ImportTaskItem` | `import_task` | 16 |  |
| `import_tasks` | `ImportTask` | `import_task` | 24 |  |
| `job_candidates` | `JobCandidate` | `source_discovery` | 22 |  |
| `job_content_corpus_members` | `JobContentCorpusMember` | `job_comprehensive_quality` | 5 |  |
| `job_content_corpus_snapshots` | `JobContentCorpusSnapshot` | `job_comprehensive_quality` | 10 |  |
| `job_content_lexical_index_states` | `JobContentLexicalIndexState` | `job_comprehensive_quality` | 9 |  |
| `job_content_lexical_projections` | `JobContentLexicalProjection` | `job_comprehensive_quality` | 11 |  |
| `job_content_relations` | `JobContentRelation` | `job_comprehensive_quality` | 26 |  |
| `job_discovery_occurrences` | `JobDiscoveryOccurrence` | `source_discovery` | 11 |  |
| `job_embedding_projection_states` | `JobEmbeddingProjectionState` | `job_comprehensive_quality` | 15 |  |
| `job_evolution_changes` | `JobEvolutionChange` | `evolution` | 17 | 演化分析中单条技能需求变化（契约 ``EvolutionChange`` 的落库形态）。 |
| `job_evolution_runs` | `JobEvolutionRun` | `evolution` | 31 | 一次既有岗位能力演化分析运行（可多次分析，latest 取最新一条）。 |
| `job_locators` | `JobLocator` | `source_discovery` | 15 |  |
| `job_match_requirements` | `JobMatchRequirement` | `matching_evidence` | 10 |  |
| `job_quality_evaluations` | `JobQualityEvaluation` | `job_quality` | 34 |  |
| `job_responsibilities` | `JobResponsibility` | `job` | 7 |  |
| `job_scenarios` | `JobScenario` | `job` | 6 |  |
| `job_skill_evidences` | `JobSkillEvidence` | `job` | 4 |  |
| `job_source_bindings` | `JobSourceBinding` | `source_discovery` | 12 |  |
| `job_status_observations` | `JobStatusObservation` | `job_comprehensive_quality` | 14 |  |
| `job_status_refresh_states` | `JobStatusRefreshState` | `job_comprehensive_quality` | 23 |  |
| `job_success_profile_build_runs` | `JobSuccessProfileBuildRun` | `matching_evidence` | 9 |  |
| `job_version_skill_ecosystem_evidence` | `JobVersionSkillEcosystemEvidence` | `ecosystem_skill_candidate` | 5 | Bind verified global ecosystem evidence to a workspace JobVersionSkill. |
| `job_version_skills` | `JobVersionSkill` | `job` | 8 |  |
| `job_version_sources` | `JobVersionSource` | `job` | 5 |  |
| `job_versions` | `JobVersion` | `job` | 13 |  |
| `jobs` | `Job` | `job` | 15 |  |
| `knowledge_skill_candidates` | `SkillCandidate` | `knowledge_store` | 8 |  |
| `knowledge_sources` | `KnowledgeSource` | `knowledge_store` | 10 |  |
| `learning_path_progress_events` | `LearningPathProgressEvent` | `matching` | 10 |  |
| `learning_path_steps` | `LearningPathStep` | `matching` | 11 |  |
| `learning_paths` | `LearningPath` | `matching` | 5 |  |
| `local_password_credentials` | `LocalPasswordCredential` | `identity` | 6 |  |
| `match_requirement_assessments` | `MatchRequirementAssessment` | `matching_evidence` | 9 |  |
| `match_results` | `MatchResult` | `matching` | 28 |  |
| `occupation_fields` | `OccupationField` | `occupation_field` | 7 |  |
| `organization_audit_logs` | `OrganizationAuditLog` | `identity` | 8 |  |
| `organization_creation_idempotency` | `OrganizationCreationIdempotency` | `identity` | 6 |  |
| `organization_memberships` | `OrganizationMembership` | `identity` | 4 |  |
| `organizations` | `Organization` | `identity` | 8 |  |
| `outbox_events` | `OutboxEvent` | `outbox` | 15 |  |
| `raw_job_postings` | `RawJobPosting` | `raw_job_posting` | 15 |  |
| `recommendation_items` | `RecommendationItem` | `matching` | 14 |  |
| `recommendations` | `Recommendation` | `matching` | 5 |  |
| `resume_job_skill_mappings` | `ResumeJobSkillMapping` | `resume` | 9 |  |
| `resume_parse_runs` | `ResumeParseRun` | `resume` | 47 |  |
| `resume_reviews` | `ResumeReview` | `resume` | 15 |  |
| `resume_run_skills` | `ResumeRunSkill` | `resume` | 24 |  |
| `resume_skill_aliases` | `ResumeSkillAlias` | `resume` | 7 |  |
| `resume_skill_relations` | `ResumeSkillRelation` | `resume` | 7 |  |
| `resume_skill_review_candidates` | `ResumeSkillReviewCandidate` | `resume` | 13 |  |
| `resume_skills` | `ResumeSkill` | `resume` | 11 |  |
| `resumes` | `Resume` | `resume` | 13 |  |
| `role_capability_candidates` | `RoleCapabilityCandidate` | `evolution` | 14 | One deterministic, reviewable item from an evolution run. |
| `role_capability_profile_items` | `RoleCapabilityProfileItem` | `evolution` | 12 | Snapshot item; payload contains the exact statistics used at publish. |
| `role_capability_profile_versions` | `RoleCapabilityProfileVersion` | `evolution` | 13 | Immutable published capability profile for one role concept. |
| `role_capability_supplement_runs` | `RoleCapabilitySupplementRun` | `evolution` | 31 | A fail-closed attempt to add real JD observations for one leaf role. |
| `role_capability_web_retrievals` | `RoleCapabilityWebRetrieval` | `evolution` | 45 | Search hit, crawl outcome, import identity, and inclusion decision. |
| `role_taxonomy_relations` | `RoleTaxonomyRelation` | `evolution` | 7 | Explicit parent-child relation used for composition-safe aggregation. |
| `skill_aliases` | `SkillAlias` | `skill` | 7 |  |
| `skill_pair_reviews` | `SkillPairReviewRecord` | `skill_pair_review` | 14 |  |
| `skill_profile_policies` | `SkillProfilePolicy` | `evolution` | 10 | Workspace-specific profile policy without mutating canonical Skill. |
| `skills` | `Skill` | `skill` | 10 |  |
| `sso_oauth_states` | `SSOOAuthState` | `identity` | 10 |  |
| `user_avatars` | `UserAvatar` | `identity` | 7 |  |
| `users` | `User` | `identity` | 8 |  |
| `workspace_api_keys` | `WorkspaceApiKey` | `identity` | 11 |  |
| `workspace_creation_idempotency` | `WorkspaceCreationIdempotency` | `identity` | 7 |  |
| `workspace_invitations` | `WorkspaceInvitation` | `identity` | 12 |  |
| `workspace_invite_links` | `WorkspaceInviteLink` | `identity` | 13 | 一码多用的加入链接：面向群发拉新，与逐个邮箱的 WorkspaceInvitation 互补。 |
| `workspace_memberships` | `WorkspaceMembership` | `identity` | 5 |  |
| `workspaces` | `Workspace` | `identity` | 8 |  |

## 验证要求

新增或修改 migration 时必须：

1. 在空数据库执行完整升级。
2. 插入最小测试数据，验证外键、唯一约束和 `CHECK` 约束。
3. 执行一次完整回滚。
4. 再次升级，确认 migration 可重复应用。
5. 在 PR 说明中记录升级和回滚结果。

新增 seed 数据时，应保证内容确定、体量小，并且适合测试和演示。

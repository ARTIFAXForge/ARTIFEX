# PostgreSQL 数据设计

PostgreSQL 是 ARTIFEX 的事实数据库，用于保存可追溯的业务数据和处理状态，包括数据源、导入任务、原始岗位、LLM 抽取记录、证据、岗位版本、技能词典、审核记录和审计日志。

Neo4j 只保存由 PostgreSQL 派生出的岗位能力图谱。模型输出必须先经过结构校验和业务审核，再进入正式岗位数据或同步到 Neo4j。

## 目录结构

```text
database/postgres/
├── migrations/  # 按顺序执行的结构变更
└── seed/        # 小规模、确定性的开发种子数据
```

## 设计原则

- 表名和字段名使用 `snake_case`。
- 主业务实体使用带前缀的稳定文本 ID，例如 `src_*`、`task_*`、`job_*`、`jobv_*`、`skill_*` 和 `evd_*`。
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
| 原始层 | 未清洗、未确认的数据 | `raw_job_postings` |
| 任务层 | 导入和处理状态 | `import_tasks`、`import_task_items` |
| 抽取层 | LLM 运行记录和原文证据 | `extraction_runs`、`evidences` |
| 业务层 | 审核后的岗位和技能 | `jobs`、`job_versions`、`skills` |
| 关系层 | 岗位、技能、来源和证据关系 | `job_version_sources`、`job_version_skills`、`job_skill_evidences` |
| 支撑层 | 审计与可靠同步 | `audit_logs`、`outbox_events` |

## 实体关系

```mermaid
erDiagram
    DATA_SOURCES ||--o{ RAW_JOB_POSTINGS : provides
    DATA_SOURCES ||--o{ IMPORT_TASKS : starts
    IMPORT_TASKS ||--o{ IMPORT_TASK_ITEMS : contains
    RAW_JOB_POSTINGS ||--o{ IMPORT_TASK_ITEMS : imported_as

    RAW_JOB_POSTINGS ||--o{ EXTRACTION_RUNS : processed_by
    RAW_JOB_POSTINGS ||--o{ EVIDENCES : contains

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

## 导入任务

### `import_tasks`

记录一次批量导入的整体进度。

| 字段 | 类型 | 说明 |
|---|---|---|
| `task_id` | `text` PK | 例如 `task_import_*` |
| `source_id` | `text` FK | 本次导入的数据源 |
| `status` | `varchar(20)` | 任务状态 |
| `accepted_count` | `integer` | 已接收数量 |
| `rejected_count` | `integer` | 请求校验时拒绝的数量 |
| `processed_count` | `integer` | 已处理数量 |
| `failed_count` | `integer` | 处理失败数量 |
| `progress` | `numeric(5,4)` | 进度，范围 `0` 到 `1` |
| `message` | `text` | 当前状态说明，可空 |
| `started_at` | `timestamptz` | 开始时间，可空 |
| `finished_at` | `timestamptz` | 结束时间，可空 |
| `created_at` | `timestamptz` | 创建时间 |
| `updated_at` | `timestamptz` | 更新时间 |

任务状态遵循：

```text
pending → running → succeeded
                  ↘ failed
pending/running → cancelled
```

### `import_task_items`

记录批量导入中每条 JD 的处理结果，支持部分成功和失败定位。

| 字段 | 类型 | 说明 |
|---|---|---|
| `item_id` | `bigserial` PK | 内部 ID |
| `task_id` | `text` FK | 关联导入任务 |
| `raw_posting_id` | `text` FK | 成功入库的原始岗位，可空 |
| `external_id` | `text` | 来源系统中的岗位 ID |
| `status` | `varchar(20)` | 单条处理状态 |
| `error_code` | `varchar(100)` | 错误代码，可空 |
| `error_message` | `text` | 错误详情，可空 |
| `created_at` | `timestamptz` | 创建时间 |
| `updated_at` | `timestamptz` | 更新时间 |

建议增加：

```sql
UNIQUE (task_id, external_id)
```

## LLM 抽取和证据

### `extraction_runs`

记录每一次模型抽取，支持重试、模型对比、提示词回归和评测。

| 字段 | 类型 | 说明 |
|---|---|---|
| `extraction_id` | `text` PK | 例如 `ext_*` |
| `raw_posting_id` | `text` FK | 被处理的原始 JD |
| `model_name` | `varchar(200)` | 模型名称 |
| `prompt_version` | `varchar(50)` | 提示词版本 |
| `schema_version` | `varchar(50)` | 结构化输出版本 |
| `status` | `varchar(20)` | 执行状态 |
| `parsed_result` | `jsonb` | Schema 校验后的中间结果 |
| `raw_response` | `jsonb` | 模型原始响应，可空 |
| `input_tokens` | `integer` | 输入 Token 数，可空 |
| `output_tokens` | `integer` | 输出 Token 数，可空 |
| `latency_ms` | `integer` | 调用耗时，可空 |
| `error_message` | `text` | 失败原因，可空 |
| `created_at` | `timestamptz` | 创建时间 |
| `finished_at` | `timestamptz` | 完成时间，可空 |

### `evidences`

保存结构化结论所引用的原文片段。任何模型派生的岗位职责和技能都应能追溯到这里。

| 字段 | 类型 | 说明 |
|---|---|---|
| `evidence_id` | `text` PK | 例如 `evd_*` |
| `raw_posting_id` | `text` FK | 原始 JD |
| `start_offset` | `integer` | 原文起始字符位置 |
| `end_offset` | `integer` | 原文结束字符位置 |
| `text_span` | `text` | 证据原文 |
| `confidence` | `numeric(5,4)` | 抽取置信度 |
| `extractor_version` | `varchar(50)` | 抽取器版本 |
| `created_at` | `timestamptz` | 创建时间 |

建议约束：

```sql
CHECK (start_offset >= 0)
CHECK (end_offset > start_offset)
CHECK (confidence BETWEEN 0 AND 1)
UNIQUE (raw_posting_id, start_offset, end_offset, extractor_version)
```

## 岗位及版本

### `jobs`

表示稳定、归一化后的岗位概念。多条相似的原始 JD 可以共同支持同一个岗位。

| 字段 | 类型 | 说明 |
|---|---|---|
| `job_id` | `text` PK | 例如 `job_*` |
| `normalized_name` | `varchar(300)` | 归一化岗位名称 |
| `field` | `varchar(50)` | 所属领域 |
| `level` | `varchar(30)` | 岗位级别 |
| `status` | `varchar(30)` | 岗位当前状态 |
| `current_version` | `integer` | 当前版本号 |
| `created_at` | `timestamptz` | 创建时间 |
| `updated_at` | `timestamptz` | 更新时间 |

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

审核状态遵循：

```text
draft → needs_review → published → archived
                     ↘ rejected
```

### `job_version_sources`

建立岗位版本和原始 JD 的多对多关系，记录某个版本由哪些原始数据支持。

| 字段 | 类型 | 说明 |
|---|---|---|
| `job_version_id` | `text` FK | 岗位版本 |
| `raw_posting_id` | `text` FK | 原始 JD |
| `contribution_weight` | `numeric(5,4)` | 对该版本的贡献权重 |
| `created_at` | `timestamptz` | 创建时间 |

联合主键：

```sql
PRIMARY KEY (job_version_id, raw_posting_id)
```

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
| `status` | `varchar(20)` | `active`、`merged` 或 `deprecated` |
| `merged_into_skill_id` | `text` FK | 合并后的技能，可空 |
| `created_at` | `timestamptz` | 创建时间 |
| `updated_at` | `timestamptz` | 更新时间 |

建议约束：

```sql
UNIQUE (normalized_name)
CHECK (status IN ('active', 'merged', 'deprecated'))
CHECK (
    (status = 'merged' AND merged_into_skill_id IS NOT NULL)
    OR (status <> 'merged' AND merged_into_skill_id IS NULL)
)
```

### `skill_aliases`

保存技能别名，例如“Python 开发”“Python 编程”都可以映射到规范技能“Python”。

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
UNIQUE (job_version_id, skill_id, requirement_type)
CHECK (requirement_type IN ('required', 'preferred'))
CHECK (weight BETWEEN 0 AND 1)
CHECK (confidence BETWEEN 0 AND 1)
```

### `job_skill_evidences`

保存岗位技能关系由哪些原文证据支持。

| 字段 | 类型 |
|---|---|
| `job_version_skill_id` | `text` FK |
| `evidence_id` | `text` FK |
| `created_at` | `timestamptz` |

联合主键：

```sql
PRIMARY KEY (job_version_skill_id, evidence_id)
```

## 审计和 Neo4j 同步

### `audit_logs`

记录用户或系统对重要资源的修改。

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

通过事务型 Outbox 可靠地把已发布岗位同步到 Neo4j，避免同一个请求同时写两个数据库造成不一致。

| 字段 | 类型 |
|---|---|
| `event_id` | `text` PK |
| `event_type` | `varchar(100)` |
| `aggregate_type` | `varchar(50)` |
| `aggregate_id` | `text` |
| `payload` | `jsonb` |
| `status` | `varchar(20)` |
| `retry_count` | `integer` |
| `available_at` | `timestamptz` |
| `processed_at` | `timestamptz` |
| `last_error` | `text` |
| `created_at` | `timestamptz` |

推荐同步流程：

```text
发布岗位版本
    ↓ 同一个 PostgreSQL 事务
更新 job_versions + 写入 outbox_events
    ↓ 后台任务
写入 Neo4j
    ↓
标记 outbox event 已处理
```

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
    ON outbox_events (status, available_at)
    WHERE status = 'pending';
```

不要提前为所有字段创建索引。新索引应由实际查询和 `EXPLAIN ANALYZE` 结果驱动。

## Migration 实施顺序

建议按依赖关系创建表：

1. `data_sources`
2. `import_tasks`
3. `raw_job_postings`
4. `import_task_items`
5. `extraction_runs`
6. `evidences`
7. `jobs`
8. `job_versions`
9. `job_version_sources`
10. `job_responsibilities`、`job_scenarios`
11. `skills`、`skill_aliases`
12. `job_version_skills`、`job_skill_evidences`
13. `audit_logs`
14. `outbox_events`

MVP 先实现以上表。简历、匹配、推荐、岗位演化和评测对应的表，在相关功能进入开发时再单独设计和迁移。

## 验证要求

新增或修改 migration 时必须：

1. 在空数据库执行完整升级。
2. 插入最小测试数据，验证外键、唯一约束和 `CHECK` 约束。
3. 执行一次完整回滚。
4. 再次升级，确认 migration 可重复应用。
5. 在 PR 说明中记录升级和回滚结果。

新增 seed 数据时，应保证内容确定、体量小，并且适合测试和演示。

# PostgreSQL 关系图历史快照（2026-07-22）

本文档只记录 2026-07-22 当时连接的 PostgreSQL 实例：数据库 Alembic revision 为
`20260721_0011 (head)`，`public` Schema 中共有 19 张业务表；Alembic 自身的
`alembic_version` 表不计入业务表。它不是当前 checkout 的完整 Schema，也不能用来
判断当前数据库是否已应用后续迁移。

当前结构的权威来源是 `backend/src/artifex/models/` 与
`database/postgres/migrations/versions/`。此快照之后至少新增了匹配表、Agent 控制面
、Agent Run lease 与 Workspace Agent 事件流迁移（`20260809_0028`、`20260813_0029`、
`20260813_0030`、`20260814_0031`）；需要
当前 ERD 时应重新连接目标数据库并按实际 `alembic current` 生成，不能在本图上增量猜测。

下图以当时数据库中的物理外键为准，并与当时的 SQLAlchemy `Base.metadata` 和 Alembic
migration 链交叉核对。`audit_logs` 与 `outbox_events` 使用逻辑资源引用，不设置业务表
外键，因此作为独立实体显示。

```mermaid
erDiagram
    DATA_SOURCES {
        text source_id PK
        varchar name
        varchar source_type
        varchar trust_level
        varchar status
    }

    IMPORT_TASKS {
        text task_id PK
        text source_id FK
        varchar status
        numeric progress
    }

    IMPORT_TASK_ITEMS {
        bigint item_id PK
        text task_id FK
        text raw_posting_id FK "可空"
        text external_id
        varchar status
    }

    RAW_JOB_POSTINGS {
        text raw_posting_id PK
        text source_id FK
        text external_id
        varchar content_hash
        varchar processing_status
    }

    CLEANED_JOB_POSTINGS {
        text cleaned_posting_id PK
        text raw_posting_id FK,UK
        text canonical_raw_posting_id FK "可空，去重指向"
        varchar content_hash
        varchar dedup_status
        json cleaning_result
    }

    EXTRACTION_RUNS {
        text extraction_id PK
        text raw_posting_id FK
        text cleaned_posting_id FK
        text job_version_id FK "可空"
        varchar extraction_fingerprint
        varchar status
        jsonb parsed_result
    }

    EVIDENCES {
        text evidence_id PK
        text extraction_id FK
        text raw_posting_id FK
        text cleaned_posting_id FK
        varchar segment_id
        numeric confidence
    }

    OCCUPATION_FIELDS {
        varchar code PK
        varchar display_name
        varchar status
    }

    JOBS {
        text job_id PK
        varchar field FK
        varchar normalized_name UK
        integer current_version
        integer published_version "可空，版本号非外键"
        varchar status
    }

    JOB_VERSIONS {
        text job_version_id PK
        text job_id FK
        integer version
        varchar review_status
        numeric confidence
    }

    JOB_VERSION_SOURCES {
        text job_version_id PK,FK
        text raw_posting_id PK,FK
        numeric contribution_weight "可空"
    }

    JOB_RESPONSIBILITIES {
        text responsibility_id PK
        text job_version_id FK
        text content
        integer sort_order
        numeric confidence
    }

    JOB_SCENARIOS {
        text scenario_id PK
        text job_version_id FK
        text content
        integer sort_order
    }

    SKILLS {
        text skill_id PK
        text merged_into_skill_id FK "可空，自引用"
        varchar normalized_name UK
        varchar category
        varchar status
    }

    SKILL_ALIASES {
        bigint alias_id PK
        text skill_id FK
        varchar normalized_alias UK
        varchar source
    }

    JOB_VERSION_SKILLS {
        text job_version_skill_id PK
        text job_version_id FK
        text skill_id FK
        varchar requirement_type
        numeric weight
        numeric confidence
    }

    JOB_SKILL_EVIDENCES {
        text job_version_skill_id PK,FK
        text evidence_id PK,FK
    }

    OUTBOX_EVENTS {
        text event_id PK
        varchar event_type
        varchar aggregate_type
        text aggregate_id
        varchar status
        integer retry_count
    }

    AUDIT_LOGS {
        text audit_id PK
        varchar actor_type
        text actor_id
        varchar action
        varchar resource_type
        text resource_id
        timestamptz created_at
    }

    DATA_SOURCES ||--o{ IMPORT_TASKS : "发起导入"
    DATA_SOURCES ||--o{ RAW_JOB_POSTINGS : "提供原始岗位"
    IMPORT_TASKS ||--o{ IMPORT_TASK_ITEMS : "包含明细"
    RAW_JOB_POSTINGS o|--o{ IMPORT_TASK_ITEMS : "对应导入明细"

    RAW_JOB_POSTINGS ||--o| CLEANED_JOB_POSTINGS : "清洗为"
    RAW_JOB_POSTINGS o|--o{ CLEANED_JOB_POSTINGS : "作为规范原文"
    RAW_JOB_POSTINGS ||--o{ EXTRACTION_RUNS : "被抽取"
    CLEANED_JOB_POSTINGS ||--o{ EXTRACTION_RUNS : "作为抽取输入"
    JOB_VERSIONS o|--o{ EXTRACTION_RUNS : "关联抽取结果"
    EXTRACTION_RUNS ||--o{ EVIDENCES : "生成证据"
    RAW_JOB_POSTINGS ||--o{ EVIDENCES : "证据追溯原文"
    CLEANED_JOB_POSTINGS ||--o{ EVIDENCES : "证据定位片段"

    OCCUPATION_FIELDS ||--o{ JOBS : "限定所属领域"
    JOBS ||--o{ JOB_VERSIONS : "拥有版本"
    JOB_VERSIONS ||--o{ JOB_VERSION_SOURCES : "汇聚来源"
    RAW_JOB_POSTINGS ||--o{ JOB_VERSION_SOURCES : "支撑岗位版本"
    JOB_VERSIONS ||--o{ JOB_RESPONSIBILITIES : "包含职责"
    JOB_VERSIONS ||--o{ JOB_SCENARIOS : "包含场景"
    JOB_VERSIONS ||--o{ JOB_VERSION_SKILLS : "要求技能"
    SKILLS ||--o{ JOB_VERSION_SKILLS : "被岗位版本引用"
    SKILLS ||--o{ SKILL_ALIASES : "拥有别名"
    SKILLS o|--o{ SKILLS : "合并到规范技能"

    JOB_VERSION_SKILLS ||--o{ JOB_SKILL_EVIDENCES : "由证据支撑"
    EVIDENCES ||--o{ JOB_SKILL_EVIDENCES : "证明岗位技能"
```

## 关系主线

```text
数据来源
  ├─ 导入任务 ─ 导入明细
  └─ 原始岗位 ─ 清洗结果 ─ 抽取记录 ─ 证据
                    └─ 规范原文（内容去重）

职业领域 ─ 岗位 ─ 岗位版本
                  ├─ 原始岗位来源
                  ├─ 岗位职责
                  ├─ 岗位场景
                  └─ 岗位版本技能 ─ 技能 ─ 技能别名
                           └─ 岗位技能证据 ─ 证据

支撑能力
  ├─ Outbox 事件（异步投影）
  └─ 审计日志（逻辑资源引用）
```

## 关键关系说明

- `job_version_sources` 使用 `(job_version_id, raw_posting_id)` 联合主键，表达岗位版本
  与原始 JD 的多对多来源关系。
- `job_skill_evidences` 使用 `(job_version_skill_id, evidence_id)` 联合主键，把岗位技能
  结论追溯到具体证据片段。
- `cleaned_job_postings.raw_posting_id` 带唯一约束，因此一条原始岗位最多对应一条清洗
  结果；可空的 `canonical_raw_posting_id` 指向内容去重后的规范原文。
- `extraction_runs.job_version_id` 可空。失败或尚未形成岗位版本的抽取记录仍可保留，
  成功落库后可关联产生的岗位版本。
- `skills.merged_into_skill_id` 是自引用外键；只有归档技能可以指向规范技能。
- `import_task_items.raw_posting_id` 可空，因为请求校验阶段被拒绝的明细可能尚未生成
  原始岗位记录。
- `jobs.published_version` 保存已发布版本号，但数据库没有把它声明为指向
  `job_versions` 的物理外键。
- `outbox_events.aggregate_type + aggregate_id` 与
  `audit_logs.resource_type + resource_id` 是多态逻辑引用，当前均不设置物理外键。

## 相对旧图的迁移增量

| Revision | 架构变化 |
|---|---|
| `20260719_0007` | 新增 `outbox_events` |
| `20260720_0008` | 新增 `occupation_fields`，`jobs.field` 改为外键 |
| `20260720_0009` | 新增 `skill_aliases`、`audit_logs` |
| `20260721_0010` | 新增 `job_version_sources`、`job_responsibilities`、`job_scenarios`，并为 `jobs` 增加 `published_version` |
| `20260721_0011` | 为清洗结果增加内容去重链路，为抽取记录增加指纹及可空的岗位版本外键 |
| `20260814_0031` | 新增 Workspace Agent 事件序号头、Run 控制幂等回执，并为每条 RunEvent 分配 Workspace 全局 `stream_sequence`；本行是迁移说明，不表示历史 ERD 已重绘 |

## 校验边界

- 当时 `alembic current` 与 `alembic heads` 均为 `20260721_0011 (head)`；该结果只
  对本快照日期有效。
- 当时实例只读反射确认 19 张业务表以及图中全部物理外键。
- 当时 SQLAlchemy `Base.metadata` 同样注册了 19 张业务表。
- 当时 `alembic check` 报告三类非关系级差异：清洗去重组合索引未在 ORM 中声明、岗位
  版本审核索引命名不一致，以及 `jobs.normalized_name` 在数据库中是唯一索引而 ORM
  表达为唯一约束。这些差异不改变本图的实体关系，本次文档更新未修改模型或 migration。

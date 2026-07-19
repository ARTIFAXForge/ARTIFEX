# PostgreSQL 当前已实现表关系图

本文档以当前连接的 PostgreSQL 实例为准。数据库当前 Alembic revision 为
`20260719_0006`，共包含 13 张业务表；Alembic 自身的 `alembic_version` 表不计入
业务表。

```mermaid
erDiagram
    DATA_SOURCES {
        text source_id PK
        varchar name
        varchar source_type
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
        varchar processing_status
    }

    CLEANED_JOB_POSTINGS {
        text cleaned_posting_id PK
        text raw_posting_id FK,UK
        varchar content_hash
        json cleaning_result
    }

    EXTRACTION_RUNS {
        text extraction_id PK
        text raw_posting_id FK
        text cleaned_posting_id FK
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

    JOBS {
        text job_id PK
        varchar normalized_name
        integer current_version
        varchar status
    }

    JOB_VERSIONS {
        text job_version_id PK
        text job_id FK
        integer version
        varchar review_status
        numeric confidence
    }

    SKILLS {
        text skill_id PK
        text merged_into_skill_id FK "可空，自引用"
        varchar normalized_name UK
        varchar category
        varchar status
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

    DATA_SOURCES ||--o{ IMPORT_TASKS : "发起导入"
    DATA_SOURCES ||--o{ RAW_JOB_POSTINGS : "提供原始岗位"
    IMPORT_TASKS ||--o{ IMPORT_TASK_ITEMS : "包含明细"
    RAW_JOB_POSTINGS o|--o{ IMPORT_TASK_ITEMS : "对应导入明细"

    RAW_JOB_POSTINGS ||--o| CLEANED_JOB_POSTINGS : "清洗为"
    RAW_JOB_POSTINGS ||--o{ EXTRACTION_RUNS : "被抽取"
    CLEANED_JOB_POSTINGS ||--o{ EXTRACTION_RUNS : "作为抽取输入"
    EXTRACTION_RUNS ||--o{ EVIDENCES : "生成证据"
    RAW_JOB_POSTINGS ||--o{ EVIDENCES : "证据追溯原文"
    CLEANED_JOB_POSTINGS ||--o{ EVIDENCES : "证据定位片段"

    JOBS ||--o{ JOB_VERSIONS : "拥有版本"
    JOB_VERSIONS ||--o{ JOB_VERSION_SKILLS : "要求技能"
    SKILLS ||--o{ JOB_VERSION_SKILLS : "被岗位版本引用"
    SKILLS o|--o{ SKILLS : "合并到规范技能"

    JOB_VERSION_SKILLS ||--o{ JOB_SKILL_EVIDENCES : "由证据支撑"
    EVIDENCES ||--o{ JOB_SKILL_EVIDENCES : "证明岗位技能"
```

## 关系主线

```text
数据来源
  ├─ 导入任务 ─ 导入明细
  └─ 原始岗位 ─ 清洗结果 ─ 抽取记录 ─ 证据

岗位 ─ 岗位版本 ─ 岗位版本技能 ─ 技能
                     └─ 岗位技能证据 ─ 证据
```

其中：

- `job_version_skills` 是 `job_versions` 与 `skills` 的业务关系表。
- `job_skill_evidences` 是 `job_version_skills` 与 `evidences` 的联合主键关系表，
  把岗位技能结论追溯到原始 JD 证据。
- `skills.merged_into_skill_id` 是自引用外键，用于把归档技能合并到规范技能。
- `cleaned_job_postings.raw_posting_id` 带唯一约束，因此当前一条原始岗位最多对应
  一条清洗结果。
- `import_task_items.raw_posting_id` 可空，因为请求校验阶段被拒绝的明细可能尚未生成
  原始岗位记录。

## 当前实现边界

工作区中存在尚未应用的 migration `20260719_0007`，计划新增 `outbox_events`。
由于当前数据库 revision 仍为 `20260719_0006`，`outbox_events` 未计入上图。
`database/postgres/README.md` 中提到但未出现在当前数据库中的其他规划表也未计入。

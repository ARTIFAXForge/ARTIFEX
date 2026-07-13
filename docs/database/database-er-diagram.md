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

    OUTBOX_EVENTS }o--|| JOB_VERSIONS : syncs
    AUDIT_LOGS }o--|| JOBS : records
```
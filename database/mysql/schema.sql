-- ARTIFEX MySQL 8.4 Authoritative Schema Baseline (InnoDB + utf8mb4)
-- Replaces legacy PostgreSQL + Transactional Outbox with MySQL 8.4 Binlog -> Canal -> Kafka
-- + Incremental Aggregation Read Models & Fault Recovery tables.
-- Note: outbox_events and outbox_dlq_events are intentionally removed.

CREATE DATABASE IF NOT EXISTS artifex
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

USE artifex;

SET NAMES utf8mb4;
SET time_zone = '+00:00';

-- =============================================================================
-- 1. Identity, Tenancy & Audit
-- =============================================================================

CREATE TABLE IF NOT EXISTS users (
    user_id VARCHAR(128) NOT NULL,
    email VARCHAR(255) NOT NULL,
    email_normalized VARCHAR(255) NOT NULL,
    display_name VARCHAR(200) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'active',
    created_via VARCHAR(64) NOT NULL DEFAULT 'local',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (user_id),
    UNIQUE KEY uq_users_email_normalized (email_normalized)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS organizations (
    organization_id VARCHAR(128) NOT NULL,
    name VARCHAR(200) NOT NULL,
    slug VARCHAR(100) NOT NULL,
    created_by_user_id VARCHAR(128) NULL,
    initial_owner_generated_at DATETIME(6) NULL,
    deleted_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (organization_id),
    UNIQUE KEY uq_organizations_slug (slug),
    KEY ix_organizations_deleted_at (deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS workspaces (
    workspace_id VARCHAR(128) NOT NULL,
    organization_id VARCHAR(128) NOT NULL,
    name VARCHAR(200) NOT NULL,
    slug VARCHAR(100) NOT NULL,
    reviewer_can_run_agent TINYINT(1) NOT NULL DEFAULT 0,
    deleted_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (workspace_id),
    UNIQUE KEY uq_workspaces_org_slug (organization_id, slug),
    KEY ix_workspaces_organization_id (organization_id),
    CONSTRAINT fk_workspaces_organization FOREIGN KEY (organization_id) REFERENCES organizations (organization_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS workspace_memberships (
    workspace_id VARCHAR(128) NOT NULL,
    user_id VARCHAR(128) NOT NULL,
    role VARCHAR(32) NOT NULL,
    joined_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (workspace_id, user_id),
    KEY ix_workspace_memberships_user (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS auth_sessions (
    session_id VARCHAR(128) NOT NULL,
    user_id VARCHAR(128) NOT NULL,
    token_hash VARCHAR(128) NOT NULL,
    csrf_token_hash VARCHAR(128) NOT NULL,
    bootstrap_restricted TINYINT(1) NOT NULL DEFAULT 0,
    expires_at DATETIME(6) NOT NULL,
    revoked_at DATETIME(6) NULL,
    last_seen_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (session_id),
    UNIQUE KEY uq_auth_sessions_token_hash (token_hash),
    KEY ix_auth_sessions_user (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    actor_type VARCHAR(64) NULL,
    actor_id VARCHAR(128) NULL,
    action VARCHAR(100) NOT NULL,
    resource_type VARCHAR(64) NOT NULL,
    resource_id VARCHAR(128) NOT NULL,
    before_data JSON NULL,
    after_data JSON NULL,
    request_id VARCHAR(128) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (audit_id),
    KEY ix_audit_logs_ws_created_desc (workspace_id, created_at DESC, audit_id),
    KEY ix_audit_logs_ws_resource (workspace_id, resource_type, resource_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- =============================================================================
-- 2. Core Domain: Occupation Fields, Skills, Jobs & Job Versions
-- =============================================================================

CREATE TABLE IF NOT EXISTS artifex_sequence_counters (
    sequence_name VARCHAR(128) NOT NULL,
    current_value BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (sequence_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS occupation_fields (
    workspace_id VARCHAR(128) NOT NULL,
    code VARCHAR(100) NOT NULL,
    display_name VARCHAR(200) NOT NULL,
    description TEXT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'published',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (workspace_id, code),
    KEY ix_occupation_fields_ws_status (workspace_id, status, code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS skills (
    skill_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    name VARCHAR(200) NOT NULL,
    normalized_name VARCHAR(200) NOT NULL,
    category VARCHAR(64) NOT NULL,
    description TEXT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'published',
    merged_into_skill_id VARCHAR(128) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (skill_id),
    KEY ix_skills_ws_category_status_name (workspace_id, category, status, normalized_name),
    KEY ix_skills_ws_status_norm (workspace_id, status, normalized_name, skill_id),
    UNIQUE KEY uq_skills_normalized_name (workspace_id, normalized_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS skill_aliases (
    alias_id BIGINT NOT NULL AUTO_INCREMENT,
    workspace_id VARCHAR(128) NOT NULL,
    skill_id VARCHAR(128) NOT NULL,
    alias VARCHAR(200) NOT NULL,
    normalized_alias VARCHAR(200) NOT NULL,
    source VARCHAR(64) NOT NULL DEFAULT 'manual',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (alias_id),
    KEY ix_skill_aliases_ws_skill (workspace_id, skill_id),
    KEY ix_skill_aliases_ws_norm (workspace_id, normalized_alias),
    UNIQUE KEY uq_skill_aliases_normalized_alias (workspace_id, normalized_alias)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS jobs (
    job_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    job_number VARCHAR(64) NOT NULL,
    normalized_name VARCHAR(255) NOT NULL,
    field VARCHAR(100) NOT NULL,
    level VARCHAR(32) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'draft',
    current_version INT NOT NULL DEFAULT 1,
    published_version INT NULL,
    identity_type VARCHAR(32) NOT NULL DEFAULT 'concept',
    current_extraction_revision_id VARCHAR(128) NULL,
    extraction_revision_no INT NULL,
    note TEXT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (job_id),
    -- Composite index for multi-tenant paginated job listing (eliminates filesort)
    KEY ix_jobs_workspace_status_updated_desc (workspace_id, status, updated_at DESC, job_id),
    KEY ix_jobs_ws_field_level_status (workspace_id, field, level, status),
    KEY ix_jobs_ws_number (workspace_id, job_number),
    UNIQUE KEY uq_jobs_job_number (job_number),
    UNIQUE KEY uq_jobs_workspace_job_id (workspace_id, job_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_versions (
    job_version_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    job_id VARCHAR(128) NOT NULL,
    version INT NOT NULL,
    job_name VARCHAR(255) NOT NULL,
    definition TEXT NOT NULL,
    confidence DECIMAL(5,4) NOT NULL DEFAULT 0.0000,
    review_status VARCHAR(32) NOT NULL DEFAULT 'draft',
    change_reason TEXT NULL,
    reviewer VARCHAR(128) NULL,
    review_note TEXT NULL,
    published_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (job_version_id),
    UNIQUE KEY uq_job_versions_ws_job_ver (workspace_id, job_id, version),
    KEY ix_job_versions_workspace_job_version_desc (workspace_id, job_id, version DESC),
    UNIQUE KEY uq_job_versions_job_version (job_id, version),
    UNIQUE KEY uq_job_versions_workspace_job_version_id (workspace_id, job_id, job_version_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_responsibilities (
    responsibility_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    job_version_id VARCHAR(128) NOT NULL,
    content TEXT NOT NULL,
    sort_order INT NOT NULL DEFAULT 0,
    confidence DECIMAL(5,4) NOT NULL DEFAULT 0.0000,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (responsibility_id),
    KEY ix_job_resp_ws_jv_order (workspace_id, job_version_id, sort_order, responsibility_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_scenarios (
    scenario_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    job_version_id VARCHAR(128) NOT NULL,
    content TEXT NOT NULL,
    sort_order INT NOT NULL DEFAULT 0,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (scenario_id),
    KEY ix_job_scenarios_ws_jv_order (workspace_id, job_version_id, sort_order, scenario_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_version_skills (
    job_version_skill_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    job_version_id VARCHAR(128) NOT NULL,
    skill_id VARCHAR(128) NOT NULL,
    requirement_type VARCHAR(32) NOT NULL,
    weight DECIMAL(5,4) NOT NULL,
    confidence DECIMAL(5,4) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (job_version_skill_id),
    UNIQUE KEY uq_jvs_ws_jv_skill (workspace_id, job_version_id, skill_id),
    -- Covering index for hot job skill queries by weight DESC (InnoDB Using index, zero table lookup)
    KEY ix_job_version_skills_ws_jv_req_weight (workspace_id, job_version_id, requirement_type, weight DESC, skill_id, confidence),
    KEY ix_job_version_skills_ws_skill (workspace_id, skill_id, job_version_id),
    UNIQUE KEY uq_job_version_skills_job_version_skill (job_version_id, skill_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS evidences (
    evidence_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    extraction_id VARCHAR(128) NOT NULL,
    raw_posting_id VARCHAR(128) NOT NULL,
    cleaned_posting_id VARCHAR(128) NOT NULL,
    segment_id VARCHAR(100) NOT NULL,
    start_offset INT NULL,
    end_offset INT NULL,
    text_span TEXT NOT NULL,
    source_text TEXT NOT NULL,
    source_order INT NOT NULL DEFAULT 0,
    confidence DECIMAL(5,4) NOT NULL DEFAULT 0.0000,
    extractor_version VARCHAR(50) NOT NULL DEFAULT 'v1',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (evidence_id),
    KEY ix_evidences_ws_raw (workspace_id, raw_posting_id),
    UNIQUE KEY uq_evidences_extraction_segment (extraction_id, segment_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_skill_evidences (
    job_version_skill_id VARCHAR(128) NOT NULL,
    evidence_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (job_version_skill_id, evidence_id),
    KEY ix_jse_ws_jvs (workspace_id, job_version_skill_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_version_skill_ecosystem_evidence (
    workspace_id VARCHAR(128) NOT NULL,
    job_version_skill_id VARCHAR(128) NOT NULL,
    evidence_id VARCHAR(128) NOT NULL,
    candidate_id VARCHAR(128) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (workspace_id, job_version_skill_id, evidence_id, candidate_id),
    KEY ix_jvsee_ws_jvs (workspace_id, job_version_skill_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_quality_evaluations (
    evaluation_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    raw_posting_id VARCHAR(128) NOT NULL,
    cleaned_posting_id VARCHAR(128) NOT NULL,
    extraction_id VARCHAR(128) NOT NULL,
    job_version_id VARCHAR(128) NULL,
    status_observation_id VARCHAR(128) NULL,
    corpus_snapshot_id VARCHAR(128) NULL,
    rubric_version VARCHAR(64) NOT NULL,
    schema_version VARCHAR(64) NOT NULL,
    score_scope VARCHAR(64) NOT NULL,
    score_status VARCHAR(64) NOT NULL,
    score_policy_version VARCHAR(64) NULL,
    score_as_of DATETIME(6) NULL,
    valid_until DATETIME(6) NULL,
    data_record_score DECIMAL(5,2) NULL,
    content_quality_score DECIMAL(5,2) NULL,
    extraction_evidence_score DECIMAL(5,2) NULL,
    temporal_score DECIMAL(5,2) NULL,
    content_independence_score DECIMAL(5,2) NULL,
    jd_snapshot_quality_score DECIMAL(5,2) NULL,
    jd_overall_score DECIMAL(5,2) NULL,
    graph_eligibility TINYINT(1) NOT NULL DEFAULT 0,
    allow_formal_graph_publish TINYINT(1) NOT NULL DEFAULT 0,
    model_name VARCHAR(128) NOT NULL,
    prompt_version VARCHAR(64) NOT NULL,
    evaluator_version VARCHAR(64) NOT NULL,
    llm_assessment JSON NOT NULL,
    evaluation_result JSON NOT NULL,
    raw_response JSON NOT NULL,
    input_tokens INT NOT NULL DEFAULT 0,
    output_tokens INT NOT NULL DEFAULT 0,
    latency_ms INT NOT NULL DEFAULT 0,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (evaluation_id),
    KEY ix_jqe_ws_jv_scope (workspace_id, job_version_id, score_scope, score_as_of DESC),
    UNIQUE KEY uq_job_quality_evaluations_versioned_snapshot (workspace_id, raw_posting_id, extraction_id, rubric_version, model_name, prompt_version, evaluator_version, score_policy_version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS generated_job_quality_evaluations (
    evaluation_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    job_version_id VARCHAR(128) NOT NULL,
    revision_id VARCHAR(128) NOT NULL,
    rubric_version VARCHAR(64) NOT NULL,
    schema_version VARCHAR(64) NOT NULL,
    evaluator_version VARCHAR(64) NOT NULL,
    score_scope VARCHAR(64) NOT NULL,
    score_status VARCHAR(64) NOT NULL,
    overall_score DECIMAL(5,2) NOT NULL,
    content_detail_score DECIMAL(5,2) NOT NULL,
    skill_profile_score DECIMAL(5,2) NOT NULL,
    direction_alignment_score DECIMAL(5,2) NOT NULL,
    evaluation_result JSON NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (evaluation_id),
    KEY ix_gjqe_ws_jv (workspace_id, job_version_id, created_at DESC),
    UNIQUE KEY uq_generated_job_quality_versioned_snapshot (workspace_id, job_version_id, revision_id, rubric_version, evaluator_version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- =============================================================================
-- 3. Ingestion, Sources & Import Tasks
-- =============================================================================

CREATE TABLE IF NOT EXISTS data_sources (
    source_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    name VARCHAR(200) NOT NULL,
    source_type VARCHAR(64) NOT NULL,
    base_url TEXT NULL,
    license VARCHAR(200) NULL,
    trust_level VARCHAR(32) NOT NULL DEFAULT 'medium',
    description TEXT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'active',
    allowed_domains JSON NOT NULL,
    crawl_enabled TINYINT(1) NOT NULL DEFAULT 0,
    crawl_interval_seconds INT NOT NULL DEFAULT 86400,
    health_score DECIMAL(5,4) NOT NULL DEFAULT 1.0000,
    consecutive_failures INT NOT NULL DEFAULT 0,
    last_probe_at DATETIME(6) NULL,
    last_discovery_at DATETIME(6) NULL,
    last_success_at DATETIME(6) NULL,
    next_discovery_at DATETIME(6) NULL,
    active_profile_id VARCHAR(128) NULL,
    status_before_archive VARCHAR(32) NULL,
    archived_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (source_id),
    UNIQUE KEY uq_data_sources_name_type (workspace_id, name, source_type),
    KEY ix_data_sources_ws_status (workspace_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS raw_job_postings (
    raw_posting_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    source_id VARCHAR(128) NOT NULL,
    external_id VARCHAR(255) NOT NULL,
    title VARCHAR(255) NOT NULL,
    company VARCHAR(255) NULL,
    location VARCHAR(255) NULL,
    raw_text MEDIUMTEXT NOT NULL,
    source_url TEXT NULL,
    content_hash VARCHAR(128) NOT NULL,
    published_at DATETIME(6) NULL,
    collected_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    processing_status VARCHAR(32) NOT NULL DEFAULT 'pending',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (raw_posting_id),
    UNIQUE KEY uq_raw_postings_ws_src_ext (workspace_id, source_id, external_id),
    KEY ix_raw_postings_ws_status (workspace_id, processing_status),
    UNIQUE KEY uq_raw_job_postings_source_external (source_id, external_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_version_sources (
    job_version_id VARCHAR(128) NOT NULL,
    raw_posting_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    contribution_weight DECIMAL(5,4) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (job_version_id, raw_posting_id),
    KEY ix_jvs_sources_ws_jv (workspace_id, job_version_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS import_tasks (
    task_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    source_id VARCHAR(128) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    accepted_count INT NOT NULL DEFAULT 0,
    rejected_count INT NOT NULL DEFAULT 0,
    processed_count INT NOT NULL DEFAULT 0,
    failed_count INT NOT NULL DEFAULT 0,
    progress DECIMAL(5,4) NOT NULL DEFAULT 0.00,
    message TEXT NULL,
    origin VARCHAR(32) NOT NULL DEFAULT 'manual',
    review_status VARCHAR(32) NOT NULL DEFAULT 'not_required',
    discovery_run_id VARCHAR(128) NULL,
    discovery_run_count INT NOT NULL DEFAULT 0,
    reviewed_by_actor_id VARCHAR(128) NULL,
    reviewed_at DATETIME(6) NULL,
    locked_by VARCHAR(128) NULL,
    locked_until DATETIME(6) NULL,
    attempt_count INT NOT NULL DEFAULT 0,
    started_at DATETIME(6) NULL,
    finished_at DATETIME(6) NULL,
    deleted_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (task_id),
    KEY ix_import_tasks_ws_status_created_desc (workspace_id, deleted_at, status, created_at DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS import_task_items (
    item_id BIGINT NOT NULL AUTO_INCREMENT,
    workspace_id VARCHAR(128) NOT NULL,
    task_id VARCHAR(128) NOT NULL,
    raw_posting_id VARCHAR(128) NULL,
    external_id VARCHAR(255) NOT NULL,
    candidate_id VARCHAR(128) NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'accepted',
    error_code VARCHAR(64) NULL,
    error_message TEXT NULL,
    locked_by VARCHAR(128) NULL,
    locked_until DATETIME(6) NULL,
    attempt_count INT NOT NULL DEFAULT 0,
    started_at DATETIME(6) NULL,
    finished_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (item_id),
    KEY ix_import_items_ws_task (workspace_id, task_id, status, item_id),
    UNIQUE KEY uq_import_task_items_task_external (task_id, external_id),
    UNIQUE KEY uq_import_task_items_candidate (candidate_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- =============================================================================
-- 4. Evaluation & Matching
-- =============================================================================

CREATE TABLE IF NOT EXISTS evaluation_datasets (
    dataset_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    dataset_name VARCHAR(200) NOT NULL,
    evaluation_type VARCHAR(64) NOT NULL,
    dataset_version VARCHAR(64) NOT NULL,
    prediction_model_version VARCHAR(128) NOT NULL,
    description TEXT NULL,
    sample_count INT NOT NULL DEFAULT 0,
    status VARCHAR(32) NOT NULL DEFAULT 'ready',
    content_sha256 VARCHAR(64) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (dataset_id),
    KEY ix_eval_datasets_ws_created_desc (workspace_id, created_at DESC, dataset_id),
    UNIQUE KEY uq_evaluation_datasets_workspace_dataset (workspace_id, dataset_id),
    UNIQUE KEY uq_evaluation_datasets_identity (workspace_id, evaluation_type, dataset_name, dataset_version, content_sha256)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS evaluation_runs (
    run_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    dataset_id VARCHAR(128) NOT NULL,
    evaluation_type VARCHAR(64) NOT NULL,
    model_version VARCHAR(128) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    metrics JSON NOT NULL,
    thresholds JSON NOT NULL,
    primary_metric VARCHAR(64) NOT NULL DEFAULT 'f1',
    metric_policy_version VARCHAR(32) NOT NULL DEFAULT 'v1',
    sample_count INT NOT NULL DEFAULT 0,
    passed TINYINT(1) NULL,
    notes TEXT NULL,
    error_message TEXT NULL,
    started_at DATETIME(6) NULL,
    finished_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (run_id),
    KEY ix_eval_runs_ws_created_desc (workspace_id, created_at DESC),
    UNIQUE KEY uq_evaluation_runs_workspace_run (workspace_id, run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS evaluation_acceptance_runs (
    run_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    phase VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    concurrency INT NOT NULL DEFAULT 4,
    sample_limit INT NULL,
    is_sampled TINYINT(1) NOT NULL DEFAULT 0,
    total_cases INT NOT NULL DEFAULT 0,
    completed_cases INT NOT NULL DEFAULT 0,
    failed_cases INT NOT NULL DEFAULT 0,
    progress JSON NOT NULL,
    profile_scenario VARCHAR(64) NOT NULL DEFAULT 'default',
    requested_model VARCHAR(128) NULL,
    effective_model VARCHAR(128) NULL,
    dataset_id VARCHAR(128) NOT NULL,
    dataset_version VARCHAR(64) NOT NULL,
    taxonomy_sha256 VARCHAR(64) NOT NULL DEFAULT '',
    run_dir TEXT NOT NULL,
    primary_metric VARCHAR(64) NOT NULL DEFAULT 'f1',
    metric_policy_version VARCHAR(32) NOT NULL DEFAULT 'v1',
    metrics JSON NOT NULL,
    thresholds JSON NOT NULL,
    passed TINYINT(1) NULL,
    report JSON NULL,
    prediction_sha256 JSON NOT NULL,
    llm_profile JSON NOT NULL,
    error_message TEXT NULL,
    attempt_count INT NOT NULL DEFAULT 0,
    locked_by VARCHAR(128) NULL,
    locked_until DATETIME(6) NULL,
    requested_by VARCHAR(128) NULL,
    started_at DATETIME(6) NULL,
    finished_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (run_id),
    KEY ix_eval_acc_ws_created_desc (workspace_id, created_at DESC),
    UNIQUE KEY uq_evaluation_acceptance_runs_workspace_run (workspace_id, run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS match_results (
    match_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    target_job_id VARCHAR(128) NOT NULL,
    job_version_id VARCHAR(128) NULL,
    resume_id VARCHAR(128) NULL,
    resume_parse_run_id VARCHAR(128) NULL,
    agent_action_id VARCHAR(128) NULL,
    candidate_name VARCHAR(200) NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'succeeded',
    overall_score DECIMAL(5,4) NULL,
    dimension_scores JSON NULL,
    matched_skills JSON NULL,
    missing_skills JSON NULL,
    advantage_skills JSON NULL,
    project_experience JSON NULL,
    domain_experience JSON NULL,
    evidence_report JSON NULL,
    algorithm_version VARCHAR(64) NULL,
    origin_tool_name VARCHAR(128) NULL,
    origin_tool_version VARCHAR(64) NULL,
    interview_recommendation VARCHAR(64) NULL,
    eligibility_status VARCHAR(64) NULL,
    candidate_evidence_run_id VARCHAR(128) NULL,
    job_profile_run_id VARCHAR(128) NULL,
    error_message TEXT NULL,
    archived_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (match_id),
    UNIQUE KEY uq_match_results_workspace_match (workspace_id, match_id),
    CONSTRAINT ck_match_results_overall_score CHECK (overall_score IS NULL OR (overall_score >= 0 AND overall_score <= 1)),
    CONSTRAINT ck_match_results_agent_provenance CHECK (
        (agent_action_id IS NULL AND origin_tool_name IS NULL AND origin_tool_version IS NULL)
        OR (
            agent_action_id IS NOT NULL AND job_version_id IS NOT NULL AND resume_id IS NOT NULL
            AND resume_parse_run_id IS NOT NULL AND algorithm_version IS NOT NULL
            AND origin_tool_name IS NOT NULL AND origin_tool_version IS NOT NULL
            AND origin_tool_name = 'matching.create_match' AND origin_tool_version = '1'
        )
    ),
    KEY ix_match_results_ws_job_created_desc (workspace_id, target_job_id, created_at DESC),
    KEY ix_match_results_ws_archived_created (workspace_id, archived_at, created_at DESC, match_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- =============================================================================
-- 5. Knowledge Store (Sparse BM25 is now served natively by Qdrant v1.21.0+)
-- =============================================================================

CREATE TABLE IF NOT EXISTS knowledge_sources (
    source_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    name VARCHAR(200) NOT NULL,
    domains JSON NOT NULL,
    source_type VARCHAR(64) NOT NULL,
    trust_score DECIMAL(5,4) NOT NULL DEFAULT 0.8000,
    knowledge_domains JSON NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'active',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (source_id),
    KEY ix_ks_ws_status (workspace_id, status),
    UNIQUE KEY uq_knowledge_sources_workspace_source (workspace_id, source_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS knowledge_documents (
    document_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    source_id VARCHAR(128) NOT NULL,
    url TEXT NOT NULL,
    canonical_url TEXT NOT NULL,
    title VARCHAR(500) NOT NULL,
    content_hash VARCHAR(128) NOT NULL,
    content_location TEXT NULL,
    published_at DATETIME(6) NULL,
    updated_at DATETIME(6) NULL,
    first_seen_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    fetched_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    status VARCHAR(32) NOT NULL DEFAULT 'active',
    metadata_json JSON NOT NULL,
    PRIMARY KEY (document_id),
    KEY ix_kd_ws_source_status (workspace_id, source_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS knowledge_versions (
    version_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    document_id VARCHAR(128) NOT NULL,
    version_no INT NOT NULL DEFAULT 1,
    content_hash VARCHAR(128) NOT NULL,
    quality_score DECIMAL(5,4) NOT NULL DEFAULT 0.0000,
    extraction_model VARCHAR(128) NULL,
    prompt_version VARCHAR(64) NULL,
    schema_version VARCHAR(64) NOT NULL DEFAULT 'v1',
    valid_from DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    valid_to DATETIME(6) NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'active',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (version_id),
    KEY ix_kv_ws_doc_status (workspace_id, document_id, status),
    UNIQUE KEY uq_dynamic_knowledge_versions_document_version (workspace_id, document_id, version_no)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS knowledge_entities (
    entity_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    canonical_name VARCHAR(255) NOT NULL,
    entity_type VARCHAR(64) NOT NULL,
    knowledge_class VARCHAR(64) NOT NULL,
    description TEXT NULL,
    aliases JSON NOT NULL,
    confidence DECIMAL(5,4) NOT NULL DEFAULT 0.0000,
    trust_score DECIMAL(5,4) NOT NULL DEFAULT 0.0000,
    freshness_score DECIMAL(5,4) NOT NULL DEFAULT 0.0000,
    quality_score DECIMAL(5,4) NOT NULL DEFAULT 0.0000,
    first_seen_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    last_seen_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    status VARCHAR(32) NOT NULL DEFAULT 'active',
    metadata_json JSON NOT NULL,
    PRIMARY KEY (entity_id),
    KEY ix_ke_ws_status (workspace_id, status),
    UNIQUE KEY uq_dynamic_knowledge_entities_name_type (workspace_id, canonical_name, entity_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS knowledge_relations (
    relation_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    source_entity_id VARCHAR(128) NOT NULL,
    target_entity_id VARCHAR(128) NOT NULL,
    relation_type VARCHAR(64) NOT NULL,
    version_id VARCHAR(128) NOT NULL,
    confidence DECIMAL(5,4) NOT NULL DEFAULT 0.0000,
    evidence_text TEXT NOT NULL,
    valid_from DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    valid_to DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (relation_id),
    KEY ix_kr_ws_ver (workspace_id, version_id),
    UNIQUE KEY uq_dynamic_knowledge_relations_version_edge (workspace_id, source_entity_id, target_entity_id, relation_type, version_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS entity_evidences (
    evidence_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    version_id VARCHAR(128) NOT NULL,
    entity_id VARCHAR(128) NULL,
    relation_id VARCHAR(128) NULL,
    evidence_text MEDIUMTEXT NOT NULL,
    source_url TEXT NULL,
    content_hash VARCHAR(128) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (evidence_id),
    KEY ix_ee_ws_ver (workspace_id, version_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- =============================================================================
-- 6. Canal + Kafka CDC Checkpoints, Idempotency & Fault Recovery (Replaces Outbox)
-- =============================================================================

CREATE TABLE IF NOT EXISTS cdc_consumed_events (
    consumer_group VARCHAR(64) NOT NULL,
    event_id VARCHAR(160) NOT NULL,
    table_name VARCHAR(64) NOT NULL,
    event_type VARCHAR(32) NOT NULL,
    binlog_file VARCHAR(128) NULL,
    binlog_offset BIGINT NULL,
    gtid VARCHAR(128) NULL,
    consumed_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (consumer_group, event_id),
    KEY ix_cdc_consumed_at (consumed_at),
    KEY ix_cdc_consumed_binlog (binlog_file, binlog_offset)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS cdc_consumer_checkpoints (
    consumer_group VARCHAR(64) NOT NULL,
    topic VARCHAR(128) NOT NULL,
    partition_id INT NOT NULL,
    kafka_offset BIGINT NOT NULL,
    binlog_file VARCHAR(128) NULL,
    binlog_offset BIGINT NULL,
    gtid VARCHAR(128) NULL,
    last_event_id VARCHAR(160) NULL,
    processed_events BIGINT NOT NULL DEFAULT 0,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (consumer_group, topic, partition_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS cdc_dlq_events (
    dlq_id VARCHAR(64) NOT NULL,
    event_id VARCHAR(160) NOT NULL,
    source_topic VARCHAR(128) NOT NULL,
    dlq_topic VARCHAR(128) NOT NULL,
    table_name VARCHAR(64) NOT NULL,
    event_type VARCHAR(32) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL DEFAULT 'ws_default',
    aggregate_id VARCHAR(128) NOT NULL,
    binlog_file VARCHAR(128) NULL,
    binlog_offset BIGINT NULL,
    payload JSON NOT NULL,
    error_message TEXT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'pending_replay',
    replay_count INT NOT NULL DEFAULT 0,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    replayed_at DATETIME(6) NULL,
    PRIMARY KEY (dlq_id),
    KEY ix_cdc_dlq_status_created (status, created_at DESC),
    KEY ix_cdc_dlq_event_id (event_id),
    CONSTRAINT ck_cdc_dlq_status CHECK (status IN ('pending_replay', 'replayed', 'discarded')),
    CONSTRAINT ck_cdc_dlq_replay_count CHECK (replay_count >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- =============================================================================
-- 7. Incremental Aggregation Read-Model Tables (Updated atomically by Canal CDC)
-- =============================================================================

CREATE TABLE IF NOT EXISTS agg_workspace_summary (
    workspace_id VARCHAR(128) NOT NULL,
    published_jobs BIGINT NOT NULL DEFAULT 0,
    total_jobs BIGINT NOT NULL DEFAULT 0,
    published_skills BIGINT NOT NULL DEFAULT 0,
    published_fields BIGINT NOT NULL DEFAULT 0,
    active_import_tasks BIGINT NOT NULL DEFAULT 0,
    last_binlog_file VARCHAR(128) NULL,
    last_binlog_offset BIGINT NULL,
    agg_version BIGINT NOT NULL DEFAULT 0,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (workspace_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agg_field_job_stats (
    workspace_id VARCHAR(128) NOT NULL,
    field_code VARCHAR(100) NOT NULL,
    level VARCHAR(32) NOT NULL,
    published_job_count BIGINT NOT NULL DEFAULT 0,
    total_job_count BIGINT NOT NULL DEFAULT 0,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (workspace_id, field_code, level),
    KEY ix_agg_field_ws_pub (workspace_id, published_job_count DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agg_skill_demand_stats (
    workspace_id VARCHAR(128) NOT NULL,
    skill_id VARCHAR(128) NOT NULL,
    skill_name VARCHAR(200) NOT NULL,
    category VARCHAR(64) NOT NULL,
    demand_job_count BIGINT NOT NULL DEFAULT 0,
    weight_sum DECIMAL(18,4) NOT NULL DEFAULT 0.0000,
    weight_count BIGINT NOT NULL DEFAULT 0,
    avg_weight DECIMAL(6,4) NOT NULL DEFAULT 0.0000,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (workspace_id, skill_id),
    KEY ix_agg_skill_ws_demand (workspace_id, demand_job_count DESC, avg_weight DESC, skill_id),
    KEY ix_agg_skill_ws_cat_demand (workspace_id, category, demand_job_count DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- =============================================================================
-- 7b. Transactional Outbox & Multi-Topic Kafka Domain Event Bus
-- =============================================================================

CREATE TABLE IF NOT EXISTS outbox_events (
    event_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    topic VARCHAR(128) NOT NULL,
    event_type VARCHAR(128) NOT NULL,
    aggregate_type VARCHAR(64) NOT NULL,
    aggregate_id VARCHAR(128) NOT NULL,
    payload JSON NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    retry_count INT NOT NULL DEFAULT 0,
    next_retry_at DATETIME(6) NULL,
    locked_by VARCHAR(128) NULL,
    locked_until DATETIME(6) NULL,
    last_error TEXT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    processed_at DATETIME(6) NULL,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (event_id),
    KEY ix_outbox_pending_poll (status, next_retry_at, locked_until, created_at),
    KEY ix_outbox_ws_topic_created (workspace_id, topic, created_at DESC),
    KEY ix_outbox_aggregate (workspace_id, aggregate_type, aggregate_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS outbox_dlq_events (
    dlq_id VARCHAR(128) NOT NULL,
    event_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    source_topic VARCHAR(128) NOT NULL,
    dlq_topic VARCHAR(128) NOT NULL,
    event_type VARCHAR(128) NOT NULL,
    aggregate_id VARCHAR(128) NOT NULL,
    payload JSON NOT NULL,
    error_message TEXT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending_replay',
    replayed_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (dlq_id),
    KEY ix_outbox_dlq_status_created (status, created_at DESC),
    KEY ix_outbox_dlq_event_id (event_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS consumed_events (
    consumer_group VARCHAR(128) NOT NULL,
    event_id VARCHAR(128) NOT NULL,
    topic VARCHAR(128) NOT NULL,
    event_type VARCHAR(128) NOT NULL,
    consumed_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (consumer_group, event_id),
    KEY ix_consumed_events_topic_time (topic, consumed_at DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- =============================================================================
-- 8. Default Tenant Seed (ws_default)
-- =============================================================================

INSERT IGNORE INTO organizations (organization_id, name, slug, initial_owner_generated_at)
VALUES ('org_default', 'ARTIFEX Default Organization', 'org-default', NOW(6));

INSERT IGNORE INTO workspaces (workspace_id, organization_id, name, slug, reviewer_can_run_agent)
VALUES ('ws_default', 'org_default', 'Default Workspace', 'ws-default', 0);

INSERT IGNORE INTO occupation_fields (workspace_id, code, display_name, description, status) VALUES
('ws_default', 'backend_engineering', '后端研发', '服务端架构与高并发业务研发', 'published'),
('ws_default', 'frontend_engineering', '前端研发', 'Web 与客户端交互工程', 'published'),
('ws_default', 'ai_ml_engineering', '人工智能与机器学习', '大模型、算法工程与智能体研发', 'published'),
('ws_default', 'data_engineering', '数据工程', '数仓、实时流计算与数据平台', 'published'),
('ws_default', 'cloud_infrastructure', '云原生与基础设施', '容器编排、SRE 与分布式基础架构', 'published'),
('ws_default', 'cybersecurity', '网络安全', '应用安全、攻防与合规治理', 'published');

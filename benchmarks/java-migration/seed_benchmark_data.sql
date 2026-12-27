-- Reproducible MySQL 8.4 benchmark dataset in isolated workspace 'ws_bench' (never pollutes ws_default).
-- Run via: mysql -u root artifex < benchmarks/java-migration/seed_benchmark_data.sql

SET NAMES utf8mb4;
SET time_zone = '+00:00';
SET cte_max_recursion_depth = 5000;

START TRANSACTION;

INSERT IGNORE INTO organizations (organization_id, name, slug)
VALUES ('org_bench', 'Benchmark Org', 'org-bench');

INSERT IGNORE INTO workspaces (workspace_id, organization_id, name, slug, reviewer_can_run_agent)
VALUES ('ws_bench', 'org_bench', 'MySQL + Canal CDC Benchmark', 'ws-bench', 0);

INSERT IGNORE INTO occupation_fields (workspace_id, code, display_name, description, status)
WITH RECURSIVE seq(g) AS (
    SELECT 1
    UNION ALL
    SELECT g + 1 FROM seq WHERE g < 10
)
SELECT
    'ws_bench',
    CONCAT('bench_field_', LPAD(g, 2, '0')),
    CONCAT('Benchmark Field ', g),
    CONCAT('Synthetic benchmark occupation field #', g),
    'published'
FROM seq;

INSERT IGNORE INTO skills (skill_id, workspace_id, name, normalized_name, category, description, status)
WITH RECURSIVE seq(g) AS (
    SELECT 1
    UNION ALL
    SELECT g + 1 FROM seq WHERE g < 200
)
SELECT
    CONCAT('skill_bench_', LPAD(g, 4, '0')),
    'ws_bench',
    CONCAT('Skill-', g),
    CONCAT('skill-', g),
    ELT(1 + (g % 5), 'software_development', 'data_ai', 'infrastructure_network', 'cybersecurity_privacy', 'quantitative_methods'),
    CONCAT('Benchmark skill #', g),
    'published'
FROM seq;

INSERT IGNORE INTO jobs (
    job_id, workspace_id, job_number, normalized_name, field, level, status,
    current_version, published_version, identity_type, created_at, updated_at
)
WITH RECURSIVE seq(g) AS (
    SELECT 1
    UNION ALL
    SELECT g + 1 FROM seq WHERE g < 500
)
SELECT
    CONCAT('job_bench_', LPAD(g, 4, '0')),
    'ws_bench',
    CONCAT('BENCH-', LPAD(g, 5, '0')),
    CONCAT('benchmark software engineer ', g),
    CONCAT('bench_field_', LPAD(1 + (g % 10), 2, '0')),
    ELT(1 + (g % 5), 'intern', 'junior', 'intermediate', 'senior', 'expert'),
    'published',
    1,
    1,
    'concept',
    TIMESTAMPADD(MINUTE, -(500 - g), NOW(6)),
    TIMESTAMPADD(MINUTE, -(500 - g), NOW(6))
FROM seq;

INSERT IGNORE INTO job_versions (
    job_version_id, workspace_id, job_id, version, job_name, definition,
    confidence, review_status, published_at, created_at
)
WITH RECURSIVE seq(g) AS (
    SELECT 1
    UNION ALL
    SELECT g + 1 FROM seq WHERE g < 500
)
SELECT
    CONCAT('jobv_bench_', LPAD(g, 4, '0')),
    'ws_bench',
    CONCAT('job_bench_', LPAD(g, 4, '0')),
    1,
    CONCAT('Benchmark Software Engineer #', g),
    CONCAT('High-concurrency backend systems engineer benchmark profile #', g),
    0.9200,
    'published',
    TIMESTAMPADD(MINUTE, -(500 - g), NOW(6)),
    TIMESTAMPADD(MINUTE, -(500 - g), NOW(6))
FROM seq;

INSERT IGNORE INTO job_version_skills (
    job_version_skill_id, workspace_id, job_version_id, skill_id,
    requirement_type, weight, confidence, created_at
)
WITH RECURSIVE jobs_seq(j) AS (
    SELECT 1
    UNION ALL
    SELECT j + 1 FROM jobs_seq WHERE j < 500
),
skills_seq(s) AS (
    SELECT 1
    UNION ALL
    SELECT s + 1 FROM skills_seq WHERE s < 8
)
SELECT
    CONCAT('jvs_bench_', LPAD(j, 4, '0'), '_', s),
    'ws_bench',
    CONCAT('jobv_bench_', LPAD(j, 4, '0')),
    CONCAT('skill_bench_', LPAD(1 + ((j * 7 + s * 13) % 200), 4, '0')),
    CASE WHEN s <= 5 THEN 'required' ELSE 'preferred' END,
    ROUND(0.50 + (s / 20.0), 4),
    0.9000,
    NOW(6)
FROM jobs_seq
CROSS JOIN skills_seq;

INSERT IGNORE INTO evaluation_datasets (
    dataset_id, workspace_id, dataset_name, evaluation_type, dataset_version,
    prediction_model_version, description, sample_count, status, content_sha256, created_at
)
VALUES (
    'ds_bench_001',
    'ws_bench',
    'Benchmark Gold Dataset',
    'jd_parsing',
    'v1.0',
    'bench-model-v1',
    'Synthetic dataset for Scenario C concurrency & idempotency testing',
    100,
    'ready',
    'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    NOW(6)
);

COMMIT;

ANALYZE TABLE jobs, job_versions, job_version_skills, skills, occupation_fields;

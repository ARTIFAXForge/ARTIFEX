-- Reproducible benchmark dataset in isolated workspace 'ws_bench' (never pollutes ws_default).
-- Run via: psql -d artifex -f benchmarks/java-migration/seed_benchmark_data.sql

BEGIN;

INSERT INTO organizations (organization_id, name, slug)
VALUES ('org_bench', 'Benchmark Org', 'org-bench')
ON CONFLICT (organization_id) DO NOTHING;

INSERT INTO workspaces (workspace_id, organization_id, name, slug, reviewer_can_run_agent)
VALUES ('ws_bench', 'org_bench', 'Java Migration Benchmark', 'ws-bench', false)
ON CONFLICT (workspace_id) DO NOTHING;

INSERT INTO occupation_fields (code, workspace_id, display_name, description, status)
SELECT
    'bench_field_' || lpad(g::text, 2, '0'),
    'ws_bench',
    'Benchmark Field ' || g,
    'Synthetic benchmark occupation field #' || g,
    'published'
FROM generate_series(1, 10) g
ON CONFLICT (workspace_id, code) DO NOTHING;

INSERT INTO skills (skill_id, workspace_id, name, normalized_name, category, description, status)
SELECT
    'skill_bench_' || lpad(g::text, 4, '0'),
    'ws_bench',
    'Skill-' || g,
    'skill-' || g,
    (ARRAY['software_development','data_ai','infrastructure_network','cybersecurity_privacy','quantitative_methods'])[1 + (g % 5)],
    'Benchmark skill #' || g,
    'published'
FROM generate_series(1, 200) g
ON CONFLICT (skill_id) DO NOTHING;

INSERT INTO jobs (
    job_id, workspace_id, job_number, normalized_name, field, level, status,
    current_version, published_version, identity_type, created_at, updated_at
)
SELECT
    'job_bench_' || lpad(g::text, 4, '0'),
    'ws_bench',
    'BENCH-' || lpad(g::text, 5, '0'),
    'benchmark software engineer ' || g,
    'bench_field_' || lpad((1 + (g % 10))::text, 2, '0'),
    (ARRAY['intern','junior','intermediate','senior','expert'])[1 + (g % 5)],
    'published',
    1,
    1,
    'concept',
    NOW() - ((500 - g) || ' minutes')::interval,
    NOW() - ((500 - g) || ' minutes')::interval
FROM generate_series(1, 500) g
ON CONFLICT (job_id) DO NOTHING;

INSERT INTO job_versions (
    job_version_id, workspace_id, job_id, version, job_name, definition,
    confidence, review_status, published_at, created_at
)
SELECT
    'jobv_bench_' || lpad(g::text, 4, '0'),
    'ws_bench',
    'job_bench_' || lpad(g::text, 4, '0'),
    1,
    'Benchmark Software Engineer #' || g,
    'High-concurrency backend systems engineer benchmark profile #' || g,
    0.9200,
    'published',
    NOW() - ((500 - g) || ' minutes')::interval,
    NOW() - ((500 - g) || ' minutes')::interval
FROM generate_series(1, 500) g
ON CONFLICT (job_version_id) DO NOTHING;

INSERT INTO job_version_skills (
    job_version_skill_id, workspace_id, job_version_id, skill_id,
    requirement_type, weight, confidence, created_at
)
SELECT
    'jvs_bench_' || lpad(j::text, 4, '0') || '_' || s,
    'ws_bench',
    'jobv_bench_' || lpad(j::text, 4, '0'),
    'skill_bench_' || lpad((1 + ((j * 7 + s * 13) % 200))::text, 4, '0'),
    CASE WHEN s <= 5 THEN 'required' ELSE 'preferred' END,
    round((0.50 + (s::numeric / 20.0))::numeric, 4),
    0.9000,
    NOW()
FROM generate_series(1, 500) j
CROSS JOIN generate_series(1, 8) s
ON CONFLICT DO NOTHING;

INSERT INTO evaluation_datasets (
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
    NOW()
)
ON CONFLICT (dataset_id) DO NOTHING;

COMMIT;
ANALYZE jobs;
ANALYZE job_versions;
ANALYZE job_version_skills;
ANALYZE skills;
ANALYZE occupation_fields;

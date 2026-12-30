package com.artifex.outbox;

import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.domain.graphs.Neo4jGraphRepository;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

/**
 * Materialized workspace projection store and Neo4j projection loader.
 *
 * Rebuilds the three read-model summary tables atomically from authoritative MySQL tables:
 * - agg_workspace_summary
 * - agg_field_job_stats
 * - agg_skill_demand_stats
 */
@Repository
public class WorkspaceProjectionRepository {

    private final JdbcTemplate jdbcTemplate;

    public WorkspaceProjectionRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    public Optional<Map<String, Object>> readAggregatedSummary(String workspaceId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT workspace_id, published_jobs, total_jobs, published_skills,
                       published_fields, active_import_tasks, agg_version, updated_at
                FROM agg_workspace_summary
                WHERE workspace_id = ?
                """,
                workspaceId
        );
        return rows.stream().findFirst();
    }

    public Map<String, Long> computeAuthoritativeSummary(String workspaceId) {
        Map<String, Long> truth = new LinkedHashMap<>();
        truth.put("published_jobs", queryLong(
                "SELECT COUNT(*) FROM jobs WHERE workspace_id = ? AND status = 'published'", workspaceId));
        truth.put("total_jobs", queryLong(
                "SELECT COUNT(*) FROM jobs WHERE workspace_id = ?", workspaceId));
        truth.put("published_skills", queryLong(
                "SELECT COUNT(*) FROM skills WHERE workspace_id = ? AND status = 'published'", workspaceId));
        truth.put("published_fields", queryLong(
                "SELECT COUNT(*) FROM occupation_fields WHERE workspace_id = ? AND status = 'published'", workspaceId));
        truth.put("active_import_tasks", queryLong(
                "SELECT COUNT(*) FROM import_tasks WHERE workspace_id = ? AND deleted_at IS NULL AND status IN ('pending', 'running')",
                workspaceId));
        return truth;
    }

    @Transactional
    public Map<String, Object> reconcileWorkspace(String workspaceId) {
        long startNs = System.nanoTime();
        Optional<Map<String, Object>> beforeOpt = readAggregatedSummary(workspaceId);
        Map<String, Long> truth = computeAuthoritativeSummary(workspaceId);

        boolean driftDetected = beforeOpt.isEmpty();
        if (beforeOpt.isPresent()) {
            Map<String, Object> before = beforeOpt.get();
            for (var entry : truth.entrySet()) {
                long aggVal = ((Number) before.get(entry.getKey())).longValue();
                if (aggVal != entry.getValue()) {
                    driftDetected = true;
                    break;
                }
            }
        }

        jdbcTemplate.update(
                """
                INSERT INTO agg_workspace_summary (
                    workspace_id, published_jobs, total_jobs, published_skills,
                    published_fields, active_import_tasks, agg_version, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 1, NOW(6))
                ON DUPLICATE KEY UPDATE
                    published_jobs = VALUES(published_jobs),
                    total_jobs = VALUES(total_jobs),
                    published_skills = VALUES(published_skills),
                    published_fields = VALUES(published_fields),
                    active_import_tasks = VALUES(active_import_tasks),
                    agg_version = agg_version + 1,
                    updated_at = NOW(6)
                """,
                workspaceId,
                truth.get("published_jobs"),
                truth.get("total_jobs"),
                truth.get("published_skills"),
                truth.get("published_fields"),
                truth.get("active_import_tasks")
        );

        jdbcTemplate.update("DELETE FROM agg_field_job_stats WHERE workspace_id = ?", workspaceId);
        int fieldRows = jdbcTemplate.update(
                """
                INSERT INTO agg_field_job_stats (
                    workspace_id, field_code, level, published_job_count, total_job_count, updated_at
                )
                SELECT workspace_id,
                       field,
                       level,
                       SUM(CASE WHEN status = 'published' THEN 1 ELSE 0 END) AS published_job_count,
                       COUNT(*) AS total_job_count,
                       NOW(6)
                FROM jobs
                WHERE workspace_id = ?
                GROUP BY workspace_id, field, level
                """,
                workspaceId
        );

        jdbcTemplate.update("DELETE FROM agg_skill_demand_stats WHERE workspace_id = ?", workspaceId);
        int skillRows = jdbcTemplate.update(
                """
                INSERT INTO agg_skill_demand_stats (
                    workspace_id, skill_id, skill_name, category,
                    demand_job_count, weight_sum, weight_count, avg_weight, updated_at
                )
                SELECT s.workspace_id,
                       s.skill_id,
                       s.name,
                       s.category,
                       COUNT(DISTINCT j.job_id) AS demand_job_count,
                       COALESCE(SUM(jvs.weight), 0) AS weight_sum,
                       COUNT(jvs.job_version_skill_id) AS weight_count,
                       COALESCE(ROUND(AVG(jvs.weight), 4), 0.0000) AS avg_weight,
                       NOW(6)
                FROM job_version_skills jvs
                JOIN job_versions jv
                  ON jv.workspace_id = jvs.workspace_id
                 AND jv.job_version_id = jvs.job_version_id
                JOIN jobs j
                  ON j.workspace_id = jv.workspace_id
                 AND j.job_id = jv.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                JOIN skills s
                  ON s.workspace_id = jvs.workspace_id
                 AND s.skill_id = jvs.skill_id
                WHERE j.workspace_id = ?
                  AND j.status = 'published'
                  AND s.status = 'published'
                GROUP BY s.workspace_id, s.skill_id, s.name, s.category
                """,
                workspaceId
        );

        double elapsedMs = Math.round(((System.nanoTime() - startNs) / 1_000_000.0) * 100.0) / 100.0;

        Map<String, Object> report = new LinkedHashMap<>();
        report.put("workspace_id", workspaceId);
        report.put("drift_detected", driftDetected);
        report.put("before", beforeOpt.orElse(null));
        report.put("after", truth);
        report.put("rebuilt_field_level_buckets", fieldRows);
        report.put("rebuilt_skill_demand_rows", skillRows);
        report.put("elapsed_ms", elapsedMs);
        return report;
    }

    public Map<String, Object> reconcileWorkspaceFull(
            String workspaceId,
            boolean syncNeo4j,
            Neo4jGraphRepository neo4jGraphRepository,
            ArtifexCacheService cacheService
    ) {
        Map<String, Object> report = reconcileWorkspace(workspaceId);
        int neo4jSynced = 0;
        if (syncNeo4j && neo4jGraphRepository.isAvailable()) {
            List<Map<String, Object>> projections = new ArrayList<>();
            for (String jobId : listPublishedJobIdsForWorkspace(workspaceId)) {
                loadPublishedJobProjectionByJobId(workspaceId, jobId).ifPresent(projections::add);
            }
            if (!projections.isEmpty()) {
                neo4jGraphRepository.replaceJobProjectionsBatch(projections);
                neo4jSynced = projections.size();
            }
        }
        cacheService.evictWorkspaceGraphCaches(workspaceId);
        report.put("neo4j_jobs_resynced", neo4jSynced);
        report.put("caches_invalidated", true);
        report.put("reconciled_at", Instant.now());
        return report;
    }

    public Optional<Map<String, Object>> loadPublishedJobProjectionByJobId(String workspaceId, String jobId) {
        List<Map<String, Object>> jobRows = jdbcTemplate.queryForList(
                """
                SELECT j.workspace_id,
                       j.job_id,
                       jv.job_version_id,
                       jv.version,
                       j.normalized_name,
                       jv.job_name AS name,
                       jv.definition,
                       j.field,
                       j.level,
                       j.status,
                       jv.confidence,
                       jv.published_at
                FROM jobs j
                JOIN job_versions jv
                  ON jv.workspace_id = j.workspace_id
                 AND jv.job_id = j.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                WHERE j.workspace_id = ?
                  AND j.job_id = ?
                  AND j.status = 'published'
                LIMIT 1
                """,
                workspaceId,
                jobId
        );
        if (jobRows.isEmpty()) {
            return Optional.empty();
        }
        return Optional.of(hydrateProjectionSkills(workspaceId, new LinkedHashMap<>(jobRows.getFirst())));
    }

    public Optional<Map<String, Object>> loadPublishedJobProjectionByVersionId(String workspaceId, String jobVersionId) {
        List<Map<String, Object>> jobRows = jdbcTemplate.queryForList(
                """
                SELECT j.workspace_id,
                       j.job_id,
                       jv.job_version_id,
                       jv.version,
                       j.normalized_name,
                       jv.job_name AS name,
                       jv.definition,
                       j.field,
                       j.level,
                       j.status,
                       jv.confidence,
                       jv.published_at
                FROM jobs j
                JOIN job_versions jv
                  ON jv.workspace_id = j.workspace_id
                 AND jv.job_id = j.job_id
                WHERE j.workspace_id = ?
                  AND jv.job_version_id = ?
                  AND j.status = 'published'
                LIMIT 1
                """,
                workspaceId,
                jobVersionId
        );
        if (jobRows.isEmpty()) {
            return Optional.empty();
        }
        return Optional.of(hydrateProjectionSkills(workspaceId, new LinkedHashMap<>(jobRows.getFirst())));
    }

    public List<String> listPublishedJobVersionIdsForSkill(String workspaceId, String skillId) {
        return jdbcTemplate.queryForList(
                """
                SELECT DISTINCT jv.job_version_id
                FROM job_version_skills jvs
                JOIN job_versions jv
                  ON jv.workspace_id = jvs.workspace_id
                 AND jv.job_version_id = jvs.job_version_id
                JOIN jobs j
                  ON j.workspace_id = jv.workspace_id
                 AND j.job_id = jv.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                WHERE jvs.workspace_id = ?
                  AND jvs.skill_id = ?
                  AND j.status = 'published'
                """,
                String.class,
                workspaceId,
                skillId
        );
    }

    public List<String> listPublishedJobIdsForWorkspace(String workspaceId) {
        return jdbcTemplate.queryForList(
                "SELECT job_id FROM jobs WHERE workspace_id = ? AND status = 'published'",
                String.class,
                workspaceId
        );
    }

    private Map<String, Object> hydrateProjectionSkills(String workspaceId, Map<String, Object> job) {
        String jobVersionId = (String) job.get("job_version_id");
        Object pubAt = job.get("published_at");
        if (pubAt instanceof Timestamp ts) {
            job.put("published_at", ts.toInstant().toString());
        } else if (pubAt instanceof java.time.LocalDateTime ldt) {
            job.put("published_at", ldt.toInstant(java.time.ZoneOffset.UTC).toString());
        }
        job.put("projection_revision", job.get("version"));

        List<Map<String, Object>> skills = jdbcTemplate.query(
                """
                SELECT jvs.job_version_skill_id AS edge_id,
                       jvs.skill_id,
                       s.name,
                       s.normalized_name,
                       s.category,
                       COALESCE(s.description, '') AS description,
                       s.status,
                       jvs.requirement_type,
                       jvs.weight,
                       jvs.confidence
                FROM job_version_skills jvs
                JOIN skills s
                  ON s.workspace_id = jvs.workspace_id
                 AND s.skill_id = jvs.skill_id
                WHERE jvs.workspace_id = ? AND jvs.job_version_id = ?
                """,
                (rs, idx) -> {
                    Map<String, Object> s = new LinkedHashMap<>();
                    s.put("edge_id", rs.getString("edge_id"));
                    s.put("skill_id", rs.getString("skill_id"));
                    s.put("name", rs.getString("name"));
                    s.put("normalized_name", rs.getString("normalized_name"));
                    s.put("category", rs.getString("category"));
                    s.put("description", rs.getString("description"));
                    s.put("status", rs.getString("status"));
                    s.put("requirement_type", rs.getString("requirement_type"));
                    s.put("weight", rs.getBigDecimal("weight").doubleValue());
                    s.put("confidence", rs.getBigDecimal("confidence").doubleValue());
                    s.put("evidence_ids", List.of());
                    s.put("evidences", List.of());
                    return s;
                },
                workspaceId,
                jobVersionId
        );
        job.put("skills", skills);
        return job;
    }

    private long queryLong(String sql, Object... args) {
        Long val = jdbcTemplate.queryForObject(sql, Long.class, args);
        return val == null ? 0L : val;
    }
}

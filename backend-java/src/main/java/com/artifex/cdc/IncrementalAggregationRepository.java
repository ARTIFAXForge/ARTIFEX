package com.artifex.cdc;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

/**
 * Atomic MySQL incremental aggregation store + full-workspace fault-recovery reconciler.
 *
 * Maintains three materialized read-model tables updated in O(1) from Canal binlog deltas:
 * - agg_workspace_summary
 * - agg_field_job_stats
 * - agg_skill_demand_stats
 */
@Repository
public class IncrementalAggregationRepository {

    private final JdbcTemplate jdbcTemplate;

    public IncrementalAggregationRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    public void applyWorkspaceSummaryDelta(
            String workspaceId,
            long deltaPublishedJobs,
            long deltaTotalJobs,
            long deltaPublishedSkills,
            long deltaPublishedFields,
            long deltaActiveImports,
            String binlogFile,
            Long binlogOffset
    ) {
        jdbcTemplate.update(
                """
                INSERT INTO agg_workspace_summary (
                    workspace_id, published_jobs, total_jobs, published_skills,
                    published_fields, active_import_tasks,
                    last_binlog_file, last_binlog_offset, agg_version, updated_at
                ) VALUES (
                    ?, GREATEST(0, ?), GREATEST(0, ?), GREATEST(0, ?),
                    GREATEST(0, ?), GREATEST(0, ?), ?, ?, 1, NOW(6)
                )
                ON DUPLICATE KEY UPDATE
                    published_jobs = GREATEST(0, CAST(published_jobs AS SIGNED) + ?),
                    total_jobs = GREATEST(0, CAST(total_jobs AS SIGNED) + ?),
                    published_skills = GREATEST(0, CAST(published_skills AS SIGNED) + ?),
                    published_fields = GREATEST(0, CAST(published_fields AS SIGNED) + ?),
                    active_import_tasks = GREATEST(0, CAST(active_import_tasks AS SIGNED) + ?),
                    last_binlog_file = COALESCE(?, last_binlog_file),
                    last_binlog_offset = COALESCE(?, last_binlog_offset),
                    agg_version = agg_version + 1,
                    updated_at = NOW(6)
                """,
                workspaceId,
                deltaPublishedJobs,
                deltaTotalJobs,
                deltaPublishedSkills,
                deltaPublishedFields,
                deltaActiveImports,
                binlogFile,
                binlogOffset,
                deltaPublishedJobs,
                deltaTotalJobs,
                deltaPublishedSkills,
                deltaPublishedFields,
                deltaActiveImports,
                binlogFile,
                binlogOffset
        );
    }

    public void applyFieldJobStatsDelta(
            String workspaceId,
            String fieldCode,
            String level,
            long deltaPublished,
            long deltaTotal
    ) {
        if (fieldCode == null || fieldCode.isBlank() || level == null || level.isBlank()) {
            return;
        }
        jdbcTemplate.update(
                """
                INSERT INTO agg_field_job_stats (
                    workspace_id, field_code, level, published_job_count, total_job_count, updated_at
                ) VALUES (?, ?, ?, GREATEST(0, ?), GREATEST(0, ?), NOW(6))
                ON DUPLICATE KEY UPDATE
                    published_job_count = GREATEST(0, CAST(published_job_count AS SIGNED) + ?),
                    total_job_count = GREATEST(0, CAST(total_job_count AS SIGNED) + ?),
                    updated_at = NOW(6)
                """,
                workspaceId,
                fieldCode,
                level,
                deltaPublished,
                deltaTotal,
                deltaPublished,
                deltaTotal
        );
    }

    public void applySkillDemandDelta(
            String workspaceId,
            String skillId,
            String skillName,
            String category,
            long deltaDemand,
            BigDecimal deltaWeightSum,
            long deltaWeightCount
    ) {
        if (skillId == null || skillId.isBlank()) {
            return;
        }
        BigDecimal safeWeightDelta = deltaWeightSum == null ? BigDecimal.ZERO : deltaWeightSum;
        BigDecimal initialWeightSum = safeWeightDelta.max(BigDecimal.ZERO);
        long initialWeightCount = Math.max(0L, deltaWeightCount);
        BigDecimal initialAvg = initialWeightCount > 0
                ? initialWeightSum.divide(BigDecimal.valueOf(initialWeightCount), 4, RoundingMode.HALF_UP)
                : BigDecimal.ZERO;

        jdbcTemplate.update(
                """
                INSERT INTO agg_skill_demand_stats (
                    workspace_id, skill_id, skill_name, category,
                    demand_job_count, weight_sum, weight_count, avg_weight, updated_at
                ) VALUES (?, ?, ?, ?, GREATEST(0, ?), ?, ?, ?, NOW(6))
                ON DUPLICATE KEY UPDATE
                    skill_name = CASE WHEN VALUES(skill_name) <> '' THEN VALUES(skill_name) ELSE skill_name END,
                    category = CASE WHEN VALUES(category) <> '' THEN VALUES(category) ELSE category END,
                    demand_job_count = GREATEST(0, CAST(demand_job_count AS SIGNED) + ?),
                    weight_sum = GREATEST(0, weight_sum + ?),
                    weight_count = GREATEST(0, CAST(weight_count AS SIGNED) + ?),
                    avg_weight = CASE
                        WHEN GREATEST(0, CAST(weight_count AS SIGNED) + ?) > 0
                        THEN ROUND(GREATEST(0, weight_sum + ?) / GREATEST(0, CAST(weight_count AS SIGNED) + ?), 4)
                        ELSE 0.0000
                    END,
                    updated_at = NOW(6)
                """,
                workspaceId,
                skillId,
                skillName == null ? "" : skillName,
                category == null ? "software_development" : category,
                deltaDemand,
                initialWeightSum,
                initialWeightCount,
                initialAvg,
                deltaDemand,
                safeWeightDelta,
                deltaWeightCount,
                deltaWeightCount,
                safeWeightDelta,
                deltaWeightCount
        );
    }

    public void updateSkillMetadataInAgg(String workspaceId, String skillId, String skillName, String category) {
        jdbcTemplate.update(
                """
                UPDATE agg_skill_demand_stats
                SET skill_name = ?, category = ?, updated_at = NOW(6)
                WHERE workspace_id = ? AND skill_id = ?
                """,
                skillName,
                category,
                workspaceId,
                skillId
        );
    }

    public Optional<Map<String, Object>> loadSkillMeta(String workspaceId, String skillId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT name, category FROM skills WHERE workspace_id = ? AND skill_id = ? LIMIT 1",
                workspaceId,
                skillId
        );
        return rows.stream().findFirst();
    }

    public Optional<Map<String, Object>> readAggregatedSummary(String workspaceId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT workspace_id, published_jobs, total_jobs, published_skills,
                       published_fields, active_import_tasks,
                       last_binlog_file, last_binlog_offset, agg_version, updated_at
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

    /**
     * Atomic fault-recovery reconciliation: compares incremental read models against
     * authoritative MySQL fact tables and rebuilds all three agg_* tables in one transaction.
     */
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

        // 1. Rebuild agg_workspace_summary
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

        // 2. Rebuild agg_field_job_stats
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

        // 3. Rebuild agg_skill_demand_stats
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

    private long queryLong(String sql, Object... args) {
        Long val = jdbcTemplate.queryForObject(sql, Long.class, args);
        return val == null ? 0L : val;
    }
}

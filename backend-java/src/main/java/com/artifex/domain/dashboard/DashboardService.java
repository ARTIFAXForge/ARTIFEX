package com.artifex.domain.dashboard;

import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.cache.CacheKeys;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.config.ArtifexProperties;
import com.fasterxml.jackson.core.type.TypeReference;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

@Service
public class DashboardService {

    private final JdbcTemplate jdbcTemplate;
    private final ArtifexCacheService cacheService;
    private final ArtifexProperties properties;

    public DashboardService(
            JdbcTemplate jdbcTemplate,
            ArtifexCacheService cacheService,
            ArtifexProperties properties
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.cacheService = cacheService;
        this.properties = properties;
    }

    public Map<String, Object> getSummary() {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        String cacheKey = CacheKeys.dashboardSummary(workspaceId);
        Duration ttl = Duration.ofSeconds(Math.max(30L, properties.redis().defaultTtlSeconds()));

        return cacheService.getOrLoad(
                cacheKey,
                new TypeReference<Map<String, Object>>() {},
                ttl,
                () -> Optional.of(querySummary(workspaceId))
        ).orElseThrow();
    }

    public Map<String, Object> getQualitySummary(String field, String level, String jobStatus) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        String hash = (field == null ? "*" : field) + ":" + (level == null ? "*" : level)
                + ":" + (jobStatus == null ? "published" : jobStatus);
        String cacheKey = CacheKeys.dashboardQuality(workspaceId, hash);
        Duration ttl = Duration.ofSeconds(Math.max(30L, properties.redis().defaultTtlSeconds()));

        return cacheService.getOrLoad(
                cacheKey,
                new TypeReference<Map<String, Object>>() {},
                ttl,
                () -> Optional.of(queryQualitySummary(workspaceId, field, level, jobStatus))
        ).orElseThrow();
    }

    public Map<String, Object> getEvaluationSummary() {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Long datasetCount = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM evaluation_datasets WHERE workspace_id = ?",
                Long.class,
                workspaceId
        );
        Long runCount = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM evaluation_runs WHERE workspace_id = ?",
                Long.class,
                workspaceId
        );
        Long passedCount = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM evaluation_runs WHERE workspace_id = ? AND passed = TRUE",
                Long.class,
                workspaceId
        );
        List<Map<String, Object>> recentRuns = jdbcTemplate.queryForList(
                """
                SELECT run_id, evaluation_type, dataset_id, model_version, status, passed, sample_count, created_at
                FROM evaluation_runs
                WHERE workspace_id = ?
                ORDER BY created_at DESC
                LIMIT 10
                """,
                workspaceId
        );
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("total_datasets", datasetCount == null ? 0L : datasetCount);
        out.put("total_runs", runCount == null ? 0L : runCount);
        out.put("passed_runs", passedCount == null ? 0L : passedCount);
        out.put("recent_runs", recentRuns);
        out.put("as_of", Instant.now());
        return out;
    }

    public Map<String, Object> getDynamics(Instant from, Instant to, String sourceId) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        StringBuilder sql = new StringBuilder("""
                SELECT DATE_FORMAT(created_at, '%Y-%m-%d 00:00:00') AS bucket,
                       COUNT(*) AS task_count,
                       COALESCE(SUM(accepted_count), 0) AS accepted_total,
                       COALESCE(SUM(processed_count), 0) AS processed_total,
                       COALESCE(SUM(failed_count), 0) AS failed_total
                FROM import_tasks
                WHERE workspace_id = ?
                  AND deleted_at IS NULL
                  AND created_at >= ?
                  AND created_at <= ?
                """);
        List<Object> params = new ArrayList<>();
        params.add(workspaceId);
        params.add(java.sql.Timestamp.from(from));
        params.add(java.sql.Timestamp.from(to));
        if (sourceId != null && !sourceId.isBlank()) {
            sql.append(" AND source_id = ? ");
            params.add(sourceId);
        }
        sql.append(" GROUP BY DATE_FORMAT(created_at, '%Y-%m-%d 00:00:00') ORDER BY bucket ASC ");
        List<Map<String, Object>> series = jdbcTemplate.queryForList(sql.toString(), params.toArray());

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("from", from);
        out.put("to", to);
        out.put("series", series);
        return out;
    }

    private Map<String, Object> querySummary(String workspaceId) {
        // Fast O(1) read path: prefer Canal CDC incrementally aggregated summary table
        List<Map<String, Object>> aggRows = jdbcTemplate.queryForList(
                """
                SELECT published_jobs, total_jobs, published_skills, published_fields,
                       active_import_tasks, last_binlog_file, last_binlog_offset, agg_version, updated_at
                FROM agg_workspace_summary
                WHERE workspace_id = ?
                LIMIT 1
                """,
                workspaceId
        );
        Long pendingDlq = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM cdc_dlq_events WHERE workspace_id = ? AND status = 'pending_replay'",
                Long.class, workspaceId
        );

        Map<String, Object> summary = new LinkedHashMap<>();
        if (!aggRows.isEmpty()) {
            Map<String, Object> agg = aggRows.getFirst();
            summary.put("published_jobs", ((Number) agg.get("published_jobs")).longValue());
            summary.put("total_jobs", ((Number) agg.get("total_jobs")).longValue());
            summary.put("published_skills", ((Number) agg.get("published_skills")).longValue());
            summary.put("published_fields", ((Number) agg.get("published_fields")).longValue());
            summary.put("active_import_tasks", ((Number) agg.get("active_import_tasks")).longValue());
            summary.put("cdc_pending_dlq_events", pendingDlq == null ? 0L : pendingDlq);
            summary.put("aggregation_source", "canal_incremental_agg");
            summary.put("agg_version", ((Number) agg.get("agg_version")).longValue());
            summary.put("as_of", Instant.now());
            return summary;
        }

        Long publishedJobs = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM jobs WHERE workspace_id = ? AND status = 'published'",
                Long.class, workspaceId
        );
        Long totalJobs = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM jobs WHERE workspace_id = ?",
                Long.class, workspaceId
        );
        Long publishedSkills = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM skills WHERE workspace_id = ? AND status = 'published'",
                Long.class, workspaceId
        );
        Long publishedFields = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM occupation_fields WHERE workspace_id = ? AND status = 'published'",
                Long.class, workspaceId
        );
        Long activeImports = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM import_tasks WHERE workspace_id = ? AND deleted_at IS NULL AND status IN ('pending', 'running')",
                Long.class, workspaceId
        );

        summary.put("published_jobs", publishedJobs == null ? 0L : publishedJobs);
        summary.put("total_jobs", totalJobs == null ? 0L : totalJobs);
        summary.put("published_skills", publishedSkills == null ? 0L : publishedSkills);
        summary.put("published_fields", publishedFields == null ? 0L : publishedFields);
        summary.put("active_import_tasks", activeImports == null ? 0L : activeImports);
        summary.put("cdc_pending_dlq_events", pendingDlq == null ? 0L : pendingDlq);
        summary.put("aggregation_source", "mysql_live_fallback");
        summary.put("as_of", Instant.now());
        return summary;
    }

    private Map<String, Object> queryQualitySummary(String workspaceId, String field, String level, String jobStatus) {
        String effectiveStatus = (jobStatus == null || jobStatus.isBlank()) ? "published" : jobStatus;
        StringBuilder where = new StringBuilder(" WHERE j.workspace_id = ? AND j.status = ? ");
        List<Object> params = new ArrayList<>();
        params.add(workspaceId);
        params.add(effectiveStatus);
        if (field != null && !field.isBlank()) {
            where.append(" AND j.field = ? ");
            params.add(field);
        }
        if (level != null && !level.isBlank()) {
            where.append(" AND j.level = ? ");
            params.add(level);
        }

        Map<String, Object> stats = jdbcTemplate.queryForMap(
                """
                SELECT COUNT(*) AS job_count,
                       COALESCE(AVG(jv.confidence), 0) AS avg_confidence
                FROM jobs j
                JOIN job_versions jv
                  ON jv.workspace_id = j.workspace_id
                 AND jv.job_id = j.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                """ + where,
                params.toArray()
        );
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("status_filter", effectiveStatus);
        out.put("job_count", ((Number) stats.get("job_count")).longValue());
        out.put("avg_confidence", stats.get("avg_confidence"));
        out.put("as_of", Instant.now());
        return out;
    }
}

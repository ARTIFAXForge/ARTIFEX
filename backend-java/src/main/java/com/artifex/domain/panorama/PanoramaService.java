package com.artifex.domain.panorama;

import com.artifex.common.api.PageResult;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.cache.CacheKeys;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.config.ArtifexProperties;
import com.artifex.domain.jobs.JobDtos;
import com.fasterxml.jackson.core.type.TypeReference;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

@Service
public class PanoramaService {

    private final JdbcTemplate jdbcTemplate;
    private final ArtifexCacheService cacheService;
    private final ArtifexProperties properties;

    public PanoramaService(
            JdbcTemplate jdbcTemplate,
            ArtifexCacheService cacheService,
            ArtifexProperties properties
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.cacheService = cacheService;
        this.properties = properties;
    }

    public Map<String, Object> overview(String field, String level, String category, int topN) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        String queryHash = (field == null ? "*" : field) + ":" + (level == null ? "*" : level)
                + ":" + (category == null ? "*" : category) + ":" + topN;
        String cacheKey = CacheKeys.panoramaOverview(workspaceId, queryHash);
        Duration ttl = Duration.ofSeconds(Math.max(30L, properties.redis().defaultTtlSeconds()));

        return cacheService.getOrLoad(
                cacheKey,
                new TypeReference<Map<String, Object>>() {},
                ttl,
                () -> Optional.of(queryOverview(workspaceId, field, level, category, topN))
        ).orElseThrow();
    }

    public PageResult<Map<String, Object>> listJobs(String field, String level, int page, int pageSize) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        StringBuilder where = new StringBuilder(" WHERE j.workspace_id = ? AND j.status = 'published' ");
        List<Object> params = new ArrayList<>();
        params.add(workspaceId);
        if (field != null && !field.isBlank()) {
            where.append(" AND j.field = ? ");
            params.add(field);
        }
        if (level != null && !level.isBlank()) {
            where.append(" AND j.level = ? ");
            params.add(level);
        }

        Long total = jdbcTemplate.queryForObject("SELECT COUNT(*) FROM jobs j " + where, Long.class, params.toArray());
        long safeTotal = total == null ? 0L : total;
        if (safeTotal == 0L) {
            return PageResult.of(List.of(), page, pageSize, 0L);
        }

        List<Object> pageParams = new ArrayList<>(params);
        pageParams.add(pageSize);
        pageParams.add((page - 1) * pageSize);

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT j.job_id,
                       jv.job_name AS name,
                       j.field,
                       COALESCE(ofld.display_name, j.field) AS field_name,
                       j.level,
                       (SELECT COUNT(*) FROM job_version_skills jvs
                        WHERE jvs.workspace_id = j.workspace_id
                          AND jvs.job_version_id = jv.job_version_id) AS skill_count
                FROM jobs j
                JOIN job_versions jv
                  ON jv.workspace_id = j.workspace_id
                 AND jv.job_id = j.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                LEFT JOIN occupation_fields ofld
                  ON ofld.workspace_id = j.workspace_id
                 AND ofld.code = j.field
                """ + where + " ORDER BY j.updated_at DESC, j.job_id ASC LIMIT ? OFFSET ? ",
                pageParams.toArray()
        );
        return PageResult.of(rows, page, pageSize, safeTotal);
    }

    public PageResult<Map<String, Object>> listSkills(
            String field,
            String level,
            String category,
            int minDemand,
            int page,
            int pageSize
    ) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        StringBuilder where = new StringBuilder("""
                WHERE j.workspace_id = ?
                  AND j.status = 'published'
                  AND s.status = 'published'
                """);
        List<Object> params = new ArrayList<>();
        params.add(workspaceId);
        if (field != null && !field.isBlank()) {
            where.append(" AND j.field = ? ");
            params.add(field);
        }
        if (level != null && !level.isBlank()) {
            where.append(" AND j.level = ? ");
            params.add(level);
        }
        if (category != null && !category.isBlank()) {
            where.append(" AND s.category = ? ");
            params.add(category);
        }

        String baseGroup = """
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
                """ + where + " GROUP BY s.skill_id, s.name, s.category HAVING COUNT(DISTINCT j.job_id) >= ? ";
        params.add(minDemand);

        Long total = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM (SELECT s.skill_id " + baseGroup + ") sub",
                Long.class,
                params.toArray()
        );
        long safeTotal = total == null ? 0L : total;
        if (safeTotal == 0L) {
            return PageResult.of(List.of(), page, pageSize, 0L);
        }

        List<Object> pageParams = new ArrayList<>(params);
        pageParams.add(pageSize);
        pageParams.add((page - 1) * pageSize);

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT s.skill_id,
                       s.name,
                       s.category,
                       COUNT(DISTINCT j.job_id) AS demand_jobs,
                       COUNT(DISTINCT j.field) AS demand_fields,
                       ROUND(AVG(jvs.weight), 4) AS avg_weight
                """ + baseGroup + " ORDER BY demand_jobs DESC, avg_weight DESC, s.skill_id ASC LIMIT ? OFFSET ? ",
                pageParams.toArray()
        );
        return PageResult.of(rows, page, pageSize, safeTotal);
    }

    private Map<String, Object> queryOverview(
            String workspaceId,
            String field,
            String level,
            String category,
            int topN
    ) {
        // Fast incremental-aggregation path when unfiltered by (field, level)
        if ((field == null || field.isBlank()) && (level == null || level.isBlank())) {
            Long aggCount = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM agg_field_job_stats WHERE workspace_id = ?",
                    Long.class,
                    workspaceId
            );
            if (aggCount != null && aggCount > 0) {
                return queryOverviewFromIncrementalAgg(workspaceId, category, topN);
            }
        }
        return queryOverviewLive(workspaceId, field, level, category, topN);
    }

    private Map<String, Object> queryOverviewFromIncrementalAgg(
            String workspaceId,
            String category,
            int topN
    ) {
        List<Map<String, Object>> byField = jdbcTemplate.queryForList(
                """
                SELECT a.field_code AS field,
                       COALESCE(ofld.display_name, a.field_code) AS name,
                       SUM(a.published_job_count) AS job_count
                FROM agg_field_job_stats a
                LEFT JOIN occupation_fields ofld
                  ON ofld.workspace_id = a.workspace_id AND ofld.code = a.field_code
                WHERE a.workspace_id = ? AND a.published_job_count > 0
                GROUP BY a.field_code, ofld.display_name
                ORDER BY job_count DESC
                """,
                workspaceId
        );
        List<Map<String, Object>> byLevel = jdbcTemplate.queryForList(
                """
                SELECT a.level,
                       SUM(a.published_job_count) AS job_count
                FROM agg_field_job_stats a
                WHERE a.workspace_id = ? AND a.published_job_count > 0
                GROUP BY a.level
                ORDER BY job_count DESC
                """,
                workspaceId
        );

        StringBuilder catSql = new StringBuilder("""
                SELECT category, SUM(demand_job_count) AS job_count
                FROM agg_skill_demand_stats
                WHERE workspace_id = ? AND demand_job_count > 0
                """);
        List<Object> catParams = new ArrayList<>();
        catParams.add(workspaceId);
        if (category != null && !category.isBlank()) {
            catSql.append(" AND category = ? ");
            catParams.add(category);
        }
        catSql.append(" GROUP BY category ORDER BY job_count DESC ");

        List<Map<String, Object>> byCategory = jdbcTemplate.query(catSql.toString(), (rs, idx) -> {
            String cat = rs.getString("category");
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("category", cat);
            m.put("name", JobDtos.categoryDisplayName(cat));
            m.put("job_count", rs.getLong("job_count"));
            return m;
        }, catParams.toArray());

        List<Object> topParams = new ArrayList<>(catParams);
        topParams.add(topN);
        List<Map<String, Object>> topSkills = jdbcTemplate.queryForList(
                """
                SELECT skill_id,
                       skill_name AS name,
                       category,
                       demand_job_count AS demand_jobs,
                       avg_weight
                FROM agg_skill_demand_stats
                WHERE workspace_id = ? AND demand_job_count > 0
                """ + (category != null && !category.isBlank() ? " AND category = ? " : "")
                        + " ORDER BY demand_job_count DESC, avg_weight DESC, skill_id ASC LIMIT ? ",
                topParams.toArray()
        );

        long totalJobs = byField.stream().mapToLong(r -> ((Number) r.get("job_count")).longValue()).sum();
        List<Long> aggSkills = jdbcTemplate.queryForList(
                "SELECT published_skills FROM agg_workspace_summary WHERE workspace_id = ?",
                Long.class,
                workspaceId
        );
        long totalSkills = aggSkills.isEmpty() ? topSkills.size() : aggSkills.getFirst();

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("total_jobs", totalJobs);
        out.put("total_skills", totalSkills);
        out.put("total_fields", byField.size());
        out.put("total_levels", byLevel.size());
        out.put("by_field", byField);
        out.put("by_level", byLevel);
        out.put("by_category", byCategory);
        out.put("top_skills", topSkills);
        out.put("aggregation_source", "canal_incremental_agg");
        return out;
    }

    private Map<String, Object> queryOverviewLive(
            String workspaceId,
            String field,
            String level,
            String category,
            int topN
    ) {
        StringBuilder where = new StringBuilder(" WHERE j.workspace_id = ? AND j.status = 'published' ");
        List<Object> params = new ArrayList<>();
        params.add(workspaceId);
        if (field != null && !field.isBlank()) {
            where.append(" AND j.field = ? ");
            params.add(field);
        }
        if (level != null && !level.isBlank()) {
            where.append(" AND j.level = ? ");
            params.add(level);
        }

        List<Map<String, Object>> byField = jdbcTemplate.queryForList(
                """
                SELECT j.field,
                       COALESCE(ofld.display_name, j.field) AS name,
                       COUNT(*) AS job_count
                FROM jobs j
                LEFT JOIN occupation_fields ofld
                  ON ofld.workspace_id = j.workspace_id AND ofld.code = j.field
                """ + where + " GROUP BY j.field, ofld.display_name ORDER BY job_count DESC ",
                params.toArray()
        );
        List<Map<String, Object>> byLevel = jdbcTemplate.queryForList(
                "SELECT j.level, COUNT(*) AS job_count FROM jobs j " + where + " GROUP BY j.level ORDER BY job_count DESC ",
                params.toArray()
        );

        StringBuilder catSql = new StringBuilder("""
                SELECT s.category, COUNT(DISTINCT j.job_id) AS job_count
                FROM job_version_skills jvs
                JOIN job_versions jv
                  ON jv.workspace_id = jvs.workspace_id AND jv.job_version_id = jvs.job_version_id
                JOIN jobs j
                  ON j.workspace_id = jv.workspace_id AND j.job_id = jv.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                JOIN skills s
                  ON s.workspace_id = jvs.workspace_id AND s.skill_id = jvs.skill_id
                """).append(where);
        List<Object> catParams = new ArrayList<>(params);
        if (category != null && !category.isBlank()) {
            catSql.append(" AND s.category = ? ");
            catParams.add(category);
        }
        catSql.append(" GROUP BY s.category ORDER BY job_count DESC ");

        List<Map<String, Object>> byCategory = jdbcTemplate.query(catSql.toString(), (rs, idx) -> {
            String cat = rs.getString("category");
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("category", cat);
            m.put("name", JobDtos.categoryDisplayName(cat));
            m.put("job_count", rs.getLong("job_count"));
            return m;
        }, catParams.toArray());

        List<Object> topSkillParams = new ArrayList<>(catParams);
        topSkillParams.add(topN);
        List<Map<String, Object>> topSkills = jdbcTemplate.queryForList(
                """
                SELECT s.skill_id,
                       s.name,
                       s.category,
                       COUNT(DISTINCT j.job_id) AS demand_jobs,
                       ROUND(AVG(jvs.weight), 4) AS avg_weight
                FROM job_version_skills jvs
                JOIN job_versions jv
                  ON jv.workspace_id = jvs.workspace_id AND jv.job_version_id = jvs.job_version_id
                JOIN jobs j
                  ON j.workspace_id = jv.workspace_id AND j.job_id = jv.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                JOIN skills s
                  ON s.workspace_id = jvs.workspace_id AND s.skill_id = jvs.skill_id
                """ + where + (category != null && !category.isBlank() ? " AND s.category = ? " : "")
                        + " GROUP BY s.skill_id, s.name, s.category ORDER BY demand_jobs DESC, avg_weight DESC LIMIT ? ",
                topSkillParams.toArray()
        );

        long totalJobs = byField.stream().mapToLong(r -> ((Number) r.get("job_count")).longValue()).sum();
        Long totalSkills = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM skills WHERE workspace_id = ? AND status = 'published'",
                Long.class,
                workspaceId
        );

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("total_jobs", totalJobs);
        out.put("total_skills", totalSkills == null ? 0L : totalSkills);
        out.put("total_fields", byField.size());
        out.put("total_levels", byLevel.size());
        out.put("by_field", byField);
        out.put("by_level", byLevel);
        out.put("by_category", byCategory);
        out.put("top_skills", topSkills);
        return out;
    }
}

package com.artifex.domain.graphs;

import com.artifex.common.api.ApiException;
import com.artifex.common.api.PageResult;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.cache.CacheKeys;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.config.ArtifexProperties;
import com.artifex.domain.jobs.JobDtos;
import com.fasterxml.jackson.core.type.TypeReference;
import org.springframework.http.HttpStatus;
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
public class GraphService {

    private final Neo4jGraphRepository neo4jRepository;
    private final JdbcTemplate jdbcTemplate;
    private final ArtifexCacheService cacheService;
    private final ArtifexProperties properties;

    public GraphService(
            Neo4jGraphRepository neo4jRepository,
            JdbcTemplate jdbcTemplate,
            ArtifexCacheService cacheService,
            ArtifexProperties properties
    ) {
        this.neo4jRepository = neo4jRepository;
        this.jdbcTemplate = jdbcTemplate;
        this.cacheService = cacheService;
        this.properties = properties;
    }

    public Map<String, Object> getJobGraph(String jobId) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        String cacheKey = CacheKeys.jobGraph(workspaceId, jobId);
        Duration ttl = Duration.ofSeconds(Math.max(30L, properties.redis().defaultTtlSeconds()));

        return cacheService.getOrLoad(
                cacheKey,
                new TypeReference<Map<String, Object>>() {},
                ttl,
                () -> loadJobGraph(workspaceId, jobId)
        ).orElseThrow(() -> new ApiException(HttpStatus.NOT_FOUND, "JOB_GRAPH_NOT_FOUND", "岗位图谱不存在: " + jobId));
    }

    public Map<String, Object> getFieldGraph(String fieldCode) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        String cacheKey = CacheKeys.fieldGraph(workspaceId, fieldCode);
        Duration ttl = Duration.ofSeconds(Math.max(30L, properties.redis().defaultTtlSeconds()));

        return cacheService.getOrLoad(
                cacheKey,
                new TypeReference<Map<String, Object>>() {},
                ttl,
                () -> loadFieldGraph(workspaceId, fieldCode)
        ).orElseThrow(() -> new ApiException(HttpStatus.NOT_FOUND, "FIELD_GRAPH_NOT_FOUND", "领域图谱不存在: " + fieldCode));
    }

    public Map<String, Object> getDashboardGraph(
            String field,
            String level,
            String category,
            int jobLimit,
            int edgeLimit,
            int jobOffset
    ) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        String queryKey = (field == null ? "*" : field) + ":" + (level == null ? "*" : level)
                + ":" + (category == null ? "*" : category) + ":" + jobLimit + ":" + edgeLimit + ":" + jobOffset;
        String cacheKey = CacheKeys.dashboardGraph(workspaceId, queryKey);
        Duration ttl = Duration.ofSeconds(Math.max(60L, properties.redis().defaultTtlSeconds()));

        return cacheService.getOrLoad(
                cacheKey,
                new TypeReference<Map<String, Object>>() {},
                ttl,
                () -> Optional.of(buildDashboardGraphFromMysql(workspaceId, field, level, category, jobLimit, edgeLimit, jobOffset))
        ).orElseThrow();
    }

    public PageResult<Map<String, Object>> searchNodes(
            String q,
            String field,
            String level,
            String category,
            int page,
            int pageSize
    ) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> matches = new ArrayList<>();
        String pattern = (q == null || q.isBlank()) ? "%" : "%" + q.trim().toLowerCase() + "%";

        if (category == null || category.isBlank()) {
            StringBuilder jobSql = new StringBuilder("""
                    SELECT j.job_id AS id,
                           'job' AS node_kind,
                           jv.job_name AS label,
                           j.field,
                           j.level
                    FROM jobs j
                    JOIN job_versions jv
                      ON jv.workspace_id = j.workspace_id
                     AND jv.job_id = j.job_id
                     AND jv.version = COALESCE(j.published_version, j.current_version)
                    WHERE j.workspace_id = ?
                      AND j.status = 'published'
                      AND (LOWER(jv.job_name) LIKE ? OR LOWER(j.normalized_name) LIKE ?)
                    """);
            List<Object> params = new ArrayList<>(List.of(workspaceId, pattern, pattern));
            if (field != null && !field.isBlank()) {
                jobSql.append(" AND j.field = ? ");
                params.add(field);
            }
            if (level != null && !level.isBlank()) {
                jobSql.append(" AND j.level = ? ");
                params.add(level);
            }
            jobSql.append(" ORDER BY j.updated_at DESC LIMIT 200 ");
            matches.addAll(jdbcTemplate.queryForList(jobSql.toString(), params.toArray()));
        }

        if ((field == null || field.isBlank()) && (level == null || level.isBlank())) {
            StringBuilder skillSql = new StringBuilder("""
                    SELECT skill_id AS id,
                           'skill' AS node_kind,
                           name AS label,
                           category
                    FROM skills
                    WHERE workspace_id = ?
                      AND status = 'published'
                      AND (LOWER(name) LIKE ? OR LOWER(normalized_name) LIKE ?)
                    """);
            List<Object> params = new ArrayList<>(List.of(workspaceId, pattern, pattern));
            if (category != null && !category.isBlank()) {
                skillSql.append(" AND category = ? ");
                params.add(category);
            }
            skillSql.append(" ORDER BY normalized_name ASC LIMIT 200 ");
            matches.addAll(jdbcTemplate.queryForList(skillSql.toString(), params.toArray()));
        }

        int total = matches.size();
        int from = Math.min((page - 1) * pageSize, total);
        int to = Math.min(from + pageSize, total);
        return PageResult.of(matches.subList(from, to), page, pageSize, total);
    }

    private Optional<Map<String, Object>> loadJobGraph(String workspaceId, String jobId) {
        if (neo4jRepository.isAvailable()) {
            Optional<Map<String, Object>> fromNeo4j = neo4jRepository.readJobGraph(workspaceId, jobId);
            if (fromNeo4j.isPresent()) {
                return fromNeo4j;
            }
        }
        return buildJobGraphFromMysql(workspaceId, jobId);
    }

    private Optional<Map<String, Object>> loadFieldGraph(String workspaceId, String fieldCode) {
        if (neo4jRepository.isAvailable()) {
            Optional<Map<String, Object>> fromNeo4j = neo4jRepository.readFieldGraph(workspaceId, fieldCode);
            if (fromNeo4j.isPresent()) {
                return fromNeo4j;
            }
        }
        List<Map<String, Object>> fields = jdbcTemplate.queryForList(
                "SELECT code, display_name, description, status FROM occupation_fields WHERE workspace_id = ? AND code = ?",
                workspaceId,
                fieldCode
        );
        if (fields.isEmpty()) {
            return Optional.empty();
        }
        List<Map<String, Object>> jobs = jdbcTemplate.queryForList(
                """
                SELECT j.job_id, jv.job_name AS name, j.level, j.status, jv.version, jv.confidence
                FROM jobs j
                JOIN job_versions jv
                  ON jv.workspace_id = j.workspace_id
                 AND jv.job_id = j.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                WHERE j.workspace_id = ? AND j.field = ? AND j.status = 'published'
                ORDER BY j.updated_at DESC
                LIMIT 200
                """,
                workspaceId,
                fieldCode
        );
        Map<String, Object> graph = new LinkedHashMap<>();
        graph.put("source", "mysql_projection");
        graph.put("field", fields.getFirst());
        graph.put("jobs", jobs);
        graph.put("as_of", Instant.now());
        return Optional.of(graph);
    }

    private Optional<Map<String, Object>> buildJobGraphFromMysql(String workspaceId, String jobId) {
        List<Map<String, Object>> jobRows = jdbcTemplate.queryForList(
                """
                SELECT j.job_id,
                       jv.job_version_id,
                       jv.job_name AS name,
                       j.normalized_name,
                       jv.definition,
                       j.field,
                       COALESCE(ofld.display_name, j.field) AS field_name,
                       j.level,
                       j.status,
                       jv.version,
                       jv.confidence
                FROM jobs j
                JOIN job_versions jv
                  ON jv.workspace_id = j.workspace_id
                 AND jv.job_id = j.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                LEFT JOIN occupation_fields ofld
                  ON ofld.workspace_id = j.workspace_id
                 AND ofld.code = j.field
                WHERE j.workspace_id = ? AND j.job_id = ?
                LIMIT 1
                """,
                workspaceId,
                jobId
        );
        if (jobRows.isEmpty()) {
            return Optional.empty();
        }
        Map<String, Object> job = jobRows.getFirst();
        String jobVersionId = (String) job.get("job_version_id");

        List<Map<String, Object>> skillEdges = jdbcTemplate.query(
                """
                SELECT jvs.job_version_skill_id AS edge_id,
                       jvs.skill_id,
                       s.name AS skill_name,
                       s.category,
                       jvs.requirement_type,
                       jvs.weight,
                       jvs.confidence
                FROM job_version_skills jvs
                JOIN skills s
                  ON s.workspace_id = jvs.workspace_id
                 AND s.skill_id = jvs.skill_id
                WHERE jvs.workspace_id = ? AND jvs.job_version_id = ?
                ORDER BY CASE WHEN jvs.requirement_type = 'required' THEN 0 ELSE 1 END, jvs.weight DESC
                """,
                (rs, idx) -> {
                    Map<String, Object> edge = new LinkedHashMap<>();
                    String reqType = rs.getString("requirement_type");
                    edge.put("edge_id", rs.getString("edge_id"));
                    edge.put("type", "required".equals(reqType) ? "REQUIRES" : "PREFERS");
                    edge.put("source", jobId);
                    edge.put("target", rs.getString("skill_id"));
                    edge.put("weight", rs.getBigDecimal("weight"));
                    edge.put("confidence", rs.getBigDecimal("confidence"));
                    edge.put("skill_name", rs.getString("skill_name"));
                    edge.put("category", rs.getString("category"));
                    edge.put("category_name", JobDtos.categoryDisplayName(rs.getString("category")));
                    return edge;
                },
                workspaceId,
                jobVersionId
        );

        List<Map<String, Object>> nodes = new ArrayList<>();
        nodes.add(Map.of(
                "id", jobId,
                "kind", "job",
                "label", job.get("name"),
                "field", job.get("field"),
                "level", job.get("level")
        ));
        nodes.add(Map.of(
                "id", "field:" + job.get("field"),
                "kind", "field",
                "label", job.get("field_name"),
                "code", job.get("field")
        ));
        for (Map<String, Object> se : skillEdges) {
            nodes.add(Map.of(
                    "id", se.get("target"),
                    "kind", "skill",
                    "label", se.get("skill_name"),
                    "category", se.get("category")
            ));
        }

        List<Map<String, Object>> edges = new ArrayList<>(skillEdges);
        edges.add(Map.of(
                "edge_id", "field:" + jobVersionId,
                "type", "BELONGS_TO_FIELD",
                "source", jobId,
                "target", "field:" + job.get("field")
        ));

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("source", "mysql_projection");
        out.put("job", job);
        out.put("nodes", nodes);
        out.put("edges", edges);
        out.put("as_of", Instant.now());
        return Optional.of(out);
    }

    private Map<String, Object> buildDashboardGraphFromMysql(
            String workspaceId,
            String field,
            String level,
            String category,
            int jobLimit,
            int edgeLimit,
            int jobOffset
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

        Long totalJobs = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM jobs j " + where,
                Long.class,
                params.toArray()
        );

        List<Object> jobParams = new ArrayList<>(params);
        jobParams.add(jobLimit);
        jobParams.add(jobOffset);
        List<Map<String, Object>> jobs = jdbcTemplate.queryForList(
                """
                SELECT j.job_id,
                       jv.job_version_id,
                       jv.job_name AS name,
                       j.field,
                       j.level
                FROM jobs j
                JOIN job_versions jv
                  ON jv.workspace_id = j.workspace_id
                 AND jv.job_id = j.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                """ + where + " ORDER BY j.updated_at DESC, j.job_id ASC LIMIT ? OFFSET ? ",
                jobParams.toArray()
        );

        List<Map<String, Object>> edges = new ArrayList<>();
        if (!jobs.isEmpty()) {
            List<String> jvIds = jobs.stream().map(m -> (String) m.get("job_version_id")).toList();
            String placeholders = String.join(",", java.util.Collections.nCopies(jvIds.size(), "?"));
            StringBuilder edgeSql = new StringBuilder("""
                    SELECT jv.job_id AS source,
                           jvs.skill_id AS target,
                           s.name AS skill_name,
                           s.category,
                           jvs.requirement_type,
                           jvs.weight
                    FROM job_version_skills jvs
                    JOIN job_versions jv
                      ON jv.workspace_id = jvs.workspace_id
                     AND jv.job_version_id = jvs.job_version_id
                    JOIN skills s
                      ON s.workspace_id = jvs.workspace_id
                     AND s.skill_id = jvs.skill_id
                    WHERE jvs.workspace_id = ?
                      AND jvs.job_version_id IN (
                    """).append(placeholders).append(")");
            List<Object> edgeParams = new ArrayList<>();
            edgeParams.add(workspaceId);
            edgeParams.addAll(jvIds);
            if (category != null && !category.isBlank()) {
                edgeSql.append(" AND s.category = ? ");
                edgeParams.add(category);
            }
            edgeSql.append(" ORDER BY CASE WHEN jvs.requirement_type = 'required' THEN 0 ELSE 1 END, jvs.weight DESC LIMIT ? ");
            edgeParams.add(edgeLimit);
            edges = jdbcTemplate.queryForList(edgeSql.toString(), edgeParams.toArray());
        }

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("jobs", jobs);
        result.put("edges", edges);
        result.put("truncation", Map.of(
                "jobs_returned", jobs.size(),
                "jobs_total", totalJobs == null ? 0L : totalJobs,
                "edges_returned", edges.size()
        ));
        result.put("as_of", Instant.now());
        return result;
    }
}

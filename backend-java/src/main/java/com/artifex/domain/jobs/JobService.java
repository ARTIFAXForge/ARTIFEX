package com.artifex.domain.jobs;

import com.artifex.common.api.ApiException;
import com.artifex.common.api.PageResult;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.cache.CacheKeys;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.config.ArtifexProperties;
import com.fasterxml.jackson.core.type.TypeReference;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.sql.Timestamp;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

@Service
public class JobService {

    private final JdbcTemplate jdbcTemplate;
    private final ArtifexCacheService cacheService;
    private final ArtifexProperties properties;

    public JobService(
            JdbcTemplate jdbcTemplate,
            ArtifexCacheService cacheService,
            ArtifexProperties properties
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.cacheService = cacheService;
        this.properties = properties;
    }

    public PageResult<JobDtos.JobSummary> listJobs(
            int page,
            int pageSize,
            String keyword,
            String field,
            String level,
            String status
    ) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        StringBuilder where = new StringBuilder(" WHERE j.workspace_id = ? ");
        List<Object> params = new ArrayList<>();
        params.add(workspaceId);

        if (status != null && !status.isBlank()) {
            where.append(" AND j.status = ? ");
            params.add(status);
        }
        if (field != null && !field.isBlank()) {
            where.append(" AND j.field = ? ");
            params.add(field);
        }
        if (level != null && !level.isBlank()) {
            where.append(" AND j.level = ? ");
            params.add(level);
        }
        if (keyword != null && !keyword.isBlank()) {
            String pattern = "%" + keyword.trim().toLowerCase() + "%";
            where.append(" AND (LOWER(j.normalized_name) LIKE ? OR LOWER(jv.job_name) LIKE ? OR LOWER(j.job_number) LIKE ?) ");
            params.add(pattern);
            params.add(pattern);
            params.add(pattern);
        }

        String fromClause = """
                FROM jobs j
                JOIN job_versions jv
                  ON jv.workspace_id = j.workspace_id
                 AND jv.job_id = j.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                """;

        Long total = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) " + fromClause + where,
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

        String selectSql = """
                SELECT j.job_id,
                       j.job_number,
                       j.note,
                       jv.job_name,
                       j.normalized_name,
                       j.field,
                       j.level,
                       j.status,
                       jv.confidence,
                       jv.published_at,
                       j.updated_at
                """ + fromClause + where + " ORDER BY j.updated_at DESC, j.job_id ASC LIMIT ? OFFSET ? ";

        List<JobDtos.JobSummary> items = jdbcTemplate.query(selectSql, (rs, idx) -> new JobDtos.JobSummary(
                rs.getString("job_id"),
                rs.getString("job_number"),
                rs.getString("note"),
                rs.getString("job_name"),
                rs.getString("normalized_name"),
                rs.getString("field"),
                rs.getString("level"),
                rs.getString("status"),
                rs.getBigDecimal("confidence"),
                toInstant(rs.getTimestamp("published_at")),
                toInstant(rs.getTimestamp("updated_at"))
        ), pageParams.toArray());

        return PageResult.of(items, page, pageSize, safeTotal);
    }

    public JobDtos.JobDetail getJobDetail(String jobId) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        String cacheKey = CacheKeys.jobLatest(workspaceId, jobId);
        Duration ttl = Duration.ofSeconds(Math.max(30L, properties.redis().defaultTtlSeconds()));

        Optional<JobDtos.JobDetail> cached = cacheService.getOrLoad(
                cacheKey,
                new TypeReference<>() {},
                ttl,
                () -> loadJobDetailFromDb(workspaceId, jobId)
        );
        return cached.orElseThrow(() -> new ApiException(HttpStatus.NOT_FOUND, "JOB_NOT_FOUND", "岗位不存在"));
    }

    public List<JobDtos.JobVersionItem> listJobVersions(String jobId) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        String cacheKey = CacheKeys.jobVersions(workspaceId, jobId);
        Duration ttl = Duration.ofSeconds(Math.max(30L, properties.redis().defaultTtlSeconds()));

        Optional<List<JobDtos.JobVersionItem>> versions = cacheService.getOrLoad(
                cacheKey,
                new TypeReference<>() {},
                ttl,
                () -> {
                    Integer exists = jdbcTemplate.queryForObject(
                            "SELECT COUNT(*) FROM jobs WHERE workspace_id = ? AND job_id = ?",
                            Integer.class,
                            workspaceId,
                            jobId
                    );
                    if (exists == null || exists == 0) {
                        return Optional.empty();
                    }
                    String sql = """
                            SELECT job_version_id, job_id, version, job_name, definition,
                                   confidence, review_status, change_reason, reviewer,
                                   published_at, created_at
                            FROM job_versions
                            WHERE workspace_id = ? AND job_id = ?
                            ORDER BY version DESC
                            """;
                    List<JobDtos.JobVersionItem> rows = jdbcTemplate.query(sql, (rs, idx) -> new JobDtos.JobVersionItem(
                            rs.getString("job_version_id"),
                            rs.getString("job_id"),
                            rs.getInt("version"),
                            rs.getString("job_name"),
                            rs.getString("definition"),
                            rs.getBigDecimal("confidence"),
                            rs.getString("review_status"),
                            rs.getString("change_reason"),
                            rs.getString("reviewer"),
                            toInstant(rs.getTimestamp("published_at")),
                            toInstant(rs.getTimestamp("created_at"))
                    ), workspaceId, jobId);
                    return Optional.of(rows);
                }
        );

        return versions.orElseThrow(() -> new ApiException(HttpStatus.NOT_FOUND, "JOB_NOT_FOUND", "岗位不存在"));
    }

    private Optional<JobDtos.JobDetail> loadJobDetailFromDb(String workspaceId, String jobId) {
        String headerSql = """
                SELECT j.job_id,
                       j.job_number,
                       j.note,
                       jv.job_version_id,
                       jv.job_name,
                       j.normalized_name,
                       j.field,
                       COALESCE(ofld.display_name, j.field) AS field_name,
                       j.level,
                       j.status,
                       jv.version,
                       jv.definition,
                       jv.confidence,
                       jv.review_status,
                       jv.change_reason,
                       j.created_at,
                       jv.published_at,
                       j.updated_at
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
                """;
        List<Map<String, Object>> headerRows = jdbcTemplate.queryForList(headerSql, workspaceId, jobId);
        if (headerRows.isEmpty()) {
            return Optional.empty();
        }
        Map<String, Object> row = headerRows.getFirst();
        String jobVersionId = (String) row.get("job_version_id");
        int version = ((Number) row.get("version")).intValue();

        List<String> responsibilities = jdbcTemplate.queryForList(
                """
                SELECT content
                FROM job_responsibilities
                WHERE workspace_id = ? AND job_version_id = ?
                ORDER BY sort_order ASC, responsibility_id ASC
                """,
                String.class,
                workspaceId,
                jobVersionId
        );

        List<String> scenarios = jdbcTemplate.queryForList(
                """
                SELECT content
                FROM job_scenarios
                WHERE workspace_id = ? AND job_version_id = ?
                ORDER BY sort_order ASC, scenario_id ASC
                """,
                String.class,
                workspaceId,
                jobVersionId
        );

        Map<String, List<String>> evidenceByJvsId = new HashMap<>();
        jdbcTemplate.query(
                """
                SELECT job_version_skill_id, evidence_id
                FROM job_skill_evidences
                WHERE workspace_id = ? AND job_version_skill_id IN (
                    SELECT job_version_skill_id FROM job_version_skills
                    WHERE workspace_id = ? AND job_version_id = ?
                )
                """,
                rs -> {
                    evidenceByJvsId
                            .computeIfAbsent(rs.getString("job_version_skill_id"), k -> new ArrayList<>())
                            .add(rs.getString("evidence_id"));
                },
                workspaceId,
                workspaceId,
                jobVersionId
        );

        List<JobDtos.JobSkill> requiredSkills = new ArrayList<>();
        List<JobDtos.JobSkill> preferredSkills = new ArrayList<>();
        jdbcTemplate.query(
                """
                SELECT jvs.job_version_skill_id,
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
                ORDER BY jvs.weight DESC, s.name ASC
                """,
                rs -> {
                    String jvsId = rs.getString("job_version_skill_id");
                    String category = rs.getString("category");
                    JobDtos.JobSkill skill = new JobDtos.JobSkill(
                            rs.getString("skill_id"),
                            rs.getString("skill_name"),
                            category,
                            JobDtos.categoryDisplayName(category),
                            rs.getBigDecimal("weight"),
                            rs.getBigDecimal("confidence"),
                            evidenceByJvsId.getOrDefault(jvsId, List.of()),
                            List.of(),
                            List.of()
                    );
                    if ("required".equalsIgnoreCase(rs.getString("requirement_type"))) {
                        requiredSkills.add(skill);
                    } else {
                        preferredSkills.add(skill);
                    }
                },
                workspaceId,
                jobVersionId
        );

        List<JobDtos.JobSource> sources = jdbcTemplate.query(
                """
                SELECT ds.source_id,
                       ds.name,
                       ds.source_type,
                       ds.trust_level,
                       ds.status,
                       rjp.raw_posting_id,
                       rjp.external_id,
                       rjp.source_url
                FROM job_version_sources jvs
                JOIN raw_job_postings rjp
                  ON rjp.workspace_id = jvs.workspace_id
                 AND rjp.raw_posting_id = jvs.raw_posting_id
                JOIN data_sources ds
                  ON ds.workspace_id = rjp.workspace_id
                 AND ds.source_id = rjp.source_id
                WHERE jvs.workspace_id = ? AND jvs.job_version_id = ?
                """,
                (rs, idx) -> new JobDtos.JobSource(
                        rs.getString("source_id"),
                        rs.getString("name"),
                        rs.getString("source_type"),
                        rs.getString("trust_level"),
                        rs.getString("status"),
                        rs.getString("raw_posting_id"),
                        rs.getString("external_id"),
                        rs.getString("source_url")
                ),
                workspaceId,
                jobVersionId
        );

        JobDtos.JobDetail detail = new JobDtos.JobDetail(
                (String) row.get("job_id"),
                (String) row.get("job_number"),
                (String) row.get("note"),
                jobVersionId,
                (String) row.get("job_name"),
                (String) row.get("normalized_name"),
                (String) row.get("field"),
                (String) row.get("field_name"),
                (String) row.get("level"),
                (String) row.get("status"),
                version,
                (String) row.get("definition"),
                (java.math.BigDecimal) row.get("confidence"),
                (String) row.get("review_status"),
                (String) row.get("change_reason"),
                responsibilities,
                scenarios,
                sources,
                requiredSkills,
                preferredSkills,
                toInstant(row.get("created_at")),
                toInstant(row.get("published_at")),
                toInstant(row.get("updated_at"))
        );

        cacheService.put(
                CacheKeys.jobDetail(workspaceId, jobId, version),
                detail,
                Duration.ofSeconds(Math.max(30L, properties.redis().defaultTtlSeconds()))
        );
        cacheService.recordInBloomFilter(CacheKeys.jobBloomFilter(workspaceId), jobId);
        return Optional.of(detail);
    }

    private static Instant toInstant(Object raw) {
        if (raw == null) {
            return null;
        }
        if (raw instanceof Timestamp ts) {
            return ts.toInstant();
        }
        if (raw instanceof java.time.LocalDateTime ldt) {
            return ldt.toInstant(java.time.ZoneOffset.UTC);
        }
        if (raw instanceof Instant instant) {
            return instant;
        }
        return Instant.parse(raw.toString());
    }
}

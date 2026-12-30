package com.artifex.domain.resumes;

import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiException;
import com.artifex.common.api.PageResult;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.outbox.OutboxPublisher;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

@Service
public class ResumeControlService {

    private final JdbcTemplate jdbcTemplate;
    private final ObjectMapper objectMapper;
    private final OutboxPublisher outboxPublisher;

    public ResumeControlService(
            JdbcTemplate jdbcTemplate,
            ObjectMapper objectMapper,
            OutboxPublisher outboxPublisher
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
        this.outboxPublisher = outboxPublisher;
    }

    public PageResult<Map<String, Object>> listResumes(
            int page,
            int pageSize,
            String status,
            String keyword,
            boolean archived
    ) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();

        StringBuilder where = new StringBuilder(" WHERE r.workspace_id = ? ");
        List<Object> params = new ArrayList<>(List.of(workspaceId));
        if (archived) {
            where.append(" AND r.deleted_at IS NOT NULL ");
        } else {
            where.append(" AND r.deleted_at IS NULL ");
        }
        if (keyword != null && !keyword.isBlank()) {
            where.append(" AND LOWER(r.original_file_name) LIKE ? ");
            params.add("%" + keyword.trim().toLowerCase() + "%");
        }
        if (status != null && !status.isBlank()) {
            where.append(" AND latest.status = ? ");
            params.add(status.trim());
        }

        String fromSql = """
                FROM resumes r
                LEFT JOIN (
                    SELECT rpr.*
                    FROM resume_parse_runs rpr
                    INNER JOIN (
                        SELECT resume_id, MAX(run_no) AS max_run_no
                        FROM resume_parse_runs
                        WHERE workspace_id = ?
                        GROUP BY resume_id
                    ) m ON m.resume_id = rpr.resume_id AND m.max_run_no = rpr.run_no
                    WHERE rpr.workspace_id = ?
                ) latest ON latest.resume_id = r.resume_id
                """;
        List<Object> fullParams = new ArrayList<>();
        fullParams.add(workspaceId);
        fullParams.add(workspaceId);
        fullParams.addAll(params);

        Long totalObj = jdbcTemplate.queryForObject("SELECT COUNT(*) " + fromSql + where, Long.class, fullParams.toArray());
        long total = totalObj == null ? 0L : totalObj;
        if (total == 0L) {
            return PageResult.of(List.of(), page, pageSize, 0L);
        }

        List<Object> pageParams = new ArrayList<>(fullParams);
        pageParams.add(pageSize);
        pageParams.add((page - 1) * pageSize);

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT r.resume_id, r.original_file_name, r.detected_content_type, r.file_size,
                       r.workflow_disposition, r.deleted_at, r.created_at, r.updated_at,
                       latest.parse_run_id, latest.run_no, latest.status AS parse_status,
                       latest.stage, latest.progress, latest.overall_confidence,
                       latest.error_code, latest.error_message, latest.finished_at
                """ + fromSql + where + " ORDER BY r.created_at DESC, r.resume_id ASC LIMIT ? OFFSET ? ",
                pageParams.toArray()
        );
        return PageResult.of(rows, page, pageSize, total);
    }

    public Map<String, Object> getResume(String resumeId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Map<String, Object> resume = requireResumeRow(workspaceId, resumeId);
        List<Map<String, Object>> runs = jdbcTemplate.queryForList(
                """
                SELECT parse_run_id, run_no, status, stage, progress, completed_stages,
                       model_name, parser_version, prompt_version, schema_version,
                       parsed_result, overall_confidence, warnings,
                       error_code, error_message, started_at, finished_at, created_at, updated_at
                FROM resume_parse_runs
                WHERE workspace_id = ? AND resume_id = ?
                ORDER BY run_no DESC
                LIMIT 1
                """,
                workspaceId,
                resumeId
        );
        Map<String, Object> out = new LinkedHashMap<>(resume);
        if (!runs.isEmpty()) {
            Map<String, Object> latest = formatRunRow(runs.getFirst());
            out.put("latest_run", latest);
            out.put("parse_run_id", latest.get("parse_run_id"));
            out.put("run_no", latest.get("run_no"));
            out.put("status", latest.get("status"));
            out.put("parsed_result", latest.get("parsed_result"));
            out.put("overall_confidence", latest.get("overall_confidence"));
        } else {
            out.put("latest_run", null);
            out.put("status", "pending");
        }
        return out;
    }

    public Map<String, Object> getParseProgress(String resumeId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        requireResumeRow(workspaceId, resumeId);
        List<Map<String, Object>> runs = jdbcTemplate.queryForList(
                """
                SELECT parse_run_id, run_no, status, stage, progress, completed_stages,
                       stage_updated_at, state_version, attempt_count,
                       error_code, error_message, started_at, finished_at
                FROM resume_parse_runs
                WHERE workspace_id = ? AND resume_id = ?
                ORDER BY run_no DESC
                LIMIT 1
                """,
                workspaceId,
                resumeId
        );
        if (runs.isEmpty()) {
            return Map.of(
                    "resume_id", resumeId,
                    "status", "pending",
                    "stage", "queued",
                    "progress", 0.0,
                    "completed_stages", List.of()
            );
        }
        Map<String, Object> run = formatRunRow(runs.getFirst());
        run.put("resume_id", resumeId);
        return run;
    }

    public List<Map<String, Object>> listVersions(String resumeId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        requireResumeRow(workspaceId, resumeId);
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT parse_run_id, run_no, status, stage, progress, `trigger` AS run_trigger,
                       model_name, overall_confidence, change_reason,
                       error_code, error_message, started_at, finished_at, created_at
                FROM resume_parse_runs
                WHERE workspace_id = ? AND resume_id = ?
                ORDER BY run_no DESC
                """,
                workspaceId,
                resumeId
        );
        return rows.stream().map(this::formatRunRow).toList();
    }

    public Map<String, Object> getVersion(String resumeId, int runNo) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        requireResumeRow(workspaceId, resumeId);
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT parse_run_id, resume_id, run_no, status, stage, progress, completed_stages,
                       model_name, parser_version, prompt_version, schema_version,
                       parsed_result, overall_confidence, warnings, change_reason,
                       error_code, error_message, started_at, finished_at, created_at, updated_at
                FROM resume_parse_runs
                WHERE workspace_id = ? AND resume_id = ? AND run_no = ?
                LIMIT 1
                """,
                workspaceId,
                resumeId,
                runNo
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "RESUME_VERSION_NOT_FOUND", "简历解析版本不存在");
        }
        return formatRunRow(rows.getFirst());
    }

    @Transactional
    public Map<String, Object> cancelParse(String resumeId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        requireResumeRow(workspaceId, resumeId);
        int updated = jdbcTemplate.update(
                """
                UPDATE resume_parse_runs
                SET status = 'cancelled',
                    locked_by = NULL,
                    locked_until = NULL,
                    finished_at = NOW(),
                    updated_at = NOW()
                WHERE workspace_id = ? AND resume_id = ? AND status IN ('pending', 'running')
                """,
                workspaceId,
                resumeId
        );
        if (updated == 0) {
            throw new ApiException(HttpStatus.CONFLICT, "RESUME_NOT_CANCELLABLE", "当前没有可取消的解析任务");
        }
        outboxPublisher.publishTask(
                workspaceId,
                "resume.cancelled",
                "resume",
                resumeId,
                Map.of("resume_id", resumeId)
        );
        return Map.of("resume_id", resumeId, "status", "cancelled", "workflow_disposition", "active");
    }

    @Transactional
    public Map<String, Object> ignoreParse(String resumeId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        requireResumeRow(workspaceId, resumeId);
        jdbcTemplate.update(
                "UPDATE resumes SET workflow_disposition = 'ignored', updated_at = NOW() WHERE workspace_id = ? AND resume_id = ?",
                workspaceId,
                resumeId
        );
        return Map.of("resume_id", resumeId, "workflow_disposition", "ignored");
    }

    @Transactional
    public Map<String, Object> markManualEntry(String resumeId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        requireResumeRow(workspaceId, resumeId);
        jdbcTemplate.update(
                "UPDATE resumes SET workflow_disposition = 'manual_entry', updated_at = NOW() WHERE workspace_id = ? AND resume_id = ?",
                workspaceId,
                resumeId
        );
        return Map.of("resume_id", resumeId, "workflow_disposition", "manual_entry");
    }

    @Transactional
    public Map<String, Object> retryParse(String resumeId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        requireResumeRow(workspaceId, resumeId);
        List<Map<String, Object>> latestList = jdbcTemplate.queryForList(
                """
                SELECT parse_run_id, run_no, status, skill_review_mode, target_job_id,
                       normalize_skills, hallucination_guard, request_variant,
                       source_object_key, source_file_name, source_content_type,
                       source_file_sha256, source_file_size, model_name,
                       parser_version, prompt_version, schema_version, extractor_version,
                       extraction_fingerprint, manual_retry_count
                FROM resume_parse_runs
                WHERE workspace_id = ? AND resume_id = ?
                ORDER BY run_no DESC
                LIMIT 1
                """,
                workspaceId,
                resumeId
        );
        if (latestList.isEmpty()) {
            throw new ApiException(HttpStatus.CONFLICT, "RESUME_NOT_RETRYABLE", "没有可重试的解析记录");
        }
        Map<String, Object> prev = latestList.getFirst();
        String prevStatus = String.valueOf(prev.get("status"));
        if ("pending".equals(prevStatus) || "running".equals(prevStatus)) {
            throw new ApiException(HttpStatus.CONFLICT, "RESUME_PARSE_IN_PROGRESS", "当前简历已有正在进行的解析任务");
        }
        String newRunId = "rpr_" + UUID.randomUUID().toString().replace("-", "");
        int nextRunNo = ((Number) prev.get("run_no")).intValue() + 1;
        int nextManualRetries = ((Number) prev.get("manual_retry_count")).intValue() + 1;

        jdbcTemplate.update(
                """
                INSERT INTO resume_parse_runs (
                    parse_run_id, workspace_id, resume_id, run_no, status, attempt_count,
                    stage, progress, completed_stages, stage_updated_at, state_version,
                    skill_review_mode, target_job_id, normalize_skills, hallucination_guard,
                    request_variant, `trigger`, manual_retry_count, parent_parse_run_id,
                    source_object_key, source_file_name, source_content_type,
                    source_file_sha256, source_file_size, model_name,
                    parser_version, prompt_version, schema_version, extractor_version,
                    extraction_fingerprint, warnings, created_at, updated_at
                ) VALUES (
                    ?, ?, ?, ?, 'pending', 0,
                    'queued', 0, CAST('[]' AS JSON), NOW(), 0,
                    ?, ?, ?, ?,
                    ?, 'retry', ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, CAST('[]' AS JSON), NOW(), NOW()
                )
                """,
                newRunId, workspaceId, resumeId, nextRunNo,
                prev.get("skill_review_mode"), prev.get("target_job_id"),
                prev.get("normalize_skills"), prev.get("hallucination_guard"),
                prev.get("request_variant"), nextManualRetries, prev.get("parse_run_id"),
                prev.get("source_object_key"), prev.get("source_file_name"), prev.get("source_content_type"),
                prev.get("source_file_sha256"), prev.get("source_file_size"), prev.get("model_name"),
                prev.get("parser_version"), prev.get("prompt_version"), prev.get("schema_version"),
                prev.get("extractor_version"), prev.get("extraction_fingerprint")
        );
        jdbcTemplate.update(
                "UPDATE resumes SET workflow_disposition = 'active', updated_at = NOW() WHERE workspace_id = ? AND resume_id = ?",
                workspaceId, resumeId
        );
        outboxPublisher.publishTask(
                workspaceId,
                "resume.retry_requested",
                "resume",
                resumeId,
                Map.of("resume_id", resumeId, "parse_run_id", newRunId, "run_no", nextRunNo)
        );
        return Map.of(
                "resume_id", resumeId,
                "parse_run_id", newRunId,
                "run_no", nextRunNo,
                "status", "pending",
                "workflow_disposition", "active"
        );
    }

    @Transactional
    public Map<String, Object> archiveResume(String resumeId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        requireResumeRow(workspaceId, resumeId);
        jdbcTemplate.update(
                "UPDATE resumes SET deleted_at = NOW(), workflow_disposition = 'archived', updated_at = NOW() WHERE workspace_id = ? AND resume_id = ?",
                workspaceId,
                resumeId
        );
        return Map.of("resource_type", "resume", "resource_id", resumeId, "status", "archived");
    }

    @Transactional
    public Map<String, Object> unarchiveResume(String resumeId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        requireResumeRow(workspaceId, resumeId);
        jdbcTemplate.update(
                "UPDATE resumes SET deleted_at = NULL, workflow_disposition = 'active', updated_at = NOW() WHERE workspace_id = ? AND resume_id = ?",
                workspaceId,
                resumeId
        );
        return Map.of("resource_type", "resume", "resource_id", resumeId, "status", "active");
    }

    /**
     * Hard-deletes the resume and enqueues all owned object keys into resume_file_deletions
     * inside the same MySQL transaction so Python ResumeWorker cleans up files safely post-commit.
     */
    @Transactional
    public void deleteResume(String resumeId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Map<String, Object> resume = requireResumeRow(workspaceId, resumeId);

        Set<String> objectKeys = new LinkedHashSet<>();
        if (resume.get("object_key") != null && !String.valueOf(resume.get("object_key")).isBlank()) {
            objectKeys.add(String.valueOf(resume.get("object_key")));
        }
        List<String> runKeys = jdbcTemplate.queryForList(
                "SELECT DISTINCT source_object_key FROM resume_parse_runs WHERE workspace_id = ? AND resume_id = ?",
                String.class,
                workspaceId,
                resumeId
        );
        for (String k : runKeys) {
            if (k != null && !k.isBlank()) objectKeys.add(k);
        }

        for (String key : objectKeys) {
            jdbcTemplate.update(
                    """
                    INSERT INTO resume_file_deletions (
                        deletion_id, workspace_id, resume_id, object_key, due_at, attempts
                    ) VALUES (?, ?, ?, ?, NOW(), 0)
                    """,
                    "rdel_" + UUID.randomUUID().toString().replace("-", ""),
                    workspaceId,
                    resumeId,
                    key
            );
        }

        jdbcTemplate.update(
                "DELETE FROM resumes WHERE workspace_id = ? AND resume_id = ?",
                workspaceId,
                resumeId
        );
        outboxPublisher.publishTask(
                workspaceId,
                "resume.file_cleanup_requested",
                "resume",
                resumeId,
                Map.of("resume_id", resumeId, "object_key_count", objectKeys.size())
        );
    }

    // -------------------------------------------------------------------------
    // Resume Workbench Read Views
    // -------------------------------------------------------------------------

    public Map<String, Object> getWorkbenchTodayStats() {
        WorkspacePermissions.require(WorkspacePermissions.DATA_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Instant startOfToday = LocalDate.now(ZoneOffset.UTC).atStartOfDay().toInstant(ZoneOffset.UTC);

        Long uploadedToday = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM resumes WHERE workspace_id = ? AND deleted_at IS NULL AND created_at >= ?",
                Long.class, workspaceId, java.sql.Timestamp.from(startOfToday)
        );
        Long totalActive = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM resumes WHERE workspace_id = ? AND deleted_at IS NULL",
                Long.class, workspaceId
        );
        Map<String, Object> runCounts = jdbcTemplate.queryForMap(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN status IN ('pending', 'running') THEN 1 ELSE 0 END), 0) AS in_progress,
                    COALESCE(SUM(CASE WHEN status = 'succeeded' THEN 1 ELSE 0 END), 0) AS succeeded,
                    COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed
                FROM resume_parse_runs
                WHERE workspace_id = ? AND created_at >= ?
                """,
                workspaceId, java.sql.Timestamp.from(startOfToday)
        );
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("date", LocalDate.now(ZoneOffset.UTC).toString());
        out.put("uploaded_today", uploadedToday == null ? 0L : uploadedToday);
        out.put("total_resumes", totalActive == null ? 0L : totalActive);
        out.put("in_progress_count", toLong(runCounts.get("in_progress")));
        out.put("succeeded_today", toLong(runCounts.get("succeeded")));
        out.put("failed_today", toLong(runCounts.get("failed")));
        return out;
    }

    public PageResult<Map<String, Object>> getWorkbenchQueue(int page, int pageSize, String status) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        StringBuilder where = new StringBuilder(" WHERE r.workspace_id = ? AND r.deleted_at IS NULL ");
        List<Object> params = new ArrayList<>(List.of(workspaceId));
        if (status != null && !status.isBlank()) {
            where.append(" AND rpr.status = ? ");
            params.add(status.trim());
        }
        String from = """
                FROM resume_parse_runs rpr
                JOIN resumes r ON r.workspace_id = rpr.workspace_id AND r.resume_id = rpr.resume_id
                """;
        Long totalObj = jdbcTemplate.queryForObject("SELECT COUNT(*) " + from + where, Long.class, params.toArray());
        long total = totalObj == null ? 0L : totalObj;
        if (total == 0L) {
            return PageResult.of(List.of(), page, pageSize, 0L);
        }
        List<Object> pageParams = new ArrayList<>(params);
        pageParams.add(pageSize);
        pageParams.add((page - 1) * pageSize);
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT rpr.parse_run_id, rpr.resume_id, r.original_file_name, rpr.run_no,
                       rpr.status, rpr.stage, rpr.progress, rpr.error_code, rpr.error_message,
                       r.workflow_disposition, rpr.created_at, rpr.updated_at
                """ + from + where + " ORDER BY rpr.created_at DESC LIMIT ? OFFSET ? ",
                pageParams.toArray()
        );
        return PageResult.of(rows, page, pageSize, total);
    }

    public PageResult<Map<String, Object>> listWorkbenchTalents(int page, int pageSize, String keyword) {
        return listResumes(page, pageSize, "succeeded", keyword, false);
    }

    public Map<String, Object> getWorkbenchTalent(String talentId) {
        return getResume(talentId);
    }

    // -------------------------------------------------------------------------
    // Resume Skills Archive / Unarchive
    // -------------------------------------------------------------------------

    @Transactional
    public Map<String, Object> archiveResumeSkill(String resumeSkillId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        int updated = jdbcTemplate.update(
                "UPDATE resume_skills SET is_active = 0, updated_at = NOW() WHERE workspace_id = ? AND resume_skill_id = ?",
                workspaceId, resumeSkillId
        );
        if (updated == 0) {
            throw new ApiException(HttpStatus.NOT_FOUND, "RESUME_SKILL_NOT_FOUND", "简历技能不存在");
        }
        return Map.of("resource_type", "resume_skill", "resource_id", resumeSkillId, "status", "archived");
    }

    @Transactional
    public Map<String, Object> unarchiveResumeSkill(String resumeSkillId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT resume_skill_id, is_active, merged_into_skill_id FROM resume_skills WHERE workspace_id = ? AND resume_skill_id = ? LIMIT 1",
                workspaceId, resumeSkillId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "RESUME_SKILL_NOT_FOUND", "简历技能不存在");
        }
        Map<String, Object> row = rows.getFirst();
        if (row.get("merged_into_skill_id") != null) {
            throw new ApiException(HttpStatus.CONFLICT, "RESUME_SKILL_INVALID_TRANSITION", "已合并的简历技能无法恢复");
        }
        jdbcTemplate.update(
                "UPDATE resume_skills SET is_active = 1, updated_at = NOW() WHERE workspace_id = ? AND resume_skill_id = ?",
                workspaceId, resumeSkillId
        );
        return Map.of("resource_type", "resume_skill", "resource_id", resumeSkillId, "status", "active");
    }

    // -------------------------------------------------------------------------
    // Helpers
    // -------------------------------------------------------------------------

    private Map<String, Object> requireResumeRow(String workspaceId, String resumeId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT resume_id, original_file_name, declared_content_type, detected_content_type,
                       file_size, file_sha256, object_key, workflow_disposition, deleted_at,
                       created_at, updated_at
                FROM resumes
                WHERE workspace_id = ? AND resume_id = ?
                LIMIT 1
                """,
                workspaceId,
                resumeId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "RESUME_NOT_FOUND", "简历不存在");
        }
        return rows.getFirst();
    }

    private Map<String, Object> formatRunRow(Map<String, Object> row) {
        Map<String, Object> out = new LinkedHashMap<>(row);
        if (row.containsKey("progress") && row.get("progress") instanceof BigDecimal bd) {
            out.put("progress", bd.doubleValue());
        }
        if (row.containsKey("completed_stages")) {
            out.put("completed_stages", parseJsonValue(row.get("completed_stages"), List.of()));
        }
        if (row.containsKey("warnings")) {
            out.put("warnings", parseJsonValue(row.get("warnings"), List.of()));
        }
        if (row.containsKey("parsed_result")) {
            out.put("parsed_result", parseJsonValue(row.get("parsed_result"), null));
        }
        return out;
    }

    private Object parseJsonValue(Object raw, Object fallback) {
        if (raw == null) return fallback;
        if (raw instanceof String s && !s.isBlank()) {
            try {
                return objectMapper.readValue(s, new TypeReference<>() {});
            } catch (Exception ignored) {
                return fallback;
            }
        }
        return raw;
    }

    private static long toLong(Object val) {
        return val instanceof Number n ? n.longValue() : 0L;
    }
}

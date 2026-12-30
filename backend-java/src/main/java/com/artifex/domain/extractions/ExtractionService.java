package com.artifex.domain.extractions;

import com.artifex.auth.SessionAuthFilter;
import com.artifex.auth.SessionPrincipal;
import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiException;
import com.artifex.common.api.PageResult;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.outbox.OutboxPublisher;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

@Service
public class ExtractionService {

    private static final Pattern IF_MATCH_PATTERN = Pattern.compile(
            "^(?:(?<bare>0|[1-9][0-9]*)|(?:W/)?\"(?<quoted>0|[1-9][0-9]*)\")$"
    );

    private final JdbcTemplate jdbcTemplate;
    private final ArtifexCacheService cacheService;
    private final OutboxPublisher outboxPublisher;
    private final ObjectMapper objectMapper;

    public ExtractionService(
            JdbcTemplate jdbcTemplate,
            ArtifexCacheService cacheService,
            OutboxPublisher outboxPublisher,
            ObjectMapper objectMapper
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.cacheService = cacheService;
        this.outboxPublisher = outboxPublisher;
        this.objectMapper = objectMapper;
    }

    public record RevisionMutationOutcome(
            boolean changed,
            Map<String, Object> current,
            Map<String, Object> revision,
            int currentRevisionNo
    ) {}

    // -------------------------------------------------------------------------
    // Extraction Runs (/api/v1/extraction-runs)
    // -------------------------------------------------------------------------

    public PageResult<Map<String, Object>> listRuns(int page, int pageSize, String status, String keyword) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();

        StringBuilder where = new StringBuilder(" WHERE er.workspace_id = ? AND er.deleted_at IS NULL ");
        List<Object> params = new ArrayList<>(List.of(workspaceId));
        if (status != null && !status.isBlank()) {
            where.append(" AND er.status = ? ");
            params.add(status.trim());
        }
        if (keyword != null && !keyword.isBlank()) {
            String pattern = "%" + keyword.trim().toLowerCase() + "%";
            where.append(" AND (LOWER(er.extraction_id) LIKE ? OR LOWER(er.model_name) LIKE ? OR LOWER(COALESCE(rjp.title, '')) LIKE ?) ");
            params.add(pattern);
            params.add(pattern);
            params.add(pattern);
        }

        String fromSql = """
                FROM extraction_runs er
                LEFT JOIN raw_job_postings rjp
                  ON rjp.workspace_id = er.workspace_id
                 AND rjp.raw_posting_id = er.raw_posting_id
                """;
        Long totalObj = jdbcTemplate.queryForObject("SELECT COUNT(*) " + fromSql + where, Long.class, params.toArray());
        long total = totalObj == null ? 0L : totalObj;
        if (total == 0L) {
            return PageResult.of(List.of(), page, pageSize, 0L);
        }

        List<Object> pageParams = new ArrayList<>(params);
        pageParams.add(pageSize);
        pageParams.add((page - 1) * pageSize);

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT er.extraction_id, er.raw_posting_id, er.cleaned_posting_id, er.job_version_id,
                       rjp.title AS posting_title, rjp.company,
                       er.model_name, er.prompt_version, er.schema_version, er.status,
                       er.input_tokens, er.output_tokens, er.latency_ms, er.error_message,
                       er.created_at, er.finished_at
                """ + fromSql + where + " ORDER BY er.created_at DESC, er.extraction_id ASC LIMIT ? OFFSET ? ",
                pageParams.toArray()
        );
        return PageResult.of(rows, page, pageSize, total);
    }

    @Transactional
    public Map<String, Object> clearRuns() {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Instant deletedAt = Instant.now();
        int deletedCount = jdbcTemplate.update(
                "UPDATE extraction_runs SET deleted_at = ? WHERE workspace_id = ? AND deleted_at IS NULL",
                Timestamp.from(deletedAt),
                workspaceId
        );
        return Map.of("deleted_count", deletedCount, "deleted_at", deletedAt);
    }

    // -------------------------------------------------------------------------
    // Job Extraction Revisions (/api/v1/jobs/{jobId}/extraction)
    // -------------------------------------------------------------------------

    public Map<String, Object> getCurrentExtraction(String jobId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Map<String, Object> rev = loadLatestRevisionRow(workspaceId, jobId);
        if (rev == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "EXTRACTION_NOT_FOUND", "当前抽取结果不存在");
        }
        return formatRevisionData(rev, true);
    }

    public Map<String, Object> getCurrentExtractionEvidence(String jobId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Map<String, Object> rev = loadLatestRevisionRow(workspaceId, jobId);
        if (rev == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "EXTRACTION_NOT_FOUND", "当前抽取结果不存在");
        }
        List<Map<String, Object>> evRows = jdbcTemplate.queryForList(
                """
                SELECT jvs.requirement_type, s.name AS skill_name,
                       e.evidence_id, e.segment_id, e.text_span, e.source_text
                FROM jobs j
                JOIN job_versions jv
                  ON jv.workspace_id = j.workspace_id
                 AND jv.job_id = j.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                JOIN job_version_skills jvs
                  ON jvs.workspace_id = jv.workspace_id
                 AND jvs.job_version_id = jv.job_version_id
                JOIN skills s
                  ON s.workspace_id = jvs.workspace_id
                 AND s.skill_id = jvs.skill_id
                LEFT JOIN job_skill_evidences jse
                  ON jse.workspace_id = jvs.workspace_id
                 AND jse.job_version_skill_id = jvs.job_version_skill_id
                LEFT JOIN evidences e
                  ON e.workspace_id = jse.workspace_id
                 AND e.evidence_id = jse.evidence_id
                WHERE j.workspace_id = ? AND j.job_id = ?
                ORDER BY s.name ASC
                """,
                workspaceId,
                jobId
        );
        Map<String, Map<String, Object>> claimsBySkill = new LinkedHashMap<>();
        for (Map<String, Object> r : evRows) {
            String key = r.get("requirement_type") + ":" + r.get("skill_name");
            Map<String, Object> claim = claimsBySkill.computeIfAbsent(key, k -> {
                Map<String, Object> c = new LinkedHashMap<>();
                c.put("claim_type", "skill");
                c.put("text", r.get("skill_name"));
                c.put("requirement_type", r.get("requirement_type"));
                c.put("evidence", new ArrayList<Map<String, Object>>());
                return c;
            });
            if (r.get("evidence_id") != null) {
                @SuppressWarnings("unchecked")
                List<Map<String, Object>> list = (List<Map<String, Object>>) claim.get("evidence");
                Map<String, Object> ev = new LinkedHashMap<>();
                ev.put("evidence_id", r.get("evidence_id"));
                ev.put("segment_id", r.get("segment_id"));
                ev.put("text_span", r.get("text_span"));
                ev.put("source_text", r.get("source_text"));
                list.add(ev);
            }
        }
        return Map.of("claims", new ArrayList<>(claimsBySkill.values()));
    }

    public PageResult<Map<String, Object>> listRevisions(String jobId, int page, int pageSize) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Long totalObj = jdbcTemplate.queryForObject(
                """
                SELECT COUNT(*)
                FROM extraction_revisions
                WHERE workspace_id = ? AND resource_type = 'job' AND resource_id = ?
                """,
                Long.class,
                workspaceId,
                jobId
        );
        long total = totalObj == null ? 0L : totalObj;
        if (total == 0L) {
            throw new ApiException(HttpStatus.NOT_FOUND, "EXTRACTION_NOT_FOUND", "抽取历史不存在");
        }
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT revision_id, job_id, revision_no, parent_revision_id, restored_from_revision_id,
                       source, run_id, created_by, created_at, change_reason,
                       payload_digest, schema_version, normalizer_version, diff_version,
                       source_revision_id, source_content_digest, diff_from_parent, diff_summary
                FROM extraction_revisions
                WHERE workspace_id = ? AND resource_type = 'job' AND resource_id = ?
                ORDER BY revision_no DESC
                LIMIT ? OFFSET ?
                """,
                workspaceId,
                jobId,
                pageSize,
                (page - 1) * pageSize
        );
        List<Map<String, Object>> items = rows.stream().map(r -> formatRevisionData(r, false)).toList();
        return PageResult.of(items, page, pageSize, total);
    }

    public Map<String, Object> getRevision(String jobId, int revisionNo) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT revision_id, job_id, revision_no, parent_revision_id, restored_from_revision_id,
                       source, run_id, created_by, created_at, change_reason,
                       payload, payload_digest, schema_version, normalizer_version, diff_version,
                       source_revision_id, source_content_digest, diff_from_parent, diff_summary
                FROM extraction_revisions
                WHERE workspace_id = ? AND resource_type = 'job' AND resource_id = ? AND revision_no = ?
                LIMIT 1
                """,
                workspaceId,
                jobId,
                revisionNo
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "EXTRACTION_REVISION_NOT_FOUND", "抽取版本不存在");
        }
        return formatRevisionData(rows.getFirst(), true);
    }

    @Transactional
    public RevisionMutationOutcome updateCurrentExtraction(
            String jobId,
            Map<String, Object> payload,
            String reason,
            String idempotencyKey,
            String ifMatchHeader
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        int expectedRevisionNo = requireIfMatch(ifMatchHeader, "人工修改必须提供 If-Match 当前版本号");
        if (payload == null || payload.isEmpty()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "EXTRACTION_VALIDATION_FAILED", "payload 不能为空");
        }
        return applyRevisionMutation(jobId, payload, reason, idempotencyKey, expectedRevisionNo, null);
    }

    @Transactional
    public RevisionMutationOutcome restoreRevision(
            String jobId,
            int targetRevisionNo,
            String reason,
            String idempotencyKey,
            String ifMatchHeader
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        int expectedRevisionNo = requireIfMatch(ifMatchHeader, "恢复抽取版本必须提供 If-Match 当前版本号");
        String workspaceId = WorkspaceContext.requireWorkspaceId();

        List<Map<String, Object>> targetRows = jdbcTemplate.queryForList(
                """
                SELECT revision_id, payload, source_content_digest
                FROM extraction_revisions
                WHERE workspace_id = ? AND resource_type = 'job' AND resource_id = ? AND revision_no = ?
                LIMIT 1
                """,
                workspaceId,
                jobId,
                targetRevisionNo
        );
        if (targetRows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "EXTRACTION_REVISION_NOT_FOUND", "目标抽取版本不存在");
        }
        Map<String, Object> target = targetRows.getFirst();
        Map<String, Object> current = loadLatestRevisionRow(workspaceId, jobId);
        if (current == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "EXTRACTION_NOT_FOUND", "当前抽取结果不存在");
        }
        Object currDigest = current.get("source_content_digest");
        Object targetDigest = target.get("source_content_digest");
        if (currDigest != null && targetDigest != null && !currDigest.equals(targetDigest)) {
            throw new ApiException(HttpStatus.CONFLICT, "EXTRACTION_SOURCE_CHANGED", "原始岗位内容已经变化，不能直接恢复旧抽取结果");
        }
        Map<String, Object> targetPayload = parseJsonMap(target.get("payload"));
        return applyRevisionMutation(
                jobId,
                targetPayload,
                reason == null ? "恢复至版本 #" + targetRevisionNo : reason,
                idempotencyKey,
                expectedRevisionNo,
                String.valueOf(target.get("revision_id"))
        );
    }

    // -------------------------------------------------------------------------
    // Helpers
    // -------------------------------------------------------------------------

    private RevisionMutationOutcome applyRevisionMutation(
            String jobId,
            Map<String, Object> newPayload,
            String reason,
            String idempotencyKey,
            int expectedRevisionNo,
            String restoredFromRevisionId
    ) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        if (idempotencyKey == null || idempotencyKey.isBlank()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "必须提供 Idempotency-Key");
        }
        String payloadJson = toJson(newPayload);
        String payloadDigest = SessionAuthFilter.sha256Hex(payloadJson);
        String requestDigest = SessionAuthFilter.sha256Hex(
                expectedRevisionNo + "|" + payloadDigest + "|" + (restoredFromRevisionId == null ? "" : restoredFromRevisionId)
        );

        // Idempotency check
        List<Map<String, Object>> idemRows = jdbcTemplate.queryForList(
                """
                SELECT request_digest, changed, response
                FROM extraction_revision_idempotency
                WHERE workspace_id = ? AND job_id = ? AND idempotency_key = ?
                LIMIT 1
                """,
                workspaceId,
                jobId,
                idempotencyKey.trim()
        );
        if (!idemRows.isEmpty()) {
            Map<String, Object> prev = idemRows.getFirst();
            if (!requestDigest.equals(prev.get("request_digest"))) {
                throw new ApiException(HttpStatus.CONFLICT, "EXTRACTION_IDEMPOTENCY_CONFLICT", "Idempotency-Key 已被不同修改内容使用");
            }
            Map<String, Object> stored = parseJsonMap(prev.get("response"));
            @SuppressWarnings("unchecked")
            Map<String, Object> cur = (Map<String, Object>) stored.get("current");
            @SuppressWarnings("unchecked")
            Map<String, Object> rev = (Map<String, Object>) stored.get("revision");
            int curNo = cur != null && cur.get("revision_no") instanceof Number n ? n.intValue() : expectedRevisionNo;
            return new RevisionMutationOutcome(toBool(prev.get("changed")), cur, rev, curNo);
        }

        Map<String, Object> current = loadLatestRevisionRow(workspaceId, jobId);
        if (current == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "EXTRACTION_NOT_FOUND", "当前抽取结果不存在");
        }
        int currentNo = ((Number) current.get("revision_no")).intValue();
        if (currentNo != expectedRevisionNo) {
            throw new ApiException(
                    HttpStatus.CONFLICT,
                    "EXTRACTION_REVISION_CONFLICT",
                    "期望版本号 " + expectedRevisionNo + "，当前实际版本号 " + currentNo
            );
        }

        // No-op if payload digest unchanged
        if (payloadDigest.equals(current.get("payload_digest"))) {
            Map<String, Object> currentData = formatRevisionData(current, true);
            Map<String, Object> respMap = new LinkedHashMap<>();
            respMap.put("changed", false);
            respMap.put("current", currentData);
            respMap.put("revision", null);
            saveIdempotency(workspaceId, jobId, idempotencyKey.trim(), requestDigest, null, false, respMap);
            return new RevisionMutationOutcome(false, currentData, null, currentNo);
        }

        int nextNo = currentNo + 1;
        String newRevisionId = "erev_" + UUID.randomUUID().toString().replace("-", "");
        SessionPrincipal principal = WorkspaceContext.getPrincipal();
        String actorId = principal == null ? "system" : principal.actorId();
        String source = restoredFromRevisionId != null ? "restore" : "human";
        String diffSummary = restoredFromRevisionId != null
                ? "从历史版本恢复"
                : (reason == null || reason.isBlank() ? "人工修订抽取结果" : reason.trim());

        // Insert new revision with quality_status='pending' so Python JobQualityScoringWorker picks it up
        jdbcTemplate.update(
                """
                INSERT INTO extraction_revisions (
                    revision_id, workspace_id, job_id, resource_type, resource_id, revision_no,
                    parent_revision_id, restored_from_revision_id, source, created_by, created_at,
                    change_reason, payload, payload_digest, schema_version, normalizer_version,
                    diff_version, source_revision_id, source_content_digest, diff_from_parent,
                    diff_summary, quality_status, quality_owner, quality_due_at, quality_attempt,
                    quality_retries, quality_error
                ) VALUES (
                    ?, ?, ?, 'job', ?, ?,
                    ?, ?, ?, ?, NOW(),
                    ?, CAST(? AS JSON), ?, ?, ?,
                    ?, ?, ?, CAST('{}' AS JSON),
                    ?, 'pending', NULL, NULL, 0,
                    0, NULL
                )
                """,
                newRevisionId,
                workspaceId,
                jobId,
                jobId,
                nextNo,
                current.get("revision_id"),
                restoredFromRevisionId,
                source,
                actorId,
                reason,
                payloadJson,
                payloadDigest,
                current.get("schema_version") == null ? "v1" : current.get("schema_version"),
                current.get("normalizer_version") == null ? "v1" : current.get("normalizer_version"),
                current.get("diff_version") == null ? "v1" : current.get("diff_version"),
                current.get("source_revision_id"),
                current.get("source_content_digest"),
                diffSummary
        );

        jdbcTemplate.update(
                """
                UPDATE jobs
                SET current_extraction_revision_id = ?,
                    extraction_revision_no = ?,
                    updated_at = NOW()
                WHERE workspace_id = ? AND job_id = ?
                """,
                newRevisionId,
                nextNo,
                workspaceId,
                jobId
        );

        Map<String, Object> newRevRow = loadLatestRevisionRow(workspaceId, jobId);
        Map<String, Object> revData = formatRevisionData(newRevRow, true);
        Map<String, Object> respMap = new LinkedHashMap<>();
        respMap.put("changed", true);
        respMap.put("current", revData);
        respMap.put("revision", revData);
        saveIdempotency(workspaceId, jobId, idempotencyKey.trim(), requestDigest, newRevisionId, true, respMap);
        outboxPublisher.publishTask(
                workspaceId,
                restoredFromRevisionId != null ? "extraction.revision_restored" : "extraction.revision_created",
                "job",
                jobId,
                Map.of(
                        "job_id", jobId,
                        "revision_id", newRevisionId,
                        "revision_no", nextNo,
                        "quality_status", "pending"
                )
        );
        cacheService.evictJobCaches(workspaceId, jobId);

        return new RevisionMutationOutcome(true, revData, revData, nextNo);
    }

    private void saveIdempotency(
            String workspaceId,
            String jobId,
            String key,
            String digest,
            String revisionId,
            boolean changed,
            Map<String, Object> response
    ) {
        jdbcTemplate.update(
                """
                INSERT IGNORE INTO extraction_revision_idempotency (
                    request_id, workspace_id, job_id, idempotency_key,
                    request_digest, revision_id, changed, response, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, CAST(? AS JSON), NOW())
                """,
                "ereq_" + UUID.randomUUID().toString().replace("-", ""),
                workspaceId,
                jobId,
                key,
                digest,
                revisionId,
                changed ? 1 : 0,
                toJson(response)
        );
    }

    private Map<String, Object> loadLatestRevisionRow(String workspaceId, String jobId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT revision_id, job_id, revision_no, parent_revision_id, restored_from_revision_id,
                       source, run_id, created_by, created_at, change_reason,
                       payload, payload_digest, schema_version, normalizer_version, diff_version,
                       source_revision_id, source_content_digest, diff_from_parent, diff_summary
                FROM extraction_revisions
                WHERE workspace_id = ? AND resource_type = 'job' AND resource_id = ?
                ORDER BY revision_no DESC
                LIMIT 1
                """,
                workspaceId,
                jobId
        );
        return rows.isEmpty() ? null : rows.getFirst();
    }

    private Map<String, Object> formatRevisionData(Map<String, Object> row, boolean includePayload) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("job_id", row.get("job_id"));
        out.put("revision_id", row.get("revision_id"));
        out.put("revision_no", row.get("revision_no"));
        out.put("source", row.get("source"));
        out.put("parent_revision_id", row.get("parent_revision_id"));
        out.put("restored_from_revision_id", row.get("restored_from_revision_id"));
        out.put("run_id", row.get("run_id"));
        out.put("created_by", row.get("created_by"));
        out.put("created_at", row.get("created_at"));
        out.put("change_reason", row.get("change_reason"));
        out.put("schema_version", row.get("schema_version"));
        out.put("normalizer_version", row.get("normalizer_version"));
        out.put("diff_version", row.get("diff_version"));
        out.put("payload_digest", row.get("payload_digest"));
        out.put("source_revision_id", row.get("source_revision_id"));
        out.put("source_content_digest", row.get("source_content_digest"));
        out.put("diff_from_previous", parseJsonMap(row.get("diff_from_parent")));
        out.put("diff_summary", row.get("diff_summary"));
        if (includePayload) {
            out.put("payload", parseJsonMap(row.get("payload")));
        }
        return out;
    }

    private static int requireIfMatch(String header, String message) {
        if (header == null || header.isBlank()) {
            throw new ApiException(HttpStatus.PRECONDITION_REQUIRED, "EXTRACTION_REVISION_REQUIRED", message);
        }
        Matcher m = IF_MATCH_PATTERN.matcher(header.trim());
        if (!m.matches()) {
            throw new ApiException(HttpStatus.PRECONDITION_REQUIRED, "EXTRACTION_REVISION_REQUIRED", message);
        }
        String raw = m.group("bare") != null ? m.group("bare") : m.group("quoted");
        return Integer.parseInt(raw);
    }

    private Map<String, Object> parseJsonMap(Object raw) {
        if (raw == null) return Map.of();
        if (raw instanceof Map<?, ?> m) {
            Map<String, Object> copy = new LinkedHashMap<>();
            m.forEach((k, v) -> copy.put(String.valueOf(k), v));
            return copy;
        }
        if (raw instanceof String s && !s.isBlank()) {
            try {
                return objectMapper.readValue(s, new TypeReference<>() {});
            } catch (Exception ignored) {
                return Map.of();
            }
        }
        return Map.of();
    }

    private String toJson(Object obj) {
        try {
            return objectMapper.writeValueAsString(obj);
        } catch (Exception ex) {
            return "{}";
        }
    }

    private static boolean toBool(Object val) {
        if (val instanceof Boolean b) return b;
        if (val instanceof Number n) return n.intValue() != 0;
        return false;
    }
}

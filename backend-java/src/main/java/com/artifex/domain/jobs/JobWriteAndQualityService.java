package com.artifex.domain.jobs;

import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiException;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.outbox.OutboxPublisher;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

@Service
public class JobWriteAndQualityService {

    private static final Set<String> VALID_LEVELS = Set.of(
            "intern", "junior", "intermediate", "senior", "expert"
    );
    private static final List<DimensionSpec> QUALITY_DIMENSIONS = List.of(
            new DimensionSpec("data_record", "数据记录完整性", "data_record_score"),
            new DimensionSpec("content_quality", "岗位内容质量", "content_quality_score"),
            new DimensionSpec("extraction_evidence", "抽取证据支撑", "extraction_evidence_score"),
            new DimensionSpec("temporal", "时效性", "temporal_score"),
            new DimensionSpec("content_independence", "内容独立性", "content_independence_score")
    );
    private static final Map<String, DimensionSpec> DIMENSION_BY_KEY;
    static {
        Map<String, DimensionSpec> m = new LinkedHashMap<>();
        for (DimensionSpec s : QUALITY_DIMENSIONS) {
            m.put(s.key(), s);
        }
        DIMENSION_BY_KEY = Collections.unmodifiableMap(m);
    }

    private record DimensionSpec(String key, String label, String scoreColumn) {}

    private final JdbcTemplate jdbcTemplate;
    private final JobService jobService;
    private final ArtifexCacheService cacheService;
    private final OutboxPublisher outboxPublisher;
    private final ObjectMapper objectMapper;

    public JobWriteAndQualityService(
            JdbcTemplate jdbcTemplate,
            JobService jobService,
            ArtifexCacheService cacheService,
            OutboxPublisher outboxPublisher,
            ObjectMapper objectMapper
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.jobService = jobService;
        this.cacheService = cacheService;
        this.outboxPublisher = outboxPublisher;
        this.objectMapper = objectMapper;
    }

    public record SkillLinkInput(
            String skillId,
            BigDecimal weight,
            BigDecimal confidence,
            List<String> evidenceIds
    ) {}

    public record CreateJobRequest(
            String jobName,
            String field,
            String level,
            String definition,
            String note,
            List<SkillLinkInput> requiredSkills,
            List<SkillLinkInput> preferredSkills,
            List<String> coreResponsibilities,
            List<String> applicationScenarios,
            BigDecimal confidence
    ) {}

    public record UpdateJobNoteRequest(String note) {}

    @Transactional
    public Map<String, Object> createJob(CreateJobRequest request) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        String workspaceId = WorkspaceContext.requireWorkspaceId();

        if (request == null
                || isBlank(request.jobName())
                || isBlank(request.field())
                || isBlank(request.level())
                || isBlank(request.definition())) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "JOB_VALIDATION_FAILED", "job_name、field、level、definition 不能为空");
        }
        String jobName = request.jobName().trim();
        String normalizedName = jobName.replaceAll("\\s+", " ").toLowerCase(Locale.ROOT);
        String field = request.field().trim();
        String level = request.level().trim().toLowerCase(Locale.ROOT);
        String definition = request.definition().trim();
        if (!VALID_LEVELS.contains(level)) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "JOB_VALIDATION_FAILED", "不支持的岗位级别: " + level);
        }
        if (request.note() != null && request.note().length() > 2000) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "JOB_VALIDATION_FAILED", "note 最长 2000 字符");
        }

        // Verify occupation field exists & not archived
        List<Map<String, Object>> fieldRows = jdbcTemplate.queryForList(
                "SELECT code, status FROM occupation_fields WHERE workspace_id = ? AND code = ? LIMIT 1",
                workspaceId,
                field
        );
        if (fieldRows.isEmpty() || "archived".equals(fieldRows.getFirst().get("status"))) {
            throw new ApiException(HttpStatus.NOT_FOUND, "FIELD_NOT_FOUND", "职业领域不存在或已归档: " + field);
        }

        List<SkillLinkInput> reqSkills = request.requiredSkills() == null ? List.of() : request.requiredSkills();
        List<SkillLinkInput> prefSkills = request.preferredSkills() == null ? List.of() : request.preferredSkills();
        Set<String> seenSkillIds = new HashSet<>();
        Set<String> allEvidenceIds = new HashSet<>();
        validateSkillLinks(reqSkills, seenSkillIds, allEvidenceIds);
        validateSkillLinks(prefSkills, seenSkillIds, allEvidenceIds);

        if (!seenSkillIds.isEmpty()) {
            String placeholders = String.join(",", Collections.nCopies(seenSkillIds.size(), "?"));
            List<Object> params = new ArrayList<>(seenSkillIds.size() + 1);
            params.add(workspaceId);
            params.addAll(seenSkillIds);
            List<String> validSkills = jdbcTemplate.queryForList(
                    "SELECT skill_id FROM skills WHERE workspace_id = ? AND status <> 'archived' AND skill_id IN ("
                            + placeholders + ")",
                    String.class,
                    params.toArray()
            );
            Set<String> validSet = new HashSet<>(validSkills);
            for (String sid : seenSkillIds) {
                if (!validSet.contains(sid)) {
                    throw new ApiException(HttpStatus.NOT_FOUND, "SKILL_NOT_FOUND", "技能不存在或已归档: " + sid);
                }
            }
        }
        if (!allEvidenceIds.isEmpty()) {
            String placeholders = String.join(",", Collections.nCopies(allEvidenceIds.size(), "?"));
            List<Object> params = new ArrayList<>(allEvidenceIds.size() + 1);
            params.add(workspaceId);
            params.addAll(allEvidenceIds);
            List<String> validEvs = jdbcTemplate.queryForList(
                    "SELECT evidence_id FROM evidences WHERE workspace_id = ? AND evidence_id IN (" + placeholders + ")",
                    String.class,
                    params.toArray()
            );
            Set<String> validEvSet = new HashSet<>(validEvs);
            for (String eid : allEvidenceIds) {
                if (!validEvSet.contains(eid)) {
                    throw new ApiException(HttpStatus.NOT_FOUND, "EVIDENCE_NOT_FOUND", "证据不存在: " + eid);
                }
            }
        }

        String jobNumber = nextJobNumber();
        String jobId = "job_" + UUID.randomUUID().toString().replace("-", "");
        String jobVersionId = "jobv_" + UUID.randomUUID().toString().replace("-", "");
        String changeLogId = "cl_" + UUID.randomUUID().toString().replace("-", "");
        BigDecimal confidence = request.confidence() == null ? new BigDecimal("1.0000") : request.confidence();

        try {
            jdbcTemplate.update(
                    """
                    INSERT INTO jobs (
                        job_id, workspace_id, job_number, normalized_name, field, level,
                        status, current_version, published_version, identity_type, note,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'published', 1, 1, 'concept', ?, NOW(), NOW())
                    """,
                    jobId,
                    workspaceId,
                    jobNumber,
                    normalizedName,
                    field,
                    level,
                    request.note()
            );
            jdbcTemplate.update(
                    """
                    INSERT INTO job_versions (
                        job_version_id, workspace_id, job_id, version, job_name, definition,
                        confidence, review_status, change_reason, published_at, created_at
                    ) VALUES (?, ?, ?, 1, ?, ?, ?, 'published', '人工创建', NOW(), NOW())
                    """,
                    jobVersionId,
                    workspaceId,
                    jobId,
                    jobName,
                    definition,
                    confidence
            );

            insertSkillLinks(workspaceId, jobVersionId, "required", reqSkills);
            insertSkillLinks(workspaceId, jobVersionId, "preferred", prefSkills);

            if (request.coreResponsibilities() != null) {
                int order = 0;
                for (String resp : request.coreResponsibilities()) {
                    if (isBlank(resp)) continue;
                    jdbcTemplate.update(
                            """
                            INSERT INTO job_responsibilities (
                                responsibility_id, workspace_id, job_version_id, content, sort_order, confidence, created_at
                            ) VALUES (?, ?, ?, ?, ?, 1.0000, NOW())
                            """,
                            "resp_" + UUID.randomUUID().toString().replace("-", ""),
                            workspaceId,
                            jobVersionId,
                            resp.trim(),
                            order++
                    );
                }
            }
            if (request.applicationScenarios() != null) {
                int order = 0;
                for (String sc : request.applicationScenarios()) {
                    if (isBlank(sc)) continue;
                    jdbcTemplate.update(
                            """
                            INSERT INTO job_scenarios (
                                scenario_id, workspace_id, job_version_id, content, sort_order, created_at
                            ) VALUES (?, ?, ?, ?, ?, NOW())
                            """,
                            "scen_" + UUID.randomUUID().toString().replace("-", ""),
                            workspaceId,
                            jobVersionId,
                            sc.trim(),
                            order++
                    );
                }
            }
        } catch (DataIntegrityViolationException ex) {
            throw new ApiException(HttpStatus.CONFLICT, "JOB_CONFLICT", "岗位创建发生唯一性冲突");
        }

        outboxPublisher.publishCatalog(
                workspaceId,
                "job.created",
                "job",
                jobId,
                Map.of("job_id", jobId, "job_number", jobNumber, "field", field, "level", level)
        );
        cacheService.evictJobCaches(workspaceId, jobId);

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("job_id", jobId);
        out.put("job_number", jobNumber);
        out.put("note", request.note());
        out.put("status", "published");
        out.put("version", 1);
        out.put("change_log_id", changeLogId);
        return out;
    }

    @Transactional
    public Map<String, Object> updateNote(String jobId, UpdateJobNoteRequest request) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT job_id, job_number, status FROM jobs WHERE workspace_id = ? AND job_id = ? LIMIT 1",
                workspaceId,
                jobId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "JOB_NOT_FOUND", "岗位不存在");
        }
        Map<String, Object> row = rows.getFirst();
        if ("archived".equals(row.get("status"))) {
            throw new ApiException(HttpStatus.CONFLICT, "JOB_CONFLICT", "已归档岗位不能编辑");
        }
        String note = request == null ? null : request.note();
        if (note != null && note.length() > 2000) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "JOB_VALIDATION_FAILED", "note 最长 2000 字符");
        }
        jdbcTemplate.update(
                "UPDATE jobs SET note = ?, updated_at = NOW() WHERE workspace_id = ? AND job_id = ?",
                note,
                workspaceId,
                jobId
        );
        cacheService.evictJobCaches(workspaceId, jobId);
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("job_id", jobId);
        out.put("job_number", row.get("job_number"));
        out.put("note", note);
        return out;
    }

    @Transactional
    public Map<String, Object> archiveJob(String jobId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT job_id, status FROM jobs WHERE workspace_id = ? AND job_id = ? LIMIT 1",
                workspaceId,
                jobId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "JOB_NOT_FOUND", "岗位不存在");
        }
        jdbcTemplate.update(
                "UPDATE jobs SET status = 'archived', updated_at = NOW() WHERE workspace_id = ? AND job_id = ?",
                workspaceId,
                jobId
        );
        jdbcTemplate.update(
                """
                UPDATE job_versions
                SET review_status = 'archived'
                WHERE workspace_id = ? AND job_id = ?
                """,
                workspaceId,
                jobId
        );
        outboxPublisher.publishCatalog(
                workspaceId,
                "job.archived",
                "job",
                jobId,
                Map.of("job_id", jobId, "status", "archived")
        );
        cacheService.evictJobCaches(workspaceId, jobId);
        return Map.of(
                "resource_type", "job",
                "resource_id", jobId,
                "status", "archived"
        );
    }

    @Transactional
    public Map<String, Object> unarchiveJob(String jobId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT job_id, status, current_version FROM jobs WHERE workspace_id = ? AND job_id = ? LIMIT 1",
                workspaceId,
                jobId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "JOB_NOT_FOUND", "岗位不存在");
        }
        Map<String, Object> row = rows.getFirst();
        if (!"archived".equals(row.get("status"))) {
            throw new ApiException(HttpStatus.CONFLICT, "JOB_INVALID_TRANSITION", "岗位当前未处于归档状态，无法取消归档");
        }
        int currentVersion = ((Number) row.get("current_version")).intValue();
        jdbcTemplate.update(
                """
                UPDATE jobs
                SET status = 'published',
                    published_version = COALESCE(published_version, ?),
                    updated_at = NOW()
                WHERE workspace_id = ? AND job_id = ?
                """,
                currentVersion,
                workspaceId,
                jobId
        );
        jdbcTemplate.update(
                """
                UPDATE job_versions
                SET review_status = 'published',
                    published_at = COALESCE(published_at, NOW())
                WHERE workspace_id = ? AND job_id = ? AND version = ?
                """,
                workspaceId,
                jobId,
                currentVersion
        );
        outboxPublisher.publishCatalog(
                workspaceId,
                "job.unarchived",
                "job",
                jobId,
                Map.of("job_id", jobId, "status", "published")
        );
        cacheService.evictJobCaches(workspaceId, jobId);
        return Map.of(
                "resource_type", "job",
                "resource_id", jobId,
                "status", "published"
        );
    }

    public Map<String, Object> getEvidenceQuality(String jobId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        JobDtos.JobDetail job = jobService.getJobDetail(jobId);

        List<Map<String, Object>> evRows = jdbcTemplate.queryForList(
                """
                SELECT DISTINCT e.evidence_id, e.segment_id, e.raw_posting_id, e.text_span, e.source_text
                FROM job_version_skills jvs
                JOIN job_skill_evidences jse
                  ON jse.workspace_id = jvs.workspace_id
                 AND jse.job_version_skill_id = jvs.job_version_skill_id
                JOIN evidences e
                  ON e.workspace_id = jse.workspace_id
                 AND e.evidence_id = jse.evidence_id
                WHERE jvs.workspace_id = ? AND jvs.job_version_id = ?
                """,
                workspaceId,
                job.jobVersionId()
        );

        Map<String, Map<String, Object>> evidenceById = new LinkedHashMap<>();
        List<Map<String, Object>> excerpts = new ArrayList<>();
        for (Map<String, Object> r : evRows) {
            String eid = String.valueOf(r.get("evidence_id"));
            String segId = r.get("segment_id") == null ? "" : String.valueOf(r.get("segment_id"));
            String textSpan = r.get("text_span") == null ? "" : String.valueOf(r.get("text_span"));
            String sourceText = r.get("source_text") == null ? "" : String.valueOf(r.get("source_text"));
            if (eid.isBlank() || segId.isBlank() || (textSpan.isBlank() && sourceText.isBlank())) {
                continue;
            }
            if (evidenceById.containsKey(eid)) continue;
            evidenceById.put(eid, r);
            Map<String, Object> ex = new LinkedHashMap<>();
            ex.put("evidence_id", eid);
            ex.put("segment_id", segId);
            ex.put("raw_posting_id", r.get("raw_posting_id") == null ? "not_available" : r.get("raw_posting_id"));
            ex.put("text_span", textSpan.isBlank() ? sourceText : textSpan);
            ex.put("source_text", sourceText.isBlank() ? null : sourceText);
            excerpts.add(ex);
        }

        List<Map<String, Object>> claims = new ArrayList<>();
        claims.add(buildClaimSupport("server-title", "title", job.jobName(), null, List.of(), evidenceById));
        claims.add(buildClaimSupport("server-field", "field", job.fieldName() != null ? job.fieldName() : job.field(), null, List.of(), evidenceById));
        claims.add(buildClaimSupport("server-level", "level", job.level(), null, List.of(), evidenceById));
        claims.add(buildClaimSupport("server-definition", "definition", job.definition(), null, List.of(), evidenceById));
        for (int i = 0; i < job.coreResponsibilities().size(); i++) {
            claims.add(buildClaimSupport("server-responsibility-" + (i + 1), "responsibility", job.coreResponsibilities().get(i), null, List.of(), evidenceById));
        }
        for (JobDtos.JobSkill skill : job.requiredSkills()) {
            claims.add(buildClaimSupport("server-skill-required-" + skill.skillId(), "skill", skill.skillName(), "required", skill.evidenceIds(), evidenceById));
        }
        for (JobDtos.JobSkill skill : job.preferredSkills()) {
            claims.add(buildClaimSupport("server-skill-preferred-" + skill.skillId(), "skill", skill.skillName(), "preferred", skill.evidenceIds(), evidenceById));
        }
        for (int i = 0; i < job.applicationScenarios().size(); i++) {
            claims.add(buildClaimSupport("server-scenario-" + (i + 1), "scenario", job.applicationScenarios().get(i), null, List.of(), evidenceById));
        }

        long complete = claims.stream().filter(c -> "complete".equals(c.get("citation_status"))).count();
        long partial = claims.stream().filter(c -> "partial".equals(c.get("citation_status"))).count();
        long missing = claims.stream().filter(c -> "missing".equals(c.get("citation_status"))).count();
        int skillCount = job.requiredSkills().size() + job.preferredSkills().size();
        boolean hasOriginalText = excerpts.stream().anyMatch(e -> e.get("source_text") != null);

        Map<String, Object> jobContext = new LinkedHashMap<>();
        jobContext.put("field", job.field());
        jobContext.put("field_name", job.fieldName());
        jobContext.put("level", job.level());
        jobContext.put("status", job.status());
        jobContext.put("published_at", job.publishedAt());
        jobContext.put("updated_at", job.updatedAt());

        Map<String, Object> summary = new LinkedHashMap<>();
        summary.put("headline", "岗位证据已由服务端读取，完整审计所需来源台账仍不足。");
        summary.put("source_statement", "当前岗位有 " + skillCount + " 项技能关系，服务端读取到 " + excerpts.size()
                + " 个证据原文片段；来源可信度、清洗与去重台账未进入当前抽取快照。");
        summary.put("grounding_statement", hasOriginalText
                ? "已校验证据引用可以解析到原文；尚未执行语义蕴含和事实正确性核验。"
                : "当前抽取没有可展示的证据原文，不能判断引用完整或事实正确。");

        Map<String, Object> scope = new LinkedHashMap<>();
        scope.put("normalized_name", job.normalizedName());
        scope.put("field", job.fieldName() != null ? job.fieldName() : job.field());
        scope.put("level", job.level());
        scope.put("peer_job_count", 0);
        scope.put("document_count", 0);
        scope.put("evaluated_document_count", 0);
        scope.put("source_count", 0);
        scope.put("evaluated_source_count", 0);
        scope.put("independent_source_count", 0);

        Map<String, Object> grounding = new LinkedHashMap<>();
        grounding.put("assessment", excerpts.isEmpty() ? "not_available" : "partial");
        grounding.put("total_claim_count", claims.size());
        grounding.put("complete_claim_count", complete);
        grounding.put("partial_claim_count", partial);
        grounding.put("missing_claim_count", missing);
        grounding.put("citation_coverage", (!excerpts.isEmpty() && !claims.isEmpty())
                ? (complete + 0.5 * partial) / claims.size()
                : null);
        grounding.put("semantic_verification", "not_assessed");
        grounding.put("statement", excerpts.isEmpty()
                ? "服务端未取得对应证据片段，暂无法验证声明。"
                : "服务端已读取引用原文；引用存在不代表原文足以支持对应声明。");

        Map<String, Object> dimensions = new LinkedHashMap<>();
        dimensions.put("cross_source", Map.of(
                "target_skill_count", skillCount,
                "corroborated_skill_count", 0,
                "single_source_skill_count", 0,
                "unsupported_skill_count", skillCount,
                "requirement_conflict_count", 0,
                "trusted_independent_source_count", 0,
                "low_trust_only", false,
                "missing_is_negative_evidence", false
        ));
        Map<String, Object> noise = new LinkedHashMap<>();
        noise.put("segment_count", excerpts.size());
        noise.put("removed_duplicate_count", 0);
        noise.put("warning_count", 0);
        noise.put("penalized_warning_count", 0);
        noise.put("noisy_document_count", 0);
        noise.put("missing_result_document_count", 0);
        noise.put("warning_counts", Map.of());
        noise.put("score", null);
        dimensions.put("noise", noise);

        Map<String, Object> freshness = new LinkedHashMap<>();
        freshness.put("fresh_document_count", 0);
        freshness.put("aging_document_count", 0);
        freshness.put("stale_document_count", 0);
        freshness.put("future_document_count", 0);
        freshness.put("unknown_document_count", 0);
        freshness.put("latest_published_at", null);
        freshness.put("basis", "published_at_only");
        dimensions.put("freshness", freshness);

        dimensions.put("duplication", Map.of(
                "exact_duplicate_document_count", 0,
                "near_duplicate_document_count", 0,
                "same_origin_document_count", 0,
                "collapsed_document_count", 0,
                "statement", "当前抽取快照未携带可比较的来源原文，不执行重复关系推断。"
        ));
        dimensions.put("grounding", grounding);

        Map<String, Object> finding = new LinkedHashMap<>();
        finding.put("code", "SOURCE_LEDGER_NOT_AVAILABLE");
        finding.put("severity", excerpts.isEmpty() ? "critical" : "warning");
        finding.put("title", "来源审计台账尚不完整");
        finding.put("detail", "服务端已返回当前抽取证据，但缺少来源可信度、清洗、时效和重复台账，因此不会生成质量分或可靠结论。");
        finding.put("claim_ids", claims.stream().map(c -> c.get("claim_id")).toList());
        finding.put("raw_posting_ids", List.of());

        Map<String, Object> policy = new LinkedHashMap<>();
        policy.put("policy_version", "server-visible-evidence/1.0");
        policy.put("near_duplicate_threshold", 0);
        policy.put("shingle_size", 0);
        policy.put("max_documents", 0);
        policy.put("max_comparison_characters", 0);
        policy.put("comparison_text_truncated_document_count", 0);
        policy.put("comparison_truncated", false);
        policy.put("freshness_fresh_days", 0);
        policy.put("freshness_stale_days", 0);
        policy.put("reliable_min_independent_sources", 0);
        policy.put("reliable_trust_levels", List.of());
        policy.put("non_penalized_cleaning_warnings", List.of());
        policy.put("score_interpretation", "缺少完整来源台账时不生成证据质量分。");
        policy.put("noise_interpretation", "未取得清洗结果，不把零计数解释为无噪声。");
        policy.put("trust_level_interpretation", "未取得来源治理评级，不推断可信度。");
        policy.put("missing_cleaning_result_interpretation", "清洗结果缺失时保持未评估。");
        policy.put("duplication_interpretation", "未取得来源原文时不执行重复比较。");
        policy.put("threshold_interpretation", "当前报告不应用质量阈值。");

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("report_mode", "server_audit");
        out.put("jd_quality", null);
        out.put("job_context", jobContext);
        out.put("job_id", job.jobId());
        out.put("job_version_id", job.jobVersionId());
        out.put("job_name", job.jobName());
        out.put("generated_at", Instant.now());
        out.put("status", "insufficient_evidence");
        out.put("overall_score", null);
        out.put("summary", summary);
        out.put("scope", scope);
        out.put("dimensions", dimensions);
        out.put("claim_support", claims);
        out.put("evidence_excerpts", excerpts);
        out.put("sources", List.of());
        out.put("findings", List.of(finding));
        out.put("policy", policy);
        return out;
    }

    public Map<String, Object> getQualityReasons(
            String jobId,
            String dimension,
            int limit,
            int offset,
            boolean includeEvidence
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        if (dimension != null && !dimension.isBlank() && !DIMENSION_BY_KEY.containsKey(dimension)) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "QUALITY_REASON_INVALID", "未知的 JD 质量评分维度: " + dimension);
        }

        List<Map<String, Object>> versionRows = jdbcTemplate.queryForList(
                """
                SELECT jv.job_version_id
                FROM jobs j
                JOIN job_versions jv
                  ON jv.workspace_id = j.workspace_id
                 AND jv.job_id = j.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                WHERE j.workspace_id = ? AND j.job_id = ?
                LIMIT 1
                """,
                workspaceId,
                jobId
        );
        if (versionRows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "JOB_NOT_FOUND", "岗位不存在");
        }
        String jobVersionId = String.valueOf(versionRows.getFirst().get("job_version_id"));

        List<Map<String, Object>> evalRows = jdbcTemplate.queryForList(
                """
                SELECT evaluation_id, rubric_version, score_as_of, score_status,
                       data_record_score, content_quality_score, extraction_evidence_score,
                       temporal_score, content_independence_score, evaluation_result
                FROM job_quality_evaluations
                WHERE workspace_id = ? AND job_version_id = ?
                ORDER BY score_as_of DESC, created_at DESC
                LIMIT 1
                """,
                workspaceId,
                jobVersionId
        );
        if (evalRows.isEmpty()) {
            Map<String, Object> empty = new LinkedHashMap<>();
            empty.put("available", false);
            empty.put("evaluation_id", null);
            empty.put("job_version_id", jobVersionId);
            empty.put("rubric_version", null);
            empty.put("score_as_of", null);
            empty.put("score_status", "not_assessed");
            empty.put("dimensions", List.of());
            empty.put("selected_dimension", dimension);
            empty.put("detail", null);
            return empty;
        }

        Map<String, Object> eval = evalRows.getFirst();
        Map<String, Object> evalResult = parseJsonMap(eval.get("evaluation_result"));
        List<Map<String, Object>> allFindings = extractList(evalResult.get("findings"));
        Map<String, List<Map<String, Object>>> byDim = new LinkedHashMap<>();
        for (DimensionSpec spec : QUALITY_DIMENSIONS) {
            byDim.put(spec.key(), new ArrayList<>());
        }
        for (Map<String, Object> finding : allFindings) {
            String fDim = finding.get("dimension") == null ? "" : String.valueOf(finding.get("dimension"));
            String bucket = mapFindingDimension(fDim);
            if (bucket != null) {
                byDim.get(bucket).add(finding);
            }
        }

        List<Map<String, Object>> dimSummaries = new ArrayList<>();
        for (DimensionSpec spec : QUALITY_DIMENSIONS) {
            List<Map<String, Object>> dimFindings = byDim.get(spec.key());
            Map<String, Object> s = new LinkedHashMap<>();
            s.put("key", spec.key());
            s.put("label", spec.label());
            s.put("score", eval.get(spec.scoreColumn()));
            s.put("finding_count", dimFindings.size());
            dimSummaries.add(s);
        }

        Map<String, Object> detail = null;
        if (dimension != null && !dimension.isBlank()) {
            List<Map<String, Object>> selected = byDim.getOrDefault(dimension, List.of());
            int total = selected.size();
            int from = Math.min(offset, total);
            int to = Math.min(from + limit, total);
            List<Map<String, Object>> pageItems = new ArrayList<>();
            for (int i = from; i < to; i++) {
                Map<String, Object> item = new LinkedHashMap<>(selected.get(i));
                if (!includeEvidence) {
                    item.remove("evidence_text");
                    item.remove("source_text");
                }
                pageItems.add(item);
            }
            detail = new LinkedHashMap<>();
            detail.put("dimension", dimension);
            detail.put("total", total);
            detail.put("limit", limit);
            detail.put("offset", offset);
            detail.put("has_more", to < total);
            detail.put("findings", pageItems);
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("available", true);
        out.put("evaluation_id", eval.get("evaluation_id"));
        out.put("job_version_id", jobVersionId);
        out.put("rubric_version", eval.get("rubric_version"));
        out.put("score_as_of", eval.get("score_as_of"));
        out.put("score_status", eval.get("score_status"));
        out.put("dimensions", dimSummaries);
        out.put("selected_dimension", dimension);
        out.put("detail", detail);
        return out;
    }

    // -------------------------------------------------------------------------
    // Helpers
    // -------------------------------------------------------------------------

    private String nextJobNumber() {
        jdbcTemplate.update(
                """
                INSERT INTO artifex_sequence_counters (sequence_name, current_value)
                VALUES ('job_number_seq', LAST_INSERT_ID(1))
                ON DUPLICATE KEY UPDATE current_value = LAST_INSERT_ID(current_value + 1)
                """
        );
        Long seq = jdbcTemplate.queryForObject("SELECT LAST_INSERT_ID()", Long.class);
        long value = seq == null ? 1L : seq;
        return String.format("JOB-%06d", value);
    }

    private void validateSkillLinks(
            List<SkillLinkInput> links,
            Set<String> seenSkillIds,
            Set<String> allEvidenceIds
    ) {
        for (SkillLinkInput link : links) {
            if (link == null || isBlank(link.skillId())) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "JOB_VALIDATION_FAILED", "技能关联必须包含 skill_id");
            }
            String sid = link.skillId().trim();
            if (!seenSkillIds.add(sid)) {
                throw new ApiException(HttpStatus.CONFLICT, "SKILL_CONFLICT", "同一技能不能重复关联: " + sid);
            }
            if (link.weight() != null && (link.weight().compareTo(BigDecimal.ZERO) < 0 || link.weight().compareTo(BigDecimal.ONE) > 0)) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "JOB_VALIDATION_FAILED", "技能权重必须在 [0, 1] 范围内");
            }
            if (link.evidenceIds() != null) {
                for (String eid : link.evidenceIds()) {
                    if (!isBlank(eid)) allEvidenceIds.add(eid.trim());
                }
            }
        }
    }

    private void insertSkillLinks(
            String workspaceId,
            String jobVersionId,
            String requirementType,
            List<SkillLinkInput> links
    ) {
        for (SkillLinkInput link : links) {
            String jvsId = "jvs_" + UUID.randomUUID().toString().replace("-", "");
            BigDecimal weight = link.weight() == null ? new BigDecimal("0.8000") : link.weight();
            BigDecimal confidence = link.confidence() == null ? new BigDecimal("1.0000") : link.confidence();
            jdbcTemplate.update(
                    """
                    INSERT INTO job_version_skills (
                        job_version_skill_id, workspace_id, job_version_id, skill_id,
                        requirement_type, weight, confidence, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, NOW())
                    """,
                    jvsId,
                    workspaceId,
                    jobVersionId,
                    link.skillId().trim(),
                    requirementType,
                    weight,
                    confidence
            );
            if (link.evidenceIds() != null) {
                for (String eid : link.evidenceIds()) {
                    if (isBlank(eid)) continue;
                    jdbcTemplate.update(
                            """
                            INSERT IGNORE INTO job_skill_evidences (
                                job_version_skill_id, evidence_id, workspace_id, created_at
                            ) VALUES (?, ?, ?, NOW())
                            """,
                            jvsId,
                            eid.trim(),
                            workspaceId
                    );
                }
            }
        }
    }

    private Map<String, Object> buildClaimSupport(
            String claimId,
            String claimType,
            String text,
            String requirementType,
            List<String> evidenceIds,
            Map<String, Map<String, Object>> evidenceById
    ) {
        List<String> safeIds = evidenceIds == null ? List.of() : evidenceIds;
        List<Map<String, Object>> matched = safeIds.stream()
                .filter(evidenceById::containsKey)
                .map(evidenceById::get)
                .toList();
        List<String> segmentIds = matched.stream()
                .map(m -> m.get("segment_id") == null ? "" : String.valueOf(m.get("segment_id")).trim())
                .filter(s -> !s.isEmpty())
                .distinct()
                .toList();
        int validCount = matched.size();
        String citationStatus = (safeIds.isEmpty() || validCount == 0)
                ? "missing"
                : (validCount == safeIds.size() ? "complete" : "partial");

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("claim_id", claimId);
        out.put("claim_type", claimType);
        out.put("text", text == null ? "" : text);
        out.put("requirement_type", requirementType);
        out.put("citation_status", citationStatus);
        out.put("referenced_segment_ids", segmentIds);
        out.put("valid_segment_ids", segmentIds);
        out.put("referenced_evidence_count", safeIds.size());
        out.put("valid_evidence_count", validCount);
        out.put("independent_support_count", 0);
        out.put("required_support_count", 0);
        out.put("preferred_support_count", 0);
        out.put("supporting_source_groups", List.of());
        out.put("required_source_groups", List.of());
        out.put("preferred_source_groups", List.of());
        out.put("requirement_conflict", false);
        return out;
    }

    private static String mapFindingDimension(String raw) {
        if (raw == null || raw.isBlank()) return null;
        String lower = raw.trim().toLowerCase(Locale.ROOT);
        if (DIMENSION_BY_KEY.containsKey(lower)) return lower;
        if (lower.contains("record")) return "data_record";
        if (lower.contains("content_quality") || lower.contains("content")) return "content_quality";
        if (lower.contains("evidence") || lower.contains("extraction")) return "extraction_evidence";
        if (lower.contains("temporal") || lower.contains("fresh")) return "temporal";
        if (lower.contains("independen") || lower.contains("dup")) return "content_independence";
        return null;
    }

    private Map<String, Object> parseJsonMap(Object raw) {
        if (raw == null) return Map.of();
        if (raw instanceof String s && !s.isBlank()) {
            try {
                return objectMapper.readValue(s, new TypeReference<>() {});
            } catch (Exception ignored) {
                return Map.of();
            }
        }
        return Map.of();
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> extractList(Object raw) {
        if (!(raw instanceof List<?> list)) return List.of();
        List<Map<String, Object>> out = new ArrayList<>();
        for (Object item : list) {
            if (item instanceof Map<?, ?> m) {
                out.add((Map<String, Object>) m);
            }
        }
        return out;
    }

    private static boolean isBlank(String s) {
        return s == null || s.isBlank();
    }
}

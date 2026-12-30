package com.artifex.domain.matching;

import com.artifex.auth.SessionAuthFilter;
import com.artifex.common.api.ApiException;
import com.artifex.common.api.PageResult;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.cache.CacheKeys;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.config.ArtifexProperties;
import com.artifex.outbox.OutboxPublisher;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.stream.Collectors;

@Service
public class MatchingService {

    private final JdbcTemplate jdbcTemplate;
    private final ArtifexCacheService cacheService;
    private final PythonMatchingClient pythonClient;
    private final OutboxPublisher outboxPublisher;
    private final ArtifexProperties properties;
    private final ObjectMapper objectMapper;

    public MatchingService(
            JdbcTemplate jdbcTemplate,
            ArtifexCacheService cacheService,
            PythonMatchingClient pythonClient,
            OutboxPublisher outboxPublisher,
            ArtifexProperties properties,
            ObjectMapper objectMapper
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.cacheService = cacheService;
        this.pythonClient = pythonClient;
        this.outboxPublisher = outboxPublisher;
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    public record CandidateSkillInput(
            String skillId,
            String skillName,
            String proficiencyLevel,
            Double yearsExperience,
            String source,
            String evidence
    ) {}

    public record CreateMatchRequest(
            String targetJobId,
            String resumeId,
            String candidateName,
            List<CandidateSkillInput> candidateSkills,
            Boolean delegatePython
    ) {}

    public PageResult<Map<String, Object>> listMatches(
            int page,
            int pageSize,
            String jobId,
            String resumeId,
            String status,
            boolean archived
    ) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        StringBuilder where = new StringBuilder(" WHERE m.workspace_id = ? ");
        List<Object> params = new ArrayList<>();
        params.add(workspaceId);
        if (archived) {
            where.append(" AND m.archived_at IS NOT NULL ");
        } else {
            where.append(" AND m.archived_at IS NULL ");
        }
        if (jobId != null && !jobId.isBlank()) {
            where.append(" AND m.target_job_id = ? ");
            params.add(jobId);
        }
        if (resumeId != null && !resumeId.isBlank()) {
            where.append(" AND m.resume_id = ? ");
            params.add(resumeId);
        }
        if (status != null && !status.isBlank()) {
            where.append(" AND m.status = ? ");
            params.add(status);
        }

        Long total = jdbcTemplate.queryForObject("SELECT COUNT(*) FROM match_results m " + where, Long.class, params.toArray());
        long safeTotal = total == null ? 0L : total;
        if (safeTotal == 0L) {
            return PageResult.of(List.of(), page, pageSize, 0L);
        }

        List<Object> pageParams = new ArrayList<>(params);
        pageParams.add(pageSize);
        pageParams.add((page - 1) * pageSize);

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT m.match_id,
                       m.target_job_id,
                       COALESCE(jv.job_name, j.normalized_name) AS target_job_title,
                       m.resume_id,
                       m.candidate_name,
                       m.overall_score,
                       CASE
                           WHEN m.overall_score >= 0.85 THEN 'excellent'
                           WHEN m.overall_score >= 0.65 THEN 'good'
                           WHEN m.overall_score >= 0.45 THEN 'fair'
                           ELSE 'poor'
                       END AS match_level,
                       m.status,
                       m.created_at,
                       m.archived_at,
                       m.error_message,
                       m.interview_recommendation
                FROM match_results m
                LEFT JOIN jobs j
                  ON j.workspace_id = m.workspace_id AND j.job_id = m.target_job_id
                LEFT JOIN job_versions jv
                  ON jv.workspace_id = m.workspace_id AND jv.job_version_id = m.job_version_id
                """ + where + " ORDER BY m.created_at DESC, m.match_id ASC LIMIT ? OFFSET ? ",
                pageParams.toArray()
        );
        return PageResult.of(rows, page, pageSize, safeTotal);
    }

    public Map<String, Object> getMatch(String matchId) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT match_id, target_job_id, job_version_id, resume_id, candidate_name,
                       status, overall_score, dimension_scores,
                       matched_skills, missing_skills,
                       advantage_skills, error_message,
                       interview_recommendation, eligibility_status, created_at, updated_at, archived_at
                FROM match_results
                WHERE workspace_id = ? AND match_id = ?
                """,
                workspaceId,
                matchId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "MATCH_NOT_FOUND", "匹配记录不存在");
        }
        Map<String, Object> row = new LinkedHashMap<>(rows.getFirst());
        row.put("dimension_scores", parseJson(row.get("dimension_scores")));
        row.put("matched_skills", parseJson(row.get("matched_skills")));
        row.put("missing_skills", parseJson(row.get("missing_skills")));
        row.put("advantage_skills", parseJson(row.get("advantage_skills")));
        return row;
    }

    public Map<String, Object> createMatch(CreateMatchRequest request) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        if (request == null || request.targetJobId() == null || request.targetJobId().isBlank()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "target_job_id 不能为空");
        }

        List<Map<String, Object>> jobRows = jdbcTemplate.queryForList(
                """
                SELECT j.job_id, jv.job_version_id, jv.job_name
                FROM jobs j
                JOIN job_versions jv
                  ON jv.workspace_id = j.workspace_id
                 AND jv.job_id = j.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                WHERE j.workspace_id = ? AND j.job_id = ?
                LIMIT 1
                """,
                workspaceId,
                request.targetJobId()
        );
        if (jobRows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "JOB_NOT_FOUND", "岗位不存在");
        }
        String jobVersionId = (String) jobRows.getFirst().get("job_version_id");
        String resumeHash = computeResumeHash(request);
        String cacheKey = CacheKeys.matchResult(workspaceId, resumeHash, jobVersionId);
        Duration ttl = Duration.ofSeconds(Math.max(60L, properties.redis().defaultTtlSeconds()));

        Optional<Map<String, Object>> cached = cacheService.get(cacheKey, new TypeReference<>() {});
        if (cached.isPresent()) {
            Map<String, Object> hit = new LinkedHashMap<>(cached.get());
            hit.put("cache_hit", true);
            return hit;
        }

        if (Boolean.TRUE.equals(request.delegatePython())) {
            Map<String, Object> pyPayload = new LinkedHashMap<>();
            pyPayload.put("target_job_id", request.targetJobId());
            if (request.resumeId() != null) pyPayload.put("resume_id", request.resumeId());
            if (request.candidateName() != null) pyPayload.put("candidate_name", request.candidateName());
            if (request.candidateSkills() != null) pyPayload.put("candidate_skills", request.candidateSkills());

            Optional<Map<String, Object>> fromPy = pythonClient.delegateMatchToPython(workspaceId, pyPayload);
            if (fromPy.isPresent()) {
                cacheService.put(cacheKey, fromPy.get(), ttl);
                Map<String, Object> resp = new LinkedHashMap<>(fromPy.get());
                resp.put("cache_hit", false);
                resp.put("engine", "python_ai_worker");
                return resp;
            }
        }

        Map<String, Object> computed = computeAndPersistDeterministicMatch(workspaceId, request, jobVersionId);
        Object matchIdObj = computed.get("match_id");
        if (matchIdObj != null) {
            outboxPublisher.publishMatching(
                    workspaceId,
                    "match.created",
                    String.valueOf(matchIdObj),
                    Map.of("match_id", matchIdObj, "target_job_id", request.targetJobId())
            );
        }
        cacheService.put(cacheKey, computed, ttl);
        computed.put("cache_hit", false);
        computed.put("engine", "java_platform_orchestrator");
        return computed;
    }

    public Map<String, Object> archiveMatch(String matchId) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        int updated = jdbcTemplate.update(
                """
                UPDATE match_results
                SET archived_at = NOW(), updated_at = NOW()
                WHERE workspace_id = ? AND match_id = ? AND archived_at IS NULL
                """,
                workspaceId,
                matchId
        );
        if (updated == 0) {
            throw new ApiException(HttpStatus.NOT_FOUND, "MATCH_NOT_FOUND", "匹配记录不存在或已归档");
        }
        outboxPublisher.publishMatching(workspaceId, "match.archived", matchId, Map.of("match_id", matchId));
        return Map.of(
                "resource_type", "match",
                "resource_id", matchId,
                "status", "archived"
        );
    }

    public Map<String, Object> unarchiveMatch(String matchId) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Integer exists = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM match_results WHERE workspace_id = ? AND match_id = ?",
                Integer.class,
                workspaceId,
                matchId
        );
        if (exists == null || exists == 0) {
            throw new ApiException(HttpStatus.NOT_FOUND, "MATCH_NOT_FOUND", "匹配记录不存在");
        }
        jdbcTemplate.update(
                """
                UPDATE match_results
                SET archived_at = NULL, updated_at = NOW()
                WHERE workspace_id = ? AND match_id = ?
                """,
                workspaceId,
                matchId
        );
        outboxPublisher.publishMatching(workspaceId, "match.unarchived", matchId, Map.of("match_id", matchId));
        return Map.of(
                "resource_type", "match",
                "resource_id", matchId,
                "status", "active"
        );
    }

    private Map<String, Object> computeAndPersistDeterministicMatch(
            String workspaceId,
            CreateMatchRequest request,
            String jobVersionId
    ) {
        List<Map<String, Object>> jobSkills = jdbcTemplate.queryForList(
                """
                SELECT jvs.skill_id, s.name AS skill_name, s.normalized_name, jvs.requirement_type, jvs.weight
                FROM job_version_skills jvs
                JOIN skills s ON s.workspace_id = jvs.workspace_id AND s.skill_id = jvs.skill_id
                WHERE jvs.workspace_id = ? AND jvs.job_version_id = ?
                """,
                workspaceId,
                jobVersionId
        );

        List<CandidateSkillInput> candidateInputs = request.candidateSkills() == null ? List.of() : request.candidateSkills();
        Set<String> candIds = candidateInputs.stream()
                .map(CandidateSkillInput::skillId)
                .filter(s -> s != null && !s.isBlank())
                .collect(Collectors.toSet());
        Set<String> candNames = candidateInputs.stream()
                .map(CandidateSkillInput::skillName)
                .filter(s -> s != null && !s.isBlank())
                .map(s -> s.trim().toLowerCase())
                .collect(Collectors.toSet());

        List<Map<String, Object>> matched = new ArrayList<>();
        List<Map<String, Object>> missing = new ArrayList<>();
        double totalWeight = 0.0;
        double matchedWeight = 0.0;

        for (Map<String, Object> js : jobSkills) {
            String sid = (String) js.get("skill_id");
            String sname = (String) js.get("skill_name");
            String norm = (String) js.get("normalized_name");
            String reqType = (String) js.get("requirement_type");
            double w = ((Number) js.get("weight")).doubleValue();
            totalWeight += w;

            boolean isHit = candIds.contains(sid)
                    || (norm != null && candNames.contains(norm.toLowerCase()))
                    || (sname != null && candNames.contains(sname.toLowerCase()));
            if (isHit) {
                matchedWeight += w;
                matched.add(Map.of(
                        "skill_id", sid,
                        "skill_name", sname,
                        "score", 1.0,
                        "match_type", "exact",
                        "job_evidence_ids", List.of()
                ));
            } else {
                missing.add(Map.of(
                        "skill_id", sid,
                        "skill_name", sname,
                        "importance", "required".equals(reqType) ? "high" : "medium",
                        "reason", "候选人技能画像未覆盖该岗位要求"
                ));
            }
        }

        double rawScore = totalWeight > 0.0 ? Math.min(1.0, matchedWeight / totalWeight) : 0.0;
        BigDecimal overall = BigDecimal.valueOf(rawScore).setScale(4, RoundingMode.HALF_UP);
        String matchLevel = rawScore >= 0.85 ? "excellent"
                : rawScore >= 0.65 ? "good"
                : rawScore >= 0.45 ? "fair" : "poor";
        String recommendation = rawScore >= 0.65 ? "recommend_interview" : "needs_review";
        Map<String, Object> dimScores = Map.of(
                "required_skills", overall,
                "preferred_skills", overall,
                "overall", overall
        );

        String matchId = "match_" + UUID.randomUUID().toString().replace("-", "");
        jdbcTemplate.update(
                """
                INSERT INTO match_results (
                    match_id, workspace_id, target_job_id, job_version_id, resume_id, candidate_name,
                    status, overall_score, dimension_scores, matched_skills, missing_skills, advantage_skills,
                    algorithm_version, interview_recommendation, eligibility_status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'succeeded', ?, CAST(? AS JSON), CAST(? AS JSON), CAST(? AS JSON), CAST('[]' AS JSON),
                          'java-v1', ?, 'eligible', NOW(), NOW())
                """,
                matchId,
                workspaceId,
                request.targetJobId(),
                jobVersionId,
                request.resumeId(),
                request.candidateName(),
                overall,
                toJson(dimScores),
                toJson(matched),
                toJson(missing),
                recommendation
        );

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("match_id", matchId);
        result.put("target_job_id", request.targetJobId());
        result.put("job_version_id", jobVersionId);
        result.put("resume_id", request.resumeId());
        result.put("candidate_name", request.candidateName());
        result.put("status", "succeeded");
        result.put("overall_score", overall);
        result.put("match_level", matchLevel);
        result.put("dimension_scores", dimScores);
        result.put("matched_skills", matched);
        result.put("missing_skills", missing);
        result.put("advantage_skills", List.of());
        result.put("interview_recommendation", recommendation);
        result.put("eligibility_status", "eligible");
        result.put("created_at", Instant.now());
        return result;
    }

    private String computeResumeHash(CreateMatchRequest request) {
        if (request.resumeId() != null && !request.resumeId().isBlank()) {
            return SessionAuthFilter.sha256Hex("resume:" + request.resumeId().trim());
        }
        String canonical = (request.candidateSkills() == null ? List.<CandidateSkillInput>of() : request.candidateSkills())
                .stream()
                .map(s -> (s.skillId() == null ? "" : s.skillId()) + "|" + (s.skillName() == null ? "" : s.skillName().trim().toLowerCase()))
                .sorted(Comparator.naturalOrder())
                .collect(Collectors.joining(";"));
        return SessionAuthFilter.sha256Hex("skills:" + canonical);
    }

    private String toJson(Object obj) {
        try {
            return objectMapper.writeValueAsString(obj);
        } catch (Exception ex) {
            return "{}";
        }
    }

    private Object parseJson(Object raw) {
        if (!(raw instanceof String s) || s.isBlank()) {
            return null;
        }
        try {
            return objectMapper.readValue(s, Object.class);
        } catch (Exception ex) {
            return s;
        }
    }
}

package com.artifex.domain.trends;

import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.ApiException;
import com.artifex.common.client.PythonBackendProxyClient;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/api/v1/ecosystem-trends")
public class EcosystemTrendController {

    private final JdbcTemplate jdbcTemplate;
    private final ObjectMapper objectMapper;
    private final PythonBackendProxyClient pythonProxyClient;

    public EcosystemTrendController(
            JdbcTemplate jdbcTemplate,
            ObjectMapper objectMapper,
            PythonBackendProxyClient pythonProxyClient
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
        this.pythonProxyClient = pythonProxyClient;
    }

    @GetMapping("/latest")
    public ResponseEntity<?> getLatest(
            @RequestParam(name = "job_id", required = false) String jobId,
            HttpServletRequest request
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        // Job-specific semantic trend matching stays on Python JobOptimizationService
        if (jobId != null && !jobId.isBlank()) {
            return pythonProxyClient.forwardGet("/api/v1/ecosystem-trends/latest?job_id=" + jobId, request);
        }

        List<Map<String, Object>> runs = jdbcTemplate.queryForList(
                """
                SELECT scan_run_id, status, previous_scan_run_id, taxonomy_version, source_policy_version,
                       requested_sources, source_results, evidence_count, matched_evidence_count,
                       novel_evidence_count, ambiguous_evidence_count, noise_evidence_count,
                       discovered_topic_count, topic_count, fetch_request_count, web_request_count,
                       cache_hit_count, llm_request_count, llm_tokens, error_code, error_message,
                       duration_ms, stage_timings_ms, started_at, finished_at
                FROM ecosystem_trend_scan_runs
                WHERE finished_at IS NOT NULL
                ORDER BY finished_at DESC
                LIMIT 1
                """
        );
        if (runs.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "ECOSYSTEM_TREND_SNAPSHOT_NOT_FOUND", "尚无可用的开发者生态趋势快照");
        }
        Map<String, Object> run = runs.getFirst();
        String scanRunId = String.valueOf(run.get("scan_run_id"));

        List<Map<String, Object>> topicRows = jdbcTemplate.queryForList(
                """
                SELECT s.topic_snapshot_id, s.topic_id, s.lifecycle_state, s.confidence, s.signal_payload,
                       t.normalized_name, t.display_name, t.description, t.topic_type,
                       t.ecosystems, t.categories, t.concepts, t.use_cases, t.first_seen_at, t.last_seen_at
                FROM ecosystem_trend_topic_snapshots s
                JOIN ecosystem_trend_topics t ON t.topic_id = s.topic_id
                WHERE s.scan_run_id = ?
                ORDER BY s.confidence DESC, t.display_name ASC
                """,
                scanRunId
        );
        List<Map<String, Object>> topics = new ArrayList<>(topicRows.size());
        for (Map<String, Object> r : topicRows) {
            Map<String, Object> item = new LinkedHashMap<>(parseJsonMap(r.get("signal_payload")));
            item.putIfAbsent("topic_id", r.get("topic_id"));
            item.putIfAbsent("topic_snapshot_id", r.get("topic_snapshot_id"));
            item.putIfAbsent("normalized_name", r.get("normalized_name"));
            item.putIfAbsent("display_name", r.get("display_name"));
            item.putIfAbsent("description", r.get("description"));
            item.putIfAbsent("topic_type", r.get("topic_type"));
            item.putIfAbsent("lifecycle_state", r.get("lifecycle_state"));
            item.putIfAbsent("confidence", r.get("confidence") instanceof BigDecimal bd ? bd.doubleValue() : r.get("confidence"));
            item.putIfAbsent("ecosystems", parseJsonList(r.get("ecosystems")));
            item.putIfAbsent("categories", parseJsonList(r.get("categories")));
            item.putIfAbsent("concepts", parseJsonList(r.get("concepts")));
            item.putIfAbsent("use_cases", parseJsonList(r.get("use_cases")));
            topics.add(item);
        }

        String errorCode = run.get("error_code") == null ? "" : String.valueOf(run.get("error_code"));
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("scan_run_id", scanRunId);
        out.put("status", run.get("status"));
        out.put("previous_scan_run_id", run.get("previous_scan_run_id"));
        out.put("taxonomy_version", run.get("taxonomy_version"));
        out.put("source_policy_version", run.get("source_policy_version"));
        out.put("requested_sources", parseJsonList(run.get("requested_sources")));
        out.put("source_results", parseJsonList(run.get("source_results")));
        out.put("evidence_count", run.get("evidence_count"));
        out.put("matched_evidence_count", run.get("matched_evidence_count"));
        out.put("novel_evidence_count", run.get("novel_evidence_count"));
        out.put("ambiguous_evidence_count", run.get("ambiguous_evidence_count"));
        out.put("noise_evidence_count", run.get("noise_evidence_count"));
        out.put("discovered_topic_count", run.get("discovered_topic_count"));
        out.put("topic_count", run.get("topic_count"));
        out.put("fetch_request_count", run.get("fetch_request_count"));
        out.put("web_request_count", run.get("web_request_count"));
        out.put("cache_hit_count", run.get("cache_hit_count"));
        out.put("llm_request_count", run.get("llm_request_count"));
        out.put("llm_tokens", run.get("llm_tokens"));
        out.put("topic_modeling_error", errorCode.startsWith("ECOSYSTEM_TOPIC_MODELING_") ? run.get("error_message") : null);
        out.put("duration_ms", run.get("duration_ms"));
        out.put("stage_timings_ms", parseJsonMap(run.get("stage_timings_ms")));
        out.put("started_at", run.get("started_at"));
        out.put("finished_at", run.get("finished_at"));
        out.put("topics", topics);
        out.put("job_match", null);
        return ResponseEntity.ok(ApiEnvelope.ok(out));
    }

    @GetMapping("/evidence/{evidenceId}")
    public ApiEnvelope<Map<String, Object>> getEvidence(@PathVariable String evidenceId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT evidence_id, source_type, source_role, source_item_id, url, canonical_url,
                       title, raw_text, published_at, collected_at, time_window, `rank`,
                       metrics, canonical_entity, entity_type, tags, language, source_weight,
                       content_digest, first_seen_at, last_seen_at
                FROM ecosystem_trend_evidence
                WHERE evidence_id = ?
                LIMIT 1
                """,
                evidenceId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "ECOSYSTEM_TREND_EVIDENCE_NOT_FOUND", "生态趋势证据不存在");
        }
        Map<String, Object> row = rows.getFirst();
        Map<String, Object> out = new LinkedHashMap<>(row);
        out.put("metrics", parseJsonMap(row.get("metrics")));
        out.put("tags", parseJsonList(row.get("tags")));
        out.put("source_weight", row.get("source_weight") instanceof BigDecimal bd ? bd.doubleValue() : row.get("source_weight"));

        List<Map<String, Object>> semRows = jdbcTemplate.queryForList(
                """
                SELECT schema_version, entities, concepts, ecosystems, categories, use_cases,
                       resolution_state, novelty_hint, quality_score, source_quality_score,
                       matched_topic_ids, strong_singleton, reason_codes, analyzed_at
                FROM ecosystem_trend_evidence_semantics
                WHERE evidence_id = ?
                LIMIT 1
                """,
                evidenceId
        );
        if (semRows.isEmpty()) {
            out.put("semantic_analysis", null);
        } else {
            Map<String, Object> sem = new LinkedHashMap<>(semRows.getFirst());
            sem.put("entities", parseJsonList(sem.get("entities")));
            sem.put("concepts", parseJsonList(sem.get("concepts")));
            sem.put("ecosystems", parseJsonList(sem.get("ecosystems")));
            sem.put("categories", parseJsonList(sem.get("categories")));
            sem.put("use_cases", parseJsonList(sem.get("use_cases")));
            sem.put("matched_topic_ids", parseJsonList(sem.get("matched_topic_ids")));
            sem.put("reason_codes", parseJsonList(sem.get("reason_codes")));
            out.put("semantic_analysis", sem);
        }
        return ApiEnvelope.ok(out);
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

    private List<Object> parseJsonList(Object raw) {
        if (raw == null) return List.of();
        if (raw instanceof String s && !s.isBlank()) {
            try {
                return objectMapper.readValue(s, new TypeReference<>() {});
            } catch (Exception ignored) {
                return List.of();
            }
        }
        return List.of();
    }
}

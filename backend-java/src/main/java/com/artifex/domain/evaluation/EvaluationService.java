package com.artifex.domain.evaluation;

import com.artifex.auth.SessionAuthFilter;
import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiException;
import com.artifex.common.api.PageResult;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.outbox.OutboxPublisher;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicReference;

@Service
public class EvaluationService {

    private final JdbcTemplate jdbcTemplate;
    private final EvaluationConcurrencyGuard concurrencyGuard;
    private final OutboxPublisher outboxPublisher;
    private final ObjectMapper objectMapper;

    public EvaluationService(
            JdbcTemplate jdbcTemplate,
            EvaluationConcurrencyGuard concurrencyGuard,
            OutboxPublisher outboxPublisher,
            ObjectMapper objectMapper
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.concurrencyGuard = concurrencyGuard;
        this.outboxPublisher = outboxPublisher;
        this.objectMapper = objectMapper;
    }

    public record CreateCaseRequest(
            String caseId,
            String inputSummary,
            Object expected,
            Object actual,
            Map<String, Object> metadata
    ) {}

    public record CreateDatasetRequest(
            String datasetName,
            String evaluationType,
            String datasetVersion,
            String predictionModelVersion,
            String description,
            List<CreateCaseRequest> cases
    ) {}

    public record CreateRunRequest(
            String datasetId,
            String evaluationType,
            String modelVersion,
            Map<String, Object> thresholds,
            String notes
    ) {}

    @Transactional
    public Map<String, Object> createDataset(CreateDatasetRequest request) {
        WorkspacePermissions.require(WorkspacePermissions.ANALYSIS_RUN);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        if (request == null
                || isBlank(request.datasetName())
                || isBlank(request.evaluationType())
                || isBlank(request.datasetVersion())
                || isBlank(request.predictionModelVersion())
                || request.cases() == null
                || request.cases().isEmpty()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_EVALUATION_CONTENT", "数据集必填字段及 cases 不能为空");
        }

        Set<String> seenCaseIds = new HashSet<>();
        for (CreateCaseRequest c : request.cases()) {
            if (c == null || isBlank(c.caseId()) || isBlank(c.inputSummary())) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_EVALUATION_CONTENT", "每条评测用例必须包含 case_id 与 input_summary");
            }
            if (!seenCaseIds.add(c.caseId().trim())) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "DUPLICATE_EVALUATION_CASE", "存在重复的用例 ID: " + c.caseId());
            }
        }

        String contentSha256 = SessionAuthFilter.sha256Hex(toJson(request.cases()));
        List<Map<String, Object>> existing = jdbcTemplate.queryForList(
                """
                SELECT dataset_id
                FROM evaluation_datasets
                WHERE workspace_id = ?
                  AND evaluation_type = ?
                  AND dataset_name = ?
                  AND dataset_version = ?
                  AND content_sha256 = ?
                LIMIT 1
                """,
                workspaceId,
                request.evaluationType().trim(),
                request.datasetName().trim(),
                request.datasetVersion().trim(),
                contentSha256
        );
        if (!existing.isEmpty()) {
            throw new ApiException(
                    HttpStatus.CONFLICT,
                    "EVALUATION_DATASET_EXISTS",
                    "相同不可变评测数据集已经注册",
                    List.of(Map.of("dataset_id", existing.getFirst().get("dataset_id"))),
                    Map.of()
            );
        }

        String datasetId = "evalds_" + UUID.randomUUID().toString().replace("-", "");
        try {
            jdbcTemplate.update(
                    """
                    INSERT INTO evaluation_datasets (
                        dataset_id, workspace_id, dataset_name, evaluation_type, dataset_version,
                        prediction_model_version, description, sample_count, status, content_sha256, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ready', ?, NOW())
                    """,
                    datasetId,
                    workspaceId,
                    request.datasetName().trim(),
                    request.evaluationType().trim(),
                    request.datasetVersion().trim(),
                    request.predictionModelVersion().trim(),
                    request.description(),
                    request.cases().size(),
                    contentSha256
            );

            for (CreateCaseRequest c : request.cases()) {
                String internalCaseId = "evalcase_" + UUID.randomUUID().toString().replace("-", "");
                jdbcTemplate.update(
                        """
                        INSERT INTO evaluation_cases (
                            case_id, workspace_id, dataset_id, external_case_id,
                            input_summary, expected, actual, metadata, created_at
                        ) VALUES (?, ?, ?, ?, ?, CAST(? AS JSON), CAST(? AS JSON), CAST(? AS JSON), NOW())
                        """,
                        internalCaseId,
                        workspaceId,
                        datasetId,
                        c.caseId().trim(),
                        c.inputSummary(),
                        toJson(c.expected() == null ? Map.of() : c.expected()),
                        toJson(c.actual() == null ? Map.of() : c.actual()),
                        toJson(c.metadata() == null ? Map.of() : c.metadata())
                );
            }
        } catch (DataIntegrityViolationException ex) {
            throw new ApiException(HttpStatus.CONFLICT, "EVALUATION_DATASET_EXISTS", "相同不可变评测数据集已经注册");
        }

        return jdbcTemplate.queryForMap(
                """
                SELECT dataset_id, dataset_name, evaluation_type, dataset_version,
                       prediction_model_version, description, sample_count, status, created_at
                FROM evaluation_datasets
                WHERE workspace_id = ? AND dataset_id = ?
                """,
                workspaceId,
                datasetId
        );
    }

    public PageResult<Map<String, Object>> listDatasets(int page, int pageSize, String datasetType) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        StringBuilder where = new StringBuilder(" WHERE workspace_id = ? ");
        List<Object> params = new ArrayList<>();
        params.add(workspaceId);
        if (datasetType != null && !datasetType.isBlank()) {
            where.append(" AND evaluation_type = ? ");
            params.add(datasetType);
        }
        Long total = jdbcTemplate.queryForObject("SELECT COUNT(*) FROM evaluation_datasets " + where, Long.class, params.toArray());
        long safeTotal = total == null ? 0L : total;
        List<Object> pageParams = new ArrayList<>(params);
        pageParams.add(pageSize);
        pageParams.add((page - 1) * pageSize);

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT dataset_id, dataset_name, evaluation_type, dataset_version,
                       prediction_model_version, description, sample_count, status, created_at
                FROM evaluation_datasets
                """ + where + " ORDER BY created_at DESC, dataset_id ASC LIMIT ? OFFSET ? ",
                pageParams.toArray()
        );
        return PageResult.of(rows, page, pageSize, safeTotal);
    }

    public Map<String, Object> createRun(CreateRunRequest request, String idempotencyKey) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        if (request == null || request.datasetId() == null || request.datasetId().isBlank()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "dataset_id 不能为空");
        }

        AtomicReference<String> createdRunIdRef = new AtomicReference<>();
        return concurrencyGuard.executeIdempotent(
                workspaceId,
                idempotencyKey,
                createdRunIdRef::get,
                () -> {
                    List<Map<String, Object>> datasets = jdbcTemplate.queryForList(
                            """
                            SELECT dataset_id, evaluation_type, prediction_model_version, sample_count, status
                            FROM evaluation_datasets
                            WHERE workspace_id = ? AND dataset_id = ?
                            """,
                            workspaceId,
                            request.datasetId()
                    );
                    if (datasets.isEmpty()) {
                        throw new ApiException(HttpStatus.NOT_FOUND, "EVALUATION_DATASET_NOT_FOUND", "评测数据集不存在");
                    }
                    Map<String, Object> ds = datasets.getFirst();
                    if (!"ready".equals(ds.get("status"))) {
                        throw new ApiException(HttpStatus.CONFLICT, "EVALUATION_DATASET_ARCHIVED", "评测数据集已归档");
                    }

                    String runId = "evalrun_" + UUID.randomUUID().toString().replace("-", "");
                    EvaluationConcurrencyGuard.PermitStatus permit = concurrencyGuard.tryAcquire(workspaceId, runId);
                    if (!permit.acquired()) {
                        throw new ApiException(
                                HttpStatus.TOO_MANY_REQUESTS,
                                "EVALUATION_CONCURRENCY_LIMITED",
                                permit.reason(),
                                null,
                                Map.of("Retry-After", "5")
                        );
                    }

                    String evalType = (request.evaluationType() != null && !request.evaluationType().isBlank())
                            ? request.evaluationType()
                            : (String) ds.get("evaluation_type");
                    String modelVersion = (request.modelVersion() != null && !request.modelVersion().isBlank())
                            ? request.modelVersion()
                            : (String) ds.get("prediction_model_version");
                    int sampleCount = ((Number) ds.get("sample_count")).intValue();

                    try {
                        jdbcTemplate.update(
                                """
                                INSERT INTO evaluation_runs (
                                    run_id, workspace_id, dataset_id, evaluation_type, model_version,
                                    status, metrics, thresholds, primary_metric, metric_policy_version,
                                    sample_count, notes, started_at, created_at
                                ) VALUES (?, ?, ?, ?, ?, 'running', CAST('{}' AS JSON), CAST(? AS JSON), 'f1', 'v1', ?, ?, NOW(), NOW())
                                """,
                                runId,
                                workspaceId,
                                request.datasetId(),
                                evalType,
                                modelVersion,
                                toJson(request.thresholds() == null ? Map.of() : request.thresholds()),
                                sampleCount,
                                request.notes()
                        );
                    } catch (Exception ex) {
                        concurrencyGuard.release(runId);
                        throw ex;
                    }

                    createdRunIdRef.set(runId);
                    outboxPublisher.publishTask(
                            workspaceId,
                            "evaluation.run_created",
                            "evaluation_run",
                            runId,
                            Map.of(
                                    "run_id", runId,
                                    "dataset_id", request.datasetId(),
                                    "evaluation_type", evalType,
                                    "sample_count", sampleCount
                            )
                    );
                    Map<String, Object> resp = new LinkedHashMap<>();
                    resp.put("run_id", runId);
                    resp.put("dataset_id", request.datasetId());
                    resp.put("evaluation_type", evalType);
                    resp.put("model_version", modelVersion);
                    resp.put("status", "running");
                    resp.put("sample_count", sampleCount);
                    resp.put("idempotent_replay", false);
                    resp.put("concurrency", concurrencyGuard.snapshot(workspaceId));
                    return resp;
                },
                existingRunId -> {
                    Map<String, Object> existing = new LinkedHashMap<>(getRun(existingRunId));
                    existing.put("idempotent_replay", true);
                    return existing;
                }
        );
    }

    public Map<String, Object> getRun(String runId) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT run_id, evaluation_type, dataset_id, model_version, status,
                       metrics, thresholds,
                       primary_metric, metric_policy_version, sample_count, passed,
                       error_message, started_at, finished_at, created_at
                FROM evaluation_runs
                WHERE workspace_id = ? AND run_id = ?
                """,
                workspaceId,
                runId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "EVALUATION_RUN_NOT_FOUND", "评测任务不存在");
        }
        Map<String, Object> row = new LinkedHashMap<>(rows.getFirst());
        row.put("failed_cases_url", "/api/v1/evaluation/runs/" + runId + "/failures");
        return row;
    }

    public Map<String, Object> cancelRun(String runId) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        int updated = jdbcTemplate.update(
                """
                UPDATE evaluation_runs
                SET status = 'failed',
                    error_message = 'Cancelled by user request',
                    finished_at = NOW()
                WHERE workspace_id = ?
                  AND run_id = ?
                  AND status IN ('pending', 'running')
                """,
                workspaceId,
                runId
        );
        if (updated == 0) {
            Integer exists = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM evaluation_runs WHERE workspace_id = ? AND run_id = ?",
                    Integer.class,
                    workspaceId,
                    runId
            );
            if (exists == null || exists == 0) {
                throw new ApiException(HttpStatus.NOT_FOUND, "EVALUATION_RUN_NOT_FOUND", "评测任务不存在");
            }
            throw new ApiException(HttpStatus.CONFLICT, "EVALUATION_RUN_NOT_CANCELLABLE", "评测任务已结束，无法取消");
        }
        concurrencyGuard.release(runId);
        outboxPublisher.publishTask(
                workspaceId,
                "evaluation.run_cancelled",
                "evaluation_run",
                runId,
                Map.of("run_id", runId)
        );
        return Map.of(
                "run_id", runId,
                "status", "failed",
                "cancelled", true,
                "concurrency", concurrencyGuard.snapshot(workspaceId)
        );
    }

    public PageResult<Map<String, Object>> listFailures(String runId, int page, int pageSize) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Integer exists = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM evaluation_runs WHERE workspace_id = ? AND run_id = ?",
                Integer.class,
                workspaceId,
                runId
        );
        if (exists == null || exists == 0) {
            throw new ApiException(HttpStatus.NOT_FOUND, "EVALUATION_RUN_NOT_FOUND", "评测运行不存在");
        }
        Long total = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM evaluation_failures WHERE workspace_id = ? AND run_id = ?",
                Long.class,
                workspaceId,
                runId
        );
        long safeTotal = total == null ? 0L : total;
        if (safeTotal == 0L) {
            return PageResult.of(List.of(), page, pageSize, 0L);
        }
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT f.failure_id,
                       f.run_id,
                       COALESCE(c.external_case_id, f.case_id) AS case_id,
                       f.input_summary,
                       f.expected,
                       f.actual,
                       f.error_type,
                       f.note,
                       f.created_at
                FROM evaluation_failures f
                LEFT JOIN evaluation_cases c
                  ON c.workspace_id = f.workspace_id
                 AND c.case_id = f.case_id
                WHERE f.workspace_id = ? AND f.run_id = ?
                ORDER BY f.created_at ASC, f.failure_id ASC
                LIMIT ? OFFSET ?
                """,
                workspaceId,
                runId,
                pageSize,
                (page - 1) * pageSize
        );
        List<Map<String, Object>> items = new ArrayList<>(rows.size());
        for (Map<String, Object> row : rows) {
            Map<String, Object> item = new LinkedHashMap<>(row);
            item.put("expected", parseJsonValue(row.get("expected")));
            item.put("actual", parseJsonValue(row.get("actual")));
            items.add(item);
        }
        return PageResult.of(items, page, pageSize, safeTotal);
    }

    public PageResult<Map<String, Object>> listAcceptanceRuns(int page, int pageSize, String phase) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        StringBuilder where = new StringBuilder(" WHERE workspace_id = ? ");
        List<Object> params = new ArrayList<>(List.of(workspaceId));
        if (phase != null && !phase.isBlank()) {
            where.append(" AND phase = ? ");
            params.add(phase.trim());
        }
        Long total = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM evaluation_acceptance_runs " + where,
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
                SELECT run_id, phase, status, sample_limit, concurrency, is_sampled,
                       total_cases, completed_cases, failed_cases, progress,
                       profile_scenario, requested_model, effective_model,
                       dataset_id, dataset_version, taxonomy_sha256,
                       primary_metric, metric_policy_version, metrics, thresholds,
                       passed, error_message, attempt_count, requested_by,
                       started_at, finished_at, created_at, updated_at
                FROM evaluation_acceptance_runs
                """ + where + " ORDER BY created_at DESC LIMIT ? OFFSET ? ",
                pageParams.toArray()
        );
        List<Map<String, Object>> formatted = rows.stream().map(this::formatAcceptanceRunSummary).toList();
        return PageResult.of(formatted, page, pageSize, safeTotal);
    }

    public Map<String, Object> getAcceptanceRunDetail(String runId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT run_id, phase, status, sample_limit, concurrency, is_sampled,
                       total_cases, completed_cases, failed_cases, progress,
                       profile_scenario, requested_model, effective_model,
                       dataset_id, dataset_version, taxonomy_sha256,
                       primary_metric, metric_policy_version, metrics, thresholds,
                       passed, error_message, attempt_count, requested_by,
                       report, prediction_sha256, llm_profile,
                       started_at, finished_at, created_at, updated_at
                FROM evaluation_acceptance_runs
                WHERE workspace_id = ? AND run_id = ?
                LIMIT 1
                """,
                workspaceId,
                runId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "EVALUATION_ACCEPTANCE_RUN_NOT_FOUND", "验收评测运行不存在");
        }
        Map<String, Object> row = rows.getFirst();
        Map<String, Object> detail = new LinkedHashMap<>(formatAcceptanceRunSummary(row));
        Map<String, Object> report = parseJsonMap(row.get("report"));
        detail.put("report", report.isEmpty() && row.get("report") == null ? null : report);
        detail.put("failures", extractAcceptanceFailures(report));
        detail.put("unmapped_diagnostics", extractUnmappedDiagnostics(report));
        detail.put("prediction_sha256", parseJsonMap(row.get("prediction_sha256")));
        detail.put("llm_profile", parseJsonMap(row.get("llm_profile")));
        detail.put("limitations", List.of());
        return detail;
    }

    public Map<String, Object> concurrencySnapshot() {
        return concurrencyGuard.snapshot(WorkspaceContext.requireWorkspaceId());
    }

    private Map<String, Object> formatAcceptanceRunSummary(Map<String, Object> row) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("run_id", row.get("run_id"));
        out.put("phase", row.get("phase"));
        out.put("status", row.get("status"));
        out.put("sample_limit", row.get("sample_limit"));
        out.put("concurrency", row.get("concurrency"));
        out.put("is_sampled", toBool(row.get("is_sampled")));
        out.put("total_cases", toInt(row.get("total_cases")));
        out.put("completed_cases", toInt(row.get("completed_cases")));
        out.put("failed_cases", toInt(row.get("failed_cases")));
        out.put("progress", formatAcceptanceProgress(parseJsonMap(row.get("progress"))));
        out.put("profile_scenario", row.get("profile_scenario"));
        out.put("requested_model", row.get("requested_model"));
        out.put("effective_model", row.get("effective_model"));
        out.put("dataset_id", row.get("dataset_id"));
        out.put("dataset_version", row.get("dataset_version"));
        out.put("taxonomy_sha256", row.get("taxonomy_sha256"));
        out.put("primary_metric", row.get("primary_metric"));
        out.put("metric_policy_version", row.get("metric_policy_version"));
        out.put("metrics", parseJsonMap(row.get("metrics")));
        out.put("thresholds", parseJsonMap(row.get("thresholds")));
        out.put("passed", row.get("passed") == null ? null : toBool(row.get("passed")));
        out.put("error_message", row.get("error_message"));
        out.put("attempt_count", toInt(row.get("attempt_count")));
        out.put("requested_by", row.get("requested_by"));
        out.put("started_at", row.get("started_at"));
        out.put("finished_at", row.get("finished_at"));
        out.put("created_at", row.get("created_at"));
        out.put("updated_at", row.get("updated_at"));
        return out;
    }

    private List<Map<String, Object>> formatAcceptanceProgress(Map<String, Object> raw) {
        List<Map<String, Object>> entries = new ArrayList<>();
        for (String phase : List.of("jd", "resume", "matching")) {
            Object val = raw.get(phase);
            if (val instanceof Map<?, ?> m) {
                Map<String, Object> item = new LinkedHashMap<>();
                item.put("phase", phase);
                item.put("finished", toInt(m.get("finished")));
                item.put("total", toInt(m.get("total")));
                item.put("succeeded", toInt(m.get("succeeded")));
                item.put("failed", toInt(m.get("failed")));
                entries.add(item);
            }
        }
        return entries;
    }

    private List<Map<String, Object>> extractAcceptanceFailures(Map<String, Object> report) {
        if (report == null || !(report.get("failures") instanceof List<?> rawList)) {
            return List.of();
        }
        List<Map<String, Object>> out = new ArrayList<>();
        for (Object elem : rawList) {
            if (elem instanceof Map<?, ?> m) {
                Map<String, Object> item = new LinkedHashMap<>();
                item.put("case_id", m.get("case_id") == null ? "" : String.valueOf(m.get("case_id")));
                item.put("score", m.get("score") instanceof Number n ? n.doubleValue() : null);
                item.put("components", m.get("components") instanceof Map<?, ?> c ? c : Map.of());
                item.put("missing_prediction", Boolean.TRUE.equals(m.get("missing_prediction")));
                item.put("error_type", m.get("error_type") == null ? null : String.valueOf(m.get("error_type")));
                item.put("error", m.get("error") == null ? null : String.valueOf(m.get("error")));
                out.add(item);
            }
        }
        return out;
    }

    private List<Map<String, String>> extractUnmappedDiagnostics(Map<String, Object> report) {
        if (report == null || !(report.get("unmapped_diagnostics") instanceof List<?> rawList)) {
            return List.of();
        }
        List<Map<String, String>> out = new ArrayList<>();
        for (Object elem : rawList) {
            if (elem instanceof Map<?, ?> m) {
                Map<String, String> item = new LinkedHashMap<>();
                m.forEach((k, v) -> item.put(String.valueOf(k), v == null ? "" : String.valueOf(v)));
                out.add(item);
            }
        }
        return out;
    }

    private Object parseJsonValue(Object raw) {
        if (raw == null) {
            return null;
        }
        if (raw instanceof String s) {
            try {
                return objectMapper.readValue(s, Object.class);
            } catch (Exception ignored) {
                return s;
            }
        }
        return raw;
    }

    private Map<String, Object> parseJsonMap(Object raw) {
        if (raw == null) {
            return Map.of();
        }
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

    private static boolean isBlank(String value) {
        return value == null || value.isBlank();
    }

    private static boolean toBool(Object val) {
        if (val instanceof Boolean b) {
            return b;
        }
        if (val instanceof Number n) {
            return n.intValue() != 0;
        }
        return false;
    }

    private static int toInt(Object val) {
        return val instanceof Number n ? n.intValue() : 0;
    }

    private String toJson(Object obj) {
        try {
            return objectMapper.writeValueAsString(obj);
        } catch (Exception ex) {
            return "{}";
        }
    }
}
